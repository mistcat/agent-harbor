-- config.lua: parsing, validation messages, defaults and precedence (bash load_config/parse_config).
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
local H = require("helper")
local lu = require("luaunit")
local config = require("agent_session.config")
local util = H.util

local function defaults()
  return { prefix = "proj-", copy_files = { ".env" }, practice_doc = "shipped.md",
           controller_model = "opus", advisor_model = "fable", panel = "1", tests_tab = "1", collapse_agents = "1" }
end

-- Parse text as a config file; returns cfg, stderr, and the die message (or nil).
local function parse(text)
  local path = os.tmpname()
  H.write(path, text)
  local cfg = defaults()
  local err, died = H.stderr_of(function() config.parse(cfg, path) end)
  os.remove(path)
  return cfg, err, died, path
end

-- The cfg from text that must parse without dying.
local function parsed(text)
  local cfg, _, died = parse(text)
  lu.assertNil(died, text)
  return cfg
end

TestParse = {}

function TestParse:setUp() H.reset() end

function TestParse:test_missing_file_changes_nothing()
  local cfg = defaults()
  local err = H.stderr_of(function() config.parse(cfg, "/nonexistent/config") end)
  lu.assertEquals(cfg, defaults())
  lu.assertEquals(err, "")
end

function TestParse:test_blank_and_comment_lines_are_skipped()
  local cfg, err, died = parse("\n   \n\t\n# a comment\n   # indented comment\n#PREFIX=zz-\n")
  lu.assertNil(died)
  lu.assertEquals(cfg, defaults())
  lu.assertEquals(err, "")
end

function TestParse:test_line_without_equals_warns_and_is_skipped()
  local cfg, err, died = parse("no equals sign here\nPREFIX=zz-\n")
  lu.assertNil(died)
  lu.assertEquals(err, "agent-session: ignoring config line without '=': no equals sign here\n")
  lu.assertEquals(cfg.prefix, "zz-")
end

function TestParse:test_unknown_key_warns_with_the_file_path()
  local cfg, err, died, path = parse("BOGUS=1\n=x\n")
  lu.assertNil(died)
  lu.assertEquals(err, "agent-session: ignoring unknown config key 'BOGUS' in " .. path .. "\n"
                    .. "agent-session: ignoring unknown config key '' in " .. path .. "\n")
  lu.assertEquals(cfg, defaults())
end

function TestParse:test_quotes_and_surrounding_whitespace_are_stripped()
  lu.assertEquals(parsed('PREFIX="zz-"\n').prefix, "zz-")
  lu.assertEquals(parsed("PREFIX='qq-'\n").prefix, "qq-")
  lu.assertEquals(parsed("  PRE FIX =   zz-  \t\n").prefix, "zz-")
  lu.assertEquals(parsed('PRACTICE_DOC=" a b.md "\n').practice_doc, " a b.md ")
end

function TestParse:test_mismatched_or_lone_quotes_are_kept()
  local _, _, died = parse("PREFIX=\"zz-'\n")
  lu.assertEquals(died, "config: PREFIX must match ^[a-z0-9][a-z0-9-]{0,20}$: '\"zz-''")
  lu.assertEquals(parsed('PRACTICE_DOC="\n').practice_doc, '"')
end

function TestParse:test_value_keeps_later_equals_signs()
  lu.assertEquals(parsed("PRACTICE_DOC=a=b.md\n").practice_doc, "a=b.md")
end

function TestParse:test_crlf_and_a_last_line_without_newline()
  local cfg = parsed("PANEL=0\r\nPREFIX=zz-")
  lu.assertEquals(cfg.panel, "0")
  lu.assertEquals(cfg.prefix, "zz-")
end

function TestParse:test_later_lines_win()
  lu.assertEquals(parsed("PREFIX=aa-\nPREFIX=bb-\n").prefix, "bb-")
end

function TestParse:test_prefix_validation()
  lu.assertEquals(parsed("PREFIX=" .. string.rep("a", 21) .. "\n").prefix, string.rep("a", 21))
  lu.assertEquals(parsed("PREFIX=0-9\n").prefix, "0-9")
  for _, bad in ipairs({ "Bad_Prefix", string.rep("a", 22), "-zz", "zz-$(touch pwned)", "z z" }) do
    local _, _, died = parse("PREFIX=" .. bad .. "\n")
    lu.assertEquals(died, "config: PREFIX must match ^[a-z0-9][a-z0-9-]{0,20}$: '" .. bad .. "'")
  end
end

function TestParse:test_copy_files_are_split_on_whitespace()
  lu.assertEquals(parsed("COPY_FILES=.env  .dev.vars\tconfig/local.yml\n").copy_files,
                  { ".env", ".dev.vars", "config/local.yml" })
  lu.assertEquals(parsed("COPY_FILES=\n").copy_files, {})
  lu.assertEquals(parsed("COPY_FILES=a..b ..x x..\n").copy_files, { "a..b", "..x", "x.." })
