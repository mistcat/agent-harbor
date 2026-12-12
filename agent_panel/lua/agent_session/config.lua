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

-- An agent's default model and advisor (AGENT_SESSION_AGENT_MODEL/_ADVISOR, else AGENT_MODEL/AGENT_ADVISOR), each
-- nil for Claude Code's own; checked here, where `new` uses them, not in load.
function M.agent_models(cfg)
  if cfg.agent_model then M.check_model("AGENT_SESSION_AGENT_MODEL", cfg.agent_model) end
  if cfg.agent_advisor then M.check_model("AGENT_SESSION_AGENT_ADVISOR", cfg.agent_advisor) end
  return cfg.agent_model, cfg.agent_advisor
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

-- The fleet queue's keys (design: ai-ops/specs/2026-12-04-fleet-queue-design.md). Each value rule, by key:
-- validate(key, val) returns the parsed value or dies; parse and `queue setup` both use it.
local SOURCE_USAGE = "config: QUEUE_SOURCE must be 'gh-project <owner>/<number> [<field>=<value>]' or " ..
                     "'roadmap-file <path> [\"<heading>\"]': "

local function clean_text(s)
  return s ~= "" and not s:find("[%c\"'\\]")
end

local function owner_number(s)
  local owner, num = s:match("^([^/]+)/(%d+)$")
  if not owner or not owner:match("^[A-Za-z0-9][A-Za-z0-9%-]*$") then return nil end
  return owner, tonumber(num)
end

local function parse_source(val)
  local bad = function() util.die(SOURCE_USAGE .. "'" .. val .. "'") end
  local kind, rest = val:match("^(%S+)%s*(.*)$")
  if kind == "gh-project" then
    local proj, filter = rest:match("^(%S+)%s*(.*)$")
    local owner, number = owner_number(proj or "")
    if not owner then bad() end
    -- name: what refusals and "move ... in" messages call the source.
    local src = { spec = val, type = "gh-project", owner = owner, number = number,
                  name = "gh-project " .. owner .. "/" .. number }
    if filter ~= "" then
      local field, value = filter:match("^([^=]+)=(.+)$")
      if field then field, value = field:match("^%s*(.-)%s*$"), value:match("^%s*(.-)%s*$") end
      if not field or not clean_text(field) or not clean_text(value) then bad() end
      src.field, src.value = field, value
    end
    return src
  elseif kind == "roadmap-file" then
    local path, heading = rest:match("^(%S+)%s*(.*)$")
    if not path then bad() end
    if path:sub(1, 1) == "/" or ("/" .. path .. "/"):find("/../", 1, true) then
      util.die("config: QUEUE_SOURCE: roadmap-file path must be relative, without '..': '" .. path .. "'")
    end
    if heading:match('^".*"$') or heading:match("^'.*'$") then heading = heading:sub(2, -2) end
    if heading:find("%c") then bad() end
    return { spec = val, type = "roadmap-file", path = path, name = path,
             heading = heading ~= "" and heading or "Roadmap" }
  end
  bad()
end

