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

-- Block's program status: the root record (the one with no id) or nil, every record, and the root record as Rex
-- gave it (or nil). With
-- attached (session.attach_all ran), a refused read attaches to the session and reads once more.
local function program_status(sid, block, attached)
  local params = { session_id = sid, block_id = block }
  local r = rex.block.call("com.superlogical.terminal", "program_status", params)
  if not r and attached and rexids.attach(sid) then
    r = rex.block.call("com.superlogical.terminal", "program_status", params)
  end
  local root, records, raw = nil, {}, nil
  for _, rec in ipairs(r and r.records or {}) do
    if root == nil and (rec.id == nil or rec.id == "") then root, raw = record_object(rec, false), rec end
    records[#records + 1] = record_object(rec, true)
  end
  return root, records, raw
end

M.program_status = program_status  -- the queue's plain list reads each linked open agent's state

local function ship(name, role, path, sid, attached)
  local block, status, records = nil, nil, {}
  if sid then
    block = rexids.agent_block(sid, nil, { attached = attached, saved = rexids.saved_block(path) })
    if block then status, records = program_status(sid, block, attached) end
  end
  return util.json_object({
    { "name", name }, { "role", role }, { "path", path }, { "session_id", sid }, { "open", sid ~= nil },
    { "claude_block", block }, { "status", status }, { "records", records },
  })
end

local function text(v)
  if type(v) == "string" and v ~= "" then return v end
  return nil
end

-- Whether a root record speaks for Claude, by agent-panel's rule (rexstatus.claude_record): an effective_app (else
-- app) of claude-code; with neither, an owner named claude, or no owner name at all ("" is a name, and not claude).
function M.is_claude(rec)
  -- As `effective_app or app` in Python: an empty effective_app gives way to app, and an app key that is there,
  -- even empty, decides.
  local app = text(rec.effective_app) or rec.app
  if type(app) == "string" then return app == "claude-code" end
  local name = type(rec.owner) == "table" and rec.owner.name or nil
  if name == nil or type(name) == "userdata" then return true end  -- absent, or JSON null
  return util.basename(tostring(name)) == "claude"
end

-- This repo's agents whose Claude is blocked, in `ls` order: { name, kind, msg, updated_at } each (the controller
-- is left out: its pane is the one asking). The same reads as `ships`, so as read-only.
function M.blocked(cfg)
  local open = rexids.sessions()
  local attached = rex.call("session.attach_all", { event_scope = "session" }) ~= nil
  local out = {}
  for _, name in ipairs(inspect.agent_names(cfg)) do
    local sid = rexids.agent_sid(cfg, name, open)
    local block = sid and rexids.agent_block(sid, nil, { attached = attached,
                                                         saved = rexids.saved_block(cfg.worktrees .. "/" .. name) })
    if block then
      local _, _, raw = program_status(sid, block, attached)
      if raw and raw.state == "blocked" and M.is_claude(raw) then
        out[#out + 1] = { name = name, kind = text(raw.kind), msg = text(raw.msg), updated_at = text(raw.updated_at) }
      end
    end
  end
  return out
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
