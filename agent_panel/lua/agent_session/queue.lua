-- `agent-session queue`: the fleet queue's commands, its files and the list. The pure rules live in
-- queue_model.lua; this file reads and writes $STATE and (from Task 6 on) asks git and Rex.
--
-- Files in cfg.state (see ai-ops/plans/2026-12-06-fleet-queue.md, "Decisions this plan makes"):
--   queue.json              what the user's commands set; written only by them, under queue.lock
--   queue-suggestions.json  suggestions, written only by suggest, apply and reject, under the same lock
--   queue-seen.json         what reads learn (tips, merged_at); written by reads, only when it changed
-- A read takes no lock and never makes the state directory.
local util = require("agent_session.util")
local model = require("agent_session.queue_model")

local M = {}

M.LOCK_WAIT_S = 3    -- how long a write waits for another to finish
M.LOCK_STALE_S = 10  -- a lock older than this was left by a write that died: it is cleared

M.USAGE = [[
agent-session queue [--json]
agent-session queue add "<title>" [--id <id>] [--agent <name>] [--after <id>] [--at <N>]
agent-session queue order <id> <N>
agent-session queue link <id> <agent>
agent-session queue after <id> <other>
agent-session queue done <id> [--deployed]
agent-session queue rm <id>
agent-session queue suggest <add|order|link|after|done> <args as for that command>
agent-session queue suggestions
agent-session queue apply <sid>
agent-session queue reject <sid>
agent-session queue setup [--deploy-ref <ref> | --deploy-tag <glob> | --manual] [--merge-check git|gh|manual] [--source "<source>" | --source local] [--meta "<providers>"]
agent-session queue sync
]]

local function usage()
  io.stdout:write(M.USAGE)
  util.exit(1)
end
M.usage = usage

function M.path(cfg, name)
  return cfg.state .. "/" .. name
end

-- A JSON file's decoded table, or nil when it is missing. Dies with one line when it can't be read or parsed.
local function read_json(path)
  local text = util.read(path)
  if text == nil then
    if util.test("-e", path) then util.die(path .. " can't be read; fix or remove it") end
    return nil
  end
  local ok, data = pcall(rex.json.decode, text)
  if not ok or type(data) ~= "table" then util.die(path .. " is not valid JSON; fix or remove it") end
  return data
end
M.read_json = read_json

-- The queue and whether its file exists. Dies when the file is there but isn't a queue.
function M.load(cfg)
  local path = M.path(cfg, "queue.json")
  local data = read_json(path)
  if data == nil then return model.new(), false end
  if type(data.items) ~= "table" then util.die(path .. " is not valid JSON; fix or remove it") end
  for _, item in ipairs(data.items) do
    if type(item) ~= "table" or type(item.id) ~= "string" then
      util.die(path .. " is not valid JSON; fix or remove it")
    end
    item.key = item.key or item.id
    item.after = type(item.after) == "table" and item.after or {}
  end
  data.version = 1
  return data, true
end

local function write(path, text)
  local ok, err = util.write_atomic(path, text)
  if not ok then util.die("can't write " .. path .. ": " .. tostring(err)) end
end

function M.save(cfg, q)
  write(M.path(cfg, "queue.json"), model.encode(q))
end

-- Run fn holding queue.lock, after making the state directory. Every write command goes through here.
function M.with_lock(cfg, fn)
  util.must({ "mkdir", "-p", cfg.state })
  return util.with_lock(M.path(cfg, "queue.lock"), { wait_s = M.LOCK_WAIT_S, stale_s = M.LOCK_STALE_S,
    busy = function(dir)
      return "the queue is locked (" .. dir .. "); try again, or remove that directory if no queue command runs"
    end }, fn)
end

-- A source's cards, each with its id where the source gives one, or nil and why (no cache yet, gh missing).
-- Issue and PR cards are #<number> unless their title starts with a key (design seam 1). Also returns the cache
-- record and the last refresh record (gh-project).
function M.source_cards(cfg, now)
  local src = cfg.queue_source
  if src.type == "roadmap-file" then
    -- Read fresh on every call, in the main checkout. A file with an error gives no cards (never an empty list,
    -- which would read as every row leaving). An After id that isn't a row is dropped.
    local r = require("agent_session.roadmap").read(cfg, src)
    if r.error then return nil, r.error, nil, nil, r end
    local rows = {}
    for _, c in ipairs(r.cards) do rows[c.id] = true end
    for _, c in ipairs(r.cards) do
      local after = {}
      for _, a in ipairs(c.after or {}) do
        if rows[a] then after[#after + 1] = a end
      end
      c.after = after
    end
    return r.cards, nil, nil, nil, r
  end
  local qs = require("agent_session.queue_source")
  local cache, err, rec = qs.cache(cfg, now)
  if not cache then return nil, err, nil, rec end
  local cards = {}
  for i, c in ipairs(cache.cards) do
    local card = { key = c.key, title = c.title, fields = c.fields, assignees = c.assignees, kind = c.kind,
                   number = c.number }
    if (c.kind == "Issue" or c.kind == "PullRequest") and c.number and not model.title_key(c.title) then
      card.id = "#" .. tostring(c.number)
    end
    cards[i] = card
  end
  return cards, cache.error, cache, rec
end

-- What a write command changes. Local: the queue itself. With a source: the source's items (the cache with the
-- overlay merged by key), written back into the overlay afterwards (open_work / commit_work).
local function open_work(cfg, q, now)
  if not cfg.queue_source then return { work = q } end
  local seen, text = M.seen(cfg)
  local cards, err = M.source_cards(cfg, now)
  if not cards then
    local src = cfg.queue_source
    if src.type == "roadmap-file" then
      util.die("source: " .. src.name .. ", " .. (err or "not read") .. " (agent-session queue setup)")
    end
    util.die("source: " .. (err or "not read yet") .. "; run: agent-session queue sync")
  end
  local items = model.from_source(cards, q.items, seen, now)
  local departed = {}
  if cfg.queue_source.type == "gh-project" then
    local n = #items
    M.add_departed(items, q, seen, now)
    for i = n + 1, #items do departed[items[i].key] = true end
  end
  local card_after = {}
  for _, c in ipairs(cards) do card_after[c.key] = c.after ~= nil and #c.after > 0 end
  return { work = { version = 1, items = items }, seen = seen, seen_text = text, card_after = card_after,
           departed = departed }
