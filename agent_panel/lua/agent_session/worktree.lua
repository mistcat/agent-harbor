-- `new` and `done`: an agent's worktree, branch and Rex session, made and torn down. Same steps,
-- output and refusals as cmd_new/cmd_done in the bash agent-session they replace.
local util = require("agent_session.util")
local config = require("agent_session.config")
local rexids = require("agent_session.rexids")
local prompts = require("agent_session.prompts")
local panel = require("agent_session.panel")
local hooks = require("agent_session.hooks")

local M = {}

function M.valid_name(name)
  if not (name:match("^[a-z0-9][a-z0-9%-]*$") and #name <= 41) then
    util.die("name must be lowercase letters, digits and dashes: '" .. name .. "'")
  end
end

-- `new` after the worktree exists: undo what it made (the session, then teardown if setup had
-- started, the worktree, and the branch only if `new` created it), then leave with the failure's
-- status. The failure is reported first, as bash printed it before its EXIT trap ran.
local function rollback(cfg, made, err)
  local code = util.report(err)
  -- Journalled first: a signal from here on still has the launcher replay the (idempotent) steps,
  -- but it doesn't print the notice a second time.
  util.journal("rollback")
  io.stderr:write("== Setup failed; rolling back\n")
  io.stderr:flush()
  if made.sid then pcall(rexids.destroy, made.sid) end
  if made.setup and cfg.hooks.teardown then
    io.stderr:write("== Running .agent-session/teardown\n")
    io.stderr:flush()
    pcall(hooks.teardown, cfg, made.setup, { to_stderr = true })
  end
  local r = util.run({ "git", "-C", cfg.root, "worktree", "remove", "--force", made.wt })
  io.stdout:write(r.stdout)
  io.stderr:write(r.stderr)
  if made.branch then
    util.run({ "git", "-C", cfg.root, "branch", "-D", made.branch }, { stdout = false, stderr = false })
  end
  util.exit(code)
end

-- The worktree's Rex session: Agent window (Claude, with the panel split beside it unless
-- PANEL=0) and a Tests window running the caller's $SHELL, kept open, not focused.
local function open_session(cfg, made, name, wt, branch, prompt, claude, values, server, brief, model, advisor)
  local label = cfg.prefix .. name
  util.say("== Opening Rex session '" .. label .. "'")
  local panel_bin, panel_missing
  if cfg.panel ~= "0" then
    panel_bin = util.which("agent-panel")
    panel_missing = panel_bin == nil
  end
  -- Setup's values first, so the AGENT_SESSION_* variables win over a value of the same name.
  local agent = { "/usr/bin/env", util.claude_config_env() }
  for _, kv in ipairs(values and values.vars or {}) do agent[#agent + 1] = kv[1] .. "=" .. kv[2] end
  for _, a in ipairs({ "AGENT_SESSION_NAME=" .. name, "AGENT_SESSION_INBOX=" .. cfg.inbox, claude }) do
    agent[#agent + 1] = a
  end
  if model then agent[#agent + 1] = "--model"; agent[#agent + 1] = model end
  if advisor then
    agent[#agent + 1] = "--settings"
    agent[#agent + 1] = '{"advisorModel":"' .. advisor .. '"}'
  end
  if prompt ~= "" then
    local vars = values and values.vars
    local preamble = brief and prompts.brief_preamble(cfg, wt, vars) or prompts.preamble(cfg, wt, branch, vars)
    agent[#agent + 1] = preamble .. "\n" .. prompt
  end
  local layout = { block = { flavor = panel.FLAVOR, label = rexids.CLAUDE_LABEL,
                           options = { command = util.wrap(cfg, agent), cwd = wt } } }
  if panel_bin then layout = panel.beside(layout, panel_bin, wt, cfg.panel_args) end
  util.journal("label", label)
  local s, err = rex.call("session.create", { label = label,
                                               initial_windows = { { window_label = "Agent", layout = layout } } })
  if not s then util.die("couldn't open Rex session '" .. label .. "': " .. tostring(err)) end
  local sid = s.session_id
  made.sid = sid
  util.journal("sid", sid)
  local ok, aerr = rexids.attach(sid)
  if not ok then util.die("couldn't attach to Rex session " .. sid .. ": " .. tostring(aerr)) end
  rexids.save(wt, sid)
  -- Only a restored agent needs it (the launch env carries the inbox), so a failed write warns.
  local iok, ierr = rexids.save_inbox(wt, cfg.inbox)
  if not iok then
    util.warn("warning: couldn't save the inbox path in " .. wt .. "'s git dir"
              .. (ierr and (": " .. ierr) or "") .. "; if Rex restores this agent, it won't report")
  end
  local shell = util.getenv("SHELL")
  if not shell then util.die("SHELL is not set") end
  -- Tests and Server get setup's values too (none: the command is just the shell, as before).
  local shell_cmd = { shell }
  if values and #values.vars > 0 then
    shell_cmd = { "/usr/bin/env" }
    for _, w in ipairs(hooks.value_words(values)) do shell_cmd[#shell_cmd + 1] = w end
    shell_cmd[#shell_cmd + 1] = shell
  end
  local w, werr = rex.call("session.new_window", {
    session_id = sid, window_label = "Tests", focus = false,
    layout = { block = { flavor = panel.FLAVOR, options = { command = util.wrap(cfg, shell_cmd), cwd = wt,
                                                       exit = { on_completion = false } } } },
  })
  if not w then util.die("couldn't open the Tests tab: " .. tostring(werr)) end
  if server then
    local cmd = hooks.command(cfg, "server", server, values and hooks.value_words(values) or nil)
    local sw, swerr = rex.call("session.new_window", {
      session_id = sid, window_label = "Server", focus = false,
      layout = { block = { flavor = panel.FLAVOR, options = { command = cmd, cwd = wt,
                                                         exit = { on_completion = false } } } },
    })
    if not sw then util.die("couldn't open the Server tab: " .. tostring(swerr)) end
  end
  if panel_missing then util.warn("agent-panel not on PATH, skipping the panel") end
  return sid
end

-- Before the session opens: make the empty values file, then run setup (if there is one) and read
-- back what it saved. The journal gets, before setup starts, the values file and the full teardown
-- command (one `teardown_arg` line per word), then `setup`: a signal from there on has the launcher
-- stop setup's processes and run teardown before it removes the worktree. A failed setup leaves
-- with its exit status, into the rollback (which runs teardown). Returns the values, or nil when
-- there is no setup.
local function run_setup(cfg, made, name, wt, branch, server, brief)
  local ctx = { name = name, wt = wt, branch = branch, mode = brief and "brief" or "agent", server = server,
                values_file = hooks.values_path(wt) }
  -- How `new` launched, for `done`'s teardown (same AGENT_SESSION_MODE/SERVER as setup got).
  local lok, lerr = hooks.write_launch(wt, ctx)
  if not lok then util.die("can't write the launch record for " .. wt .. ": " .. tostring(lerr)) end
  local f, ferr = io.open(ctx.values_file, "wb")
  if not f then util.die("can't create " .. ctx.values_file .. ": " .. tostring(ferr)) end
  f:close()
  if not cfg.hooks.setup then return nil end
  util.journal("values", ctx.values_file)
  if cfg.hooks.teardown then
    local words = hooks.command(cfg, "teardown", ctx)
    for _, w in ipairs(words) do
      if w:find("\n", 1, true) then util.die("can't run .agent-session hooks with a newline in: " .. w) end
    end
    for _, w in ipairs(words) do util.journal("teardown_arg", w) end
  end
  util.journal("setup")
  made.setup = ctx
  util.say("== Running .agent-session/setup")
  local ok, code, err = hooks.run(cfg, "setup", ctx, {
    group = true, started = function(pid) util.journal("setup_pid", tostring(pid)) end })
  util.journal("setup_exited")
  if not ok then
    util.warn(".agent-session/setup failed (" .. (err and err or ("exit " .. code)) .. ")")
    util.exit(code)
  end
  local values = hooks.read_values(wt)
  for _, line in ipairs(values.bad) do
    util.warn("warning: ignoring a line setup wrote to agent-session-values: " .. line)
  end
  return values
end

function M.new(args, cfg, usage)
  local argv = args.argv
  local name = argv[2]
  if name == nil or name == "" then usage() end
  local branch, prompt = "", ""
  local server, brief = false, false
  local model, advisor
  local i = 3
  while argv[i] ~= nil do
    local opt, val = argv[i], argv[i + 1]
    if opt == "--brief" then
      -- A flag, no value.
      brief = true
      i = i + 1
    elseif opt == "--server" then
      -- A flag, no value.
      if not cfg.hooks.server then usage() end
      server = true
      i = i + 1
    else
      if val == nil or (opt ~= "--branch" and opt ~= "--prompt" and opt ~= "--prompt-file"
                        and opt ~= "--model" and opt ~= "--advisor") then usage() end
      if opt == "--branch" then
        branch = val
      elseif opt == "--model" then
        config.check_model("--model", val)
        model = val
      elseif opt == "--advisor" then
        config.check_model("--advisor", val)
        advisor = val
      elseif opt == "--prompt" then
        prompt = val
      else
        -- Read once, whole: the file can be a pipe (/dev/stdin, <(...)), so nothing may peek at it.
        local text = util.read(val)
        if text == nil or text == "" then util.die("prompt file missing or empty: " .. val) end
        prompt = util.strip_newlines(text)
      end
      i = i + 2
    end
  end
  if brief and (branch ~= "" or server) then usage() end
  if brief and prompt == "" then util.die("--brief needs --prompt or --prompt-file") end
  M.valid_name(name)
  config.require_opt_in(cfg)
  hooks.warn_unusable(cfg)
  local claude = util.which("claude")
  if not claude then util.die("claude not found") end

  local wt = cfg.worktrees .. "/" .. name
  if util.test("-e", wt) then util.die(wt .. " already exists") end
  if rexids.by_label(cfg.prefix .. name) then
    util.die("a Rex session named '" .. cfg.prefix .. name .. "' already exists")
  end

  util.say("== Creating worktree " .. wt)
  -- What an interrupted `new` leaves for the launcher to undo (see util.journal): the worktree
  -- path before it exists (the checks above found nothing there), the branch only once
  -- `worktree add -b` has made it, so a user's own branch is never on the list.
  util.journal("root", cfg.root)
  util.journal("wt", wt)
  util.must({ "mkdir", "-p", cfg.worktrees })
  local made = { wt = wt }
  -- The local base branch can lag origin (someone else pushed), so fetch first and fail rather
  -- than start from a stale one.
  if brief then
    -- Detached at origin/<base>: no branch, so nothing is journalled as one and none is ever deleted.
    util.must({ "git", "-C", cfg.root, "fetch", "--quiet", "origin", cfg.base })
    util.must({ "git", "-C", cfg.root, "worktree", "add", "--quiet", "--detach", wt, "origin/" .. cfg.base })
  elseif branch ~= "" then
    util.run({ "git", "-C", cfg.root, "fetch", "--quiet", "origin", branch }, { stdout = false, stderr = false })
    util.must({ "git", "-C", cfg.root, "worktree", "add", "--quiet", wt, branch })
  else
    branch = "agent/" .. name
    util.must({ "git", "-C", cfg.root, "fetch", "--quiet", "origin", cfg.base })
    -- --no-track: otherwise the branch's upstream becomes origin/<base> and a bare push goes there.
    util.must({ "git", "-C", cfg.root, "worktree", "add", "--quiet", "--no-track", "-b", branch, wt,
                "origin/" .. cfg.base })
    made.branch = branch
    util.journal("branch", branch)
  end

  local sid, values
  local ok, err = pcall(function()
    util.say("== Copying git-ignored files")
    for _, f in ipairs(cfg.copy_files) do
      if util.test("-f", cfg.root .. "/" .. f) then
        -- cp, not a Lua copy: it keeps the file's mode (a read-only .env stays read-only).
        util.must({ "mkdir", "-p", util.dirname(wt .. "/" .. f) })
        util.must({ "cp", cfg.root .. "/" .. f, wt .. "/" .. f })
      else
        util.warn("warning: " .. f .. " not found in " .. cfg.root .. ", not copied")
      end
    end
    local direnv = util.which("direnv")
    if direnv then util.run({ direnv, "allow", wt }, { stdout = false, stderr = false }) end
    if next(cfg.hooks) then values = run_setup(cfg, made, name, wt, branch, server, brief) end
    sid = open_session(cfg, made, name, wt, branch, prompt, claude, values,
                       server and { name = name, wt = wt, branch = branch, mode = "agent", server = true,
                                    values_file = hooks.values_path(wt) },
                       brief, model, advisor)
  end)
  if not ok then rollback(cfg, made, err) end
  -- Set up: from here a signal (say while the summary prints) must undo nothing, so tell the
  -- launcher before printing anything more.
  util.journal("finished")

  io.stdout:write("\n",
    "Ready.\n",
    "  worktree:  ", wt, "\n",
    "  branch:    ", brief and ("none (detached at origin/" .. cfg.base .. ", read-only brief)") or branch, "\n")
  for _, r in ipairs(values and values.ready or {}) do
    io.stdout:write(string.format("  %-11s%s\n", r[1] .. ":", r[2]))
  end
  io.stdout:write(
    "  rex:       ", sid, " (", cfg.prefix, name, ")\n",
    "Tear down with: agent-session done ", name, "\n")
  return 0
end

function M.done(args, cfg, usage)
  local name = args.argv[2]
  if name == nil or name == "" then usage() end
  local force = args.argv[3] == "--force"
  M.valid_name(name)
  local wt = cfg.worktrees .. "/" .. name
  if not util.test("-d", wt) then util.die("no worktree at " .. wt) end

  if not force then config.require_opt_in(cfg) end
  local branch = util.strip_newlines(util.must_output({ "git", "-C", wt, "branch", "--show-current" }))
  if not force then
    local status = util.must_output({ "git", "-C", wt, "status", "--porcelain" })
    if util.strip_newlines(status) ~= "" then
      util.die(wt .. " has uncommitted changes (use --force to discard)")
    end
    -- A brief's detached checkout has no branch, so there is nothing to be merged.
    local unmerged = ""
    if branch ~= "" then
      unmerged = util.strip_newlines(util.must_output({ "git", "-C", cfg.root, "log", "--oneline",
                                                        cfg.base .. ".." .. branch }))
    end
    if unmerged ~= "" then
      util.die(branch .. " has commits that aren't merged into " .. cfg.base .. " (use --force to abandon):\n"
               .. unmerged)
    end
  end

  local sid = rexids.agent_sid(cfg, name)
  if sid then
    util.say("== Closing Rex session " .. sid)
    local ok, err = rexids.destroy(sid)
    if not ok then
      io.stderr:write(err, "\n")
      io.stderr:flush()
    end
  end

  if cfg.hooks.teardown then
    if cfg.run_hooks then
      util.say("== Running .agent-session/teardown")
      local launch = hooks.read_launch(wt)
      hooks.teardown(cfg, { name = name, wt = wt, branch = branch, mode = launch.mode, server = launch.server,
                            values_file = hooks.values_path(wt) })
    else
      util.warn("warning: skipping .agent-session/teardown (not allowed: agent-session.runHooks isn't true)")
    end
  end

  util.say("== Removing worktree")
  util.must({ "git", "-C", cfg.root, "worktree", "remove", "--force", wt })
  util.must({ "git", "-C", cfg.root, "worktree", "prune" })
  if branch ~= "" and branch ~= cfg.base then
    local merged = util.sh({ "git", "-C", cfg.root, "merge-base", "--is-ancestor", branch, cfg.base }).ok
      and util.sh({ "git", "-C", cfg.root, "branch", "-D", branch }).ok
    if merged then
      util.say("== Deleted merged branch " .. branch)
    else
      util.say("== Kept branch " .. branch .. " (not merged into " .. cfg.base .. ")")
    end
  end
  return 0
end

return M
