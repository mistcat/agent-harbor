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
    elseif method == "session.attach_all" then
      return nil, "not_found"  -- as a server without it: ships attaches per session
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
               state = self.dir .. "/state", inbox = self.dir .. "/inbox",
               heartbeat = self.dir .. "/state/inbox.heartbeat" }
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

-- A Rex for the record and attach tests (Task 6). opts:
--   records = { [sid] = { record, ... } }   what program_status returns for that session's block
--   attach_all = "ok" | "fail"              session.attach_all succeeds, or returns nil, "not_found"
--   refuse_until_attached = bool            session.view and program_status fail with a conflict on a
--                                           session this script hasn't session.attach'ed
-- Counts session.attach calls per session, and attach_all calls.
local function rex_with(open, opts)
  local calls = { list = 0, attach = 0, attach_all = 0, attached = {}, process = 0, ports = 0 }
  local real_call, real_block = rex.call, rex.block
  local function refused(sid)
    if opts.refuse_until_attached and not calls.attached[sid] then
      return nil, "stream is not attached to session " .. sid .. " (status=409 code=conflict)"
    end
  end
  rex.call = function(method, params)
    if method == "session.list" then
      calls.list = calls.list + 1
      local list = {}
      for _, s in ipairs(open) do list[#list + 1] = { session_id = s[1], label = s[2] } end
      return { sessions = list }
    elseif method == "session.attach_all" then
      calls.attach_all = calls.attach_all + 1
      if opts.attach_all == "fail" then return nil, "not_found" end
      return { sessions = {} }
    elseif method == "session.attach" then
      calls.attach = calls.attach + 1
      calls.attached[params.session_id] = true
      return {}
    elseif method == "session.view" then
      local r, e = refused(params.session_id)
      if e then return r, e end
      if opts.attach_all ~= "ok" and not calls.attached[params.session_id] then
        return nil, "stream is not attached to session (status=409 code=conflict)"
      end
      local blocks = (opts.blocks or {})[params.session_id]
                     or { { block_id = "blk-" .. params.session_id, label = "Claude" } }
      local windows = { { label = "Agent", layers = { { blocks = blocks } } } }
      for _, w in ipairs((opts.windows or {})[params.session_id] or {}) do
        windows[#windows + 1] = { label = w[1], layers = { { blocks = { { block_id = w[2] } } } } }
      end
      return { windows = windows }
    end
    error("unexpected rex.call " .. tostring(method))
  end
  rex.block = { call = function(_, method, params)
    if method == "process" or method == "ports" then
      calls[method] = calls[method] + 1
      local answer = ((opts[method] or {})[params.block_id])
      if answer == nil then return nil, "not_found" end
      return answer
    end
    if method ~= "program_status" then error("unexpected block call " .. tostring(method)) end
    local r, e = refused(params.session_id)
    if e then return r, e end
    return { records = (opts.records or {})[params.session_id] or {} }
  end }
  return calls, function() rex.call, rex.block = real_call, real_block end
end

local OPEN = { { "sid-c", "proj-controller" }, { "sid-a1", "proj-a1" }, { "sid-a3", "proj-a3" } }

function TestShips:run_ships(opts, argv)
  local calls, restore = rex_with(OPEN, opts)
  local ok, out = pcall(stdout_of, function() ships.ships({ argv = argv or { "__ships", "--json" } }, self.cfg) end)
  restore()
  lu.assertTrue(ok, out)
  return out, calls
end

function TestShips:test_status_carries_the_whole_root_record()
  local out = self:run_ships({ attach_all = "ok", records = { ["sid-a1"] = {
    { state = "working", msg = "m", updated_at = "t", app = "claude-code", effective_app = "claude-code",
      progress = 40, owner = { pid = 7, name = "claude" } } } } })
  lu.assertStrContains(out, '"status":{"state":"working","kind":null,"msg":"m","updated_at":"t","app":"claude-code",'
    .. '"effective_app":"claude-code","title":null,"progress":40,"owner":{"pid":7,"name":"claude"}}')
end

function TestShips:test_no_record_is_a_null_status_and_no_records()
  local out = self:run_ships({ attach_all = "ok" })
  lu.assertStrContains(out, '"claude_block":"blk-sid-a1","status":null,"records":[]')
  lu.assertStrContains(out, '"session_id":null,"open":false,"claude_block":null,"status":null,"records":[]')
end

function TestShips:test_child_records_are_passed_through()
  local out = self:run_ships({ attach_all = "ok", records = { ["sid-a1"] = {
    { state = "working", msg = "m", updated_at = "t" },
    { id = "sub/x", state = "blocked", kind = "question", msg = "q", updated_at = "u", title = "x" } } } })
  lu.assertStrContains(out, '"status":{"state":"working","kind":null,"msg":"m","updated_at":"t"')
  lu.assertStrContains(out, '"records":[{"id":null,"state":"working","kind":null,"msg":"m","updated_at":"t","app":null,'
    .. '"effective_app":null,"title":null,"progress":null,"owner":null},{"id":"sub/x","state":"blocked",'
    .. '"kind":"question","msg":"q","updated_at":"u","app":null,"effective_app":null,"title":"x","progress":null,'
    .. '"owner":null}]')
end

function TestShips:test_the_root_records_empty_id_is_null()
  -- Rex gives the root record id "" (the live check): records print it as null, as the notes document.
  local out = self:run_ships({ attach_all = "ok", records = { ["sid-a1"] = {
    { id = "", state = "done", updated_at = "t" }, { id = "m1", state = "working", updated_at = "u" } } } })
  lu.assertStrContains(out, '"records":[{"id":null,"state":"done"')
  lu.assertStrContains(out, '{"id":"m1","state":"working"')
  lu.assertStrContains(out, '"status":{"state":"done"')
end

function TestShips:test_a_child_record_alone_leaves_status_null()
  local out = self:run_ships({ attach_all = "ok", records = { ["sid-a1"] = {
    { id = "sub/x", state = "working", updated_at = "u" } } } })
  lu.assertStrContains(out, '"claude_block":"blk-sid-a1","status":null,"records":[{"id":"sub/x"')
end

function TestShips:test_attach_all_success_attaches_nothing()
  local _, calls = self:run_ships({ attach_all = "ok" })
  lu.assertEquals({ calls.attach_all, calls.attach }, { 1, 0 })
end

function TestShips:test_attach_all_failure_falls_back_to_attach()
  local recs = { ["sid-a1"] = { { state = "blocked", kind = "question", msg = "q", updated_at = "u" } } }
  local with, _ = self:run_ships({ attach_all = "ok", records = recs })
  local without, calls = self:run_ships({ attach_all = "fail", records = recs })
  lu.assertEquals(without, with)
  lu.assertEquals(calls.attach, 3)  -- once per open ship: controller, a1, a3 (a2's saved session is gone)
end

function TestShips:test_a_read_refused_after_attach_all_attaches_and_retries()
  local recs = { ["sid-a1"] = { { state = "blocked", kind = "question", msg = "q", updated_at = "u" } } }
  local fallback = self:run_ships({ attach_all = "fail", records = recs })
  local out, calls = self:run_ships({ attach_all = "ok", refuse_until_attached = true, records = recs })
  lu.assertEquals(out, fallback)
  lu.assertEquals(calls.attach, 3)
end

function TestShips:test_the_saved_block_id_beats_the_label()
  -- a1's git dir holds the block `new` saved: the user has since renamed it and added a pane labelled Claude.
  H.write(self.dir .. "/a1-git-dir/agent-session-claude-block", "blk-saved\n")
  local blocks = { ["sid-a1"] = { { block_id = "blk-pane", label = "Claude" }, { block_id = "blk-saved", label = "x" } } }
  local out = self:run_ships({ attach_all = "ok", blocks = blocks })
  lu.assertStrContains(out, '"session_id":"sid-a1","open":true,"claude_block":"blk-saved"')
  H.write(self.dir .. "/a1-git-dir/agent-session-claude-block", "blk-gone\n")
  out = self:run_ships({ attach_all = "ok", blocks = blocks })
  lu.assertStrContains(out, '"session_id":"sid-a1","open":true,"claude_block":"blk-pane"')
end

function TestShips:test_blocked_reads_the_saved_block_too()
  H.write(self.dir .. "/a1-git-dir/agent-session-claude-block", "blk-saved\n")
  local blocks = { ["sid-a1"] = { { block_id = "blk-pane", label = "Claude" }, { block_id = "blk-saved", label = "x" } } }
  local seen = {}
  local calls, restore = rex_with(OPEN, { attach_all = "ok", blocks = blocks })
  local real = rex.block.call
  rex.block.call = function(t, method, params) seen[#seen + 1] = params.block_id return real(t, method, params) end
  local ok, err = pcall(ships.blocked, self.cfg)
  restore()
  lu.assertTrue(ok, err)
  lu.assertEquals(seen, { "blk-saved", "blk-sid-a3" })
end

-- Recorded from the code before --wide (2026-12-08); a characterization, so it never failed first.
local PLAIN_EXPECTED = '{"state":"@DIR@/state","inbox":"@DIR@/inbox","heartbeat":"@DIR@/state/inbox.heartbeat","worktrees":"@DIR@/wt","prefix":"proj-","ships":[{"name":"controller","role":"controller","path":"@DIR@/proj","session_id":"sid-c","open":true,"claude_block":"blk-sid-c","status":null,"records":[]},{"name":"a1","role":"agent","path":"@DIR@/wt/a1","session_id":"sid-a1","open":true,"claude_block":"blk-sid-a1","status":{"state":"blocked","kind":"question","msg":"q","updated_at":"u","app":"claude-code","effective_app":null,"title":null,"progress":null,"owner":null},"records":[{"id":null,"state":"blocked","kind":"question","msg":"q","updated_at":"u","app":"claude-code","effective_app":null,"title":null,"progress":null,"owner":null}]},{"name":"a2","role":"agent","path":"@DIR@/wt/a2","session_id":null,"open":false,"claude_block":null,"status":null,"records":[]},{"name":"a3","role":"agent","path":"@DIR@/wt/a3","session_id":"sid-a3","open":true,"claude_block":"blk-sid-a3","status":null,"records":[]}]}\n'

function TestShips:test_plain_json_is_byte_for_byte_unchanged()
  -- What the inbox follower and the panel's older launchers read: --wide only adds keys to the ships. Plain --json
  -- changed once since this was recorded: def-4 added the top-level heartbeat key, so a panel that fell back from
  -- --wide still finds the follower's beat.
  local out = self:run_ships({ attach_all = "ok", records = { ["sid-a1"] = {
    { state = "blocked", kind = "question", msg = "q", updated_at = "u", app = "claude-code" } } } })
  lu.assertEquals(out, (PLAIN_EXPECTED:gsub("@DIR@", self.dir)))
end

-- a1 has a Tests tab running a command and a Server tab listening on 3001; a3 a Tests shell whose program exited 3.
local WIDE = {
  attach_all = "ok",
  windows = { ["sid-a1"] = { { "Tests", "blk-t1" }, { "Server", "blk-s1" } }, ["sid-a3"] = { { "Tests", "blk-t3" } } },
  process = {
    ["blk-t1"] = { child = { pid = 10, name = "zsh" }, foreground = { pid = 11, name = "pytest" }, last_exit = nil },
    ["blk-s1"] = { child = { pid = 20, name = "node" }, foreground = { pid = 20, name = "node" } },
    ["blk-t3"] = { last_exit = { exit_code = 3, error = "exit status 3" } },
  },
  ports = { ["blk-s1"] = { status = "ok", ports = { { port = 3001, address = "127.0.0.1", protocol = "tcp" },
                                                    { port = 9229, address = "127.0.0.1", protocol = "tcp" } } } },
}
local WIDE_ARGV = { "__ships", "--json", "--wide" }

function TestShips:test_wide_adds_tabs()
  local out = self:run_ships(WIDE, WIDE_ARGV)
  lu.assertStrContains(out, '"records":[],"tabs":{"tests":{"running":true,"exit":null},'
    .. '"server":{"exit":null,"ports":[3001,9229]}},"values":[]}')
  lu.assertStrContains(out, '"claude_block":"blk-sid-a3","status":null,"records":[],'
    .. '"tabs":{"tests":{"running":false,"exit":3},"server":null},"values":[]}')
  -- The controller has neither tab (TESTS_TAB=0, no server hook): both null, which the panel draws as nothing.
  lu.assertStrContains(out, '"claude_block":"blk-sid-c","status":null,"records":[],"tabs":{"tests":null,"server":null}')
  -- A closed ship has no tabs to read.
  lu.assertStrContains(out, '"session_id":null,"open":false,"claude_block":null,"status":null,"records":[],'
    .. '"tabs":null,"values":[]')
end

function TestShips:test_wide_names_the_heartbeat()
  -- The panel's one source for the follower's heartbeat path (def-4), in plain --json and --wide alike.
  for _, argv in ipairs({ WIDE_ARGV, { "__ships", "--json" } }) do
    local out = self:run_ships(WIDE, argv)
    lu.assertStrContains(out, '"inbox":"' .. self.cfg.inbox .. '","heartbeat":"' .. self.cfg.heartbeat .. '",')
  end
end

function TestShips:test_a_half_process_reply_is_not_running()
  -- A reply with a child and no foreground (or the other way round) can't say a command runs: running is false.
  local half = { attach_all = "ok", windows = { ["sid-a1"] = { { "Tests", "blk-t1" } }, ["sid-a3"] = { { "Tests", "blk-t3" } } },
                 process = { ["blk-t1"] = { child = { pid = 10 } }, ["blk-t3"] = { foreground = { pid = 11 } } } }
  local out = self:run_ships(half, WIDE_ARGV)
  lu.assertNil(out:find('"running":true', 1, true))
  lu.assertStrContains(out, '"tests":{"running":false,"exit":null}')
end

function TestShips:test_wide_calls_fail_soft()
  local failing = { attach_all = "ok", windows = WIDE.windows, process = {}, ports = {},
                    records = { ["sid-a1"] = { { state = "blocked", kind = "question", msg = "q", updated_at = "u" } } } }
  local wide = self:run_ships(failing, WIDE_ARGV)
  local plain = self:run_ships(failing)
  lu.assertStrContains(wide, '"tabs":{"tests":null,"server":null}')
  local status = plain:match('"name":"a1".-("status":%b{})')
  lu.assertStrContains(wide, status)
end

function TestShips:test_plain_json_makes_no_process_or_ports_call()
  local out, calls = self:run_ships(WIDE)
  lu.assertEquals({ calls.process, calls.ports }, { 0, 0 })
  lu.assertNil(out:find('"tabs"', 1, true))
  lu.assertNil(out:find('"values"', 1, true))
end

function TestShips:test_values_follow_ls_values()
  self.cfg.ls_values = { { label = "port", key = "PORT_X" }, { label = "db", key = "DB_NAME" } }
  H.write(self.dir .. "/a1-git-dir/agent-session-values", "PORT_X=3001\nOTHER=1\n")
  local out = self:run_ships(WIDE, WIDE_ARGV)
  lu.assertStrContains(out, '"values":[{"label":"port","value":"3001"},{"label":"db","value":null}]}')
  lu.assertStrContains(out, '"tabs":{"tests":null,"server":null},"values":[]},{"name":"a1"')  -- the main checkout: none
end

function TestShips:test_ls_values_is_what_ls_shows()
  local inspect = require("agent_session.inspect")
  self.cfg.ls_values = { { label = "port", key = "PORT_X" } }
  H.write(self.dir .. "/a1-git-dir/agent-session-values", "PORT_X=3001\n")
  lu.assertEquals(inspect.ls_values(self.cfg, self.cfg.worktrees .. "/a1"), { { label = "port", value = "3001" } })
  lu.assertEquals(inspect.ls_values(self.cfg, nil), { { label = "port" } })
end

function TestShips:test_is_claude_follows_the_panels_rule()
  lu.assertTrue(ships.is_claude({ effective_app = "claude-code" }))
  lu.assertTrue(ships.is_claude({ app = "claude-code" }))
  lu.assertFalse(ships.is_claude({ app = "claude-code", effective_app = "cargo" }))
  lu.assertTrue(ships.is_claude({}))  -- neither app key and no owner
  lu.assertTrue(ships.is_claude({ owner = { name = "/usr/local/bin/claude" } }))
  lu.assertFalse(ships.is_claude({ owner = { name = "node" } }))
  lu.assertFalse(ships.is_claude({ owner = { name = "" } }))  -- as rexrecord.claude_record: "" is not claude
  lu.assertFalse(ships.is_claude({ app = "" }))  -- an app key, empty: not Claude's (claude_record)
  lu.assertFalse(ships.is_claude({ effective_app = "", app = "" }))
  lu.assertTrue(ships.is_claude({ effective_app = "", app = "claude-code" }))  -- an empty effective_app gives way
end

os.exit(lu.LuaUnit.run())
