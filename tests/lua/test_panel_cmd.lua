-- controller.panel (`agent-session panel`) against a stubbed Rex: each failure says what really went wrong.
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
local H = require("helper")
local lu = require("luaunit")
local controller = require("agent_session.controller")

local AGENT_VIEW = { windows = { { label = "Agent", layers = { { blocks = { { block_id = "blk-1", label = "Claude" } } } } } } }

-- The Agent tab with the panel already beside Claude.
local PANEL_VIEW = { windows = { { label = "Agent", layers = { { blocks = {
  { block_id = "blk-1", label = "Claude" }, { block_id = "blk-p", label = "Agents" } } } } } } }

-- A Rex whose session.list shows the controller open; `answers` maps other methods to { result, err }.
-- Each call other than session.list is appended to `calls` (if given) as { method, params }.
local function stub_rex(answers, calls)
  local real = rex.call
  rex.call = function(method, params)
    if method == "session.list" then return { sessions = { { session_id = "sid-c", label = "proj-controller" } } } end
    if calls then calls[#calls + 1] = { method, params } end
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

-- Runs controller.panel with argv; returns its exit code, stdout and the calls made.
function TestPanelCmd:ran(argv, answers)
  local calls = {}
  local restore = stub_rex(answers, calls)
  local out = {}
  local stdout = io.stdout
  io.stdout = { write = function(_, ...) for _, v in ipairs({ ... }) do out[#out + 1] = v end end,
                flush = function() end }
  local ok, code = pcall(controller.panel, { argv = argv }, self.cfg, function() error("usage") end)
  io.stdout = stdout
  restore()
  if not ok then error(code, 0) end
  return code, table.concat(out), calls
end

local function methods(calls)
  local m = {}
  for _, c in ipairs(calls) do m[#m + 1] = c[1] end
  return m
end

local STACKED_VIEW = { windows = { { label = "Agent", layers = { { blocks = {
  { block_id = "blk-1", label = "Claude" }, { block_id = "blk-p", label = "Agents" },
  { block_id = "blk-q", label = "Agents" }, { block_id = "blk-r", label = "Agents" } } } } } } }

function TestPanelCmd:test_an_open_panel_is_left_alone_not_focused_or_doubled()
  local code, out, calls = self:ran({ "panel" }, { ["session.attach"] = { {} }, ["session.view"] = { PANEL_VIEW } })
  lu.assertEquals(code, 0)
  lu.assertEquals(out, "Panel already open beside the Agent tab of 'proj-controller'; use --restart to replace it.\n")
  lu.assertEquals(methods(calls), { "session.attach", "session.view" })
end

function TestPanelCmd:test_an_open_panel_is_found_without_agent_panel_on_path()
  H.exec_handler = function() return { ok = false, code = 1, stdout = "", stderr = "" } end
  local code, out = self:ran({ "panel" }, { ["session.attach"] = { {} }, ["session.view"] = { PANEL_VIEW } })
  lu.assertEquals(code, 0)
  lu.assertStrContains(out, "Panel already open")
end

function TestPanelCmd:test_stacked_panels_keep_the_first_and_close_the_rest()
  local code, out, calls = self:ran({ "panel" }, { ["session.attach"] = { {} }, ["session.view"] = { STACKED_VIEW },
                                                   ["block.close"] = { {} } })
  lu.assertEquals(code, 0)
  lu.assertStrContains(out, "Panel already open")
  lu.assertEquals(methods(calls), { "session.attach", "session.view", "block.close", "block.close" })
  lu.assertEquals({ calls[3][2].block_id, calls[4][2].block_id }, { "blk-q", "blk-r" })
end

function TestPanelCmd:test_restart_splits_then_closes_the_old_panel()
  local code, out, calls = self:ran({ "panel", "--restart" }, {
    ["session.attach"] = { {} }, ["session.view"] = { PANEL_VIEW }, ["session.new_split"] = { {} },
    ["block.close"] = { {} } })
  lu.assertEquals(code, 0)
  lu.assertEquals(out, "Panel restarted beside the Agent tab of 'proj-controller'.\n")
  lu.assertEquals(methods(calls), { "session.attach", "session.view", "session.new_split", "block.close" })
  lu.assertEquals(calls[3][2].anchor_id, "blk-1")
  lu.assertEquals(calls[4][2], { session_id = "sid-c", block_id = "blk-p" })
end

function TestPanelCmd:test_restart_with_no_panel_just_opens_one()
  local code, out, calls = self:ran({ "panel", "--restart" }, {
    ["session.attach"] = { {} }, ["session.view"] = { AGENT_VIEW }, ["session.new_split"] = { {} } })
  lu.assertEquals(code, 0)
  lu.assertEquals(out, "Panel opened beside the Agent tab of 'proj-controller'.\n")
  lu.assertEquals(methods(calls), { "session.attach", "session.view", "session.new_split" })
end

function TestPanelCmd:test_restart_tries_every_close_and_reports_the_failures()
  local calls = {}
  local n = 0
  local restore = stub_rex({ ["session.attach"] = { {} }, ["session.view"] = { STACKED_VIEW },
                             ["session.new_split"] = { {} } }, calls)
  local stubbed = rex.call
  rex.call = function(method, params)
    if method == "block.close" then
      calls[#calls + 1] = { method, params }
      n = n + 1
      if params.block_id == "blk-r" then return {} end
      return nil, "gone " .. n
    end
    return stubbed(method, params)
  end
  local ok, msg = pcall(H.dies, function() controller.panel({ argv = { "panel", "--restart" } }, self.cfg) end)
  rex.call = stubbed
  restore()
  if not ok then error(msg, 0) end
  lu.assertEquals(n, 3)
  lu.assertEquals(msg, "couldn't close 2 old panels in 'proj-controller': blk-p: gone 1; blk-q: gone 2")
end

function TestPanelCmd:test_a_failed_close_on_restart_says_why()
  local restore = stub_rex({ ["session.attach"] = { {} }, ["session.view"] = { PANEL_VIEW },
                             ["session.new_split"] = { {} }, ["block.close"] = { nil, "no such block" } })
  local ok, msg = pcall(H.dies, function() controller.panel({ argv = { "panel", "--restart" } }, self.cfg) end)
  restore()
  if not ok then error(msg, 0) end
  lu.assertEquals(msg, "couldn't close 1 old panel in 'proj-controller': blk-p: no such block")
end

function TestPanelCmd:test_a_failed_split_on_restart_leaves_the_old_panel()
  local calls = {}
  local restore = stub_rex({ ["session.attach"] = { {} }, ["session.view"] = { PANEL_VIEW },
                             ["session.new_split"] = { nil, "anchor block is gone" } }, calls)
  local ok, msg = pcall(H.dies, function() controller.panel({ argv = { "panel", "--restart" } }, self.cfg) end)
  restore()
  if not ok then error(msg, 0) end
  lu.assertEquals(msg, "rex split failed: anchor block is gone")
  for _, c in ipairs(calls) do lu.assertNotEquals(c[1], "block.close") end
end

os.exit(lu.LuaUnit.run())
