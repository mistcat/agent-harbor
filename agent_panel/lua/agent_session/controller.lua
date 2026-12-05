-- `controller`, `panel` and rexclaude's solo session: Claude in a Rex session of its own, with the
-- panel beside it. Same output, refusals and order as cmd_controller/cmd_panel in the bash
-- agent-session and the solo half of bin/rexclaude. Nothing here makes a worktree, so there is
-- nothing to roll back: a failure after the session opens leaves the session, as bash did.
local util = require("agent_session.util")
local config = require("agent_session.config")
local rexids = require("agent_session.rexids")
local prompts = require("agent_session.prompts")
local panel = require("agent_session.panel")
local worktree = require("agent_session.worktree")

local M = {}

-- The words after the command, joined as bash's "$*" joins them.
local function words(argv, from)
  local list = {}
  for i = from, #argv do list[#list + 1] = argv[i] end
  return table.concat(list, " ")
end

-- `claude --model <model> --settings {"advisorModel":"<advisor>"} [prompt]`, by absolute path, with
-- the caller's CLAUDE_CONFIG_DIR (Rex panes don't see the caller's environment).
local function claude_argv(claude, model, advisor, prompt)
  local argv = { "/usr/bin/env", util.claude_config_env(),
                 claude, "--model", model, "--settings", '{"advisorModel":"' .. advisor .. '"}' }
  if prompt ~= "" then argv[#argv + 1] = prompt end
  return argv
end

-- Open session `label`: an Agent window running command in dir, with the panel split beside it
-- when with_panel (and agent-panel is on PATH). The Agent window is active and Claude focused.
-- Returns the session ID (this script attached to it) and whether agent-panel was missing, for
-- the caller to say at the point bash did.
local function open_session(label, dir, command, with_panel, panel_args)
  local panel_bin, panel_missing
  if with_panel then
    panel_bin = util.which("agent-panel")
    panel_missing = panel_bin == nil
  end
  local layout = { block = { flavor = panel.FLAVOR, label = rexids.CLAUDE_LABEL,
                           options = { command = command, cwd = dir } } }
  if panel_bin then layout = panel.beside(layout, panel_bin, dir, panel_args) end
  local s, err = rex.call("session.create", { label = label,
                                               initial_windows = { { window_label = "Agent", layout = layout } } })
  if not s then util.die("couldn't open Rex session '" .. label .. "': " .. tostring(err)) end
  local sid = s.session_id
  local ok, aerr = rexids.attach(sid)
  if not ok then util.die("couldn't attach to Rex session " .. sid .. ": " .. tostring(aerr)) end
  return sid, panel_missing
end

-- `controller [--model <m>] [--advisor <m>] [prompt...]`: switch to the open controller, or open
-- one in the main checkout. Words not starting with `-` are prompt words; any other `-…` word
-- (or a flag missing its value) is a usage error.
function M.controller(args, cfg, usage)
  local argv = args.argv
  local model, advisor, rest = nil, nil, {}
  local ignored = {}
  local i = 2
  while argv[i] ~= nil do
    local a = argv[i]
    if a == "--model" or a == "--advisor" then
      if argv[i + 1] == nil then usage() end
      if a == "--model" then model = argv[i + 1] else advisor = argv[i + 1] end
      ignored[#ignored + 1] = a
      ignored[#ignored + 1] = argv[i + 1]
      i = i + 2
    elseif a:sub(1, 1) == "-" then
      usage()
    else
      rest[#rest + 1] = a
      ignored[#ignored + 1] = a
      i = i + 1
    end
  end
  local extra = table.concat(rest, " ")
  local existing = rexids.controller_sid(cfg)
  if existing then
    -- Best effort, silent: gives a controller opened before the git-dir copy existed its copy.
    pcall(rexids.save_in_git_dir, cfg.root, existing)
    rexids.show_in_app(existing)
    io.stdout:write("Controller already open in Rex session ", existing, "; switched to it.\n")
    if #ignored > 0 then
      io.stderr:write("warning: controller is already open; ignored: ", table.concat(ignored, " "), "\n")
      io.stderr:flush()
    end
    return 0
  end
  if model then config.check_model("--model", model) end
  if advisor then config.check_model("--advisor", advisor) end
  model, advisor = model or cfg.controller_model, advisor or cfg.advisor_model
  -- Only a new session needs these, so switching works without them.
  config.require_opt_in(cfg)
  local claude = util.which("claude")
  if not claude then util.die("claude not found") end
  local shell = util.getenv("SHELL")
  if not shell then util.die("SHELL is not set") end
  local current = util.strip_newlines(util.must_output({ "git", "-C", cfg.root, "branch", "--show-current" }))
  if current ~= cfg.base then
    io.stderr:write("warning: the main checkout is on '", current, "', not ", cfg.base, "\n")
    io.stderr:flush()
  end

  local command = claude_argv(claude, model, advisor, prompts.controller(cfg, extra))
  local sid, panel_missing = open_session(cfg.controller, cfg.root, util.wrap(cfg, command), cfg.panel ~= "0",
                                           cfg.panel_args)
  util.must({ "mkdir", "-p", util.dirname(cfg.controller_id_file) })
  local ok, err = util.write_atomic(cfg.controller_id_file, sid .. "\n")
  if not ok then util.die(tostring(err)) end
  -- Also by path, in the main checkout's git dir, so a reader that knows only the checkout (the
  -- panel) finds the controller the way it finds an agent. Never .env: worktrees copy it. Only a
  -- warning on failure: the session already exists, and the state file above still finds it.
  local gok, gerr = rexids.save_in_git_dir(cfg.root, sid)
  if not gok then
    util.warn("warning: couldn't save the Rex session ID in " .. cfg.root .. "'s git dir: "
              .. (gerr or "no git dir found"))
  end
  local w, werr = rex.call("session.new_window", {
    session_id = sid, window_label = "Shell", focus = false,
    layout = { block = { flavor = panel.FLAVOR, options = { command = util.wrap(cfg, { shell }), cwd = cfg.root,
                                                       exit = { on_completion = false } } } },
  })
  if not w then util.die("couldn't open the Shell tab: " .. tostring(werr)) end
  if panel_missing then util.warn("agent-panel not on PATH, skipping the panel") end
  rexids.show_in_app(sid)
  io.stdout:write("Controller ready in Rex session ", sid, " (tabs: Agent, Shell).\n")
  return 0
end

-- `panel [name]`: a panel by hand beside the controller's Agent tab, or agent <name>'s. PANEL=0
-- doesn't apply (it only stops the automatic one).
function M.panel(args, cfg)
  local name = args.argv[2] or ""
  local label, dir = cfg.controller, cfg.root
  if name ~= "" then
    worktree.valid_name(name)
    label, dir = cfg.prefix .. name, cfg.worktrees .. "/" .. name
    if not util.test("-d", dir) then util.die("no worktree at " .. dir) end
  end
  local panel_bin = util.which("agent-panel")
  if not panel_bin then util.die("agent-panel not on PATH") end
  local sid
  if name ~= "" then sid = rexids.agent_sid(cfg, name) else sid = rexids.controller_sid(cfg) end
  if not sid then util.die("no Rex session named '" .. label .. "' is open") end
  -- A failed attach or read says so; "no Agent tab" only when the session really has none.
  local block, err = rexids.agent_block(sid)
  if err then util.die("can't read Rex session '" .. label .. "': " .. err) end
  if not block then util.die("no Agent tab in Rex session '" .. label .. "'") end
  local ok, serr = panel.split(sid, block, panel_bin, dir, cfg.panel_args)
  if not ok then util.die("rex split failed: " .. tostring(serr)) end
  io.stdout:write("Panel opened beside the Agent tab of '", label, "'.\n")
  return 0
end

-- rexclaude --solo [prompt...] (or rexclaude outside a repo): switch to the open "<dir>-solo"
-- session, or open one in the caller's directory. No repo config: models and the panel come from
-- the environment only.
function M.solo(args)
  local model = util.getenv("AGENT_SESSION_CONTROLLER_MODEL") or "sonnet"
  local advisor = util.getenv("AGENT_SESSION_ADVISOR_MODEL") or "fable"
  config.check_model("AGENT_SESSION_CONTROLLER_MODEL", model)
  config.check_model("AGENT_SESSION_ADVISOR_MODEL", advisor)
  local dir = args.cwd
  local label = util.basename(dir) .. "-solo"
  local existing = rexids.by_label(label)
  if existing then
    rexids.show_in_app(existing)
    io.stdout:write("Solo session already open in Rex session ", existing, "; switched to it.\n")
    return 0
  end
  local claude = util.which("claude")
  if not claude then util.die("claude not found") end

  local command = claude_argv(claude, model, advisor, words(args.argv, 1))
  local sid, panel_missing = open_session(label, dir, command, util.getenv("AGENT_SESSION_PANEL") ~= "0")
  if panel_missing then util.warn("agent-panel not on PATH, skipping the panel") end
  rexids.show_in_app(sid)
  io.stdout:write("Solo session ready in Rex session ", sid, ".\n")
  return 0
end

return M
