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

os.exit(lu.LuaUnit.run())
