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
        if not (val:match("^[a-z0-9][a-z0-9%-]*$") and #val <= 21) then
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
    controller_model = "sonnet",
    advisor_model = "fable",
    panel = "1",
  }
  if util.is_file(root .. "/ai-ops/local-config/agent-sessions.md") then
    cfg.practice_doc = "ai-ops/local-config/agent-sessions.md"
  end
  M.parse(cfg, cfg.config_dir .. "/config")
  cfg.controller = cfg.prefix .. "controller"
  cfg.controller_model = util.getenv("AGENT_SESSION_CONTROLLER_MODEL") or cfg.controller_model
  cfg.advisor_model = util.getenv("AGENT_SESSION_ADVISOR_MODEL") or cfg.advisor_model
  M.check_model("AGENT_SESSION_CONTROLLER_MODEL", cfg.controller_model)
  M.check_model("AGENT_SESSION_ADVISOR_MODEL", cfg.advisor_model)
  cfg.panel = util.getenv("AGENT_SESSION_PANEL") or cfg.panel
  local state_home = util.getenv("XDG_STATE_HOME") or ((util.args.env.HOME or "") .. "/.local/state")
  cfg.state = state_home .. "/agent-session/" .. (cfg.prefix:gsub("%-$", ""))
  cfg.inbox = util.getenv("AGENT_SESSION_INBOX") or (cfg.state .. "/inbox")
  -- Absolute, so the path `new` saves for a restored agent's hook (which runs elsewhere) means the same dir.
  if cfg.inbox:sub(1, 1) ~= "/" then cfg.inbox = (util.args.cwd or ".") .. "/" .. cfg.inbox end
  cfg.controller_id_file = cfg.state .. "/controller-rex-id"
  cfg.worktrees = util.dirname(root) .. "/" .. util.basename(root) .. "-worktrees"
  cfg.base = base_branch(root)
  return cfg
end

-- A config file's text, if the project has it (non-empty), else "".
function M.text(cfg, name)
  return util.read(cfg.config_dir .. "/" .. name) or ""
end

return M
