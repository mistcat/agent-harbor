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

-- Load, change and save the queue under the lock; fn(q) returns what the command prints.
local function change(cfg, fn)
  return M.with_lock(cfg, function()
    local q = M.load(cfg)
    local out = fn(q)
    M.save(cfg, q)
    return out
  end)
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
  return change(cfg, function(q)
    local item = model.add(q, f, os.time())
    return "Added " .. item.id .. " at " .. item.order .. "."
  end)
end

function WRITES.order(cfg, argv)
  local f = M.parse_op("order", argv, 3)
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
  return change(cfg, function(q)
    model.after(q, f.id, f.other)
    return f.id .. " now waits for " .. f.other .. "."
  end)
end

function WRITES.done(cfg, argv)
  local f = M.parse_op("done", argv, 3)
  return change(cfg, function(q)
    model.done(q, f.id, f.deployed, os.time())
    return "Marked " .. f.id .. " done" .. (f.deployed and " and deployed" or "") .. "."
  end)
end

function WRITES.rm(cfg, argv)
  local f = M.parse_op("rm", argv, 3)
  return change(cfg, function(q)
    model.rm(q, f.id)
    return "Removed " .. f.id .. "."
  end)
end

-- Everything a read knows. Task 6 fills facts from git and Rex.
local function no_facts()
  return { merged = {}, deployed = {}, open = {}, worktree = {}, rex = {}, deploy_tracked = false }
end

-- The model both the list and --json print from.
function M.view(cfg, opts)
  opts = opts or {}
  local now = os.time()
  local q, exists = M.load(cfg)
  local items = model.auto_link(q.items, {})
  local derived = model.derive(items, no_facts(), now)
  return { now = now, exists = exists, items = derived, epics = model.epics(derived), suggestions = {},
           providers = {}, stale_refs = false, source = nil }
end

local function bool(v) return v and true or false end

local function item_json(it)
  return util.json_object({
    { "id", it.id }, { "key", it.key }, { "title", it.title }, { "order", it.order }, { "agent", it.agent },
    { "matches", it.matches or {} }, { "branch", it.branch }, { "after", it.after or {} }, { "status", it.status },
    { "finished", bool(it.finished) }, { "epic", it.epic }, { "description", it.description },
    { "done_in", it.done_in }, { "state", it.state }, { "open", bool(it.open) }, { "merged", bool(it.merged) },
    { "deployed", bool(it.deployed) }, { "waiting", bool(it.waiting) }, { "next", bool(it.next) },
    { "inferred", bool(it.inferred) }, { "stacks_on", it.stacks_on }, { "merged_at", it.merged_at },
    { "hidden", bool(it.hidden) }, { "meta", it.meta } })
end

local function epics_json(epics)
  local names = {}
  for name in pairs(epics) do names[#names + 1] = name end
  table.sort(names)
  local pairs_list = {}
  for i, name in ipairs(names) do pairs_list[i] = { name, epics[name] } end
  return util.json_object(pairs_list)
end

local function print_json(cfg, v)
  local items = {}
  for i, it in ipairs(v.items) do items[i] = item_json(it) end
  local config = util.json_object({ { "nudge", cfg.queue_nudge == "1" }, { "low", cfg.queue_low },
    { "deploy_mode", cfg.deploy_mode }, { "merge_check", cfg.merge_check }, { "merge_target", cfg.merge_target } })
  io.stdout:write(util.json(util.json_object({
    { "version", 1 }, { "now", v.now }, { "exists", v.exists }, { "setup_done", cfg.deploy_mode ~= nil },
    { "config", config }, { "source", v.source }, { "items", items }, { "epics", epics_json(v.epics) },
    { "suggestions", v.suggestions }, { "providers", v.providers }, { "stale_refs", v.stale_refs } })), "\n")
end

local function print_list(v)
  local out = {}
  for _, it in ipairs(v.items) do
    if not it.hidden then out[#out + 1] = model.row(it) end
  end
  if #v.items == 0 then
    out[#out + 1] = 'queue is empty; add work with: agent-session queue add "<title>"'
  end
  for _, note in ipairs(model.notes(v.items)) do out[#out + 1] = note end
  if #out > 0 then io.stdout:write(table.concat(out, "\n"), "\n") end
end

function M.queue(args, cfg)
  local argv = args.argv
  local sub = argv[2]
  if sub == nil or sub == "--json" then
    if argv[3] ~= nil then usage() end
    local v = M.view(cfg, { rex_state = sub == nil })
    if sub == "--json" then print_json(cfg, v) else print_list(v) end
    return 0
  end
  local fn = WRITES[sub]
  if not fn then usage() end
  io.stdout:write(fn(cfg, argv), "\n")
  return 0
end

return M
