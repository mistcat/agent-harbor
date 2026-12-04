-- controller.panel (`agent-session panel`) against a stubbed Rex: each failure says what really went wrong.
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
local H = require("helper")
local lu = require("luaunit")
local controller = require("agent_session.controller")

local AGENT_VIEW = { windows = { { label = "Agent", layers = { { blocks = { { block_id = "blk-1", label = "Claude" } } } } } } }

-- A Rex whose session.list shows the controller open; `answers` maps other methods to { result, err }.
local function stub_rex(answers)
  local real = rex.call
  rex.call = function(method)
    if method == "session.list" then return { sessions = { { session_id = "sid-c", label = "proj-controller" } } } end
    local a = answers[method]
    if a == nil then error("unexpected rex.call " .. tostring(method)) end
    return a[1], a[2]
  end
  return function() rex.call = real end
end

TestPanelCmd = {}

function TestPanelCmd:setUp()
  H.reset({ PATH = "/x" })
  self.dir = H.tmpdir()
  self.cfg = { root = self.dir, worktrees = self.dir .. "/wt", prefix = "proj-", controller = "proj-controller",
               controller_id_file = self.dir .. "/controller-rex-id" }
  H.write(self.cfg.controller_id_file, "sid-c\n")
  H.exec_handler = function(argv) -- `command -v agent-panel` finds it; nothing else runs
    if argv[1] == "/bin/sh" then return { ok = true, code = 0, stdout = "/x/agent-panel\n", stderr = "" } end
    return { ok = false, code = 1, stdout = "", stderr = "" }
  end
end

function TestPanelCmd:tearDown() H.rmtree(self.dir) end

function TestPanelCmd:died_with(answers)
  local restore = stub_rex(answers)
  local ok, msg = pcall(H.dies, function() controller.panel({ argv = { "panel" } }, self.cfg) end)
  restore()
  if not ok then error(msg, 0) end
  return msg
end

function TestPanelCmd:test_attach_failure_is_reported_as_itself()
  lu.assertEquals(self:died_with({ ["session.attach"] = { nil, "session not found" } }),
                  "can't read Rex session 'proj-controller': session not found")
end

function TestPanelCmd:test_view_failure_is_reported_as_itself()
  lu.assertEquals(self:died_with({ ["session.attach"] = { {} }, ["session.view"] = { nil, "timed out" } }),
                  "can't read Rex session 'proj-controller': timed out")
end

function TestPanelCmd:test_a_missing_agent_tab_still_says_so()
  lu.assertEquals(self:died_with({ ["session.attach"] = { {} }, ["session.view"] = { { windows = {} } } }),
                  "no Agent tab in Rex session 'proj-controller'")
end

function TestPanelCmd:test_split_failure_says_why()
  lu.assertEquals(self:died_with({ ["session.attach"] = { {} }, ["session.view"] = { AGENT_VIEW },
                                   ["session.new_split"] = { nil, "anchor block is gone" } }),
                  "rex split failed: anchor block is gone")
end

os.exit(lu.LuaUnit.run())
