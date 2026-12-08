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

os.exit(lu.LuaUnit.run())
