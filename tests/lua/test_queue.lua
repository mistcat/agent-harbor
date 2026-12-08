-- queue.lua's write order, with its files and lock stubbed (no git, no Rex, no disk).
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
local H = require("helper")
local lu = require("luaunit")
local util = H.util
local queue = require("agent_session.queue")

TestApplyOrder = {}

local saved = {}
function TestApplyOrder:setUp()
  H.reset()
  saved = { must = util.must, with_lock = util.with_lock, read = util.read, write_atomic = util.write_atomic,
            json = rex.json }
end
function TestApplyOrder:tearDown()
  util.must, util.with_lock, util.read, util.write_atomic = saved.must, saved.with_lock, saved.read, saved.write_atomic
  rex.json = saved.json
end

-- A failed queue save must leave the suggestion in its file: the queue is written first.
function TestApplyOrder:test_a_failed_queue_save_keeps_the_suggestion()
  local writes = {}
  util.must = function() end
  util.with_lock = function(_, _, fn) return fn() end
  util.read = function(path)
    if path:match("/queue%.json$") then return "Q" end
    if path:match("/queue%-suggestions%.json$") then return "S" end
    return nil
  end
  rex.json = { decode = function(text)
    if text == "Q" then return { version = 1, items = {} } end
    return { version = 1, next_sid = 2, suggestions = { { sid = "s1", op = "add", title = "Two", after = {} } } }
  end }
  util.write_atomic = function(path)
    writes[#writes + 1] = util.basename(path)
    if path:match("/queue%.json$") then return nil, "disk full" end
    return true
  end
  local msg = H.dies(function() queue.queue({ argv = { "queue", "apply", "s1" } },
                                                { state = "/nowhere/state", deploy_mode = "manual" }) end)
  lu.assertStrContains(msg, "disk full")
  lu.assertEquals(writes, { "queue.json" })
end

os.exit(lu.LuaUnit.run())