end

-- The overlay from the worked list: an entry per card that has anything of the user's (or had an entry), plus the
-- entries of cards that are gone, unless they expired (7 days gone): a write drops those, and clears the mark only
-- for a card that came back.
local function commit_work(cfg, q, ctx, now)
  if not cfg.queue_source then
    M.save(cfg, q)
    return
  end
  local old, present, out = {}, {}, {}
  for _, o in ipairs(q.items) do old[o.key] = o end
  for _, it in ipairs(ctx.work.items) do present[it.key] = true end
  ctx.departed = ctx.departed or {}
  for key, rec in pairs(ctx.seen) do
    if rec.overlay_expired then
      old[key] = nil                                   -- the expired entry is dropped either way
      -- The mark clears only for a card that is back on the board (so it can be linked again); a card still gone
      -- stays expired, so a write never brings back a departed row.
      if present[key] and not ctx.departed[key] then rec.overlay_expired, rec.missing_since = nil, nil end
    end
  end
  for _, o in ipairs(q.items) do
    if not present[o.key] and old[o.key] then out[#out + 1] = o end
  end
  for _, it in ipairs(ctx.work.items) do
    local after = ctx.card_after[it.key] and {} or (it.after or {})
    local mine = it.agent or it.branch or #after > 0 or it.done or it.deployed or it.merged_sha
    if mine or old[it.key] then
      out[#out + 1] = { key = it.key, id = it.id, title = it.title, agent = it.agent, branch = it.branch,
                        after = after, done = it.done, deployed = it.deployed, done_at = it.done_at,
                        merged_sha = it.merged_sha, created_at = (old[it.key] and old[it.key].created_at) or now }
    end
  end
  q.items = out
  M.save(cfg, q)
  M.save_seen(cfg, ctx.seen, ctx.seen_text)
end

-- Load, change and save the queue under the lock; fn(q) returns what the command prints. With a source, fn gets
-- the source's items and only the overlay is saved.
local function change(cfg, fn)
  return M.with_lock(cfg, function()
    local now = os.time()
    local q = M.load(cfg)
    local ctx = open_work(cfg, q, now)
    local out = fn(ctx.work)
    commit_work(cfg, q, ctx, now)
    return out
  end)
end

-- add, order and rm belong to the source when there is one.
local function refuse_with_source(cfg)
  if cfg.queue_source then util.die(model.refusal(cfg.queue_source)) end
end

local function whole(n)
  return type(n) == "string" and n:match("^%-?%d+$") ~= nil
end

-- Arguments of add (also used by `suggest add`): fields, or usage on anything malformed.
function M.parse_add(argv, i)
  local f = { after = {} }
  while argv[i] ~= nil do
    local a = argv[i]
    if a == "--id" or a == "--agent" or a == "--after" or a == "--at" then
      local v = argv[i + 1]
      if v == nil then usage() end
      if a == "--id" then f.id = v
      elseif a == "--agent" then f.agent = v
      elseif a == "--after" then f.after[#f.after + 1] = v
      else
        if not whole(v) then usage() end
        f.at = tonumber(v)
      end
      i = i + 2
    elseif a:sub(1, 2) == "--" or f.title ~= nil then
      usage()
    else
      f.title = a
      i = i + 1
    end
  end
  if f.title == nil then usage() end
  return f
end

-- The other write commands' arguments: { id, order | agent | other | deployed }, or usage.
function M.parse_op(op, argv, i)
  local a, b, c = argv[i], argv[i + 1], argv[i + 2]
  if a == nil then usage() end
  if op == "order" then
    if not whole(b) or c ~= nil then usage() end
    return { id = a, order = tonumber(b) }
  elseif op == "link" then
    if b == nil or c ~= nil then usage() end
    return { id = a, agent = b }
  elseif op == "after" then
    if b == nil or c ~= nil then usage() end
    return { id = a, other = b }
  elseif op == "done" then
    if (b ~= nil and b ~= "--deployed") or c ~= nil then usage() end
    return { id = a, deployed = b == "--deployed" }
  elseif op == "rm" then
    if b ~= nil then usage() end
    return { id = a }
  end
  usage()
end

local WRITES = {}

function WRITES.add(cfg, argv)
  local f = M.parse_add(argv, 3)
  refuse_with_source(cfg)
  return change(cfg, function(q)
    local item = model.add(q, f, os.time())
    return "Added " .. item.id .. " at " .. item.order .. "."
  end)
end

function WRITES.order(cfg, argv)
  local f = M.parse_op("order", argv, 3)
  refuse_with_source(cfg)
  return change(cfg, function(q)
    model.order(q, f.id, f.order)
    return "Moved " .. f.id .. " to " .. model.find(q, f.id).order .. "."
  end)
end

function WRITES.link(cfg, argv)
  local f = M.parse_op("link", argv, 3)
  return change(cfg, function(q)
    model.link(q, f.id, f.agent)
    return "Linked " .. f.id .. " to agent " .. f.agent .. "."
  end)
end

function WRITES.after(cfg, argv)
  local f = M.parse_op("after", argv, 3)
  if cfg.queue_source and cfg.queue_source.type == "roadmap-file" then util.die(model.refusal(cfg.queue_source)) end
  return change(cfg, function(q)
    model.after(q, f.id, f.other)
    return f.id .. " now waits for " .. f.other .. "."
  end)
end

function WRITES.done(cfg, argv)
  local f = M.parse_op("done", argv, 3)
  if cfg.queue_source and cfg.queue_source.type == "roadmap-file" then
    util.die("mark it done in " .. cfg.queue_source.name)
  end
  return change(cfg, function(q)
    model.done(q, f.id, f.deployed, os.time())
    return "Marked " .. f.id .. " done" .. (f.deployed and " and deployed" or "") .. "."
  end)
end

function WRITES.rm(cfg, argv)
  local f = M.parse_op("rm", argv, 3)
  refuse_with_source(cfg)
  return change(cfg, function(q)
    local key = model.find(q, f.id).key
    model.rm(q, f.id)
    local seen, text = M.seen(cfg)                   -- its record must not carry over to a new item with this key
    if seen[key] then
      seen[key] = nil
      M.save_seen(cfg, seen, text)
    end
    return "Removed " .. f.id .. "."
  end)
end

-- queue-suggestions.json: { version, next_sid, suggestions }. Missing is empty; unparseable dies.
function M.load_suggestions(cfg)
  local path = M.path(cfg, "queue-suggestions.json")
  local data = read_json(path)
  if data == nil then return { version = 1, next_sid = 1, suggestions = {} } end
  if type(data.suggestions) ~= "table" then util.die(path .. " is not valid JSON; fix or remove it") end
  for _, sug in ipairs(data.suggestions) do
    if type(sug) ~= "table" or type(sug.sid) ~= "string" then util.die(path .. " is not valid JSON; fix or remove it") end
  end
  return data
end

local function save_suggestions(cfg, s)
  write(M.path(cfg, "queue-suggestions.json"), model.encode_suggestions(s))
end

function WRITES.suggest(cfg, argv)
  local op = argv[3]
  local f
  if op == "add" then
    f = M.parse_add(argv, 4)
  elseif op == "order" or op == "link" or op == "after" or op == "done" then
    f = M.parse_op(op, argv, 4)
  else
    usage()
  end
  return M.with_lock(cfg, function()
    local s = M.load_suggestions(cfg)
    local sid = model.suggest(s, op, f, os.time())
    save_suggestions(cfg, s)
    local sug = s.suggestions[#s.suggestions]
    return "Suggested " .. sid .. ": " .. model.suggestion_text(sug)
  end)
end

function WRITES.reject(cfg, argv)
  local sid = argv[3]
  if sid == nil or argv[4] ~= nil then usage() end
  return M.with_lock(cfg, function()
    local s = M.load_suggestions(cfg)
    model.reject(s, sid)
    save_suggestions(cfg, s)
    return "Rejected " .. sid .. "."
  end)
end

-- Apply: re-validated against the queue as it is now. The suggestion is dropped whether it applies or not; the
-- queue is saved only when it did.
function WRITES.apply(cfg, argv)
  local sid = argv[3]
  if sid == nil or argv[4] ~= nil then usage() end
  return M.with_lock(cfg, function()
    local now = os.time()
    local q = M.load(cfg)
    local s = M.load_suggestions(cfg)
    local before = #s.suggestions
    local ok, ctx = pcall(open_work, cfg, q, now)
    local out = ctx
    if ok then ok, out = pcall(model.apply, ctx.work, s, sid, cfg.queue_source, now) end
    if ok then commit_work(cfg, q, ctx, now) end   -- the queue first: a failed save keeps the suggestion
    if #s.suggestions < before then save_suggestions(cfg, s) end
    if not ok then error(out, 0) end
    return out
  end)
end

-- `done`'s hook: after it deletes agent's merged branch, every item linked to agent (explicitly, or by name when
-- it has no explicit link) that hasn't landed yet gets merged_sha = sha, under the lock; the first landing stays.
-- Nothing when there is no queue or no such item.
-- Prints nothing; `done` calls it in a pcall, so a broken queue file never changes what `done` does.
function M.mark_merged(cfg, agent, sha)
  if cfg.queue_source then
    local cache = cfg.queue_source.type == "gh-project" and M.path(cfg, "queue-source.json")
                  or (cfg.root .. "/" .. cfg.queue_source.path)
    if util.read(cache) == nil then return end
  elseif util.read(M.path(cfg, "queue.json")) == nil then
    return
  end
  local roster = { { name = agent } }
  for _, name in ipairs(require("agent_session.inspect").agent_names(cfg)) do
    if name ~= agent then roster[#roster + 1] = { name = name } end
  end
  M.with_lock(cfg, function()
    local now = os.time()
    local q = M.load(cfg)
    local ctx = open_work(cfg, q, now)
    local linked = model.auto_link(ctx.work.items, roster)
    local hit = false
    for i, item in ipairs(ctx.work.items) do
      if linked[i].agent == agent and not item.merged_sha and not item.done then
        item.merged_sha = sha
        hit = true
      end
    end
    if hit then commit_work(cfg, q, ctx, now) end
  end)
end

-- queue-seen.json: what reads learn, by item key: { id, title, created_at, branch, sha, moved, merged_at,
-- card_seen_at, missing_since, overlay_expired }. Never queue.json.
local SEEN_FIELDS = { "id", "title", "created_at", "branch", "sha", "moved", "merged_at", "card_seen_at",
                      "missing_since", "overlay_expired" }

local function encode_seen(seen)
  local keys = {}
  for k in pairs(seen) do keys[#keys + 1] = k end
  table.sort(keys)
  local list = {}
  for i, k in ipairs(keys) do
    local fields = {}
    for _, f in ipairs(SEEN_FIELDS) do
      if seen[k][f] ~= nil then fields[#fields + 1] = { f, seen[k][f] } end
    end
    list[i] = { k, util.json_object(fields) }
  end
  return util.json(util.json_object({ { "version", 1 }, { "items", util.json_object(list) } })) .. "\n"
end

-- The seen table, and the text it was read from (so a save can tell whether anything changed). A file that
-- can't be parsed is read as empty: it holds nothing a read can't learn again.
function M.seen(cfg)
  local path = M.path(cfg, "queue-seen.json")
  local text = util.read(path)
  if text == nil then return {}, nil end
  local ok, data = pcall(rex.json.decode, text)
  if not ok or type(data) ~= "table" or type(data.items) ~= "table" then return {}, text end
  local seen = {}
  for k, v in pairs(data.items) do
    if type(k) == "string" and type(v) == "table" then seen[k] = v end
  end
  return seen, text
end

-- A copy of a seen table, two levels deep (what a read compares against when it saves).
function M.copy_seen(seen)
  local out = {}
  for k, rec in pairs(seen) do
    local c = {}
    for f, v in pairs(rec) do c[f] = v end
    out[k] = c
  end
  return out
end

-- A read's save: re-reads queue-seen.json and applies only this read's changes to it (model.merge_seen), so a
-- write that ran meanwhile isn't undone. Never makes the state directory.
function M.save_seen_merged(cfg, seen, before)
  if not util.test("-d", cfg.state) then return end
  local fresh, text = M.seen(cfg)
  if model.merge_seen(fresh, before, seen) then M.save_seen(cfg, fresh, text) end
end

-- Writes queue-seen.json only when its text changed, and never makes the state directory.
function M.save_seen(cfg, seen, old_text)
  local text = encode_seen(seen)
  if text == old_text or not util.test("-d", cfg.state) then return end
  util.write_atomic(M.path(cfg, "queue-seen.json"), text)
end

local function git(cfg, argv)
  local full = { "git", "-C", cfg.root }
  for _, a in ipairs(argv) do full[#full + 1] = a end
  return util.run(full, { stderr = false })
end

local function git_out(cfg, argv)
  local r = git(cfg, argv)
  if not r.ok then return nil end
  return util.strip_newlines(r.stdout)
end

local function is_ancestor(cfg, a, b)
  return git(cfg, { "merge-base", "--is-ancestor", a, b }).ok
end

-- Every linked worktree but the main checkout, by folder name: { branch, sha }. One `git worktree list`.
local function worktrees(cfg)
  local out, first = {}, true
  local text = git_out(cfg, { "worktree", "list", "--porcelain" }) or ""
  for block in (text .. "\n\n"):gmatch("(.-)\n\n") do
    local path = block:match("^worktree ([^\n]+)")
    if path then
      if not first then
        out[util.basename(path)] = { sha = block:match("\nHEAD (%x+)"),
                                     branch = block:match("\nbranch refs/heads/([^\n]+)") }
      end
      first = false
    end
  end
  return out
end

-- A local branch's tip, or nil, and whether it has work of its own (util.branch_work).
local function branch_tip(cfg, branch)
  return util.branch_work(cfg.root, branch)
end

-- Whether a landed commit is deployed: an ancestor of DEPLOY_REF, or inside a tag matching DEPLOY_TAG_PATTERN.
local function deployed(cfg, sha)
  if cfg.deploy_ref and is_ancestor(cfg, sha, cfg.deploy_ref) then return true end
  if cfg.deploy_tag_pattern then
    local tags = git_out(cfg, { "tag", "--list", cfg.deploy_tag_pattern, "--contains", sha })
    if tags and tags:match("%S") then return true end
  end
  return false
end

-- Rex's word for a Claude, as the panel reads it: done and error are idle.
local REX_STATES = { working = "working", blocked = "blocked", idle = "idle", done = "idle", error = "idle" }

-- Which agents have an open session (never attaching), and, with opts.rex_state, each open one's Rex state.
local function rex_facts(cfg, names, opts)
  local open, state, sids = {}, {}, {}
  local rexids = require("agent_session.rexids")
  local ok, list = pcall(rexids.sessions)
  if not ok then return open, state end
  for _, name in ipairs(names) do
    local sid = rexids.agent_sid(cfg, name, list)
    if sid then open[name], sids[name] = true, sid end
  end
  if opts.rex_state and next(sids) then
    local ships = require("agent_session.ships")
    local attached = rex.call("session.attach_all", { event_scope = "session" }) ~= nil
    for name, sid in pairs(sids) do
      local block = rexids.agent_block(sid, nil, { attached = attached,
                                                  saved = rexids.saved_block(cfg.worktrees .. "/" .. name) })
      if block then
        local _, _, raw = ships.program_status(sid, block, attached)
        if raw and ships.is_claude(raw) then state[name] = REX_STATES[raw.state] end
      end
    end
  end
  return open, state
end

-- An item's branch and its live tip (with whether it holds work): the explicit branch, else the linked agent's
-- worktree branch, else agent/<agent>; and when that has no tip (the worktree and branch are gone, or an auto link
-- went with them), the branch a read recorded. The reads and the PR lookups both use this.
function M.item_branch(cfg, item, wts, s)
  local branch = item.branch
  if not branch and item.agent then
    branch = (wts[item.agent] and wts[item.agent].branch) or ("agent/" .. item.agent)
  end
  local sha, worked
  if branch then sha, worked = branch_tip(cfg, branch) end
  if not sha and s and s.branch and s.branch ~= branch then
    branch = s.branch
    sha, worked = branch_tip(cfg, branch)
  end
  return branch, sha, worked
end

-- An item's PR branch: its branch, else agent/<agent>, else agent/<id> when the id is an agent name (never #<n>).
function M.pr_branch(item)
  if item.branch then return item.branch end
  if item.agent then return "agent/" .. item.agent end
  if type(item.id) == "string" and item.id:match("^[a-z0-9][a-z0-9-]*$") and #item.id <= 41 then
    return "agent/" .. item.id
  end
  return nil
end

-- The branches a PR lookup may ask about, each { branch, tip }: each item's PR branch that exists here or has a
-- recorded tip, so an unstarted item costs no gh call. tip is the live tip, else the recorded one. Used by the
-- refresh; reads nothing from gh itself.
function M.pr_branches(cfg, now)
  local q = M.load(cfg)
  local seen = M.seen(cfg)
  local base = q.items
  if cfg.queue_source then base = M.source_items(cfg, q, seen, now) end
  local roster = {}
  for i, name in ipairs(require("agent_session.inspect").agent_names(cfg)) do roster[i] = { name = name } end
  local wts = worktrees(cfg)
  local out, taken = {}, {}
  for _, item in ipairs(model.auto_link(base, roster)) do
    local s = seen[item.key] or {}
    local branch, sha = M.item_branch(cfg, item, wts, s)
    item.branch = branch
    local pr = M.pr_branch(item)
    if pr ~= branch then sha = branch_tip(cfg, pr) end
    local tip = sha or (s.branch == pr and s.sha) or nil
    if pr and not taken[pr] and tip then
      taken[pr] = true
      out[#out + 1] = { branch = pr, tip = tip }
    end
  end
  return out
end

-- Facts for derive, from git and Rex, and the agents ({ name, open, branch, sha }, one per agent worktree `new`
-- made). Updates seen in place (tips, moved = has work of its own). items must already be auto-linked.
function M.facts(cfg, items, opts, seen)
  local names = require("agent_session.inspect").agent_names(cfg)
  local wts = worktrees(cfg)
  local open, rex_state = rex_facts(cfg, names, opts or {})
  local agents, worktree = {}, {}
  for _, name in ipairs(names) do
    local wt = wts[name] or {}
    agents[#agents + 1] = { name = name, open = open[name] == true, branch = wt.branch, sha = wt.sha }
    worktree[name] = true
  end
  local target = cfg.merge_target == "origin" and ("origin/" .. cfg.base) or cfg.base
  local facts = { merged = {}, deployed = {}, open = open, worktree = worktree, rex = rex_state,
                  deploy_tracked = cfg.deploy_ref ~= nil or cfg.deploy_tag_pattern ~= nil, seen = seen }
  for _, item in ipairs(items) do
    if not item.inferred then
      local s = seen[item.key]
      -- A record belongs to one item: a new item that reuses a removed one's key starts fresh.
      if s and item.created_at and s.created_at and s.created_at ~= item.created_at then
        s.branch, s.sha, s.moved, s.merged_at = nil, nil, nil, nil   -- a card's id, title and times stay
      end
      s = s or {}
      seen[item.key] = s
      s.created_at = item.created_at or s.created_at
      local sha, worked
      item.branch, sha, worked = M.item_branch(cfg, item, wts, s)
      if sha then
        s.sha, s.branch, s.moved = sha, item.branch, worked or nil
      end
      item.pr_branch = M.pr_branch(item)
      local landed = item.merged_sha
      if not landed and item.branch and s.sha and s.moved and s.branch == item.branch
          and is_ancestor(cfg, s.sha, target) then
        landed = s.sha
        facts.merged[item.key] = s.sha
      end
      -- MERGE_CHECK=gh: a merged PR counts only when its head is the tip recorded here, so an old PR for a reused
      -- branch name never marks new work merged. The landed commit is then the PR's merge commit.
      local pr = opts and opts.meta and item.pr_branch and opts.meta.pr[item.pr_branch]
      if not landed and cfg.merge_check == "gh" and pr and pr.state == "merged" and pr.head_sha
          and pr.head_sha == s.sha then
        landed = pr.merge_sha or s.sha
        facts.merged[item.key] = landed
      end
      if landed and facts.deploy_tracked and deployed(cfg, landed) then facts.deployed[item.key] = true end
    end
  end
  return facts, agents
end

-- Whether local refs look stale: FETCH_HEAD over a day old, in a repo that reads origin or a deploy rule.
local function stale_refs(cfg)
  if cfg.merge_target ~= "origin" and not cfg.deploy_ref and not cfg.deploy_tag_pattern then return false end
  local t = util.mtime(util.git_dir(cfg.root) .. "/FETCH_HEAD")
  return t ~= nil and os.time() - t > 86400
end

-- A source's items for a read, and its --json `source`. Answers from the cache at once and starts a detached refresh
-- when one is due (never with no gh: then the error says so). With no cache there are no items, and the overlay's
-- 7-day clocks don't start: only a successful read can say a card left. gh-project only: a card that left stays,
-- built from its overlay entry, until derive says whether it is merged (revision decision 2).
function M.source_items(cfg, q, seen, now)
  local src = cfg.queue_source
  local cards, err, cache, rec, file = M.source_cards(cfg, now)
  local info
  if src.type == "roadmap-file" then
    local mtime = file and file.mtime
    info = { type = src.type, spec = src.spec, name = src.path, file = src.path, heading = src.heading or "Roadmap",
             fetched_at = mtime, age = mtime and math.max(now - mtime, 0), stale = false, error = err,
             warnings = file and file.warnings or {}, cached = cards ~= nil }
  else
    if not require("agent_session.queue_source").gh() then err = "gh not found" end
    info = { type = src.type, spec = src.spec, name = "GitHub Project " .. src.owner .. "/" .. src.number,
             project = src.owner .. "/" .. src.number, filter = src.field and (src.field .. "=" .. src.value),
             fetched_at = cache and cache.fetched_at, age = cache and cache.age,
             stale = cache and cache.stale or false, error = err, warnings = {}, cached = cache ~= nil }
  end
  info.cache, info.rec = cache, rec
  if not cards then return {}, info end
  local items = model.from_source(cards, q.items, seen, now)
  if src.type ~= "gh-project" then return items, info end         -- a row that left is gone at once (decision 12)
  M.add_departed(items, q, seen, now)
  return items, info
end

-- gh-project only: rows for cards that left the board, from their overlay entry, or from the record a read kept of
-- the card (an auto-linked card has no overlay entry), for 7 days after it left. A read keeps only those that
-- derive as merged (revision decision 2); a write can act on them (done's mark_merged after the card left).
function M.add_departed(items, q, seen, now)
  local present, taken = {}, {}
  for _, it in ipairs(items) do present[it.key] = true end
  for _, o in ipairs(q.items) do
    local s = seen[o.key] or {}
    if not present[o.key] and not s.overlay_expired then
      items[#items + 1] = { key = o.key, id = s.id or o.id, title = s.title or o.title, agent = o.agent,
                            branch = o.branch, after = o.after or {}, done = o.done or false,
                            deployed = o.deployed or false, done_at = o.done_at, merged_sha = o.merged_sha,
                            created_at = o.created_at, departed = true }
      taken[o.key] = true
    end
  end
  local keys = {}
  for key, s in pairs(seen) do
    if not present[key] and not taken[key] and s.card_seen_at and s.id and not s.overlay_expired
        and s.missing_since and now - s.missing_since <= 7 * 86400 then
      keys[#keys + 1] = key
    end
  end
  table.sort(keys)
  for _, key in ipairs(keys) do
    local s = seen[key]
    items[#items + 1] = { key = key, id = s.id, title = s.title or s.id, after = {}, done = false, deployed = false,
                          departed = true }
  end
end

-- Each item's meta ({ project, pr }) and tags. Project fields come from the item's own card with a gh-project source,
-- else from QUEUE_META_PROJECT's cards matched by id (a key title gives its key, an Issue or PR card #<number>, a
-- draft its slug); an item with no matching card gets none.
function M.add_meta(cfg, items, meta, wants)
  local by_id = nil
  if wants.project and not (cfg.queue_source and cfg.queue_source.type == "gh-project") then
    by_id = {}
    for _, c in ipairs(meta.project and meta.project.cards or {}) do
      local id = model.title_key(c.title)
      if not id and (c.kind == "Issue" or c.kind == "PullRequest") and c.number then id = "#" .. tostring(c.number) end
      id = id or model.derive_id(c.title, {})
      if by_id[id] == nil then by_id[id] = c.fields or {} end
    end
  end
  for _, it in ipairs(items) do
    if not it.inferred then
      local m = { fields = wants.project }
      if wants.project then
        local fields = by_id and by_id[it.id] or (not by_id and it.fields) or nil
        if fields then
          m.project = {}
          for _, f in ipairs(wants.project) do m.project[f] = fields[f] end
        end
      end
      local pr = wants.pr and it.pr_branch and meta.pr[it.pr_branch]
      if pr and pr.number then
        m.pr = { number = pr.number, state = pr.state, review = pr.review, checks = pr.checks }
      end
      it.meta = m
      it.tags = model.tags(it, wants.project or {})
    end
  end
end

-- The model both the list and --json print from: load, auto-link, facts, derive, inferred rows.
function M.view(cfg, opts)
  opts = opts or {}
  local now = os.time()
  local q, exists = M.load(cfg)
  local seen = M.seen(cfg)
  local seen_before = M.copy_seen(seen)
  local names = require("agent_session.inspect").agent_names(cfg)
  local roster = {}
  for i, name in ipairs(names) do roster[i] = { name = name } end
  local base, source = q.items, nil
  if cfg.queue_source then base, source = M.source_items(cfg, q, seen, now) end
  local qs = require("agent_session.queue_source")
  local wants = qs.wants(cfg)
  local meta = (wants.pr or wants.project) and qs.meta(cfg) or nil
  -- The last refresh's record, for the throttle and the providers' errors, with any source type (a roadmap file
  -- has none of its own).
  local rec = source and source.rec or nil
  if not rec and (wants.pr or wants.project) then rec = qs.refresh_record(cfg) end
  if qs.uses_gh(cfg) and qs.gh() then
    qs.kick(cfg, source and source.cache, rec, now)
  end
  local items = model.auto_link(base, roster)
  opts.meta = meta
  local facts, agents = M.facts(cfg, items, opts, seen)
  local taken = {}
  for _, item in ipairs(items) do
    if item.agent then taken[item.agent] = true end
    for _, m in ipairs(item.matches or {}) do taken[m] = true end
  end
  local target = cfg.merge_target == "origin" and ("origin/" .. cfg.base) or cfg.base
  local loose, contains = {}, {}
  for _, a in ipairs(agents) do
    if not taken[a.name] then loose[#loose + 1] = a end
  end
  local by_branch = {}
  for _, a in ipairs(loose) do
    if a.branch then by_branch[a.branch] = a.name end
  end
  for _, a in ipairs(loose) do
    contains[a.name] = {}
    -- A tip already on the target's history (a fresh agent on the base) has nothing of its own to stack on.
    if a.sha and not is_ancestor(cfg, a.sha, target) then
      local refs = git_out(cfg, { "for-each-ref", "--contains", a.sha, "--format=%(refname:short)", "refs/heads/" })
      for ref in (refs or ""):gmatch("[^\n]+") do
        local other = by_branch[ref]
        if other and other ~= a.name then
          for _, b in ipairs(loose) do
            if b.name == other and b.sha ~= a.sha then contains[a.name][other] = true end
          end
        end
      end
    end
  end
  for _, row in ipairs(model.infer(loose, contains)) do items[#items + 1] = row end
  local derived, _ = model.derive(items, facts, now)
  local kept = {}
  for _, it in ipairs(derived) do
    if not it.departed or it.merged then kept[#kept + 1] = it end   -- a departed card stays only while merged
  end
  local providers = {}
  if meta then
    local errors = rec and type(rec.errors) == "table" and rec.errors or {}
    local gh_source = cfg.queue_source and cfg.queue_source.type == "gh-project"
    if wants.project then
      providers[#providers + 1] = { name = "project",
        fetched_at = gh_source and source.fetched_at or (meta.project and meta.project.fetched_at),
        error = gh_source and source.error or errors.project }
    end
    if wants.pr then
      providers[#providers + 1] = { name = "pr", fetched_at = meta.pr_checked_at, error = errors.pr }
    end
    M.add_meta(cfg, kept, meta, wants)
  end
  M.save_seen_merged(cfg, seen, seen_before)
  return { now = now, exists = exists, items = kept, agents = agents, epics = model.epics(kept),
           suggestions = M.load_suggestions(cfg).suggestions, providers = providers, stale_refs = stale_refs(cfg),
           source = source }
end

local function bool(v) return v and true or false end

local function meta_json(m)
  if not m then return nil end
  local project = nil
  if m.project then
    local list = {}
    for i, f in ipairs(m.fields or {}) do list[i] = { f, m.project[f] } end
    project = util.json_object(list)
  end
  local pr = m.pr and util.json_object({ { "number", m.pr.number }, { "state", m.pr.state }, { "review", m.pr.review },
                                         { "checks", m.pr.checks } }) or nil
  return util.json_object({ { "project", project }, { "pr", pr } })
end

local function item_json(it)
  return util.json_object({
    { "id", it.id }, { "key", it.key }, { "title", it.title }, { "order", it.order }, { "agent", it.agent },
    { "matches", it.matches or {} }, { "branch", it.branch }, { "after", it.after or {} }, { "status", it.status },
    { "finished", bool(it.finished) }, { "epic", it.epic }, { "description", it.description },
    { "done_in", it.done_in }, { "state", it.state }, { "open", bool(it.open) }, { "merged", bool(it.merged) },
    { "deployed", bool(it.deployed) }, { "waiting", bool(it.waiting) }, { "next", bool(it.next) },
    { "inferred", bool(it.inferred) }, { "stacks_on", it.stacks_on }, { "merged_at", it.merged_at },
    { "hidden", bool(it.hidden) }, { "meta", meta_json(it.meta) } })
end

local function epics_json(epics)
  local names = {}
  for name in pairs(epics) do names[#names + 1] = name end
  table.sort(names)
  local pairs_list = {}
  for i, name in ipairs(names) do pairs_list[i] = { name, epics[name] } end
  return util.json_object(pairs_list)
end

local function providers_json(list)
  local out = {}
  for i, p in ipairs(list or {}) do
    out[i] = util.json_object({ { "name", p.name }, { "fetched_at", p.fetched_at }, { "error", p.error } })
  end
  return out
end

local function warnings_json(list)
  local out = {}
  for i, w in ipairs(list or {}) do out[i] = util.json_object({ { "line", w.line }, { "reason", w.reason } }) end
  return out
end

local function print_json(cfg, v)
  local items = {}
  for i, it in ipairs(v.items) do items[i] = item_json(it) end
  local sugs = {}
  for i, sug in ipairs(v.suggestions) do
    sugs[i] = util.json_object({ { "sid", sug.sid }, { "op", sug.op }, { "id", sug.id }, { "title", sug.title },
      { "order", sug.order }, { "agent", sug.agent }, { "other", sug.other }, { "text", model.suggestion_text(sug) } })
  end
  local config = util.json_object({ { "nudge", cfg.queue_nudge == "1" }, { "low", cfg.queue_low },
    { "deploy_mode", cfg.deploy_mode }, { "merge_check", cfg.merge_check }, { "merge_target", cfg.merge_target } })
  local source = nil
  if v.source then
    local x = v.source
    source = util.json_object({ { "type", x.type }, { "spec", x.spec }, { "name", x.name }, { "project", x.project },
      { "filter", x.filter }, { "file", x.file }, { "heading", x.heading }, { "fetched_at", x.fetched_at },
      { "age", x.age }, { "stale", bool(x.stale) }, { "error", x.error }, { "warnings", warnings_json(x.warnings) },
      -- Whether the source's items are real: false when its rows or cards couldn't be read (added after version 1
      -- shipped; a reader treats it missing as true).
      { "cached", bool(x.cached) } })
  end
  io.stdout:write(util.json(util.json_object({
    { "version", 1 }, { "now", v.now }, { "exists", v.exists }, { "setup_done", cfg.deploy_mode ~= nil },
    { "config", config }, { "source", source }, { "items", items }, { "epics", epics_json(v.epics) },
    { "suggestions", sugs }, { "providers", providers_json(v.providers) }, { "stale_refs", v.stale_refs } })), "\n")
end

-- The plain list's first line with a source: what it is, or that it is stale, or why there is nothing.
local function source_line(cfg, x)
  if not x.cached then
    return "source: " .. cfg.queue_source.name .. " unavailable (" .. (x.error or "not read yet") .. ")"
  end
  if x.stale then
    local age = x.age or 0
    if age >= 3600 then return "source: stale, " .. math.floor(age / 3600) .. " h old" end
    return "source: stale, " .. math.floor(age / 60) .. " min old"
  end
  return "source: " .. x.spec
end

local function source_lines(cfg, x)
  if not x then return {} end
  if x.type == "roadmap-file" then
    if x.error then return { "source: " .. x.name .. ", " .. x.error .. " (agent-session queue setup)" } end
    local out = { "source: " .. x.name .. (x.age and (", edited " .. require("agent_session.todo").fmt_age(x.age)
                                                      .. " ago") or "") }
    for _, w in ipairs(x.warnings or {}) do
      out[#out + 1] = x.name .. ":" .. tostring(w.line) .. ": skipped (" .. tostring(w.reason) .. ")"
    end
    return out
  end
  return { source_line(cfg, x) }
end

local function print_list(cfg, v)
  local out = {}
  for _, line in ipairs(source_lines(cfg, v.source)) do out[#out + 1] = line end
  for _, it in ipairs(v.items) do
    if not it.hidden then out[#out + 1] = model.row(it) end
  end
  if #v.items == 0 and not v.source then
    out[#out + 1] = 'queue is empty; add work with: agent-session queue add "<title>"'
  end
  local roadmap = v.source and v.source.type == "roadmap-file" and v.source.name or nil
  for _, note in ipairs(model.notes(v.items, roadmap)) do out[#out + 1] = note end
  for _, sug in ipairs(v.suggestions) do out[#out + 1] = "?  " .. sug.sid .. "  " .. model.suggestion_text(sug) end
  if v.stale_refs then out[#out + 1] = "refs may be stale (last fetch over a day ago); run: git fetch" end
  if #out > 0 then io.stdout:write(table.concat(out, "\n"), "\n") end
end

M.NOTICE = [[
agent-session: queue: this repo has no deploy or merge setup yet. It carries on with manual marks.
  agent-session queue setup            (asks)
  agent-session queue setup --deploy-ref <ref> [--merge-check git|gh|manual]
  agent-session queue setup --deploy-tag '<glob>'
  agent-session queue setup --manual
]]

-- The first-use notice: once per repo (marker $STATE/queue-notice-shown), on stderr, while no deploy mode is
-- recorded; never for --json, setup, help or __refresh.
local function notice(cfg, sub)
  if cfg.deploy_mode ~= nil or sub == "--json" or sub == "setup" or sub == "help" or sub == "__refresh" then return end
  local marker = M.path(cfg, "queue-notice-shown")
  if util.read(marker) ~= nil then return end
  io.stderr:write(M.NOTICE)
  io.stderr:flush()
  util.run({ "mkdir", "-p", cfg.state }, { stderr = false })
  util.write_atomic(marker, os.date("!%Y-%m-%dT%H:%M:%SZ") .. "\n")
end

function M.queue(args, cfg)
  local argv = args.argv
  local sub = argv[2]
  notice(cfg, sub)
  if sub == "setup" then return require("agent_session.queue_setup").setup(args, cfg, usage) end
  if sub == nil or sub == "--json" then
    if argv[3] ~= nil then usage() end
    local v = M.view(cfg, { rex_state = sub == nil })
    if sub == "--json" then print_json(cfg, v) else print_list(cfg, v) end
    return 0
  end
  if sub == "suggestions" then
    if argv[3] ~= nil then usage() end
    for _, sug in ipairs(M.load_suggestions(cfg).suggestions) do
      io.stdout:write(sug.sid, "  ", model.suggestion_text(sug), "\n")
    end
    return 0
  end
  if sub == "help" then usage() end
  if sub == "sync" then
    if argv[3] ~= nil then usage() end
    local qs = require("agent_session.queue_source")
    local src = cfg.queue_source
    local roadmap = src and src.type == "roadmap-file"
    if roadmap then
      io.stdout:write("source: ", src.name, " is read fresh on every call; nothing to sync\n")
    end
    if not qs.uses_gh(cfg) then
      if not roadmap then io.stdout:write("no source; the queue's order is its own\n") end
      return 0
    end
    local report = qs.refresh(cfg, qs.SYNC_WAIT_S)   -- a read may have just started one
    local failed = false
    local function line(name, part, ok_text)
      if not part then return end
      if part.error then
        io.stderr:write(util.prog, ": ", name, ": ", part.error, "\n")
        failed = true
      else
        io.stdout:write(ok_text, "\n")
      end
    end
    local src = cfg.queue_source
    local skipped = report.source and report.source.skipped or 0
    line("source", report.source, report.source and ("source: " .. tostring(report.source.cards) .. " cards from "
      .. (src and src.name or "") .. (skipped > 0 and (" (" .. skipped .. " unreadable card"
      .. (skipped > 1 and "s" or "") .. " skipped)") or "")))
    line("project", report.project, report.project and ("project: " .. tostring(report.project.cards) .. " cards"))
    line("pr", report.pr, report.pr and ("pr: " .. tostring(report.pr.checked) .. " branches checked"))
    return failed and 1 or 0
  end
  -- Hidden (not in usage): the detached refresh a read starts. Silent; a refresh already running is no error.
  if sub == "__refresh" then
    local qs = require("agent_session.queue_source")
    if qs.uses_gh(cfg) then pcall(qs.refresh, cfg) end
    return 0
  end
  local fn = WRITES[sub]
  if not fn then usage() end
  io.stdout:write(fn(cfg, argv), "\n")
  return 0
end

return M