end

function TestParse:test_copy_files_refuse_absolute_and_dotdot_paths()
  for _, case in ipairs({ { ".env ../x", "../x" }, { "/etc/passwd", "/etc/passwd" }, { "a/../b", "a/../b" },
                          { "a/..", "a/.." }, { "..", ".." } }) do
    local _, _, died = parse("COPY_FILES=" .. case[1] .. "\n")
    lu.assertEquals(died, "config: COPY_FILES entries must be relative paths without '..': '" .. case[2] .. "'")
  end
end

function TestParse:test_practice_doc_validation()
  lu.assertEquals(parsed("PRACTICE_DOC=docs/practice.md\n").practice_doc, "docs/practice.md")
  lu.assertEquals(parsed("PRACTICE_DOC=\n").practice_doc, "")
  lu.assertEquals(parsed("PRACTICE_DOC=`touch pwned2`\n").practice_doc, "`touch pwned2`")
  for _, bad in ipairs({ "/etc/passwd", "../x.md", "docs/../../x.md" }) do
    local _, _, died = parse("PRACTICE_DOC=" .. bad .. "\n")
    lu.assertEquals(died, "config: PRACTICE_DOC entries must be relative paths without '..': '" .. bad .. "'")
  end
end

function TestParse:test_model_validation()
  local cfg = parsed("CONTROLLER_MODEL=claude-opus-4.5[1m]\nADVISOR_MODEL=sonnet\n")
  lu.assertEquals(cfg.controller_model, "claude-opus-4.5[1m]")
  lu.assertEquals(cfg.advisor_model, "sonnet")
  for _, case in ipairs({ { "CONTROLLER_MODEL", 'a"b' }, { "ADVISOR_MODEL", 'x","y' },
                          { "CONTROLLER_MODEL", "Opus" }, { "ADVISOR_MODEL", "" }, { "ADVISOR_MODEL", "a b" } }) do
    local _, _, died = parse(case[1] .. "=" .. case[2] .. "\n")
    lu.assertEquals(died, "config: " .. case[1] .. " may only use a-z 0-9 . [ ] -: '" .. case[2] .. "'")
  end
end

function TestParse:test_panel_validation()
  lu.assertEquals(parsed("PANEL=0\n").panel, "0")
  lu.assertEquals(parsed("PANEL='0'\n").panel, "0")
  for _, bad in ipairs({ "yes", "", "01" }) do
    local _, _, died = parse("PANEL=" .. bad .. "\n")
    lu.assertEquals(died, "config: PANEL must be 0 or 1: '" .. bad .. "'")
  end
end

function TestParse:test_tests_tab_validation()
  lu.assertEquals(parsed("TESTS_TAB=0\n").tests_tab, "0")
  lu.assertEquals(parsed("TESTS_TAB='1'\n").tests_tab, "1")
  for _, bad in ipairs({ "2", "yes", "" }) do
    local _, _, died = parse("TESTS_TAB=" .. bad .. "\n")
    lu.assertEquals(died, "config: TESTS_TAB must be 0 or 1: '" .. bad .. "'")
  end
end

function TestParse:test_collapse_agents_validation()
  lu.assertEquals(parsed("COLLAPSE_AGENTS=0\n").collapse_agents, "0")
  for _, bad in ipairs({ "2", "yes", "" }) do
    local _, _, died = parse("COLLAPSE_AGENTS=" .. bad .. "\n")
    lu.assertEquals(died, "config: COLLAPSE_AGENTS must be 0 or 1: '" .. bad .. "'")
  end
end

function TestParse:test_warnings_before_a_bad_line_are_kept()
  local _, err, died = parse("BOGUS=1\nPANEL=yes\nnot reached\n")
  lu.assertStrContains(err, "ignoring unknown config key 'BOGUS'")
  lu.assertNotStrContains(err, "not reached")
  lu.assertEquals(died, "config: PANEL must be 0 or 1: 'yes'")
end

function TestParse:test_check_model_names_what_was_checked()
  lu.assertNil(H.dies(function() config.check_model("X", "sonnet") end))
  lu.assertEquals(H.dies(function() config.check_model("AGENT_SESSION_ADVISOR_MODEL", "a b") end),
                  "AGENT_SESSION_ADVISOR_MODEL may only use a-z 0-9 . [ ] -: 'a b'")
end

-- config.load against a temp repo dir; git is the stub, answering origin/HEAD.
TestLoad = {}

local root, parent

function TestLoad:setUp()
  parent = H.tmpdir()
  root = parent .. "/proj"
  H.mkdir(root .. "/.agent-session")
  H.reset({ HOME = "/home/u" })
  H.exec_handler = function(argv)
    if argv[1] == "git" and argv[4] == "symbolic-ref" then
      return { ok = true, code = 0, stdout = "origin/trunk\n", stderr = "" }
    end
    return { ok = false, code = 1, stdout = "", stderr = "" }
  end
