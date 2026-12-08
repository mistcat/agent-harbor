-- appclient.lua: a session action (session.collapse, session.expand) on every connected Rex app,
-- through the CLI, bounded and silent whatever goes wrong.
-- The `rex client ls --json` shape REAL uses was observed on 2026-12-07 on Rex 1.0.2-preview.1 (API 37).
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
local H = require("helper")
local lu = require("luaunit")
local appclient = require("agent_session.appclient")

local LS = { "rex", "client", "ls", "--json" }

-- rex.exec stays the helper's (it answers the listing); rex.exec.start is stubbed here. Each start and
-- wait goes into `events`, so a test can see every call start before any is waited for.
local base_exec = rex.exec
local events, killed

-- session_action against a canned `rex client ls --json` (decoded by a stub: plain Lua has no JSON).
-- opts.perform(argv) answers each started action: a result, "hang" (never ends) or an error.
-- Returns every argv run (the listing, then each action), the stderr written and the result.
local function run_with(listing, opts)
  opts = opts or {}
  events, killed = {}, {}
  rex.json = { decode = function(text)
    lu.assertEquals(text, "LISTING")
    return listing
  end }
  H.exec_handler = function(argv)
    if argv[2] == "client" then
      return { ok = opts.list_ok ~= false, code = 0, stdout = "LISTING", stderr = "" }
    end
    error("actions are started, not run: " .. table.concat(argv, " "))
  end
  rex.exec = setmetatable({ start = function(argv, o)
    H.exec_calls[#H.exec_calls + 1] = { argv = argv, opts = o }
    events[#events + 1] = "start " .. argv[3]
    if opts.start_fails == argv[3] then return nil, "spawn failed" end
    local answer = opts.perform and opts.perform(argv) or { ok = true, code = 0, stdout = "", stderr = "" }
    return { pid = 1,
             wait = function(self, secs)
               events[#events + 1] = "wait " .. argv[3] .. " " .. tostring(secs)
               if answer == "hang" then return nil, "timeout" end
               return answer
             end,
             kill = function(self, sig) killed[#killed + 1] = argv[3] .. " " .. tostring(sig) end }
  end }, { __call = function(_, argv, o) return base_exec(argv, o) end })
  local result
  local err = H.stderr_of(function()
    result = appclient.session_action(opts.action or "session.collapse", "session:s1")
  end)
  rex.json, rex.exec = nil, base_exec
  local argvs = {}
  for _, c in ipairs(H.exec_calls) do argvs[#argvs + 1] = c.argv end
  return argvs, err, result
end

local APPS = { clients = {
  { client_id = "c-cli", info = { kind = "cli" }, connection_state = "connected" },
  { client_id = "c-gone", info = { kind = "app" }, connection_state = "disconnected" },
  { client_id = "c-app", info = { kind = "app" }, connection_state = "connected" },
  { client_id = "c-noinfo", connection_state = "connected" },
  { client_id = "c-app2", info = { kind = "app" }, connection_state = "connected" },
} }

TestAppClient = {}

function TestAppClient:setUp() H.reset() end

function TestAppClient:test_runs_the_action_on_every_connected_app()
  local argvs, err, result = run_with(APPS)
  lu.assertEquals(argvs, {
    LS,
    { "rex", "-C", "c-app", "do", "session.collapse", "session_id=session:s1" },
    { "rex", "-C", "c-app2", "do", "session.collapse", "session_id=session:s1" },
  })
  lu.assertEquals(err, "")
  lu.assertEquals(result, "done")
end

function TestAppClient:test_the_apps_run_in_parallel_within_a_bound()
  run_with(APPS)
  -- Both started before either is waited for: the total is one action's time, not one per app.
  lu.assertEquals(events, { "start c-app", "start c-app2", "wait c-app " .. appclient.WAIT,
                            "wait c-app2 " .. appclient.WAIT })
  lu.assertEquals(H.exec_calls[1].opts.timeout, appclient.LIST_TIMEOUT)
  lu.assertEquals(H.exec_calls[1].opts.stderr, false)
  lu.assertEquals(H.exec_calls[2].opts.timeout, appclient.TIMEOUT)
  lu.assertTrue(appclient.LIST_TIMEOUT + appclient.WAIT <= 2.5)
end

function TestAppClient:test_a_hung_action_is_killed_and_the_rest_still_count()
  local argvs, err, result = run_with(APPS, { perform = function(argv)
    if argv[3] == "c-app" then return "hang" end
    return { ok = true, code = 0, stdout = "", stderr = "" }
  end })
  lu.assertEquals(#argvs, 3)
  lu.assertEquals(killed, { "c-app SIGKILL" })
  lu.assertEquals(err, "")
  lu.assertEquals(result, "done")
end

function TestAppClient:test_expand_is_the_same_call()
  local argvs = run_with(APPS, { action = "session.expand" })
  lu.assertEquals(argvs[2], { "rex", "-C", "c-app", "do", "session.expand", "session_id=session:s1" })
end

function TestAppClient:test_no_app_or_no_listing_runs_nothing_more()
  for _, case in ipairs({ { { clients = {} } }, { nil }, { { clients = "junk" } },
                          { { clients = { "junk", { info = "x" } } } }, { APPS, { list_ok = false } } }) do
    H.reset()
    local argvs, _, result = run_with(case[1], case[2])
    lu.assertEquals(argvs, { LS })
    lu.assertEquals(result, "none")
  end
end

function TestAppClient:test_failures_are_quiet_and_reported_as_false()
  local fail = { ok = false, code = 1, stdout = "", stderr = "Error: refused" }
  local _, err, result = run_with(APPS, { perform = function() return fail end })
  lu.assertEquals(err, "")
  lu.assertEquals(result, "failed")
  H.reset()
  _, err, result = run_with(APPS, { perform = function(argv)
    if argv[3] == "c-app" then error("wait blew up") end
    return fail
  end })
  lu.assertEquals(err, "")
  lu.assertEquals(result, "failed")
  H.reset()
  _, err, result = run_with(APPS, { start_fails = "c-app" })
  lu.assertEquals(err, "")
  lu.assertEquals(result, "done") -- c-app2 still worked
end

function TestAppClient:test_a_broken_exec_never_raises()
  H.exec_handler = function() error("exec blew up") end
  local result
  local err = H.stderr_of(function() result = appclient.session_action("session.collapse", "session:s1") end)
  lu.assertEquals(err, "")
  lu.assertEquals(result, "none") -- the listing itself failed: no app to try
end

-- The real shape of `rex client ls --json` (observed 2026-12-07, Rex 1.0.2-preview.1, API 37; values
-- replaced): CLI-less connections carry no `info` at all, and only the app has kind "app".
local REAL = { clients = {
  { client_id = "aaaaaa", connected_at = "<time>", connection_state = "connected", principal = "<p>" },
  { client_id = "bbbbbb", connected_at = "<time>", connection_state = "connected", principal = "<p>",
    session_ids = { "session:<id>" },
    info = { kind = "app", label = "<label>", name = "<name>", platform = "<os>", version = "<v>" } },
  { client_id = "cccccc", connected_at = "<time>", connection_state = "connected", principal = "<p>",
    session_ids = { "session:<id>" },
    info = { kind = "cli", name = "<name>", platform = "<os>", version = "<v>" } },
  { client_id = "dddddd", connected_at = "<time>", connection_state = "connected", principal = "<p>" },
} }

function TestAppClient:test_the_real_listing_shape_finds_only_the_app()
  local argvs, err, result = run_with(REAL)
  lu.assertEquals(argvs, { LS, { "rex", "-C", "bbbbbb", "do", "session.collapse", "session_id=session:s1" } })
  lu.assertEquals(err, "")
  lu.assertEquals(result, "done")
end

function TestAppClient:test_an_app_not_connected_is_skipped()
  local listing = { clients = { REAL.clients[1], {
    client_id = "bbbbbb", connected_at = "<time>", connection_state = "disconnected", principal = "<p>",
    info = { kind = "app", label = "<label>", name = "<name>", platform = "<os>", version = "<v>" } } } }
  local argvs, _, result = run_with(listing)
  lu.assertEquals(argvs, { LS })
  lu.assertEquals(result, "none")
end

os.exit(lu.LuaUnit.run())
