-- ships.lua (`__ships --json`) against a stubbed Rex: one session listing per run, however many ships.
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
local H = require("helper")
local lu = require("luaunit")
local util = H.util
local rexids = require("agent_session.rexids")
local ships = require("agent_session.ships")

-- A Rex with these sessions open ({id, label} pairs); counts session.list calls.
local function stub_rex(open)
  local calls = { list = 0 }
  local real_call, real_block = rex.call, rex.block
  rex.call = function(method, params)
    if method == "session.list" then
      calls.list = calls.list + 1
      local list = {}
      for _, s in ipairs(open) do list[#list + 1] = { session_id = s[1], label = s[2] } end
      return { sessions = list }
    elseif method == "session.attach" then
      return {}
    elseif method == "session.view" then
      return { windows = { { label = "Agent", layers = { { blocks = { { block_id = "blk-" .. params.session_id,
                                                                         label = "Claude" } } } } } } }
    end
    error("unexpected rex.call " .. tostring(method))
  end
  rex.block = { call = function() return { records = {} } end }
  return calls, function() rex.call, rex.block = real_call, real_block end
end

local function stdout_of(fn)
  local real = io.stdout
  local buf = {}
  io.stdout = { write = function(self, ...)
    for _, s in ipairs({ ... }) do buf[#buf + 1] = tostring(s) end
    return self
  end, flush = function() end }
  local ok, err = pcall(fn)
  io.stdout = real
  if not ok then error(err, 0) end
  return table.concat(buf)
end

TestShips = {}

function TestShips:setUp()
  H.reset()
  self.dir = H.tmpdir()
  self.cfg = { root = self.dir .. "/proj", worktrees = self.dir .. "/wt", prefix = "proj-",
               controller = "proj-controller", controller_id_file = self.dir .. "/controller-rex-id",
               state = self.dir .. "/state", inbox = self.dir .. "/inbox" }
  H.write(self.cfg.controller_id_file, "sid-c\n")
  for _, n in ipairs({ "a1", "a2", "a3" }) do H.mkdir(self.cfg.worktrees .. "/" .. n) end
  H.write(self.cfg.worktrees .. "/a1/.env", "AGENT_SESSION_REX_ID=sid-a1\n")
  H.write(self.cfg.worktrees .. "/a2/.env", "AGENT_SESSION_REX_ID=sid-a2-gone\n")
  -- `new` marked all three with the inbox path in their git dirs (so they are listed); a3 has no
  -- saved ID: found by its label. The listing is find's, the git dirs rev-parse's; every other
  -- command fails.
  local wts = self.cfg.worktrees
  local git_dirs = {}
  for _, n in ipairs({ "a1", "a2", "a3" }) do
    git_dirs[wts .. "/" .. n] = self.dir .. "/" .. n .. "-git-dir"
    H.mkdir(git_dirs[wts .. "/" .. n])
    H.write(git_dirs[wts .. "/" .. n] .. "/agent-session-inbox", self.cfg.inbox .. "\n")
  end
  H.exec_handler = function(argv)
    if argv[1] == "find" then
      return { ok = true, code = 0, stdout = wts .. "/a1\0" .. wts .. "/a2\0" .. wts .. "/a3\0", stderr = "" }
    end
    if argv[1] == "git" and git_dirs[argv[3]] and argv[4] == "rev-parse" and argv[5] == "--absolute-git-dir" then
      return { ok = true, code = 0, stdout = git_dirs[argv[3]] .. "\n", stderr = "" }
    end
    return { ok = false, code = 1, stdout = "", stderr = "" }
  end
end

function TestShips:tearDown() H.rmtree(self.dir) end

function TestShips:test_one_session_listing_per_run()
  local calls, restore = stub_rex({ { "sid-c", "proj-controller" }, { "sid-a1", "proj-a1" }, { "sid-a3", "proj-a3" } })
  local ok, out = pcall(stdout_of, function() ships.ships({ argv = { "__ships", "--json" } }, self.cfg) end)
  restore()
  lu.assertTrue(ok, out)
  lu.assertEquals(calls.list, 1)
  -- And the answers are the ones each lookup gives on its own.
  lu.assertStrContains(out, '"name":"controller","role":"controller"')
  lu.assertStrContains(out, '"session_id":"sid-c"')
  lu.assertStrContains(out, '"session_id":"sid-a1"')
  lu.assertStrContains(out, '"name":"a2","role":"agent","path":"' .. self.cfg.worktrees .. '/a2","session_id":null,"open":false')
  lu.assertStrContains(out, '"session_id":"sid-a3"')
end

function TestShips:test_lookups_alone_still_list_once_each()
  local calls, restore = stub_rex({ { "sid-c", "proj-controller" }, { "sid-a1", "proj-a1" } })
  local a1 = rexids.agent_sid(self.cfg, "a1")
  local c = rexids.controller_sid(self.cfg)
  restore()
  lu.assertEquals({ a1, c, calls.list }, { "sid-a1", "sid-c", 2 })
end

os.exit(lu.LuaUnit.run())
