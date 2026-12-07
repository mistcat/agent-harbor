-- appclient.lua: a session action (session.collapse, session.expand) on every connected Rex app,
-- through the CLI, bounded and silent whatever goes wrong.
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
local H = require("helper")
local lu = require("luaunit")
local appclient = require("agent_session.appclient")

local LS = { "rex", "client", "ls", "--json" }

-- session_action against a canned `rex client ls --json` (decoded by a stub: plain Lua has no JSON).
-- perform(argv) answers each action's exec; returns every argv run, and the stderr written.
local function run_with(listing, opts)
  opts = opts or {}
  rex.json = { decode = function(text)
    lu.assertEquals(text, "LISTING")
    return listing
  end }
  H.exec_handler = function(argv)
    if argv[2] == "client" then
      return { ok = opts.list_ok ~= false, code = 0, stdout = "LISTING", stderr = "" }
    end
    if opts.perform then return opts.perform(argv) end
    return { ok = true, code = 0, stdout = "", stderr = "" }
  end
  local err = H.stderr_of(function() appclient.session_action(opts.action or "session.collapse", "session:s1") end)
  rex.json = nil
  local argvs = {}
  for _, c in ipairs(H.exec_calls) do argvs[#argvs + 1] = c.argv end
  return argvs, err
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
  local argvs, err = run_with(APPS)
  lu.assertEquals(argvs, {
    LS,
    { "rex", "-C", "c-app", "do", "session.collapse", "session_id=session:s1" },
    { "rex", "-C", "c-app2", "do", "session.collapse", "session_id=session:s1" },
  })
  lu.assertEquals(err, "")
end

function TestAppClient:test_every_call_is_bounded_and_quiet()
  run_with(APPS)
  lu.assertEquals(H.exec_calls[1].opts.timeout, appclient.TIMEOUT)
  lu.assertEquals(H.exec_calls[1].opts.stderr, false)
  for i = 2, 3 do
    local o = H.exec_calls[i].opts
    lu.assertEquals({ o.timeout, o.stdout, o.stderr }, { appclient.TIMEOUT, false, false })
  end
  lu.assertTrue(appclient.TIMEOUT <= 3)
end

function TestAppClient:test_expand_is_the_same_call()
  local argvs = run_with(APPS, { action = "session.expand" })
  lu.assertEquals(argvs[2], { "rex", "-C", "c-app", "do", "session.expand", "session_id=session:s1" })
end

function TestAppClient:test_no_app_or_no_listing_runs_nothing_more()
  lu.assertEquals(run_with({ clients = {} }), { LS })
  H.reset()
  lu.assertEquals(run_with(nil), { LS })
  H.reset()
  lu.assertEquals(run_with({ clients = "junk" }), { LS })
  H.reset()
  lu.assertEquals(run_with({ clients = { "junk", { info = "x" } } }), { LS })
  H.reset()
  lu.assertEquals(run_with(APPS, { list_ok = false }), { LS })
end

function TestAppClient:test_a_failing_app_is_skipped_quietly_and_the_next_still_runs()
  local argvs, err = run_with(APPS, { perform = function(argv)
    if argv[3] == "c-app" then return { ok = false, code = 1, stdout = "", stderr = "Error: refused" } end
    return { ok = true, code = 0, stdout = "", stderr = "" }
  end })
  lu.assertEquals(#argvs, 3)
  lu.assertEquals(err, "")
  H.reset()
  argvs, err = run_with(APPS, { perform = function(argv)
    if argv[3] == "c-app" then error("exec blew up") end
    return { ok = true, code = 0, stdout = "", stderr = "" }
  end })
  lu.assertEquals(#argvs, 3)
  lu.assertEquals(err, "")
end

function TestAppClient:test_a_broken_exec_never_raises()
  H.exec_handler = function() error("exec blew up") end
  local err = H.stderr_of(function() appclient.session_action("session.collapse", "session:s1") end)
  lu.assertEquals(err, "")
end

os.exit(lu.LuaUnit.run())
