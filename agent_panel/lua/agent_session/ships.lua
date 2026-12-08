-- `__ships --json` (hidden; not in usage): one read-only snapshot of every ship, for phase 3's inbox
-- follower and agent-panel, so neither re-implements the saved-ID, label-fallback or Claude-block
-- rules. Prints one JSON object:
--   { state, inbox, worktrees, prefix,
--     ships = [ { name, role, path, session_id, open, claude_block, status, records } ] }
-- The controller comes first (name "controller", path the main checkout), then each agent worktree
-- `new` made (inspect.agent_names) in `ls` order. session_id is the open session found as every
-- other command finds it (rexids.controller_sid / agent_sid), or null when closed. claude_block is
-- rexids.agent_block's; status is that block's root program_status record (the one with no id), as
-- { state, kind, msg, updated_at, app, effective_app, title, progress, owner } with absent keys
-- null (owner is { pid, name } or null), or null when there is none. records is every record the
-- block holds, in Rex's order, each with id first and then the same keys; [] when none. A session
-- that closes while it is being read leaves its block and status null rather than failing the
-- snapshot. Nothing here creates, closes, focuses or types into anything: it lists sessions,
-- attaches, and reads. One session.attach_all lets it read every session without attaching to
-- each (Rex lists no client for it); a server without it, or a read it refuses, falls back to
-- session.attach for that session.
local util = require("agent_session.util")
local rexids = require("agent_session.rexids")
local inspect = require("agent_session.inspect")

local M = {}

local STATUS_KEYS = { "state", "kind", "msg", "updated_at", "app", "effective_app", "title", "progress", "owner" }

local function owner_of(o)
  if type(o) ~= "table" then return nil end
  return util.json_object({ { "pid", o.pid }, { "name", o.name } })
end

-- One record as JSON fields, in STATUS_KEYS order (with its id first when with_id).
local function record_object(rec, with_id)
  local fields = {}
  if with_id then
    local id = rec.id
    if id == "" then id = nil end  -- Rex gives the root record id ""; it prints as null
    fields[1] = { "id", id }
  end
  for _, k in ipairs(STATUS_KEYS) do
    local v = rec[k]
    if k == "owner" then v = owner_of(v) end
    fields[#fields + 1] = { k, v }
  end
  return util.json_object(fields)
end

-- Block's program status: the root record (the one with no id) or nil, and every record. With
-- attached (session.attach_all ran), a refused read attaches to the session and reads once more.
local function program_status(sid, block, attached)
  local params = { session_id = sid, block_id = block }
  local r = rex.block.call("com.superlogical.terminal", "program_status", params)
  if not r and attached and rexids.attach(sid) then
    r = rex.block.call("com.superlogical.terminal", "program_status", params)
  end
  local root, records = nil, {}
  for _, rec in ipairs(r and r.records or {}) do
    if root == nil and (rec.id == nil or rec.id == "") then root = record_object(rec, false) end
    records[#records + 1] = record_object(rec, true)
  end
  return root, records
end

local function ship(name, role, path, sid, attached)
  local block, status, records = nil, nil, {}
  if sid then
    block = rexids.agent_block(sid, nil, { attached = attached })
    if block then status, records = program_status(sid, block, attached) end
  end
  return util.json_object({
    { "name", name }, { "role", role }, { "path", path }, { "session_id", sid }, { "open", sid ~= nil },
    { "claude_block", block }, { "status", status }, { "records", records },
  })
end

function M.ships(args, cfg, usage)
  if args.argv[2] ~= "--json" or args.argv[3] ~= nil then usage() end
  -- One session listing for every lookup (it is the same moment's snapshot anyway).
  local open = rexids.sessions()
  -- One attach_all for every read (Rex lists no client for it); without it, each ship attaches.
  local attached = rex.call("session.attach_all", { event_scope = "session" }) ~= nil
  local list = { ship("controller", "controller", cfg.root, rexids.controller_sid(cfg, open), attached) }
  for _, name in ipairs(inspect.agent_names(cfg)) do
    list[#list + 1] = ship(name, "agent", cfg.worktrees .. "/" .. name, rexids.agent_sid(cfg, name, open), attached)
  end
  io.stdout:write(util.json(util.json_object({
    { "state", cfg.state }, { "inbox", cfg.inbox }, { "worktrees", cfg.worktrees }, { "prefix", cfg.prefix },
    { "ships", list },
  })), "\n")
  return 0
end

return M
