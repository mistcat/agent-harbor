-- todo.lua's stale off-list worktrees (fleet queue Phase B, Task 17), the pure parts: which agent worktrees no queue
-- item links or matches, and how long each has been idle. The command is tested in tests/test_todo.py.
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
local H = require("helper")
local lu = require("luaunit")
local todo = require("agent_session.todo")

TestTodoStale = {}

function TestTodoStale:setUp() H.reset() end

local NOW = 1800000000
local DAY = 86400

function TestTodoStale:test_unlinked_and_idle_over_five_days()
  local items = {
    { id = "a-1", agent = "a-1-x" },
    { id = "b-2", matches = { "b-2-y", "b-2-z" } },
    { id = "other", agent = "other", inferred = true },  -- the git fallback's own row is not a link
  }
  local last = { ["a-1-x"] = NOW - 9 * DAY, ["b-2-y"] = NOW - 9 * DAY, other = NOW - 6 * DAY,
                 fresh = NOW - 4.9 * DAY, quiet = nil, gems = NOW - 7 * DAY }
  local got = todo.stale_from(items, { "a-1-x", "b-2-y", "other", "fresh", "quiet", "gems" },
                              function(name) return last[name] end, NOW)
  lu.assertEquals(got, { { name = "other", idle_s = 6 * DAY }, { name = "gems", idle_s = 7 * DAY } })
end

function TestTodoStale:test_exactly_five_days_is_not_stale()
  lu.assertEquals(todo.stale_from({}, { "x" }, function() return NOW - 5 * DAY end, NOW), {})
end

function TestTodoStale:test_last_activity_is_the_newer_of_transcript_and_an_idle_rex_record()
  local t = NOW - 6 * DAY
  lu.assertEquals(todo.last_activity(t, nil), t)
  lu.assertEquals(todo.last_activity(t, { state = "idle", updated_at = "2027-01-15T08:00:00Z" }),
                  todo.iso_epoch("2027-01-15T08:00:00Z"))
  lu.assertEquals(todo.last_activity(nil, { state = "done", updated_at = "2027-01-15T08:00:00Z" }),
                  todo.iso_epoch("2027-01-15T08:00:00Z"))
  -- A Claude that is working, blocked or errored isn't idle at all: never stale (final review, finding 1).
  for _, st in ipairs({ "working", "blocked", "error" }) do
    lu.assertNil(todo.last_activity(t, { state = st, updated_at = "2020-01-01T00:00:00Z" }), st)
  end
  lu.assertEquals(todo.last_activity(t, { state = "idle", updated_at = "2020-01-01T00:00:00Z" }), t)
  lu.assertNil(todo.last_activity(nil, nil))
end

function TestTodoStale:test_transcript_dir_maps_every_other_byte_to_a_dash()
  lu.assertEquals(todo.transcript_dir("/home/u/.claude", "/w/proj-worktrees/deps_gems.x"),
                  "/home/u/.claude/projects/-w-proj-worktrees-deps-gems-x")
end

os.exit(lu.LuaUnit.run())
