-- agent-panel's Rex event stream (panel and Rex plan Task 14), run as one child per panel:
--   rex --autostart=false do --all <real path of this file>
-- It only listens: it never attaches to a session (`--all` hears every session without it) and never writes to Rex.
-- One JSON object per line on stdout, flushed:
--   {"t":"hello","v":1}                                            once, after every handler is registered
--   {"t":"hb"}                                                     every HEARTBEAT_S
--   {"t":"status","sid","block","id","record":{state, kind, msg, updated_at, app, effective_app, title, progress,
--     owner}}                                                      terminal.program_status_changed (root id: null)
--   {"t":"status_removed","sid","block","ids":[…]}                 terminal.program_status_removed (root id: "")
--   {"t":"exit","sid","block","code"}                              terminal.child_exited
--   {"t":"session","sid","what":"created"|"destroyed"|"label"}     the session events
--   {"t":"changed","sid","block"}                                  terminal.process_changed, terminal.ports_changed
-- Unknown events and fields are left out. Writes go through io.open("/dev/stdout", "w"), whose failed write returns
-- an error instead of killing the script with SIGPIPE (rex-lua-notes section 4): a failed write (the panel is gone)
-- calls rex.stop(0), so the child exits within one heartbeat of its reader.
local util = require("agent_session.util")

local M = {}

M.HEARTBEAT_S = 5
M.VERSION = 1
M.EVENTS = { "terminal.program_status_changed", "terminal.program_status_removed", "terminal.child_exited",
             "session_created", "session_destroyed", "session_label_changed", "terminal.process_changed",
             "terminal.ports_changed" }
local RECORD_KEYS = { "state", "kind", "msg", "updated_at", "app", "effective_app", "title", "progress", "owner" }

-- A plain JSON value, or nil (a table, or Rex's JSON null, is no field value here).
local function scalar(v)
  local t = type(v)
  if t == "string" or t == "number" or t == "boolean" then return v end
  return nil
end

local function record(rec)
  local fields = {}
  for _, k in ipairs(RECORD_KEYS) do
    local v
    if k == "owner" then
      local o = rec.owner
      if type(o) == "table" then v = util.json_object({ { "pid", scalar(o.pid) }, { "name", scalar(o.name) } }) end
    else
      v = scalar(rec[k])
    end
    fields[#fields + 1] = { k, v }
  end
  return util.json_object(fields)
end

-- The line (without its newline) for event `name`, or nil when it says nothing the panel uses. Pure.
function M.line(name, ctx, ev)
  ctx = type(ctx) == "table" and ctx or {}
  ev = type(ev) == "table" and ev or {}
  local sid = scalar(ctx.session_id) or scalar(ev.session_id)
  local block = scalar(ctx.block_id) or scalar(ev.block_id)
  local fields
  if name == "terminal.program_status_changed" then
    if type(ev.record) ~= "table" then return nil end
    local id = scalar(ev.id)
    if id == "" then id = nil end  -- the root record
    fields = { { "t", "status" }, { "sid", sid }, { "block", block }, { "id", id }, { "record", record(ev.record) } }
  elseif name == "terminal.program_status_removed" then
    local ids = {}
    for _, id in ipairs(type(ev.ids) == "table" and ev.ids or {}) do
      if type(id) == "string" then ids[#ids + 1] = id end
    end
    fields = { { "t", "status_removed" }, { "sid", sid }, { "block", block }, { "ids", ids } }
  elseif name == "terminal.child_exited" then
    fields = { { "t", "exit" }, { "sid", sid }, { "block", block }, { "code", scalar(ev.exit_code) } }
  elseif name == "session_created" or name == "session_destroyed" or name == "session_label_changed" then
    if name == "session_created" and type(ev.session) == "table" then sid = sid or scalar(ev.session.session_id) end
    local what = ({ session_created = "created", session_destroyed = "destroyed", session_label_changed = "label" })[name]
    fields = { { "t", "session" }, { "sid", sid }, { "what", what } }
  elseif name == "terminal.process_changed" or name == "terminal.ports_changed" then
    fields = { { "t", "changed" }, { "sid", sid }, { "block", block } }
  else
    return nil
  end
  return util.json(util.json_object(fields))
end

-- Register every handler and the heartbeat, then say hello. out: a file handle (io.open("/dev/stdout", "w")).
function M.run(out)
  local function emit(text)
    if text == nil then return end
    local ok = out:write(text, "\n")
    if ok then ok = out:flush() end
    if not ok then rex.stop(0) end  -- the reader went away
  end
  for _, name in ipairs(M.EVENTS) do
    rex.on(name, function(ctx, ev)
      local ok, text = pcall(M.line, name, ctx, ev)
      if ok then emit(text) end
    end)
  end
  rex.every(M.HEARTBEAT_S, function() emit('{"t":"hb"}') end)
  emit(util.json(util.json_object({ { "t", "hello" }, { "v", M.VERSION } })))
end

-- Tests load the module (WATCH_NO_RUN set) and get it back. Run by `rex do`, the script returns nothing: a returned
-- table would be printed as the result, and one holding functions fails to encode and ends the script.
if WATCH_NO_RUN then return M end
local out = io.open("/dev/stdout", "w")
if not out then os.exit(1) end
M.run(out)
