-- The queue's `gh-project` source: a GitHub Project's cards, read by a refresh that never runs inside a read.
-- A read answers from the cache (queue-source.json) at once and, when a refresh is due, starts one detached
-- (`agent-session queue __refresh`, Task 1's `set -m` job). `queue sync` runs the refresh inline.
--
-- Files in cfg.state:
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
local function card_of(node)
  if type(node) ~= "table" or node.isArchived == true then return nil end
  local content = type(node.content) == "table" and node.content or {}
  if type(node.id) ~= "string" or type(content.title) ~= "string" then error("a card with no id or title") end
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
  local cards = {}
  for _, node in ipairs(items.nodes) do
    local c = card_of(node)
    if c then cards[#cards + 1] = c end
  end
  local info = type(items.pageInfo) == "table" and items.pageInfo or {}
  local cursor = info.hasNextPage == true and type(info.endCursor) == "string" and info.endCursor or nil
  if info.hasNextPage == true and not cursor then error("a page with more to come but no cursor") end
  return cards, cursor
end

-- Every card of a user's Project, in board order, archived ones dropped; or nil and why. Any failed, timed-out
-- or unparsable page fails the whole read.
function M.fetch_project(cfg, owner, number)
  local gh = M.gh()
  if not gh then return nil, "gh not found" end
  local cards, cursor = {}, nil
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
    local ok, page, next_cursor = pcall(parse_page, r.stdout)
    if not ok then return nil, (tostring(page):gsub("^.-:%d+: ", "")) end
    for _, c in ipairs(page) do cards[#cards + 1] = c end
    cursor = next_cursor
    if not cursor then return cards end
  end
  return nil, "more than " .. M.MAX_PAGES .. " pages"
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

local function write_cache(cfg, src, cards, now)
  local list = {}
  for i, c in ipairs(cards) do
    list[i] = util.json_object({ { "key", c.key }, { "title", c.title }, { "fields", object(c.fields) },
                                 { "assignees", c.assignees or {} }, { "kind", c.kind }, { "number", c.number } })
  end
  local ok, err = util.write_atomic(path(cfg, "queue-source.json"), util.json(util.json_object({
    { "version", 1 }, { "source", src.spec }, { "fetched_at", now }, { "cards", list } })) .. "\n")
  if not ok then error("can't write " .. path(cfg, "queue-source.json") .. ": " .. tostring(err)) end
end

local function refresh_lock_live(cfg)
  local t = util.mtime(path(cfg, "queue-refresh.lock"))
  return t ~= nil and os.time() - t <= M.REFRESH_LOCK_STALE_S
end

-- One refresh under queue-refresh.lock: records the attempt, reads every page, and replaces the cache only when
-- all of it was read. Returns { source = { cards = n } | { error = msg } }. Dies "a refresh is already running"
-- when another holds the lock.
function M.refresh(cfg)
  util.must({ "mkdir", "-p", cfg.state })
  local src = cfg.queue_source
  return util.with_lock(path(cfg, "queue-refresh.lock"), { wait_s = 0, stale_s = M.REFRESH_LOCK_STALE_S,
    busy = function() return "a refresh is already running" end }, function()
    local rec = read_json(path(cfg, "queue-refresh.json")) or {}
    rec.errors = type(rec.errors) == "table" and rec.errors or {}
    rec.attempted_at = os.time()
    write_refresh(cfg, rec)
    local report = {}
    local cards, err = M.fetch_project(cfg, src.owner, src.number)
    if cards then
      cards = M.filter(src, cards)
      write_cache(cfg, src, cards, os.time())
      report.source = { cards = #cards }
      rec.errors.source = nil
    else
      report.source = { error = err }
      rec.errors.source = err
    end
    rec.finished_at = os.time()
    write_refresh(cfg, rec)
    return report
  end)
end

-- The cache: { cards, fetched_at, age, stale, error } or nil when there is none (or it holds another source).
-- error is the last refresh's, else nil.
function M.cache(cfg, now)
  local src = cfg.queue_source
  local rec = read_json(path(cfg, "queue-refresh.json"))
  local err = rec and type(rec.errors) == "table" and rec.errors.source or nil
  local data = read_json(path(cfg, "queue-source.json"))
  if not data or data.source ~= src.spec or type(data.cards) ~= "table" or type(data.fetched_at) ~= "number" then
    return nil, err, rec
  end
  for _, c in ipairs(data.cards) do
    c.fields = type(c.fields) == "table" and c.fields or {}
    c.assignees = type(c.assignees) == "table" and c.assignees or {}
  end
  local age = math.max(now - data.fetched_at, 0)
  return { cards = data.cards, fetched_at = data.fetched_at, age = age, stale = age > M.STALE_S, error = err }, err, rec
end

-- Start a detached refresh when one is due: no cache or one at least FRESH_S old, no attempt in THROTTLE_S, and
-- no live lock. Never waits and never makes the state directory (the refresh does). Returns true if started.
function M.kick(cfg, cache, rec, now)
  if cache and cache.age < M.FRESH_S then return false end
  if rec and type(rec.attempted_at) == "number" and now - rec.attempted_at < M.THROTTLE_S then return false end
  if refresh_lock_live(cfg) then return false end
  local bin = util.args.bin_dir
  if not bin then return false end
  util.run({ "/bin/bash", "-c", 'set -m; "$@" </dev/null >/dev/null 2>&1 & set +m', "queue-refresh",
             bin .. "/agent-session", "queue", "__refresh" }, { cwd = cfg.root, stdout = false, stderr = false })
  return true
end

return M
