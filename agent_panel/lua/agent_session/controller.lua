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

-- `claude --model <model> --settings {"advisorModel":"<advisor>"} [args...] [prompt]`, by absolute
-- path, with the caller's CLAUDE_CONFIG_DIR and any extra env words (Rex panes don't see the
-- caller's environment).
local function claude_argv(claude, model, advisor, prompt, env, args)
  local argv = { "/usr/bin/env", util.claude_config_env() }
  for _, e in ipairs(env or {}) do argv[#argv + 1] = e end
  for _, a in ipairs({ claude, "--model", model, "--settings", '{"advisorModel":"' .. advisor .. '"}' }) do
    argv[#argv + 1] = a
  end
  for _, a in ipairs(args or {}) do argv[#argv + 1] = a end
  if prompt ~= "" then argv[#argv + 1] = prompt end
  return argv
end

-- A Claude conversation id as the controller saves and resumes it.
local CONVERSATION_ID = "^[a-zA-Z0-9][a-zA-Z0-9%-]*$"

-- The layout node for Claude's block, running command in dir.
local function claude_node(command, dir)
  return { block = { flavor = panel.FLAVOR, label = rexids.CLAUDE_LABEL, options = { command = command, cwd = dir } } }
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
  local layout = claude_node(command, dir)
  if panel_bin then layout = panel.beside(layout, panel_bin, dir, panel_args) end
  local s, err = rex.call("session.create", { label = label,
                                               initial_windows = { { window_label = "Agent", layout = layout } } })
  if not s then util.die("couldn't open Rex session '" .. label .. "': " .. tostring(err)) end
  local sid = s.session_id
  local ok, aerr = rexids.attach(sid)
  if not ok then util.die("couldn't attach to Rex session " .. sid .. ": " .. tostring(aerr)) end
  return sid, panel_missing
end

-- Put Claude back in open session sid, whose Claude has exited (view: its session.view): left of
-- the panel in the Agent window; else in that window; else in a new Agent window, with the panel
-- beside it unless the panel is off. Returns whether agent-panel was missing, for the caller to say.
local function resume_in(sid, view, cfg, command)
  local window
  for _, w in ipairs(view.windows or {}) do
    if w.label == rexids.AGENT_WINDOW then window = w; break end
  end
  local anchor = panel.open_in(view)[1]
  if window then
    local params = { session_id = sid, direction = "horizontal", side = "before", ratio = panel.RATIO,
                     focus = true, layout = claude_node(command, cfg.root) }
    if anchor then params.anchor_id = anchor else params.window_id = window.window_id end
    local r, err = rex.call("session.new_split", params)
    if not r then util.die("couldn't put Claude back in Rex session " .. sid .. ": " .. tostring(err)) end
    return false
  end
  local panel_bin, panel_missing
  if cfg.panel ~= "0" then
    panel_bin = util.which("agent-panel")
    panel_missing = panel_bin == nil
  end
  local layout = claude_node(command, cfg.root)
  if panel_bin then layout = panel.beside(layout, panel_bin, cfg.root, cfg.panel_args) end
  local r, err = rex.call("session.new_window", { session_id = sid, window_label = rexids.AGENT_WINDOW,
                                                  layout = layout })
  if not r then util.die("couldn't open the Agent tab: " .. tostring(err)) end
  return panel_missing
end

-- `controller [--fresh] [--model <m>] [--advisor <m>] [prompt...]`: switch to the open controller;
-- or, when its session is open but its Claude has exited, resume the saved conversation in it
-- (`--fresh`: start a new one); or open one in the main checkout. Words not starting with `-` are
-- prompt words; any other `-…` word (or a flag missing its value) is a usage error.
function M.controller(args, cfg, usage)
  local argv = args.argv
  local model, advisor, fresh, rest = nil, nil, false, {}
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
    elseif a == "--fresh" then
      fresh = true
      ignored[#ignored + 1] = a
      i = i + 1
    elseif a:sub(1, 1) == "-" then
      usage()
    else
      rest[#rest + 1] = a
      ignored[#ignored + 1] = a
      i = i + 1
    end
  end
  local extra = table.concat(rest, " ")
  -- Open means a live Claude: the session is found and its Agent window has a block labelled
  -- Claude (strict: a pane the user added there is not one, so it doesn't stop a resume). A
  -- failed read dies rather than start a second Claude on the conversation. A Claude-less session
  -- is resumed into only while it still carries the controller's label: one renamed since (reused
  -- for other work) is left alone, and a new controller session opens instead.
  local list = rexids.sessions()
  local existing = rexids.controller_sid(cfg, list)
  local view
  if existing then
    local block, err, v = rexids.agent_block(existing, true, { saved = rexids.saved_block(cfg.root) })
    if err then util.die("can't read Rex session '" .. cfg.controller .. "': " .. err) end
    if not block then
      local label
      for _, s in ipairs(list) do
        if s.session_id == existing then label = s.label end
      end
      if label == cfg.controller then view = v else existing = nil end
    end
  end
  if existing and not view then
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
  -- Only a new session needs these, so switching works without them. The controller runs no hooks,
  -- so only a LAUNCH_WRAPPER needs the opt-in here.
  config.require_opt_in(cfg, true)
  local claude = util.which("claude")
  if not claude then util.die("claude not found") end
  local shell
  if not view then
    shell = util.getenv("SHELL")
    if not shell then util.die("SHELL is not set") end
  end
  local current = util.strip_newlines(util.must_output({ "git", "-C", cfg.root, "branch", "--show-current" }))
  if current ~= cfg.base then
    io.stderr:write("warning: the main checkout is on '", current, "', not ", cfg.base, "\n")
    io.stderr:flush()
  end

  -- The conversation: resumed only into the open session whose Claude exited; else a new one,
  -- whose id is saved at once (the Stop hook then rewrites it at each turn end, following /clear).
  local conversation = cfg.state .. "/controller-claude-id"
  local resume_id, new_id
  if view and not fresh then
    resume_id = (util.read(conversation) or ""):gsub("%s", "")
    if resume_id == "" then
      resume_id = nil
    elseif not resume_id:match(CONVERSATION_ID) then
      util.die("saved controller conversation id is invalid; use --fresh")
    end
  end
  local claude_args, prompt
  if resume_id then
    claude_args, prompt = { "--resume", resume_id }, extra
  else
    local uuidgen = util.which("uuidgen")
    if not uuidgen then util.die("uuidgen not found") end
    new_id = util.strip_newlines(util.must_output({ uuidgen })):lower()
    if not new_id:match(CONVERSATION_ID) then util.die("uuidgen gave an unexpected id: " .. new_id) end
    claude_args, prompt = { "--session-id", new_id }, prompts.controller(cfg, extra)
  end
  -- The agents' model overrides ride along when set (even empty), so the agents this Claude starts get them.
  local env = { "AGENT_SESSION_ROLE=controller", "AGENT_SESSION_CONTROLLER_ID_FILE=" .. conversation }
  for _, k in ipairs({ "AGENT_SESSION_AGENT_MODEL", "AGENT_SESSION_AGENT_ADVISOR" }) do
    local v = (util.args.env or {})[k]
    if v ~= nil then env[#env + 1] = k .. "=" .. v end
  end
  local command = util.wrap(cfg, claude_argv(claude, model, advisor, prompt, env, claude_args))

  local sid, panel_missing
  if view then
    sid = existing
    panel_missing = resume_in(sid, view, cfg, command)
  else
    sid, panel_missing = open_session(cfg.controller, cfg.root, command, cfg.panel ~= "0", cfg.panel_args)
  end
  util.must({ "mkdir", "-p", cfg.state })
  if new_id then
    local nok, nerr = util.write_atomic(conversation, new_id .. "\n")
    if not nok then util.die(tostring(nerr)) end
  end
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
  -- Claude's block ID beside it, so a renamed block is still found (best effort, as above).
  rexids.remember_block(cfg.root, sid)
  if not view then
    local w, werr = rex.call("session.new_window", {
      session_id = sid, window_label = "Shell", focus = false,
      layout = { block = { flavor = panel.FLAVOR, options = { command = util.wrap(cfg, { shell }), cwd = cfg.root,
                                                         exit = { on_completion = false } } } },
    })
    if not w then util.die("couldn't open the Shell tab: " .. tostring(werr)) end
  end
  if panel_missing then util.warn("agent-panel not on PATH, skipping the panel") end
  rexids.show_in_app(sid)
  if resume_id then
    io.stdout:write("Controller wasn't running; resumed conversation ", resume_id, ".\n")
  elseif view then
    -- A new conversation in the session that was already open (no saved id, or --fresh).
    io.stdout:write("Controller wasn't running; started a new conversation ", new_id, ".\n")
  else
    io.stdout:write("Controller ready in Rex session ", sid, " (tabs: Agent, Shell).\n")
  end
  return 0
end

-- `panel [name] [--restart]`: a panel by hand beside the controller's Agent tab, or agent <name>'s.
-- One already open there is left alone (never focused: the controller's Claude runs this while the user
-- types to it, and focus would take their keystrokes); extra stacked panels are closed, keeping the
-- first. --restart opens a new one and then closes every old one (a failed split leaves them). PANEL=0
-- doesn't apply (it only stops the automatic one).
function M.panel(args, cfg, usage)
  local name, restart = "", false
  for i = 2, #args.argv do
    local a = args.argv[i]
    if a == "--restart" then
      restart = true
    elseif a:sub(1, 1) == "-" or name ~= "" then
      usage()
    else
      name = a
    end
  end
  local label, dir = cfg.controller, cfg.root
  if name ~= "" then
    worktree.valid_name(name)
    label, dir = cfg.prefix .. name, cfg.worktrees .. "/" .. name
    if not util.test("-d", dir) then util.die("no worktree at " .. dir) end
  end
  local sid
  if name ~= "" then sid = rexids.agent_sid(cfg, name) else sid = rexids.controller_sid(cfg) end
  if not sid then util.die("no Rex session named '" .. label .. "' is open") end
  -- A failed attach or read says so; "no Agent tab" only when the session really has none.
  local block, err, view = rexids.agent_block(sid, nil, { saved = rexids.saved_block(dir) })
  if err then util.die("can't read Rex session '" .. label .. "': " .. err) end
  if not block then util.die("no Agent tab in Rex session '" .. label .. "'") end
  local open = panel.open_in(view)
  local close = open
  if #open > 0 and not restart then
    close = {}
    for i = 2, #open do close[#close + 1] = open[i] end
  else
    -- Only a new panel needs agent-panel, so an open one is found without it.
    local panel_bin = util.which("agent-panel")
    if not panel_bin then util.die("agent-panel not on PATH") end
    -- agent_block attached this script to sid already.
    local ok, serr = panel.split(sid, block, panel_bin, dir, cfg.panel_args)
    if not ok then util.die("rex split failed: " .. tostring(serr)) end
  end
  -- Every old panel gets its close; the failures are said together after.
  local failed = {}
  for _, id in ipairs(close) do
    local r, cerr = rex.call("block.close", { session_id = sid, block_id = id })
    if not r then failed[#failed + 1] = id .. ": " .. tostring(cerr) end
  end
  if #failed > 0 then
    util.die("couldn't close " .. #failed .. " old panel" .. (#failed > 1 and "s" or "") .. " in '" .. label
             .. "': " .. table.concat(failed, "; "))
  end
  if #open > 0 and not restart then
    io.stdout:write("Panel already open beside the Agent tab of '", label, "'; use --restart to replace it.\n")
  elseif #open > 0 then
    io.stdout:write("Panel restarted beside the Agent tab of '", label, "'.\n")
  else
    io.stdout:write("Panel opened beside the Agent tab of '", label, "'.\n")
  end
  return 0
end

-- rexclaude --solo [prompt...] (or rexclaude outside a repo): switch to the open "<dir>-solo"
-- session, or open one in the caller's directory. No repo config: models and the panel come from
-- the environment only.
function M.solo(args)
  local model = util.getenv("AGENT_SESSION_CONTROLLER_MODEL") or "opus"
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