end

function TestLoad:tearDown() H.rmtree(parent) end

local function load()
  local cfg
  local err, died = H.stderr_of(function() cfg = config.load(root) end)
  return cfg, err, died
end

function TestLoad:test_defaults()
  local cfg, err = load()
  lu.assertEquals(err, "")
  lu.assertEquals(cfg.root, root)
  lu.assertEquals(cfg.config_dir, root .. "/.agent-session")
  lu.assertEquals(cfg.prefix, "proj-")
  lu.assertEquals(cfg.controller, "proj-controller")
  lu.assertEquals(cfg.copy_files, { ".env" })
  lu.assertEquals(cfg.controller_model, "opus")
  lu.assertEquals(cfg.advisor_model, "fable")
  lu.assertEquals(cfg.panel, "1")
  lu.assertEquals(cfg.tests_tab, "1")
  lu.assertEquals(cfg.collapse_agents, "1")
  lu.assertEquals(cfg.state, "/home/u/.local/state/agent-session/proj")
  lu.assertEquals(cfg.inbox, "/home/u/.local/state/agent-session/proj/inbox")
  -- The follower's heartbeat: in the state dir; for the default inbox, the same file as beside it.
  lu.assertEquals(cfg.heartbeat, "/home/u/.local/state/agent-session/proj/inbox.heartbeat")
  lu.assertEquals(cfg.controller_id_file, "/home/u/.local/state/agent-session/proj/controller-rex-id")
  lu.assertEquals(cfg.worktrees, parent .. "/proj-worktrees")
  lu.assertEquals(cfg.base, "trunk")
  lu.assertEquals(cfg.practice_doc, util.dirname(util.lua_dir()) .. "/assets/controller-practice.md")
  lu.assertTrue(util.is_file(cfg.practice_doc))
end

function TestLoad:test_base_falls_back_to_master()
  H.exec_handler = function() return { ok = false, code = 128, stdout = "", stderr = "fatal" } end
  lu.assertEquals(load().base, "master")
end

function TestLoad:test_config_values_and_derived_names()
  H.write(root .. "/.agent-session/config", "PREFIX=zz-\nCOPY_FILES=.env .dev.vars\nPANEL=0\n"
                                             .. "CONTROLLER_MODEL=opus\nADVISOR_MODEL=sonnet\nPRACTICE_DOC=docs/p.md\n")
  local cfg = load()
  lu.assertEquals(cfg.prefix, "zz-")
  lu.assertEquals(cfg.controller, "zz-controller")
  lu.assertEquals(cfg.state, "/home/u/.local/state/agent-session/zz")
  lu.assertEquals(cfg.copy_files, { ".env", ".dev.vars" })
  lu.assertEquals(cfg.panel, "0")
  lu.assertEquals(cfg.controller_model, "opus")
  lu.assertEquals(cfg.advisor_model, "sonnet")
  lu.assertEquals(cfg.practice_doc, "docs/p.md")
  lu.assertEquals(cfg.worktrees, parent .. "/proj-worktrees")  -- from the directory, not the prefix
end

function TestLoad:test_project_practice_doc_beats_the_shipped_one_and_config_beats_both()
  H.mkdir(root .. "/ai-ops/local-config")
  H.write(root .. "/ai-ops/local-config/agent-sessions.md", "mine\n")
  lu.assertEquals(load().practice_doc, "ai-ops/local-config/agent-sessions.md")
  H.write(root .. "/.agent-session/config", "PRACTICE_DOC=other.md\n")
  lu.assertEquals(load().practice_doc, "other.md")
end

function TestLoad:test_environment_overrides_config()
  H.write(root .. "/.agent-session/config", "CONTROLLER_MODEL=opus\nADVISOR_MODEL=opus\nPANEL=1\n")
  util.args.env = { HOME = "/home/u", AGENT_SESSION_CONTROLLER_MODEL = "haiku", AGENT_SESSION_ADVISOR_MODEL = "",
                    AGENT_SESSION_PANEL = "0", XDG_STATE_HOME = "/xdg", AGENT_SESSION_INBOX = "/box" }
  local cfg = load()
  lu.assertEquals(cfg.controller_model, "haiku")
  lu.assertEquals(cfg.advisor_model, "opus")  -- an empty variable counts as unset
  lu.assertEquals(cfg.panel, "0")
  lu.assertEquals(cfg.state, "/xdg/agent-session/proj")
  lu.assertEquals(cfg.inbox, "/box")
  -- An inbox override doesn't move the heartbeat: a panel without the override still finds it (def-4).
  lu.assertEquals(cfg.heartbeat, "/xdg/agent-session/proj/inbox.heartbeat")
  lu.assertEquals(cfg.controller_id_file, "/xdg/agent-session/proj/controller-rex-id")
end