local function parse_meta(val)
  local list = {}
  for _, w in ipairs(words(val)) do
    local name, settings = w:match("^([^:]+):?(.*)$")
    if name == "project" then
      local fields = {}
      if settings == "" or settings:find(",,", 1, true) or settings:match("^,") or settings:match(",$") then
        util.die("config: QUEUE_META: project fields are names without spaces or commas: '" .. w .. "'")
      end
      for f in settings:gmatch("[^,]+") do fields[#fields + 1] = f end
      list[#list + 1] = { name = "project", fields = fields }
    elseif name == "pr" and settings == "" and not w:find(":", 1, true) then
      list[#list + 1] = { name = "pr" }
    else
      util.die("config: QUEUE_META: unknown provider '" .. w .. "'")
    end
  end
  return list
end

local VALIDATE = {
  DEPLOY_REF = function(v)
    if not v:match("^[A-Za-z0-9._/][A-Za-z0-9._/%-]*$") then
      util.die("config: DEPLOY_REF must be a git ref name: '" .. v .. "'")
    end
    return v
  end,
  DEPLOY_TAG_PATTERN = function(v)
    if not v:match("^[A-Za-z0-9._/*?%[%]][A-Za-z0-9._/*?%[%]%-]*$") then
      util.die("config: DEPLOY_TAG_PATTERN must be a tag glob without spaces: '" .. v .. "'")
    end
    return v
  end,
  DEPLOY_MODE = function(v)
    if v ~= "branch" and v ~= "tag" and v ~= "manual" then
      util.die("config: DEPLOY_MODE must be branch, tag or manual: '" .. v .. "'")
    end
    return v
  end,
  MERGE_CHECK = function(v)
    if v ~= "git" and v ~= "gh" and v ~= "manual" then
      util.die("config: MERGE_CHECK must be git, gh or manual: '" .. v .. "'")
    end
    return v
  end,
  QUEUE_NUDGE = function(v)
    if v ~= "0" and v ~= "1" then util.die("config: QUEUE_NUDGE must be 0 or 1: '" .. v .. "'") end
    return v
  end,
  QUEUE_LOW = function(v)
    if not v:match("^%d+$") then util.die("config: QUEUE_LOW must be a whole number: '" .. v .. "'") end
    return tonumber(v)
  end,
  QUEUE_SOURCE = parse_source,
  QUEUE_META = parse_meta,
  QUEUE_META_PROJECT = function(v)
    local owner, number = owner_number(v)
    if not owner then util.die("config: QUEUE_META_PROJECT must be <owner>/<number>: '" .. v .. "'") end
    return { owner = owner, number = number }
  end,
}

function M.validate(key, val)
  return VALIDATE[key](val)
end

-- Whether two parsed QUEUE_SOURCE values name the same source, however each was written: GitHub owners compare
-- without case; filters and headings are already trimmed, and the heading defaulted, by parse_source.
function M.same_source(a, b)
  if not a or not b or a.type ~= b.type then return false end
  if a.type == "gh-project" then
    return a.owner:lower() == b.owner:lower() and a.number == b.number and a.field == b.field and a.value == b.value
  end
  return a.path == b.path and a.heading == b.heading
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
      elseif key == "AGENT_MODEL" or key == "AGENT_ADVISOR" then
        -- No default: empty (or no line) leaves the agent on Claude Code's own.
        if val ~= "" then M.check_model("config: " .. key, val) end
        cfg[key:lower()] = val ~= "" and val or nil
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
      elseif VALIDATE[key] then
        cfg[key:lower()] = M.validate(key, val)
      else
        util.warn("ignoring unknown config key '" .. key .. "' in " .. path)
      end
    end
  end
end

-- Set or remove KEY=value lines in the config file at path, keeping every other line byte for byte.
-- pairs_list: { { "KEY", "value" }, { "KEY2", false } }; false removes the key. An existing line for a key is
-- replaced where it stands (later lines for it are dropped); new keys are appended. Written atomically.
-- Returns true, or nil and an error; never raises. A file that exists but can't be read, a key that isn't one,
-- or a value that isn't text or false is an error and nothing is written. Values are not validated here
-- (callers use validate).
function M.set_keys(path, pairs_list)
  -- A file that exists but can't be read is never replaced: that would drop every key not being set.
  local f, open_err = io.open(path, "rb")
  local text = ""
  if f then
    local data = f:read("*a")
    f:close()
    if data == nil then return nil, "can't read " .. path end
    text = data
  elseif not tostring(open_err):lower():find("no such file", 1, true) then   -- host Lua and Rex word it differently
    return nil, "can't read " .. path .. ": " .. tostring(open_err)
  end
  local want, order = {}, {}
  for _, kv in ipairs(pairs_list) do
    if type(kv[1]) ~= "string" or not kv[1]:match("^[A-Z][A-Z0-9_]*$") then
      return nil, "not a config key: " .. tostring(kv[1])
    end
    if type(kv[2]) ~= "string" and kv[2] ~= false then
      return nil, kv[1] .. ": a value must be text or false, not " .. type(kv[2])
    end
    if want[kv[1]] == nil then order[#order + 1] = kv[1] end
    want[kv[1]] = kv[2]
  end
  local out, done = {}, {}
  for line in util.lines(text) do
    local key = line:match("^([^=#]*)=") and (line:match("^([^=]*)="):gsub("%s", "")) or nil
    if key and not line:match("^%s*#") and want[key] ~= nil then
      if not done[key] and want[key] ~= false then out[#out + 1] = key .. "=" .. want[key] end
      done[key] = true
    else
      out[#out + 1] = line
    end
  end
  for _, key in ipairs(order) do
    if not done[key] and want[key] ~= false then out[#out + 1] = key .. "=" .. want[key] end
  end
  local body = #out > 0 and (table.concat(out, "\n") .. "\n") or ""
  local ok, res, err = pcall(util.write_atomic, path, body)
  if not ok then return nil, tostring(res) end
  if not res then return nil, err end
  return true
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
    merge_check = "git",
    queue_nudge = "1",
    queue_low = 1,
    queue_meta = {},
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
  -- An agent's default models (`new`), nil for Claude Code's own; `new --model`/`--advisor` beat them. An env
  -- override that is set wins even when empty: empty means Claude Code's own. Not checked here: only `new` uses
  -- them (M.agent_models), so a typo never breaks `inbox`, `done`, `ls` or `peek`.
  local env = util.args.env or {}
  for _, k in ipairs({ { "AGENT_SESSION_AGENT_MODEL", "agent_model" }, { "AGENT_SESSION_AGENT_ADVISOR", "agent_advisor" } }) do
    local v = env[k[1]]
    if v ~= nil then cfg[k[2]] = v ~= "" and v or nil end
  end
  cfg.panel = util.getenv("AGENT_SESSION_PANEL") or cfg.panel
  local state_home = util.getenv("XDG_STATE_HOME") or ((util.args.env.HOME or "") .. "/.local/state")
  local state_name = cfg.prefix == "" and util.basename(root) or (cfg.prefix:gsub("%-$", ""))
  cfg.state = state_home .. "/agent-session/" .. state_name
  local conf_inbox = cfg.inbox_conf
  if conf_inbox and conf_inbox:sub(1, 1) ~= "/" then conf_inbox = root .. "/" .. conf_inbox end
  cfg.inbox = util.getenv("AGENT_SESSION_INBOX") or conf_inbox or (cfg.state .. "/inbox")
  -- Absolute, so the path `new` saves for a restored agent's hook (which runs elsewhere) means the same dir.
  if cfg.inbox:sub(1, 1) ~= "/" then cfg.inbox = (util.args.cwd or ".") .. "/" .. cfg.inbox end
  -- The inbox follower's heartbeat (bin/agent-session-inbox). In the state dir whatever the inbox, so a configured
  -- inbox inside a repo gets no file beside it, and a panel without the follower's AGENT_SESSION_INBOX still finds it.
  -- For the default inbox it is the file beside it. The one place the path is made: the launcher hands it to the
  -- follower, and `__ships --json --wide` names it for the panel.
  cfg.heartbeat = cfg.state .. "/inbox.heartbeat"
  if cfg.heartbeat:sub(1, 1) ~= "/" then cfg.heartbeat = (util.args.cwd or ".") .. "/" .. cfg.heartbeat end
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
