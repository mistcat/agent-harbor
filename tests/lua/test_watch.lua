-- watch.lua: one JSON line per Rex event, for agent-panel's RexLive. Pure line building plus a run() that registers
-- handlers on a stubbed rex (no server).
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
require("helper")
local lu = require("luaunit")
WATCH_NO_RUN = true  -- load the module without starting the stream
local watch = dofile(here .. "/../../agent_panel/lua/watch.lua")
WATCH_NO_RUN = nil

local CTX = { session_id = "sid-1", block_id = "blk-1", origin = "event" }

TestWatch = {}

function TestWatch:test_status_line_has_the_nine_record_keys_in_order()
  local line = watch.line("terminal.program_status_changed", CTX, { id = "sub/x", reason = "report", record = {
    state = "blocked", kind = "question", msg = "Which?", updated_at = "t", app = "claude-code",
    effective_app = "claude-code", title = "x", progress = 40, owner = { pid = 7, name = "claude" } } })
  lu.assertEquals(line, '{"t":"status","sid":"sid-1","block":"blk-1","id":"sub/x","record":{"state":"blocked",'
    .. '"kind":"question","msg":"Which?","updated_at":"t","app":"claude-code","effective_app":"claude-code",'
    .. '"title":"x","progress":40,"owner":{"pid":7,"name":"claude"}}}')
end

function TestWatch:test_root_record_has_a_null_id()
  local line = watch.line("terminal.program_status_changed", CTX, { id = "", record = { state = "working" } })
  lu.assertStrContains(line, '"id":null,"record":{"state":"working","kind":null')
  lu.assertStrContains(line, '"owner":null}}')
end

function TestWatch:test_exit_line_carries_the_code()
  lu.assertEquals(watch.line("terminal.child_exited", CTX, { exit_code = 3, error = "exit status 3" }),
                  '{"t":"exit","sid":"sid-1","block":"blk-1","code":3}')
  lu.assertEquals(watch.line("terminal.child_exited", CTX, {}), '{"t":"exit","sid":"sid-1","block":"blk-1","code":null}')
end

function TestWatch:test_removed_and_session_and_changed_lines()
  lu.assertEquals(watch.line("terminal.program_status_removed", CTX, { ids = { "", "m1" }, reason = "child_exited" }),
                  '{"t":"status_removed","sid":"sid-1","block":"blk-1","ids":["","m1"]}')
  -- Server events carry no ctx.session_id: it comes from the event.
  lu.assertEquals(watch.line("session_created", {}, { session = { session_id = "s2", label = "x" } }),
                  '{"t":"session","sid":"s2","what":"created"}')
  lu.assertEquals(watch.line("session_destroyed", {}, { session_id = "s2" }), '{"t":"session","sid":"s2","what":"destroyed"}')
  lu.assertEquals(watch.line("session_label_changed", { session_id = "s2" }, { label = "y" }),
                  '{"t":"session","sid":"s2","what":"label"}')
  lu.assertEquals(watch.line("terminal.process_changed", CTX, { foreground = { pid = 9 } }),
                  '{"t":"changed","sid":"sid-1","block":"blk-1"}')
  lu.assertEquals(watch.line("terminal.ports_changed", CTX, {}), '{"t":"changed","sid":"sid-1","block":"blk-1"}')
end

function TestWatch:test_unknown_event_fields_are_dropped()
  local line = watch.line("terminal.program_status_changed", CTX, { id = "", payload = { x = 1 }, source = "s",
    record = { state = "working", shiny = "new", owner = { pid = 1, name = "c", extra = true } } })
  lu.assertNil(line:find("shiny", 1, true))
  lu.assertNil(line:find("extra", 1, true))
  lu.assertNil(line:find("payload", 1, true))
  lu.assertNil(watch.line("terminal.something_new", CTX, {}))  -- an unknown event makes no line
  lu.assertNil(watch.line("terminal.program_status_changed", CTX, { id = "" }))  -- no record: no line
end

-- A stub rex for run(): records handlers and the order of calls.
local function stub(out_ok)
  local log = { handlers = {}, order = {}, stopped = nil, every = nil }
  rex.on = function(name, fn) log.handlers[name] = fn; log.order[#log.order + 1] = "on " .. name end
  rex.every = function(s, fn) log.every = { s, fn }; log.order[#log.order + 1] = "every" end
  rex.stop = function(code) log.stopped = code end
  local written = {}
  local out = { write = function(self, ...)
    if not out_ok() then return nil, "Broken pipe" end
    for _, s in ipairs({ ... }) do written[#written + 1] = s end
    log.order[#log.order + 1] = "write"
    return self
  end, flush = function(self) if not out_ok() then return nil, "Broken pipe" end return self end }
  return log, out, written
end

function TestWatch:test_hello_comes_after_the_handlers()
  local log, out, written = stub(function() return true end)
  watch.run(out)
  lu.assertEquals(written[1], '{"t":"hello","v":1}')
  lu.assertEquals(log.order[#log.order], "write")
  lu.assertEquals(#log.order, 8 + 1 + 1)  -- eight handlers and the heartbeat registered first, then hello
  for _, name in ipairs(watch.EVENTS) do lu.assertNotNil(log.handlers[name], name) end
  lu.assertEquals(log.every[1], watch.HEARTBEAT_S)
  log.every[2]()
  lu.assertEquals(written[#written - 1], '{"t":"hb"}')
  log.handlers["terminal.child_exited"](CTX, { exit_code = 0 })
  lu.assertEquals(written[#written - 1], '{"t":"exit","sid":"sid-1","block":"blk-1","code":0}')
end

function TestWatch:test_a_failed_write_stops_the_script()
  local ok = true
  local log, out = stub(function() return ok end)
  watch.run(out)
  lu.assertNil(log.stopped)
  ok = false  -- the reader went away
  log.every[2]()
  lu.assertEquals(log.stopped, 0)
end

function TestWatch:test_a_handler_error_never_kills_the_stream()
  local log, out, written = stub(function() return true end)
  watch.run(out)
  log.handlers["terminal.program_status_changed"](CTX, "not a table")
  log.handlers["session_created"](nil, nil)
  lu.assertNil(log.stopped)
  log.every[2]()
  lu.assertEquals(written[#written - 1], '{"t":"hb"}')
end

os.exit(lu.LuaUnit.run())
