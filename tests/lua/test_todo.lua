-- todo.lua's pure parts: timestamps, ages, the line's clean-up and the store's shape. The command itself
-- (store, refusal, blocked agents) is tested through the real launcher in tests/test_todo.py.
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
local H = require("helper")
local lu = require("luaunit")
local todo = require("agent_session.todo")

TestTodo = {}

function TestTodo:setUp() H.reset() end

function TestTodo:test_iso_epoch()
  lu.assertEquals(todo.iso_epoch("1970-01-01T00:00:00Z"), 0)
  lu.assertEquals(todo.iso_epoch("2026-12-07T18:40:00Z"), 1796668800)
  lu.assertEquals(todo.iso_epoch("2026-12-07T18:40:00.250Z"), 1796668800)
  lu.assertEquals(todo.iso_epoch("2026-12-07T19:40:00+01:00"), 1796668800)
  lu.assertEquals(todo.iso_epoch("2026-12-07T17:10:00-01:30"), 1796668800)
  lu.assertEquals(todo.iso_epoch("2000-03-01T00:00:00Z"), 951868800)  -- after a leap day
  lu.assertNil(todo.iso_epoch("yesterday"))
  lu.assertNil(todo.iso_epoch(nil))
  lu.assertNil(todo.iso_epoch(12))
end

function TestTodo:test_fmt_age()
  lu.assertEquals(todo.fmt_age(-5), "0s")
  lu.assertEquals(todo.fmt_age(45), "45s")
  lu.assertEquals(todo.fmt_age(180), "3m")
  lu.assertEquals(todo.fmt_age(7300), "2h")
  lu.assertEquals(todo.fmt_age(4 * 86400 + 5), "4d")
end

function TestTodo:test_clean_line()
  lu.assertEquals(todo.clean_line("  approve merge:\tx\nnow  "), "approve merge: x now")
  lu.assertEquals(todo.clean_line(" \n "), "")
end

function TestTodo:test_valid_store()
  lu.assertTrue(todo.valid({ next_id = 2, items = { { id = "t1", line = "a" } } }))
  lu.assertTrue(todo.valid({ items = {} }))
  lu.assertFalse(todo.valid({ next_id = 2 }))
  lu.assertFalse(todo.valid({ items = { { id = "t1" } } }))
  lu.assertFalse(todo.valid({ items = { "t1" } }))
  lu.assertFalse(todo.valid("text"))
end

function TestTodo:test_next_id_never_reuses()
  lu.assertEquals(todo.next_number({ next_id = 4, items = {} }), 4)
  lu.assertEquals(todo.next_number({ items = { { id = "t7", line = "x" } } }), 8)
  lu.assertEquals(todo.next_number({ next_id = 2, items = { { id = "t9", line = "x" } } }), 10)
  lu.assertEquals(todo.next_number({ items = {} }), 1)
end

-- `todo` (the listing) with ships.blocked replaced, no store on disk: (exit code, stdout, stderr).
local function listing(argv, blocked_fn)
  local real = package.loaded["agent_session.ships"]
  package.loaded["agent_session.ships"] = { blocked = blocked_fn }
  local out, err = {}, {}
  local real_out, real_err = io.stdout, io.stderr
  local function sink(buf)
    return { write = function(self, ...)
      for _, x in ipairs({ ... }) do buf[#buf + 1] = tostring(x) end
      return self
    end, flush = function() end }
  end
  io.stdout, io.stderr = sink(out), sink(err)
  local cfg = { root = "/tmp/proj", state = "/nonexistent-agent-session-state" }
  local ok, code = pcall(todo.todo, { argv = argv }, cfg, function() error("usage") end)
  io.stdout, io.stderr = real_out, real_err
  package.loaded["agent_session.ships"] = real
  if not ok then error(code, 0) end
  return code, table.concat(out), table.concat(err)
end

function TestTodo:test_a_failed_rex_read_is_said_and_not_nothing_waits()
  local code, out, err = listing({ "todo" }, function() H.util.die("no session list") end)
  lu.assertEquals(code, todo.REX_FAILED)
  lu.assertStrContains(out, "blocked agents couldn't be read from Rex: no session list")
  lu.assertNotStrContains(out, "nothing waits on you")
  lu.assertStrContains(err, "no session list")
  code, out = listing({ "todo", "--json" }, function() H.util.die("no session list") end)
  lu.assertEquals(code, todo.REX_FAILED)
  lu.assertStrContains(out, '"blocked":[],"blocked_read":false')
end

function TestTodo:test_a_good_rex_read_says_so_in_json()
  local code, out = listing({ "todo", "--json" }, function() return {} end)
  lu.assertEquals(code, 0)
  lu.assertStrContains(out, '"blocked":[],"blocked_read":true')
  code, out = listing({ "todo" }, function() return {} end)
  lu.assertStrContains(out, "nothing waits on you")
end

function TestTodo:test_an_exit_from_the_rex_read_shows_its_status()
  local _, out = listing({ "todo" }, function() H.util.exit(3) end)
  lu.assertStrContains(out, "exit status 3")
  lu.assertNotStrContains(out, "table: ")
end

function TestTodo:test_utf8_clean()
  lu.assertEquals(todo.utf8_clean("plain"), "plain")
  lu.assertEquals(todo.utf8_clean("caf\195\169 \226\154\147"), "caf\195\169 \226\154\147")
  lu.assertEquals(todo.utf8_clean("a\255b"), "a\239\191\189b")
  lu.assertEquals(todo.utf8_clean("\226\130"), "\239\191\189\239\191\189")  -- a cut sequence
  lu.assertEquals(todo.utf8_clean("\192\175"), "\239\191\189\239\191\189")  -- an overlong slash
  lu.assertEquals(todo.utf8_clean("\237\160\128"), "\239\191\189\239\191\189\239\191\189")  -- a surrogate
end

function TestTodo:test_cap_detail()
  lu.assertEquals(todo.cap_detail("short"), "short")
  local big = string.rep("z", todo.DETAIL_MAX_BYTES + 10)
  local cut = todo.cap_detail(big)
  lu.assertEquals(cut:sub(1, todo.DETAIL_MAX_BYTES), string.rep("z", todo.DETAIL_MAX_BYTES))
  lu.assertStrContains(cut, "[cut: the detail was " .. #big .. " bytes; the first " .. todo.DETAIL_MAX_BYTES .. " are kept]")
end

os.exit(lu.LuaUnit.run())