function TestLoad:test_panel_from_the_environment_is_not_validated()
  util.args.env = { HOME = "/home/u", AGENT_SESSION_PANEL = "off" }
  lu.assertEquals(load().panel, "off")
end

function TestLoad:test_bad_model_from_the_environment()
  util.args.env = { HOME = "/home/u", AGENT_SESSION_CONTROLLER_MODEL = 'a"b' }
  local _, _, died = load()
  lu.assertEquals(died, "AGENT_SESSION_CONTROLLER_MODEL may only use a-z 0-9 . [ ] -: 'a\"b'")
  util.args.env = { HOME = "/home/u", AGENT_SESSION_ADVISOR_MODEL = "a b" }
  _, _, died = load()
  lu.assertEquals(died, "AGENT_SESSION_ADVISOR_MODEL may only use a-z 0-9 . [ ] -: 'a b'")
end

function TestLoad:test_a_bad_config_dies_before_the_environment_is_checked()
  H.write(root .. "/.agent-session/config", "PANEL=yes\n")
  util.args.env = { HOME = "/home/u", AGENT_SESSION_CONTROLLER_MODEL = 'a"b' }
  local _, _, died = load()
  lu.assertEquals(died, "config: PANEL must be 0 or 1: 'yes'")
end

function TestLoad:test_config_is_read_as_text_never_run()
  H.write(root .. "/.agent-session/config", "COPY_FILES=.env $(touch pwned)\nPRACTICE_DOC=`touch pwned2`\n"
                                             .. "$(touch pwned3)\nBOGUS=x; touch pwned4\n")
  local cfg, err = load()
  lu.assertEquals(cfg.copy_files, { ".env", "$(touch", "pwned)" })
  lu.assertEquals(cfg.practice_doc, "`touch pwned2`")
  lu.assertStrContains(err, "ignoring config line without '=': $(touch pwned3)")
  lu.assertStrContains(err, "ignoring unknown config key 'BOGUS'")
  -- The only command run is git asking for origin's default branch.
  lu.assertEquals(#H.exec_calls, 1)
  lu.assertEquals(H.exec_calls[1].argv, { "git", "-C", root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD" })
end

function TestLoad:test_text_of_a_config_file()
  local cfg = load()
  lu.assertEquals(config.text(cfg, "agent-rules.md"), "")
  H.write(root .. "/.agent-session/agent-rules.md", "")
  lu.assertEquals(config.text(cfg, "agent-rules.md"), "")
  H.write(root .. "/.agent-session/agent-rules.md", "- be careful\n")
  lu.assertEquals(config.text(cfg, "agent-rules.md"), "- be careful\n")
end

-- ---- the cmrails-migration keys ----

local function died_of(text)
  H.write(root .. "/.agent-session/config", text)
  local _, _, died = load()
  return died
end

function TestLoad:test_empty_prefix_allowed()
  H.write(root .. "/.agent-session/config", "PREFIX=\nCONTROLLER_LABEL=cc\n")
  local cfg = load()
  lu.assertEquals(cfg.prefix, "")
  lu.assertEquals(cfg.state, "/home/u/.local/state/agent-session/proj")
  lu.assertEquals(cfg.controller, "cc")
end

-- A bare `controller` label would be global, like every bare label.
function TestLoad:test_empty_prefix_needs_controller_label()
  lu.assertEquals(died_of("PREFIX=\n"), "config: CONTROLLER_LABEL is required when PREFIX is empty")
end

function TestLoad:test_prefix_default_unchanged()
  local cfg = load()
  lu.assertEquals(cfg.prefix, "proj-")
  lu.assertEquals(cfg.state, "/home/u/.local/state/agent-session/proj")
  lu.assertEquals(cfg.controller, "proj-controller")
  lu.assertEquals(died_of("PREFIX=Bad\n"), "config: PREFIX must match ^[a-z0-9][a-z0-9-]{0,20}$: 'Bad'")
end

function TestLoad:test_controller_label()
  H.write(root .. "/.agent-session/config", "CONTROLLER_LABEL=captains-chair\n")
  lu.assertEquals(load().controller, "captains-chair")
  lu.assertEquals(died_of("CONTROLLER_LABEL=Bad Label\n"),
                  "config: CONTROLLER_LABEL must match ^[a-z0-9][a-z0-9-]{0,40}$: 'Bad Label'")
  lu.assertNotNil(died_of("CONTROLLER_LABEL=" .. string.rep("a", 42) .. "\n"))
  lu.assertNil(died_of("CONTROLLER_LABEL=" .. string.rep("a", 41) .. "\n"))
end

function TestLoad:test_inbox_relative_to_root()
  H.write(root .. "/.agent-session/config", "INBOX=tmp/agent-inbox\n")
  lu.assertEquals(load().inbox, root .. "/tmp/agent-inbox")
  -- A configured inbox inside the repo gets no heartbeat file beside it: that stays in the state dir.
  lu.assertEquals(load().heartbeat, "/home/u/.local/state/agent-session/proj/inbox.heartbeat")
  util.args.env = { HOME = "/home/u", AGENT_SESSION_INBOX = "rel/box" }
  lu.assertEquals(load().inbox, "/nowhere/rel/box")  -- the env value stays relative to the cwd
  -- A relative XDG_STATE_HOME: the heartbeat is made absolute against the cwd too, as the inbox is.
  util.args.env = { HOME = "/home/u", XDG_STATE_HOME = "relstate" }
  lu.assertEquals(load().heartbeat, "/nowhere/relstate/agent-session/proj/inbox.heartbeat")
  util.args.env = { HOME = "/home/u" }
  lu.assertEquals(died_of("INBOX=../x\n"), "config: INBOX entries must be relative paths without '..': '../x'")
  H.write(root .. "/.agent-session/config", "INBOX=/abs/box\n")
  lu.assertEquals(load().inbox, "/abs/box")
end

function TestLoad:test_empty_brief_dir_keeps_default()
  lu.assertEquals(load().brief_dir, "docs/briefs")
  H.write(root .. "/.agent-session/config", "BRIEF_DIR=\n")
  lu.assertEquals(load().brief_dir, "docs/briefs")
  H.write(root .. "/.agent-session/config", "BRIEF_DIR=notes/b\n")
  lu.assertEquals(load().brief_dir, "notes/b")
end

function TestLoad:test_merge_target()
  lu.assertEquals(load().merge_target, "local")
  H.write(root .. "/.agent-session/config", "MERGE_TARGET=origin\n")
  lu.assertEquals(load().merge_target, "origin")
  H.write(root .. "/.agent-session/config", "MERGE_TARGET=local\n")
  lu.assertEquals(load().merge_target, "local")
  lu.assertEquals(died_of("MERGE_TARGET=github\n"), "config: MERGE_TARGET must be local or origin: 'github'")
end

function TestLoad:test_push()
  lu.assertEquals(load().push, "never")
  H.write(root .. "/.agent-session/config", "PUSH=task\n")
  lu.assertEquals(load().push, "task")
  lu.assertEquals(died_of("PUSH=always\n"), "config: PUSH must be never or task: 'always'")
end

function TestLoad:test_brief_dir()
  lu.assertEquals(load().brief_dir, "docs/briefs")
  H.write(root .. "/.agent-session/config", "BRIEF_DIR=docs/defects\n")
  lu.assertEquals(load().brief_dir, "docs/defects")
  lu.assertEquals(died_of("BRIEF_DIR=/abs\n"), "config: BRIEF_DIR entries must be relative paths without '..': '/abs'")
  lu.assertEquals(died_of("BRIEF_DIR=a/../b\n"), "config: BRIEF_DIR entries must be relative paths without '..': 'a/../b'")
end

function TestLoad:test_launch_wrapper_words()
  lu.assertEquals(load().launch_wrapper, {})
  H.write(root .. "/.agent-session/config", "LAUNCH_WRAPPER=mise exec --\n")
  lu.assertEquals(load().launch_wrapper, { "mise", "exec", "--" })
end

function TestLoad:test_launch_wrapper_tilde()
  H.write(root .. "/.agent-session/config", "LAUNCH_WRAPPER=~/.local/bin/mise exec -- ~y\n")
  lu.assertEquals(load().launch_wrapper, { "/home/u/.local/bin/mise", "exec", "--", "~y" })
  util.args.env = {}
  lu.assertEquals(load().launch_wrapper, { "~/.local/bin/mise", "exec", "--", "~y" })
end

function TestLoad:test_panel_args_tilde()
  lu.assertEquals(load().panel_args, {})
  H.write(root .. "/.agent-session/config", "PANEL_ARGS=--also-repo ~/x ~y\n")
  lu.assertEquals(load().panel_args, { "--also-repo", "/home/u/x", "~y" })
end

function TestLoad:test_ls_values()
  lu.assertEquals(load().ls_values, {})
  H.write(root .. "/.agent-session/config", "LS_VALUES=port:AGENT_SESSION_PORT db:DB_NAME\n")
  lu.assertEquals(load().ls_values, { { label = "port", key = "AGENT_SESSION_PORT" }, { label = "db", key = "DB_NAME" } })
  lu.assertEquals(died_of("LS_VALUES=port\n"), "config: LS_VALUES entries are label:KEY: 'port'")
  lu.assertEquals(died_of("LS_VALUES=port:lower\n"), "config: LS_VALUES entries are label:KEY: 'port:lower'")
  lu.assertEquals(died_of("LS_VALUES=a:B c\n"), "config: LS_VALUES entries are label:KEY: 'c'")
end

-- hooks and run_hooks: files are real, /bin/test and git answer from the stub.
function TestLoad:test_hooks_and_run_hooks()
  local dir = root .. "/.agent-session"
  H.write(dir .. "/setup", "#!/bin/sh\n")
  H.write(dir .. "/teardown", "#!/bin/sh\n")
  H.write(dir .. "/server", "#!/bin/sh\n")
  local flags = { ["-x " .. dir .. "/setup"] = true, ["-x " .. dir .. "/server"] = true,
                  ["-L " .. dir .. "/server"] = true }  -- teardown is not executable; server is a symlink
  local runhooks = "true\n"
  H.exec_handler = function(argv)
    if argv[1] == "/bin/test" then
      return { ok = flags[argv[2] .. " " .. argv[3]] == true, code = 0, stdout = "", stderr = "" }
    elseif argv[4] == "config" then
      return { ok = true, code = 0, stdout = runhooks, stderr = "" }
    end
    return { ok = false, code = 1, stdout = "", stderr = "" }
  end
  local cfg = load()
  lu.assertEquals(cfg.hooks, { setup = dir .. "/setup" })
  lu.assertTrue(cfg.run_hooks)
  local ran
  for _, c in ipairs(H.exec_calls) do
    if c.argv[4] == "config" then ran = c.argv end
  end
  lu.assertEquals(ran, { "git", "-C", root, "config", "--local", "--get", "agent-session.runHooks" })
  runhooks = "yes\n"
  lu.assertFalse(load().run_hooks)
  runhooks = "true\n"
  os.remove(dir .. "/setup")
  lu.assertEquals(load().hooks, {})
end

function TestLoad:test_no_hooks_means_no_extra_command()
  local cfg = load()
  lu.assertEquals(cfg.hooks, {})
  lu.assertFalse(cfg.run_hooks)
  lu.assertEquals(#H.exec_calls, 1)
end

TestRequireOptIn = {}

function TestRequireOptIn:setUp() H.reset() end

function TestRequireOptIn:test_require_opt_in()
  local msg = "this repo has .agent-session hooks; allow them with: git config --local agent-session.runHooks true"
  local wmsg = "this repo's .agent-session/config sets LAUNCH_WRAPPER; allow it with: git config --local agent-session.runHooks true"
  lu.assertEquals(H.dies(function() config.require_opt_in({ hooks = { setup = "/x" }, launch_wrapper = {}, run_hooks = false }) end), msg)
  lu.assertEquals(H.dies(function() config.require_opt_in({ hooks = {}, launch_wrapper = { "mise" }, run_hooks = false }) end), wmsg)
  lu.assertEquals(H.dies(function() config.require_opt_in({ hooks = { setup = "/x" }, launch_wrapper = { "mise" }, run_hooks = false }) end), msg)
  lu.assertNil(H.dies(function() config.require_opt_in({ hooks = { setup = "/x" }, launch_wrapper = {}, run_hooks = true }) end))
  lu.assertNil(H.dies(function() config.require_opt_in({ hooks = {}, launch_wrapper = {}, run_hooks = false }) end))
end

-- The controller runs no hooks: only a LAUNCH_WRAPPER needs the opt-in there.
function TestRequireOptIn:test_wrapper_only_scope()
  local wmsg = "this repo's .agent-session/config sets LAUNCH_WRAPPER; allow it with: git config --local agent-session.runHooks true"
  lu.assertNil(H.dies(function() config.require_opt_in({ hooks = { setup = "/x" }, launch_wrapper = {}, run_hooks = false }, true) end))
  lu.assertEquals(H.dies(function() config.require_opt_in({ hooks = {}, launch_wrapper = { "mise" }, run_hooks = false }, true) end), wmsg)
  lu.assertEquals(H.dies(function() config.require_opt_in({ hooks = { setup = "/x" }, launch_wrapper = { "mise" }, run_hooks = false }, true) end), wmsg)
  lu.assertNil(H.dies(function() config.require_opt_in({ hooks = {}, launch_wrapper = { "mise" }, run_hooks = true }, true) end))
end

TestQueueKeys = {}
function TestQueueKeys:setUp() H.reset() end
function TestQueueKeys:test_defaults()
  local cfg = parsed("")
  lu.assertNil(cfg.queue_source); lu.assertNil(cfg.deploy_mode)
end
function TestQueueKeys:test_load_defaults()
  local dir = H.tmpdir()
  util.args.env = { HOME = dir }
  local cfg = config.load(dir)
  lu.assertEquals({ cfg.merge_check, cfg.queue_nudge, cfg.queue_low, cfg.queue_meta },
                  { "git", "1", 1, {} })
  lu.assertNil(cfg.queue_source); lu.assertNil(cfg.deploy_mode); lu.assertNil(cfg.queue_meta_project)
  H.rmtree(dir)
end
function TestQueueKeys:test_deploy_and_merge_keys()
  local cfg = parsed("DEPLOY_REF=origin/production\nDEPLOY_TAG_PATTERN=v*\nDEPLOY_MODE=tag\nMERGE_CHECK=gh\nQUEUE_NUDGE=0\nQUEUE_LOW=3\n")
  lu.assertEquals({ cfg.deploy_ref, cfg.deploy_tag_pattern, cfg.deploy_mode, cfg.merge_check, cfg.queue_nudge, cfg.queue_low },
                  { "origin/production", "v*", "tag", "gh", "0", 3 })
end
function TestQueueKeys:test_source_with_filter()
  local s = parsed("QUEUE_SOURCE=gh-project acme/7 List=Focus\n").queue_source
  lu.assertEquals({ s.type, s.owner, s.number, s.field, s.value, s.spec },
                  { "gh-project", "acme", 7, "List", "Focus", "gh-project acme/7 List=Focus" })
end
function TestQueueKeys:test_source_without_filter_and_a_value_with_spaces()
  local s = parsed("QUEUE_SOURCE=gh-project acme/7\n").queue_source
  lu.assertEquals({ s.owner, s.number, s.field, s.value }, { "acme", 7, nil, nil })
  s = parsed("QUEUE_SOURCE=gh-project acme/7 Status=In progress\n").queue_source
  lu.assertEquals({ s.field, s.value }, { "Status", "In progress" })
  s = parsed("QUEUE_SOURCE=gh-project acme/7 List = Focus \n").queue_source
  lu.assertEquals({ s.field, s.value }, { "List", "Focus" })
  s = parsed("QUEUE_SOURCE=gh-project acme/7 List=Focus\n").queue_source
  lu.assertEquals(s.name, "gh-project acme/7")
  lu.assertEquals(parsed("QUEUE_SOURCE=roadmap-file docs/plan.md Next\n").queue_source.name, "docs/plan.md")
end
function TestQueueKeys:test_roadmap_file_source()
  local s = parsed("QUEUE_SOURCE=roadmap-file ROADMAP.md\n").queue_source
  lu.assertEquals({ s.type, s.path, s.heading }, { "roadmap-file", "ROADMAP.md", "Roadmap" })
  s = parsed('QUEUE_SOURCE=roadmap-file docs/plan.md "Next up"\n').queue_source
  lu.assertEquals({ s.path, s.heading }, { "docs/plan.md", "Next up" })
  s = parsed("QUEUE_SOURCE=roadmap-file docs/plan.md Next\n").queue_source
  lu.assertEquals({ s.path, s.heading, s.spec }, { "docs/plan.md", "Next", "roadmap-file docs/plan.md Next" })
end
function TestQueueKeys:test_meta_providers()
  local m = parsed("QUEUE_META=project:Kind,Status pr\n").queue_meta
  lu.assertEquals(m, { { name = "project", fields = { "Kind", "Status" } }, { name = "pr" } })
  lu.assertEquals(parsed("QUEUE_META=\n").queue_meta, {})
  lu.assertEquals(parsed("QUEUE_META_PROJECT=acme/12\n").queue_meta_project, { owner = "acme", number = 12 })
end
function TestQueueKeys:test_bad_values_die()
  for text, msg in pairs({
    ["DEPLOY_REF=--upload-pack=x\n"] = "config: DEPLOY_REF must be a git ref name: '--upload-pack=x'",
    ["DEPLOY_TAG_PATTERN=v* x\n"] = "config: DEPLOY_TAG_PATTERN must be a tag glob without spaces: 'v* x'",
    ["DEPLOY_MODE=prod\n"] = "config: DEPLOY_MODE must be branch, tag or manual: 'prod'",
    ["MERGE_CHECK=hub\n"] = "config: MERGE_CHECK must be git, gh or manual: 'hub'",
    ["QUEUE_NUDGE=2\n"] = "config: QUEUE_NUDGE must be 0 or 1: '2'",
    ["QUEUE_LOW=-1\n"] = "config: QUEUE_LOW must be a whole number: '-1'",
    ["QUEUE_SOURCE=trello x\n"] = "config: QUEUE_SOURCE must be 'gh-project <owner>/<number> [<field>=<value>]' or 'roadmap-file <path> [\"<heading>\"]': 'trello x'",
    ["QUEUE_SOURCE=roadmap-file ../x.md\n"] = "config: QUEUE_SOURCE: roadmap-file path must be relative, without '..': '../x.md'",
    ["QUEUE_META=jira\n"] = "config: QUEUE_META: unknown provider 'jira'",
    ["QUEUE_META_PROJECT=acme\n"] = "config: QUEUE_META_PROJECT must be <owner>/<number>: 'acme'",
  }) do
    local _, _, died = parse(text); lu.assertEquals(died, msg)
  end
end
function TestQueueKeys:test_more_bad_sources_die()
  local general = "config: QUEUE_SOURCE must be 'gh-project <owner>/<number> [<field>=<value>]' or 'roadmap-file <path> [\"<heading>\"]': "
  for _, v in ipairs({ "gh-project acme", "gh-project -acme/7", "gh-project acme/x", "gh-project acme/7 List",
                       "gh-project acme/7 List=Fo\"cus", "roadmap-file", "" }) do
    local _, _, died = parse("QUEUE_SOURCE=" .. v .. "\n")
    lu.assertEquals(died, general .. "'" .. v .. "'", v)
  end
  local _, _, died = parse("QUEUE_SOURCE=roadmap-file /etc/x.md\n")
  lu.assertEquals(died, "config: QUEUE_SOURCE: roadmap-file path must be relative, without '..': '/etc/x.md'")
  _, _, died = parse("QUEUE_META=project:Kind,,X\n")
  lu.assertEquals(died, "config: QUEUE_META: project fields are names without spaces or commas: 'project:Kind,,X'")
  _, _, died = parse("QUEUE_META=pr:x\n")
  lu.assertEquals(died, "config: QUEUE_META: unknown provider 'pr:x'")
end
function TestQueueKeys:test_validate_is_the_parse_rule()
  lu.assertEquals(config.validate("MERGE_CHECK", "gh"), "gh")
  lu.assertEquals(config.validate("QUEUE_LOW", "2"), 2)
  lu.assertEquals(H.dies(function() config.validate("DEPLOY_MODE", "x") end),
                  "config: DEPLOY_MODE must be branch, tag or manual: 'x'")
end

TestSetKeys = {}
function TestSetKeys:setUp() H.reset() end
function TestSetKeys:test_replaces_in_place_appends_and_removes()
  local path = os.tmpname(); H.write(path, "# mine\nPREFIX=zz-\nDEPLOY_REF=old\n\nPANEL=0\n")
  lu.assertTrue(config.set_keys(path, { { "DEPLOY_REF", "origin/production" }, { "MERGE_CHECK", "gh" }, { "PANEL", false } }))
  lu.assertEquals(util.read(path), "# mine\nPREFIX=zz-\nDEPLOY_REF=origin/production\n\nMERGE_CHECK=gh\n")
  os.remove(path)
end
function TestSetKeys:test_a_missing_file_is_made_and_a_last_line_without_newline_kept()
  local dir = H.tmpdir()
  lu.assertTrue(config.set_keys(dir .. "/config", { { "DEPLOY_MODE", "manual" }, { "X", false } }))
  lu.assertEquals(util.read(dir .. "/config"), "DEPLOY_MODE=manual\n")
  H.write(dir .. "/config", "PREFIX=zz-")
  lu.assertTrue(config.set_keys(dir .. "/config", { { "DEPLOY_MODE", "manual" } }))
  lu.assertEquals(util.read(dir .. "/config"), "PREFIX=zz-\nDEPLOY_MODE=manual\n")
  H.rmtree(dir)
end
function TestSetKeys:test_spaced_keys_and_duplicates()
  local path = os.tmpname(); H.write(path, " MERGE_CHECK = git\nMERGE_CHECK=manual\nKEEP=1\n")
  lu.assertTrue(config.set_keys(path, { { "MERGE_CHECK", "gh" } }))
  lu.assertEquals(util.read(path), "MERGE_CHECK=gh\nKEEP=1\n")
  os.remove(path)
end
function TestSetKeys:test_an_unreadable_config_is_never_replaced()
  local dir = H.tmpdir()
  local path = dir .. "/config"
  H.write(path, "PREFIX=zz-\nPANEL=0\n")
  H.chmod(path, "000")
  local ok, err = config.set_keys(path, { { "DEPLOY_MODE", "manual" } })
  H.chmod(path, "600")
  lu.assertNil(ok); lu.assertStrContains(err, "can't read")
  lu.assertEquals(util.read(path), "PREFIX=zz-\nPANEL=0\n")
  H.mkdir(dir .. "/adir")
  ok, err = config.set_keys(dir .. "/adir", { { "DEPLOY_MODE", "manual" } })
  lu.assertNil(ok); lu.assertNotNil(err)
  H.rmtree(dir)
end
function TestSetKeys:test_a_value_that_is_not_text_is_an_error()
  local dir = H.tmpdir()
  for _, v in ipairs({ 3, true, {} }) do
    local ok, err = config.set_keys(dir .. "/config", { { "QUEUE_LOW", v } })
    lu.assertNil(ok); lu.assertStrContains(err, "QUEUE_LOW")
  end
  local ok, err = config.set_keys(dir .. "/config", { { 7, "x" } })
  lu.assertNil(ok); lu.assertNotNil(err)
  lu.assertNil(util.read(dir .. "/config"))
  H.rmtree(dir)
end
function TestSetKeys:test_an_unwritable_place_is_an_error_not_a_raise()
  local ok, err = config.set_keys("/nonexistent-dir/config", { { "A", "1" } })
  lu.assertNil(ok); lu.assertNotNil(err)
end

os.exit(lu.LuaUnit.run())
