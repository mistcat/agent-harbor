-- util.lua's pure helpers and error reporting, and rexids' .env parsing.
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
local H = require("helper")
local lu = require("luaunit")
local util = H.util
local rexids = require("agent_session.rexids")

local function collect(text)
  local out = {}
  for line in util.lines(text) do out[#out + 1] = line end
  return out
end

TestUtil = {}

function TestUtil:setUp() H.reset() end

function TestUtil:test_lines_split_like_bash_read()
  lu.assertEquals(collect(""), {})
  lu.assertEquals(collect("a"), { "a" })
  lu.assertEquals(collect("a\n"), { "a" })
  lu.assertEquals(collect("a\n\nb"), { "a", "", "b" })
  lu.assertEquals(collect("a\r\nb\n"), { "a\r", "b" })
end

function TestUtil:test_strip_newlines_is_command_substitution()
  lu.assertEquals(util.strip_newlines("x\n\n"), "x")
  lu.assertEquals(util.strip_newlines("x\ny"), "x\ny")
  lu.assertEquals(util.strip_newlines(""), "")
end

function TestUtil:test_dirname_and_basename()
  lu.assertEquals(util.dirname("/a/b/c"), "/a/b")
  lu.assertEquals(util.dirname("/a/b/"), "/a")
  lu.assertEquals(util.dirname("/a"), "/")
  lu.assertEquals(util.dirname("a"), ".")
  lu.assertEquals(util.dirname("/my proj"), "/")
  lu.assertEquals(util.basename("/a/my proj"), "my proj")
  lu.assertEquals(util.basename("/a/b/"), "b")
end

function TestUtil:test_getenv_treats_empty_as_unset()
  util.args.env = { A = "x", B = "" }
  lu.assertEquals(util.getenv("A"), "x")
  lu.assertNil(util.getenv("B"))
  lu.assertNil(util.getenv("C"))
end

-- Under `rex do` this catches Rex's Lua miscompiling `"a" .. (x or (y .. z))` to "a" when x is set.
function TestUtil:test_claude_config_env_caller_value_else_home_claude()
  util.args.env = { HOME = "/home/u", CLAUDE_CONFIG_DIR = "/cfg/acct" }
  lu.assertEquals(util.claude_config_env(), "CLAUDE_CONFIG_DIR=/cfg/acct")
  util.args.env = { HOME = "/home/u", CLAUDE_CONFIG_DIR = "" }
  lu.assertEquals(util.claude_config_env(), "CLAUDE_CONFIG_DIR=/home/u/.claude")
  util.args.env = { HOME = "/home/u" }
  lu.assertEquals(util.claude_config_env(), "CLAUDE_CONFIG_DIR=/home/u/.claude")
end

function TestUtil:test_die_and_exit_are_errors_that_report_formats()
  lu.assertEquals(H.dies(function() util.die("no worktree at /x") end), "no worktree at /x")
  local function report(fn)
    local ok, err = pcall(fn)
    lu.assertFalse(ok)
    local code
    local text = H.stderr_of(function() code = util.report(err) end)
    return code, text
  end
  lu.assertEquals({ report(function() util.die("x") end) }, { 1, "agent-session: x\n" })
  -- A die message is printed as given, even over several lines.
  lu.assertEquals({ report(function() util.die("b has commits:\nabc1 one\nabc2 two") end) },
                  { 1, "agent-session: b has commits:\nabc1 one\nabc2 two\n" })
  lu.assertEquals({ report(function() util.exit(2) end) }, { 2, "" })
  -- Anything else is a bug, said on one line.
  local code, text = report(function() error("boom\n  stack traceback:\n  here", 0) end)
  lu.assertEquals(code, 1)
  lu.assertEquals(text, "agent-session: boom stack traceback: here\n")
  util.prog = "rexclaude"
  lu.assertEquals({ report(function() util.die("x") end) }, { 1, "rexclaude: x\n" })
  util.prog = "agent-session"
end

function TestUtil:test_run_defaults_cwd_and_survives_a_command_that_cannot_start()
  util.args.cwd = "/caller"
  H.exec_handler = function(argv, opts)
    return { ok = true, code = 0, stdout = opts.cwd, stderr = "" }
  end
  lu.assertEquals(util.run({ "pwd" }).stdout, "/caller")
  lu.assertEquals(util.run({ "pwd" }, { cwd = "/else" }).stdout, "/else")
  H.exec_handler = function() return nil, "no such program" end
  local r = util.run({ "nope" })
  lu.assertEquals({ r.ok, r.code, r.stdout, r.stderr }, { false, 127, "", "no such program" })
end

function TestUtil:test_repo_root_is_the_first_worktree_even_with_spaces()
  H.exec_handler = function()
    return { ok = true, code = 0, stdout = "worktree /tmp/my proj\nHEAD abc\nbranch refs/heads/x\n\nworktree /tmp/o\n" }
  end
  lu.assertEquals(util.repo_root(), "/tmp/my proj")
  H.exec_handler = function() return { ok = false, code = 128, stdout = "", stderr = "fatal" } end
  lu.assertNil(util.repo_root())
end

function TestUtil:test_files()
  local dir = H.tmpdir()
  local f = dir .. "/f"
  lu.assertNil(util.read(f))
  lu.assertFalse(util.is_file(f))
  lu.assertTrue(util.write_atomic(f, "one\n"))
  lu.assertEquals(util.read(f), "one\n")
  lu.assertTrue(util.write_atomic(f, ""))
  lu.assertEquals(util.read(f), "")
  lu.assertTrue(util.is_file(f))  -- empty is still a file
  lu.assertFalse(util.is_file(dir))  -- a directory is not
  lu.assertNil(util.read(dir))
  local ok, err = util.write_atomic(dir .. "/missing/f", "x")
  lu.assertNil(ok)
  lu.assertNotNil(err)
  H.rmtree(dir)
end

function TestUtil:test_tmp_names_never_repeat()
  local seen = {}
  for _ = 1, 1000 do
    local n = util.tmp_name("/x/f")
    lu.assertNil(seen[n])
    lu.assertStrMatches(n, "/x/f%.tmp%..+")
    seen[n] = true
  end
end

TestRexIds = {}

function TestRexIds:setUp() H.reset() end

function TestRexIds:test_parse_env_id()
  lu.assertNil(rexids.parse_env_id(nil))
  lu.assertNil(rexids.parse_env_id("SECRET=1\n"))
  lu.assertEquals(rexids.parse_env_id("SECRET=1\nAGENT_SESSION_REX_ID=session:abc\n"), "session:abc")
  lu.assertEquals(rexids.parse_env_id("AGENT_SESSION_REX_ID=\"session:abc\"\r\n"), "session:abc")
  lu.assertEquals(rexids.parse_env_id("AGENT_SESSION_REX_ID= 'a b' "), "ab")
  lu.assertEquals(rexids.parse_env_id("AGENT_SESSION_REX_ID=old\nAGENT_SESSION_REX_ID=new"), "new")
  lu.assertEquals(rexids.parse_env_id("AGENT_SESSION_REX_ID=a=b\n"), "a=b")
  lu.assertNil(rexids.parse_env_id("AGENT_SESSION_REX_ID=old\nAGENT_SESSION_REX_ID=\n"))
  lu.assertNil(rexids.parse_env_id(" AGENT_SESSION_REX_ID=x\n# AGENT_SESSION_REX_ID=y\n"))
end

-- One Agent-window layer of blocks {id, label} for claude_block_in.
local function view_with(window_label, blocks, focused)
  local list = {}
  for _, b in ipairs(blocks) do list[#list + 1] = { block_id = b[1], label = b[2] } end
  return { windows = {
    { label = "Tests", layers = { { blocks = { { block_id = "t1", label = "Claude" } } } } },
    { label = window_label, focused_block_id = focused, layers = { { blocks = list } } },
  } }
end

function TestRexIds:test_claude_block_by_label_not_focus()
  lu.assertEquals(rexids.claude_block_in(view_with("Agent", { { "p1", "Agents" }, { "c1", "Claude" } }, "p1")), "c1")
end

function TestRexIds:test_claude_block_fallback_for_older_sessions()
  -- No Claude label (the server named it "shell"): the first block that isn't the panel.
  lu.assertEquals(rexids.claude_block_in(view_with("Agent", { { "p1", "Agents" }, { "s1", "shell" } }, "p1")), "s1")
  lu.assertEquals(rexids.claude_block_in(view_with("Agent", { { "s1", nil }, { "p1", "Agents" } })), "s1")
  lu.assertNil(rexids.claude_block_in(view_with("Agent", { { "p1", "Agents" } })))
  lu.assertNil(rexids.claude_block_in(view_with("agent", { { "c1", "Claude" } })))  -- exact window label
  lu.assertNil(rexids.claude_block_in({}))
end

-- examples/rex/harbor-actions.lua carries its own copy of the rule (a user's config can't require
-- agent_panel's modules): both must answer alike. rex.action is hidden so loading it registers nothing.
function TestRexIds:test_harbor_actions_claude_block_rule_matches_rexids()
  local saved = rex.action
  rex.action = nil
  local harbor = dofile(here .. "/../../examples/rex/harbor-actions.lua")
  rex.action = saved
  lu.assertEquals(harbor.PANEL_LABEL, "Agents")
  lu.assertEquals(harbor.AGENT_WINDOW, rexids.AGENT_WINDOW)
  lu.assertEquals(harbor.CLAUDE_LABEL, rexids.CLAUDE_LABEL)
  local two_layers = { windows = {
    { label = "Agent", layers = {
      { blocks = { { block_id = "p1", label = "Agents" } } },
      { blocks = { { block_id = "s1", label = "shell" }, { block_id = "c1", label = "Claude" } } },
    } },
  } }
  local two_layers_no_label = { windows = {
    { label = "Agent", layers = { { blocks = { { block_id = "p1", label = "Agents" } } },
                                  { blocks = { { block_id = "s1" }, { block_id = "s2" } } } } },
  } }
  -- view_with puts a Claude-labelled block in a Tests window before the Agent window.
  local cases = {
    { view_with("Agent", { { "p1", "Agents" }, { "c1", "Claude" } }, "p1"), "c1" },
    { view_with("Agent", { { "p1", "Agents" }, { "s1", "shell" } }, "p1"), "s1" },
    { view_with("Agent", { { "s1", nil }, { "p1", "Agents" } }), "s1" },
    { view_with("Agent", { { "p1", "Agents" } }), nil },
    { view_with("agent", { { "c1", "Claude" } }), nil },
    { view_with("Agent", { { nil, "Claude" }, { "c2", "Claude" } }), "c2" },
    { two_layers, "c1" },
    { two_layers_no_label, "s1" },
    { {}, nil },
    { { windows = {} }, nil },
    { "not a view", nil },
  }
  for i, case in ipairs(cases) do
    lu.assertEquals(harbor.claude_block_in(case[1]), rexids.claude_block_in(case[1]), "case " .. i)
    lu.assertEquals(harbor.claude_block_in(case[1]), case[2], "case " .. i)
  end
end

-- show_in_app against a canned `rex client ls --json` (decoded by a stub: plain Lua has no JSON).
local function show_in_app_with(listing, exec_ok)
  rex.json = { decode = function(text)
    lu.assertEquals(text, "LISTING")
    return listing
  end }
  H.exec_handler = function(argv)
    if argv[2] == "client" then return { ok = exec_ok ~= false, code = 0, stdout = "LISTING", stderr = "" } end
    return { ok = true, code = 0, stdout = "", stderr = "" }
  end
  rexids.show_in_app("session:s1")
  rex.json = nil
  local argvs = {}
  for _, c in ipairs(H.exec_calls) do argvs[#argvs + 1] = c.argv end
  return argvs
end

local LS = { "rex", "client", "ls", "--json" }

function TestRexIds:test_show_in_app_selects_in_the_first_connected_app()
  local argvs = show_in_app_with({ clients = {
    { client_id = "c-cli", info = { kind = "cli" }, connection_state = "connected" },
    { client_id = "c-gone", info = { kind = "app" }, connection_state = "disconnected" },
    { client_id = "c-app", info = { kind = "app" }, connection_state = "connected" },
    { client_id = "c-app2", info = { kind = "app" }, connection_state = "connected" },
  } })
  lu.assertEquals(argvs, { LS, { "rex", "-C", "c-app", "do", "session.select", "session_id=session:s1" } })
  lu.assertEquals(H.exec_calls[2].opts, { stdout = false, stderr = false, cwd = "/nowhere" })
end

function TestRexIds:test_show_in_app_without_an_app_or_listing_does_nothing_quietly()
  lu.assertEquals(show_in_app_with({ clients = {} }), { LS })
  H.reset()
  lu.assertEquals(show_in_app_with(nil), { LS })
  H.reset()
  lu.assertEquals(show_in_app_with({ clients = "junk" }), { LS })
  H.reset()
  lu.assertEquals(show_in_app_with({}, false), { LS })
  H.reset()
  H.exec_handler = function() error("exec blew up") end
  local err = H.stderr_of(function() rexids.show_in_app("session:s1") end)
  lu.assertEquals(err, "")
end

function TestUtil:test_status_is_the_shells_exit_status()
  lu.assertEquals(util.status({ ok = true, code = 0 }), 0)
  lu.assertEquals(util.status({ ok = false, code = 128 }), 128)
  lu.assertEquals(util.status({ ok = false, code = -1, signal = "SIGINT" }), 130)
  lu.assertEquals(util.status({ ok = false, code = -1, signal = "SIGTERM" }), 143)
  lu.assertEquals(util.status({ ok = false, code = -1, signal = "SIGWINCH" }), 1)
  lu.assertEquals(util.status({ ok = false, code = 0 }), 1) -- timed out: never 0
end

function TestUtil:test_journal_appends_one_line_per_entry()
  local dir = H.tmpdir()
  local path = dir .. "/journal"
  util.journal("wt", "/x/my proj-worktrees/a1") -- no journal in the args: nothing written
  lu.assertNil(util.read(path))
  util.args.journal = path
  util.journal("wt", "/x/my proj-worktrees/a1")
  util.journal("branch", "agent/a1")
  util.journal("finished")
  lu.assertEquals(util.read(path), "wt /x/my proj-worktrees/a1\nbranch agent/a1\nfinished\n")
  H.rmtree(dir)
end

TestJson = {}

function TestJson:test_scalars_and_null()
  lu.assertEquals(util.json(nil), "null")
  lu.assertEquals(util.json(true), "true")
  lu.assertEquals(util.json(42), "42")
  lu.assertEquals(util.json(1.5), "1.5")
  lu.assertEquals(util.json('a "b" \\ c\n\t\r\1é'), '"a \\"b\\" \\\\ c\\n\\t\\r\\u0001é"')
end

function TestJson:test_ordered_objects_keep_nulls()
  local obj = util.json_object({ { "z", 1 }, { "a", nil }, { "list", { "x", util.json_object({}) } }, { "empty", {} } })
  lu.assertEquals(util.json(obj), '{"z":1,"a":null,"list":["x",{}],"empty":[]}')
end

-- One mtime for every module. BSD stat first; GNU stat also accepts `-f %m` (filesystem info) and exits 0
-- printing "?", so only a number counts, else the GNU form is tried.
function TestUtil:test_mtime_bsd_then_gnu_only_a_number_counts()
  H.exec_handler = function(argv)
    if argv[2] == "-f" then return { ok = true, code = 0, stdout = "1700000000\n", stderr = "" } end
    return { ok = false, code = 1, stdout = "", stderr = "" }
  end
  lu.assertEquals(util.mtime("/x"), 1700000000)
  H.reset()
  H.exec_handler = function(argv)
    if argv[2] == "-f" then return { ok = true, code = 0, stdout = "?\n", stderr = "" } end
    if argv[2] == "-c" then return { ok = true, code = 0, stdout = "1600000000\n", stderr = "" } end
    return { ok = false, code = 1, stdout = "", stderr = "" }
  end
  lu.assertEquals(util.mtime("/x"), 1600000000)
  lu.assertEquals(H.exec_calls[2].argv, { "stat", "-c", "%Y", "/x" })
  H.reset()
  H.exec_handler = function() return { ok = true, code = 0, stdout = "?\n", stderr = "" } end
  lu.assertNil(util.mtime("/x"))
end


os.exit(lu.LuaUnit.run())
