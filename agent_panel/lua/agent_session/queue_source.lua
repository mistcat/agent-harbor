-- The queue's `gh-project` source: a GitHub Project's cards, read by a refresh that never runs inside a read.
-- A read answers from the cache (queue-source.json) at once and, when a refresh is due, starts one detached
-- (`agent-session queue __refresh`, Task 1's `set -m` job). `queue sync` runs the refresh inline.
--
-- PR lookups (MERGE_CHECK=gh, QUEUE_META=pr) and project fields without a gh-project source
-- (QUEUE_META_PROJECT) ride the same refresh; their results go in queue-meta.json.
--
-- Files in cfg.state:
--   queue-meta.json     { version, project = { fetched_at, cards }, pr = { <branch> = { fetched_at, number, state,
--                       review, checks, head_sha, merge_sha } }, pr_checked_at }
--   queue-source.json   { version, source, fetched_at, cards = [{ key, title, fields, assignees, kind, number }] },
--                       written only after every page was read
--   queue-refresh.json  { attempted_at, finished_at, errors = { source, project, pr } }
--   queue-refresh.lock  held by a running refresh; stale after REFRESH_LOCK_STALE_S
--
-- The GraphQL shapes: the query, cursor paging, single-select and text values, the `Title` text value and draft
-- cards were sampled on 2026-12-08 (tests/fixtures/gh/README.md). ASSUMED, unsampled: number, date, iteration and
-- user values; Issue and PullRequest content with `number`; archived cards. Only user-owned projects are read.
local util = require("agent_session.util")

local M = {}

M.GH_TIMEOUT_S = 4            -- each gh call
M.MAX_PAGES = 20
M.FRESH_S = 60                -- a cache this young needs no refresh
M.THROTTLE_S = 60             -- a refresh starts at most this often, whether or not the last one worked
M.STALE_S = 120               -- a cache older than this is stale: a refresh was due and didn't land
M.REFRESH_LOCK_STALE_S = 120
M.PR_EVERY_S = 300            -- a branch's PR is looked up again at most this often, unless final or settled
M.PR_SETTLED_EVERY_S = 3600   -- a merged PR off the tip, or a closed PR whose head is the tip, while the tip
                              -- hasn't moved since the lookup
M.PR_MAX = 20                 -- PR lookups per refresh
M.SYNC_WAIT_S = 5             -- `queue sync` waits this long for a refresh a read started

-- Must equal tests/fakegh.py's PR_FIELDS. Sampled 2026-12-08: state is an uppercase enum, reviewDecision is ""
-- with no review, statusCheckRollup is [] with no checks, mergeCommit is { oid }. ASSUMED: open PRs (null
-- mergeCommit), and the entries inside statusCheckRollup (CheckRun status/conclusion, StatusContext state).
M.PR_FIELDS = "number,state,isDraft,reviewDecision,statusCheckRollup,mergeCommit,mergedAt,headRefOid,headRefName"

-- Must equal tests/fakegh.py's GRAPHQL_QUERY (a test checks the argument sent).
M.QUERY = [[query($login:String!,$number:Int!,$c:String){ user(login:$login){ projectV2(number:$number){
  items(first:100, after:$c, orderBy:{field:POSITION, direction:ASC}){ pageInfo{ hasNextPage endCursor }
    nodes{ id isArchived
      content{ __typename ... on DraftIssue{ title } ... on Issue{ title number } ... on PullRequest{ title number } }
      fieldValues(first:30){ nodes{ __typename
        ... on ProjectV2ItemFieldSingleSelectValue{ name field{ ... on ProjectV2FieldCommon{ name } } }
        ... on ProjectV2ItemFieldTextValue{ text field{ ... on ProjectV2FieldCommon{ name } } }
        ... on ProjectV2ItemFieldNumberValue{ number field{ ... on ProjectV2FieldCommon{ name } } }
        ... on ProjectV2ItemFieldDateValue{ date field{ ... on ProjectV2FieldCommon{ name } } }
        ... on ProjectV2ItemFieldIterationValue{ title field{ ... on ProjectV2FieldCommon{ name } } }
        ... on ProjectV2ItemFieldUserValue{ users(first:5){ nodes{ login } } field{ ... on ProjectV2FieldCommon{ name } } }
      } } } } } } }]]

local function path(cfg, name)
  return cfg.state .. "/" .. name
end

-- util.run with a time limit: the result also says whether it timed out.
function M.bounded(argv, seconds, opts)
  local o = { timeout = seconds }
  for k, v in pairs(opts or {}) do o[k] = v end
  return util.run(argv, o)
end

function M.gh()
  return util.which("gh")
end

local function first_line(text)
  local line = (text or ""):match("^%s*([^\n]*)") or ""
  return line ~= "" and line or nil
end

-- One card from a node, or nil for an archived one. Fields by name (their order varies); the `Title` text value
-- repeats content.title and is skipped. A user field's logins are the card's assignees.
-- A card whose content is null (an item the token can't read, such as one from a private repo; reasoned, not
-- sampled) is skipped like an archived one, and counted: nil, "unreadable".
local function card_of(node)
  if type(node) ~= "table" or node.isArchived == true then return nil end
  if type(node.id) ~= "string" then error("a card with no id") end
  if type(node.content) ~= "table" then return nil, "unreadable" end
  local content = node.content
  if type(content.title) ~= "string" then error("a card with no title") end
  local fields, assignees = {}, {}
  local values = type(node.fieldValues) == "table" and node.fieldValues.nodes or {}
  for _, v in ipairs(type(values) == "table" and values or {}) do
    local name = type(v) == "table" and type(v.field) == "table" and v.field.name or nil
    if type(name) == "string" and name ~= "Title" then
      if type(v.users) == "table" and type(v.users.nodes) == "table" then
        for _, u in ipairs(v.users.nodes) do
          if type(u) == "table" and type(u.login) == "string" then assignees[#assignees + 1] = u.login end
        end
      else
        local value = v.name or v.text or v.number or v.date or v.title
        if value ~= nil then fields[name] = value end
      end
    end
  end
  return { key = node.id, title = content.title, kind = content.__typename, number = tonumber(content.number),
           fields = fields, assignees = assignees }
end

-- One page's cards and the next cursor (nil on the last page). Raises on any shape it doesn't know.
local function parse_page(text)
  local data = rex.json.decode(text)
  if type(data) ~= "table" or type(data.data) ~= "table" then error("unexpected answer from gh") end
  local user = data.data.user
  if type(user) ~= "table" then error("no such user's project (only user-owned projects are read)") end
  if type(user.projectV2) ~= "table" then error("no such project") end
  local items = user.projectV2.items
  if type(items) ~= "table" or type(items.nodes) ~= "table" then error("unexpected answer from gh") end
  local cards, skipped = {}, 0
  for _, node in ipairs(items.nodes) do
    local c, why = card_of(node)
    if c then cards[#cards + 1] = c elseif why == "unreadable" then skipped = skipped + 1 end
  end
  local info = type(items.pageInfo) == "table" and items.pageInfo or {}
  local cursor = info.hasNextPage == true and type(info.endCursor) == "string" and info.endCursor or nil
  if info.hasNextPage == true and not cursor then error("a page with more to come but no cursor") end
  return cards, cursor, skipped
end

-- Every card of a user's Project, in board order, archived and unreadable ones dropped (the third result counts the
-- unreadable ones); or nil and why. Any failed, timed-out or unparsable page fails the whole read.
function M.fetch_project(cfg, owner, number)
  local gh = M.gh()
  if not gh then return nil, "gh not found" end
  local cards, cursor, skipped = {}, nil, 0
  for _ = 1, M.MAX_PAGES do
    local argv = { gh, "api", "graphql", "-f", "query=" .. M.QUERY, "-f", "login=" .. owner,
                   "-F", "number=" .. tostring(number) }
    if cursor then
      argv[#argv + 1] = "-f"
      argv[#argv + 1] = "c=" .. cursor
    end
    local r = M.bounded(argv, M.GH_TIMEOUT_S, { cwd = cfg.root })
    if r.timed_out then return nil, "gh timed out after " .. M.GH_TIMEOUT_S .. " s" end
    if not r.ok then return nil, "gh failed: " .. (first_line(r.stderr) or ("exit " .. tostring(r.code))) end
    local ok, page, next_cursor, n = pcall(parse_page, r.stdout)
    if not ok then return nil, (tostring(page):gsub("^.-:%d+: ", "")) end
    for _, c in ipairs(page) do cards[#cards + 1] = c end
    skipped = skipped + n
    cursor = next_cursor
    if not cursor then return cards, nil, skipped end
  end
  return nil, "more than " .. M.MAX_PAGES .. " pages"
end

local FAILED = { FAILURE = true, TIMED_OUT = true, CANCELLED = true, ACTION_REQUIRED = true,
                 STARTUP_FAILURE = true, ERROR = true }

-- The combined check result: failing if any failed, else pending if any isn't finished, else passing; nil for none.
local function checks_of(rollup)
  if type(rollup) ~= "table" or #rollup == 0 then return nil end
  local failing, pending = false, false
  for _, c in ipairs(rollup) do
    if type(c) == "table" then
      if c.state ~= nil and c.status == nil then          -- a StatusContext (assumed shape)
        if FAILED[c.state] then failing = true elseif c.state ~= "SUCCESS" then pending = true end
      elseif c.status ~= "COMPLETED" then
        pending = true
      elseif FAILED[c.conclusion] then
        failing = true
      end
    end
  end
  if failing then return "failing" end
  if pending then return "pending" end
  return "passing"
end

local REVIEWS = { APPROVED = "approved", CHANGES_REQUESTED = "changes requested" }

-- One branch's PR, as the queue keeps it: of several, the one whose head is the branch's tip wins, then an open
-- one, then a merged one, then the newest (an old merged PR on a reused branch never stands in for the open
-- one). A branch with none gives { fetched_at } alone. nil and why when gh fails.
function M.fetch_pr(cfg, branch, tip)
  local gh = M.gh()
  if not gh then return nil, "gh not found" end
  local r = M.bounded({ gh, "pr", "list", "--head", branch, "--state", "all", "--limit", "5", "--json",
                        M.PR_FIELDS }, M.GH_TIMEOUT_S, { cwd = cfg.root })
  if r.timed_out then return nil, "gh timed out after " .. M.GH_TIMEOUT_S .. " s" end
  if not r.ok then return nil, "gh failed: " .. (first_line(r.stderr) or ("exit " .. tostring(r.code))) end
  local ok, list = pcall(rex.json.decode, r.stdout)
  if not ok or type(list) ~= "table" then return nil, "unexpected answer from gh" end
  local best, rank = nil, nil
  for _, p in ipairs(list) do
    if type(p) == "table" and tonumber(p.number) then
      local k = (tip and p.headRefOid == tip and 10 or 0)
                + ((p.state == "OPEN" and 3) or (p.state == "MERGED" and 2) or 1)
      if not best or k > rank or (k == rank and tonumber(p.number) > tonumber(best.number)) then best, rank = p, k end
    end
  end
  local now = os.time()
  if not best then return { fetched_at = now } end
  local state = ({ MERGED = "merged", CLOSED = "closed" })[best.state] or (best.isDraft == true and "draft" or "open")
  return { fetched_at = now, number = tonumber(best.number), state = state, review = REVIEWS[best.reviewDecision],
           checks = checks_of(best.statusCheckRollup),
           head_sha = type(best.headRefOid) == "string" and best.headRefOid or nil,
           merge_sha = type(best.mergeCommit) == "table" and best.mergeCommit.oid or nil }
end

-- The cards the source's filter keeps.
function M.filter(src, cards)
  if not src.field then return cards end
  local out = {}
  for _, c in ipairs(cards) do
    if tostring(c.fields[src.field]) == src.value then out[#out + 1] = c end
  end
  return out
end

local function read_json(p)
  local text = util.read(p)
  if text == nil then return nil end
  local ok, data = pcall(rex.json.decode, text)
  if ok and type(data) == "table" then return data end
  return nil
end

local function object(map)
  local keys = {}
  for k in pairs(map or {}) do keys[#keys + 1] = k end
  table.sort(keys)
  local list = {}
  for i, k in ipairs(keys) do list[i] = { k, map[k] } end
  return util.json_object(list)
end

local function write_refresh(cfg, rec)
  util.write_atomic(path(cfg, "queue-refresh.json"), util.json(util.json_object({
    { "attempted_at", rec.attempted_at }, { "finished_at", rec.finished_at },
    { "errors", util.json_object({ { "source", rec.errors.source }, { "project", rec.errors.project },
                                   { "pr", rec.errors.pr } }) } })) .. "\n")
end

local function cards_json(cards)
  local list = {}
  for i, c in ipairs(cards) do
    list[i] = util.json_object({ { "key", c.key }, { "title", c.title }, { "fields", object(c.fields) },
                                 { "assignees", c.assignees or {} }, { "kind", c.kind }, { "number", c.number } })
  end
  return list
end

-- queue-meta.json, always a table with project (or nil) and pr (a map).
function M.meta(cfg)
  local data = read_json(path(cfg, "queue-meta.json")) or {}
  data.pr = type(data.pr) == "table" and data.pr or {}
  if type(data.project) ~= "table" or type(data.project.cards) ~= "table" then data.project = nil end
  return data
end

local function write_meta(cfg, meta)
  local branches = {}
  for b in pairs(meta.pr) do branches[#branches + 1] = b end
  table.sort(branches)
  local prs = {}
  for i, b in ipairs(branches) do
    local p = meta.pr[b]
    prs[i] = { b, util.json_object({ { "fetched_at", p.fetched_at }, { "number", p.number }, { "state", p.state },
      { "review", p.review }, { "checks", p.checks }, { "head_sha", p.head_sha }, { "merge_sha", p.merge_sha },
      { "tip", p.tip } }) }
  end
  local project = meta.project and util.json_object({ { "fetched_at", meta.project.fetched_at },
                                                      { "cards", cards_json(meta.project.cards) } }) or nil
  util.write_atomic(path(cfg, "queue-meta.json"), util.json(util.json_object({
    { "version", 1 }, { "project", project }, { "pr", util.json_object(prs) },
    { "pr_checked_at", meta.pr_checked_at } })) .. "\n")
end

function M.refresh_record(cfg)
  return read_json(path(cfg, "queue-refresh.json"))
end

-- Which providers the config asks for: wants.project (field names) and wants.pr (MERGE_CHECK=gh or QUEUE_META=pr).
function M.wants(cfg)
  local w = { pr = cfg.merge_check == "gh" }
  for _, p in ipairs(cfg.queue_meta or {}) do
    if p.name == "project" then w.project = p.fields or {} end
    if p.name == "pr" then w.pr = true end
  end
  return w
end

-- Whether a read has anything to refresh through gh.
function M.uses_gh(cfg)
  local w = M.wants(cfg)
  return (cfg.queue_source and cfg.queue_source.type == "gh-project") or w.pr or w.project ~= nil
end

local function write_cache(cfg, src, cards, now)
  local list = cards_json(cards)
  local ok, err = util.write_atomic(path(cfg, "queue-source.json"), util.json(util.json_object({
    { "version", 1 }, { "source", src.spec }, { "fetched_at", now }, { "cards", list } })) .. "\n")
  if not ok then error("can't write " .. path(cfg, "queue-source.json") .. ": " .. tostring(err)) end
end

local function refresh_lock_live(cfg)
  local t = util.mtime(path(cfg, "queue-refresh.lock"))
  return t ~= nil and os.time() - t <= M.REFRESH_LOCK_STALE_S
end

-- One refresh under queue-refresh.lock: records the attempt; reads the gh-project source (replacing the cache only
-- when every page was read); reads QUEUE_META_PROJECT's cards when project fields are asked for without a gh-project
-- source; looks up the PRs that are due. Returns { source = .., project = .., pr = .. }, each { cards = n } /
-- { checked = n } or { error = msg }, present only when that part ran. Waits up to wait_s (default 0) for another
-- refresh, then dies "a refresh is already running".
function M.refresh(cfg, wait_s)
  util.must({ "mkdir", "-p", cfg.state })
  local src = cfg.queue_source
  return util.with_lock(path(cfg, "queue-refresh.lock"), { wait_s = wait_s or 0, stale_s = M.REFRESH_LOCK_STALE_S,
    busy = function() return "a refresh is already running" end }, function()
    local rec = read_json(path(cfg, "queue-refresh.json")) or {}
    rec.errors = type(rec.errors) == "table" and rec.errors or {}
    rec.attempted_at = os.time()
    write_refresh(cfg, rec)
    local report = {}
    if src and src.type == "gh-project" then
      local cards, err, skipped = M.fetch_project(cfg, src.owner, src.number)
      if cards then
        cards = M.filter(src, cards)
        write_cache(cfg, src, cards, os.time())
        report.source = { cards = #cards, skipped = skipped }
        rec.errors.source = nil
      else
        report.source = { error = err }
        rec.errors.source = err
      end
    end
    local wants = M.wants(cfg)
    local meta, meta_changed = M.meta(cfg), false
    local mp = cfg.queue_meta_project
    if wants.project and not (src and src.type == "gh-project") and mp then
      local cards, err = M.fetch_project(cfg, mp.owner, mp.number)
      if cards then
        meta.project, meta_changed = { fetched_at = os.time(), cards = cards }, true
        report.project = { cards = #cards }
        rec.errors.project = nil
      else
        report.project = { error = err }
        rec.errors.project = err
      end
    end
    if wants.pr then
      local ok, branches = pcall(function() return require("agent_session.queue").pr_branches(cfg, os.time()) end)
      local n, err = 0, nil
      for _, b in ipairs(ok and branches or {}) do
        if n >= M.PR_MAX then break end
        local branch = b.branch
        local c = meta.pr[branch]
        -- A merged PR is final only while its head is the branch's tip: a branch name reused for new work gets
        -- its PR looked up again, on the usual 300 s rule. A closed PR is never final: it can be reopened, or a
        -- new PR opened from the same commit.
        -- Settled, checked hourly while the tip is the one it was looked up at: a merged PR with another head, or
        -- a closed PR whose head is the tip (closed PRs only pile up, so each one can't cost a lookup every
        -- 300 s). A closed PR with another head is a branch being reworked, whose new PR is due any time: the
        -- 300 s rule, as is any PR once the tip moves.
        local final = c and c.state == "merged" and c.head_sha == b.tip
        local settled = c and c.tip == b.tip
                        and (c.state == "merged" or (c.state == "closed" and c.head_sha == b.tip))
        local every = settled and M.PR_SETTLED_EVERY_S or M.PR_EVERY_S
        local due = not c or (not final and os.time() - (tonumber(c.fetched_at) or 0) >= every)
        if due then
          n = n + 1
          local pr, e = M.fetch_pr(cfg, branch, b.tip)
          if not pr then
            err = e
            break
          end
          pr.tip = b.tip
          meta.pr[branch], meta_changed = pr, true
        end
      end
      if err then
        report.pr = { error = err }
        rec.errors.pr = err
      else
        report.pr = { checked = n }
        rec.errors.pr = nil
        meta.pr_checked_at, meta_changed = os.time(), true
      end
    end
    if meta_changed then write_meta(cfg, meta) end
    rec.finished_at = os.time()
    write_refresh(cfg, rec)
    return report
  end)
end

-- Whether the cache's recorded spec names src, however either was written (so a re-setup that spells the same
-- board differently keeps showing its cards until the next refresh).
local function cached_for(spec, src)
  if spec == src.spec then return true end
  if type(spec) ~= "string" then return false end
  local config = require("agent_session.config")
  local ok, old = pcall(config.validate, "QUEUE_SOURCE", spec)
  return ok and config.same_source(old, src)
end

-- The cache: { cards, fetched_at, age, stale, error } or nil when there is none (or it holds another source).
-- error is the last refresh's, else nil.
function M.cache(cfg, now)
  local src = cfg.queue_source
  local rec = read_json(path(cfg, "queue-refresh.json"))
  local err = rec and type(rec.errors) == "table" and rec.errors.source or nil
  local data = read_json(path(cfg, "queue-source.json"))
  if not data or not cached_for(data.source, src) or type(data.cards) ~= "table" or type(data.fetched_at) ~= "number" then
    return nil, err, rec
  end
  for _, c in ipairs(data.cards) do
    c.fields = type(c.fields) == "table" and c.fields or {}
    c.assignees = type(c.assignees) == "table" and c.assignees or {}
  end
  local age = math.max(now - data.fetched_at, 0)
  return { cards = data.cards, fetched_at = data.fetched_at, age = age, stale = age > M.STALE_S, error = err }, err, rec
end

-- Start a detached refresh when one is due: for a gh-project source no cache or one at least FRESH_S old (PR and
-- project lookups ride along), else (PR or project lookups only) just the throttle; no attempt in THROTTLE_S, and
-- no live lock. Never waits and never makes the state directory (the refresh does). Returns true if started.
function M.kick(cfg, cache, rec, now)
  local src = cfg.queue_source
  if src and src.type == "gh-project" and cache and cache.age < M.FRESH_S then return false end
  if rec and type(rec.attempted_at) == "number" and now - rec.attempted_at < M.THROTTLE_S then return false end
  if refresh_lock_live(cfg) then return false end
  local bin = util.args.bin_dir
  if not bin then return false end
  util.run({ "/bin/bash", "-c", 'set -m; "$@" </dev/null >/dev/null 2>&1 & set +m', "queue-refresh",
             bin .. "/agent-session", "queue", "__refresh" }, { cwd = cfg.root, stdout = false, stderr = false })
  return true
end

return M
