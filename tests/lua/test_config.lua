-- config.lua: parsing, validation messages, defaults and precedence (bash load_config/parse_config).
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
local H = require("helper")
local lu = require("luaunit")
local config = require("agent_session.config")
local util = H.util

local function defaults()
  return { prefix = "proj-", copy_files = { ".env" }, practice_doc = "shipped.md",
           controller_model = "sonnet", advisor_model = "fable", panel = "1" }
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
  for _, bad in ipairs({ "Bad_Prefix", string.rep("a", 22), "-zz", "", "zz-$(touch pwned)", "z z" }) do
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
  os.execute("mkdir -p '" .. root .. "/.agent-session'")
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
  lu.assertEquals(cfg.controller_model, "sonnet")
  lu.assertEquals(cfg.advisor_model, "fable")
  lu.assertEquals(cfg.panel, "1")
  lu.assertEquals(cfg.state, "/home/u/.local/state/agent-session/proj")
  lu.assertEquals(cfg.inbox, "/home/u/.local/state/agent-session/proj/inbox")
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
  os.execute("mkdir -p '" .. root .. "/ai-ops/local-config'")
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

os.exit(lu.LuaUnit.run())
