-- `__ships --json` (hidden; not in usage): one read-only snapshot of every ship, for phase 3's inbox
-- follower and agent-panel, so neither re-implements the saved-ID, label-fallback or Claude-block
-- rules. Prints one JSON object:
--   { state, inbox, worktrees, prefix,
--     ships = [ { name, role, path, session_id, open, claude_block, status } ] }
-- The controller comes first (name "controller", path the main checkout), then each agent worktree
-- `new` made (inspect.agent_names) in `ls` order. session_id is the open session found as every
-- other command finds it (rexids.controller_sid / agent_sid), or null when closed. claude_block is
-- rexids.agent_block's; status is that block's root program_status record, as { state, kind, msg, updated_at } with
-- absent keys null, or null when there is none. A session that closes while it is being read
-- leaves its block and status null rather than failing the snapshot. Nothing here creates,
-- closes, focuses or types into anything: it lists sessions, attaches, and reads.
local util = require("agent_session.util")
local rexids = require("agent_session.rexids")
local inspect = require("agent_session.inspect")

local M = {}

local STATUS_KEYS = { "state", "kind", "msg", "updated_at" }

-- The root record (the one with no id) of block's program status, or nil.
local function root_status(sid, block)
  local r = rex.block.call("com.superlogical.terminal", "program_status", { session_id = sid, block_id = block })
  for _, rec in ipairs(r and r.records or {}) do
    if rec.id == nil or rec.id == "" then
      local fields = {}
      for i, k in ipairs(STATUS_KEYS) do fields[i] = { k, rec[k] } end
      return util.json_object(fields)
    end
  end
  return nil
end

local function ship(name, role, path, sid)
  local block, status
  if sid then
    block = rexids.agent_block(sid)
    if block then status = root_status(sid, block) end
  end
  return util.json_object({
    { "name", name }, { "role", role }, { "path", path }, { "session_id", sid }, { "open", sid ~= nil },
    { "claude_block", block }, { "status", status },
  })
end

function M.ships(args, cfg, usage)
  if args.argv[2] ~= "--json" or args.argv[3] ~= nil then usage() end
  -- One session listing for every lookup (it is the same moment's snapshot anyway).
  local open = rexids.sessions()
  local list = { ship("controller", "controller", cfg.root, rexids.controller_sid(cfg, open)) }
  for _, name in ipairs(inspect.agent_names(cfg)) do
    list[#list + 1] = ship(name, "agent", cfg.worktrees .. "/" .. name, rexids.agent_sid(cfg, name, open))
  end
  io.stdout:write(util.json(util.json_object({
    { "state", cfg.state }, { "inbox", cfg.inbox }, { "worktrees", cfg.worktrees }, { "prefix", cfg.prefix },
    { "ships", list },
  })), "\n")
  return 0
end

return M
