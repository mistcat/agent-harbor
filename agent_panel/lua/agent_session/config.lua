-- The per-project config: <repo>/.agent-session/config KEY=value lines, plus the environment
-- overrides and the paths derived from them. Same rules, defaults and messages as load_config and
-- parse_config in the bash agent-session. The file is only ever read as text, never run.
local util = require("agent_session.util")

local M = {}

-- Refuse a model name that could break out of the --settings JSON or the command line.
function M.check_model(what, value)
  if not value:match("^[%[%]a-z0-9%.%-]+$") then
    util.die(what .. " may only use a-z 0-9 . [ ] -: '" .. value .. "'")
  end
end

-- Relative, with no `..` segment.
local function safe_relpath(key, path)
  if path:sub(1, 1) == "/" or ("/" .. path .. "/"):find("/../", 1, true) then
    util.die("config: " .. key .. " entries must be relative paths without '..': '" .. path .. "'")
  end
end

local function words(s)
  local list = {}
  for w in s:gmatch("[^ \t\n]+") do list[#list + 1] = w end
  return list
end

-- words(s), each word starting "~/" with $HOME in place of the "~" (LAUNCH_WRAPPER, PANEL_ARGS).
-- Without HOME the words stay as written, so "~/bin/x" is never quietly "/bin/x".
local function home_words(s)
  local list = words(s)
  local home = util.args.env and util.args.env.HOME or ""
  if home == "" then return list end
  for i, a in ipairs(list) do
    if a:sub(1, 2) == "~/" then list[i] = home .. a:sub(2) end
  end
  return list
end

-- Apply the KEY=value lines of the file at path (if it is a file) to cfg.
function M.parse(cfg, path)
  if not util.is_file(path) then return end
  local text = util.read(path) or ""
  for line in util.lines(text) do
    if line:match("^%s*$") or line:match("^%s*#") then
      -- blank or comment
    elseif not line:find("=", 1, true) then
      util.warn("ignoring config line without '=': " .. line)
    else
      local key = (line:match("^([^=]*)="):gsub("%s", ""))
      local val = line:match("^[^=]*=(.*)$"):match("^%s*(.-)%s*$")
      if val:match('^".*"$') or val:match("^'.*'$") then val = val:sub(2, -2) end
      if key == "PREFIX" then
        if not (val == "" or (val:match("^[a-z0-9][a-z0-9%-]*$") and #val <= 21)) then
          util.die("config: PREFIX must match ^[a-z0-9][a-z0-9-]{0,20}$: '" .. val .. "'")
        end
        cfg.prefix = val
      elseif key == "COPY_FILES" then
        cfg.copy_files = words(val)
        for _, f in ipairs(cfg.copy_files) do safe_relpath("COPY_FILES", f) end
      elseif key == "PRACTICE_DOC" then
        safe_relpath("PRACTICE_DOC", val)
        cfg.practice_doc = val
      elseif key == "CONTROLLER_MODEL" or key == "ADVISOR_MODEL" then
        M.check_model("config: " .. key, val)
        cfg[key:lower()] = val
      elseif key == "PANEL" then
        if val ~= "0" and val ~= "1" then util.die("config: PANEL must be 0 or 1: '" .. val .. "'") end
        cfg.panel = val
      elseif key == "TESTS_TAB" then
        if val ~= "0" and val ~= "1" then util.die("config: TESTS_TAB must be 0 or 1: '" .. val .. "'") end
        cfg.tests_tab = val
      elseif key == "COLLAPSE_AGENTS" then
        if val ~= "0" and val ~= "1" then util.die("config: COLLAPSE_AGENTS must be 0 or 1: '" .. val .. "'") end
        cfg.collapse_agents = val
      elseif key == "CONTROLLER_LABEL" then
        if not (val:match("^[a-z0-9][a-z0-9%-]*$") and #val <= 41) then
          util.die("config: CONTROLLER_LABEL must match ^[a-z0-9][a-z0-9-]{0,40}$: '" .. val .. "'")
        end
        cfg.controller_label = val
      elseif key == "INBOX" then
        if val ~= "" then
          if val:sub(1, 1) ~= "/" then safe_relpath("INBOX", val) end
          cfg.inbox_conf = val
        end
      elseif key == "LAUNCH_WRAPPER" then
        cfg.launch_wrapper = home_words(val)
      elseif key == "MERGE_TARGET" then
        if val ~= "local" and val ~= "origin" then
          util.die("config: MERGE_TARGET must be local or origin: '" .. val .. "'")
        end
        cfg.merge_target = val
      elseif key == "BRIEF_DIR" then
        if val ~= "" then
          safe_relpath("BRIEF_DIR", val)
          cfg.brief_dir = val
        end
      elseif key == "PUSH" then
        if val ~= "never" and val ~= "task" then
          util.die("config: PUSH must be never or task: '" .. val .. "'")
        end
        cfg.push = val
      elseif key == "PANEL_ARGS" then
        cfg.panel_args = home_words(val)
      elseif key == "LS_VALUES" then
        cfg.ls_values = {}
        for _, entry in ipairs(words(val)) do
          local label, k = entry:match("^([^:]+):(.+)$")
          if not (label and k:match("^[A-Z][A-Z0-9_]*$")) then
            util.die("config: LS_VALUES entries are label:KEY: '" .. entry .. "'")
          end
          cfg.ls_values[#cfg.ls_values + 1] = { label = label, key = k }
        end
      else
        util.warn("ignoring unknown config key '" .. key .. "' in " .. path)
      end
    end
  end
end

-- The shipped default practice doc: package data next to the Lua dir, in a clone or an install.
function M.shipped_practice_doc()
  local doc = util.dirname(util.lua_dir()) .. "/assets/controller-practice.md"
  if not util.is_file(doc) then util.die("can't find the shipped controller-practice.md") end
  return doc
end

-- origin's default branch (origin/HEAD), or master if that isn't set.
local function base_branch(root)
  local r = util.run({ "git", "-C", root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD" }, { stderr = false })
  local base = r.ok and util.strip_newlines(r.stdout) or ""
  base = base:gsub("^origin/", "")
  if base == "" then base = "master" end
  return base
end

-- The config for the repo whose main checkout is root.
function M.load(root)
  local cfg = {
    root = root,
    config_dir = root .. "/.agent-session",
    -- Rex session labels are global across projects, so prefix ours.
    prefix = util.basename(root) .. "-",
    copy_files = { ".env" },
    practice_doc = M.shipped_practice_doc(),
    controller_model = "opus",
    advisor_model = "fable",
    panel = "1",
    tests_tab = "1",
    collapse_agents = "1",
    launch_wrapper = {},
    merge_target = "local",
    brief_dir = "docs/briefs",
    push = "never",
    panel_args = {},
    ls_values = {},
  }
  if util.is_file(root .. "/ai-ops/local-config/agent-sessions.md") then
    cfg.practice_doc = "ai-ops/local-config/agent-sessions.md"
  end
  M.parse(cfg, cfg.config_dir .. "/config")
  -- Rex labels are global: a bare `controller` could be any repo's.
  if cfg.prefix == "" and not cfg.controller_label then
    util.die("config: CONTROLLER_LABEL is required when PREFIX is empty")
  end
  cfg.controller = cfg.controller_label or (cfg.prefix .. "controller")
  cfg.controller_model = util.getenv("AGENT_SESSION_CONTROLLER_MODEL") or cfg.controller_model
  cfg.advisor_model = util.getenv("AGENT_SESSION_ADVISOR_MODEL") or cfg.advisor_model
  M.check_model("AGENT_SESSION_CONTROLLER_MODEL", cfg.controller_model)
  M.check_model("AGENT_SESSION_ADVISOR_MODEL", cfg.advisor_model)
  cfg.panel = util.getenv("AGENT_SESSION_PANEL") or cfg.panel
  local state_home = util.getenv("XDG_STATE_HOME") or ((util.args.env.HOME or "") .. "/.local/state")
  local state_name = cfg.prefix == "" and util.basename(root) or (cfg.prefix:gsub("%-$", ""))
  cfg.state = state_home .. "/agent-session/" .. state_name
  local conf_inbox = cfg.inbox_conf
  if conf_inbox and conf_inbox:sub(1, 1) ~= "/" then conf_inbox = root .. "/" .. conf_inbox end
  cfg.inbox = util.getenv("AGENT_SESSION_INBOX") or conf_inbox or (cfg.state .. "/inbox")
  -- Absolute, so the path `new` saves for a restored agent's hook (which runs elsewhere) means the same dir.
  if cfg.inbox:sub(1, 1) ~= "/" then cfg.inbox = (util.args.cwd or ".") .. "/" .. cfg.inbox end
  cfg.controller_id_file = cfg.state .. "/controller-rex-id"
  cfg.worktrees = util.dirname(root) .. "/" .. util.basename(root) .. "-worktrees"
  cfg.base = base_branch(root)
  -- Hooks: executable regular files (not symlinks) in the config dir.
  cfg.hooks = {}
  for _, name in ipairs({ "setup", "teardown", "server" }) do
    local path = cfg.config_dir .. "/" .. name
    if util.is_file(path) and util.test("-x", path) and not util.test("-L", path) then
      cfg.hooks[name] = path
    end
  end
  -- Only asked when something needs the answer, so a repo with no hooks or wrapper runs no extra command.
  cfg.run_hooks = false -- only authoritative when a hook or a LAUNCH_WRAPPER exists; false otherwise, without asking git
  if next(cfg.hooks) or #cfg.launch_wrapper > 0 then
    local r = util.run({ "git", "-C", root, "config", "--local", "--get", "agent-session.runHooks" }, { stderr = false })
    cfg.run_hooks = r.ok and util.strip_newlines(r.stdout) == "true"
  end
  return cfg
end

-- Hooks and a launch wrapper run code from the repo, so a repo has to opt in (per clone, in .git/config).
-- wrapper_only: only a LAUNCH_WRAPPER counts (the controller, which never runs hooks).
function M.require_opt_in(cfg, wrapper_only)
  if cfg.run_hooks then return end
  local allow = "git config --local agent-session.runHooks true"
  if not wrapper_only and next(cfg.hooks) then
    util.die("this repo has .agent-session hooks; allow them with: " .. allow)
  end
  if #cfg.launch_wrapper > 0 then
    util.die("this repo's .agent-session/config sets LAUNCH_WRAPPER; allow it with: " .. allow)
  end
end

-- A config file's text, if the project has it (non-empty), else "".
function M.text(cfg, name)
  return util.read(cfg.config_dir .. "/" .. name) or ""
end

return M
