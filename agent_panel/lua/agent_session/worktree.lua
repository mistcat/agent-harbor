-- `new` and `done`: an agent's worktree, branch and Rex session, made and torn down. Same steps,
-- output and refusals as cmd_new/cmd_done in the bash agent-session they replace.
local util = require("agent_session.util")
local config = require("agent_session.config")
local rexids = require("agent_session.rexids")
local prompts = require("agent_session.prompts")
local panel = require("agent_session.panel")
local hooks = require("agent_session.hooks")
local appclient = require("agent_session.appclient")

local M = {}

local function is_valid_name(name)
  return name:match("^[a-z0-9][a-z0-9%-]*$") ~= nil and #name <= 41
end

function M.valid_name(name)
  if not is_valid_name(name) then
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
    hooks.teardown_guarded(cfg, function() return made.setup end, { to_stderr = true })
  end
  -- Three tries, as `done` gives it: something can still be writing into the folder.
  for try = 1, 3 do
    local r = util.run({ "git", "-C", cfg.root, "worktree", "remove", "--force", made.wt })
    if r.ok or not util.test("-e", made.wt) or try == 3 then
      io.stdout:write(r.stdout)
      io.stderr:write(r.stderr)
      break
    end
    util.run({ "sleep", "1" })
  end
  if made.branch then
    util.run({ "git", "-C", cfg.root, "branch", "-D", made.branch }, { stdout = false, stderr = false })
  end
  util.exit(code)
end

-- The worktree's Rex session: Agent window (Claude, with the panel split beside it unless
-- PANEL=0) and, unless TESTS_TAB=0, a Tests window running the caller's $SHELL, kept open, not focused.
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
    local preamble = brief and prompts.brief_preamble(cfg, wt, vars, brief) or prompts.preamble(cfg, wt, branch, vars)
    agent[#agent + 1] = preamble .. "\n" .. prompt
  end
  local layout = { block = { flavor = panel.FLAVOR, label = rexids.CLAUDE_LABEL,
                           options = { command = util.wrap(cfg, agent), cwd = wt } } }
  if panel_bin then layout = panel.beside(layout, panel_bin, wt, cfg.panel_args) end
  -- The replay kills a journalled label when no ID made it to the journal. A bare label (PREFIX=)
  -- is global and may be another repo's session, so only the ID is journalled then.
  if cfg.prefix ~= "" then util.journal("label", label) end
  local s, err = rex.call("session.create", { label = label,
                                               initial_windows = { { window_label = "Agent", layout = layout } } })
  if not s then util.die("couldn't open Rex session '" .. label .. "': " .. tostring(err)) end
  local sid = s.session_id
  made.sid = sid
  util.journal("sid", sid)
  local ok, aerr = rexids.attach(sid)
  if not ok then util.die("couldn't attach to Rex session " .. sid .. ": " .. tostring(aerr)) end
  rexids.save(wt, sid)
  rexids.remember_block(wt, sid)  -- Claude's block ID, so a renamed block is still found
  if cfg.tests_tab == "1" then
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
  end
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
-- back what it saved. The journal gets, before setup starts, the values file and the teardown
-- command in its two parts around the values slot (hooks.command_parts: one `teardown_pre` line per
-- word of the wrapper and /usr/bin/env, one `teardown_post` per word after), then `setup`: a signal from there on has the launcher
-- stop setup's processes and run teardown before it removes the worktree. A failed setup leaves
-- with its exit status, into the rollback (which runs teardown). Returns the values, or nil when
-- there is no setup.
local function run_setup(cfg, made, name, wt, gd, branch, server, brief)
  local ctx = { name = name, wt = wt, branch = branch, mode = brief and "brief" or "agent", server = server,
                values_file = hooks.values_path(wt, gd) }
  -- How `new` launched, for `done`'s teardown (same AGENT_SESSION_MODE/SERVER as setup got).
  local lok, lerr = hooks.write_launch(wt, ctx, gd)
  if not lok then util.die("can't write the launch record for " .. wt .. ": " .. tostring(lerr)) end
  local f, ferr = io.open(ctx.values_file, "wb")
  if not f then util.die("can't create " .. ctx.values_file .. ": " .. tostring(ferr)) end
  f:close()
  if not cfg.hooks.setup then return nil end
  util.journal("values", ctx.values_file)
  if cfg.hooks.teardown then
    local pre, post = hooks.command_parts(cfg, "teardown", ctx)
    for _, part in ipairs({ pre, post }) do
      for _, w in ipairs(part) do
        if w:find("\n", 1, true) then util.die("can't run .agent-session hooks with a newline in: " .. w) end
      end
    end
    for _, w in ipairs(pre) do util.journal("teardown_pre", w) end
    for _, w in ipairs(post) do util.journal("teardown_post", w) end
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
  local values = hooks.read_values(wt, gd)
  for _, line in ipairs(values.bad) do
    util.warn("warning: ignoring a line setup wrote to agent-session-values: " .. line)
  end
  return values
end

-- Where `new` starts an agent (after the fetch): the local base when it is strictly ahead of
-- origin/<base> (agent branches merge locally and are pushed later, so origin lags), else
-- origin/<base> (local behind, diverged, equal or missing, so a stale checkout never wins).
-- MERGE_TARGET=origin repos merge through PRs, so they always start from origin. Says which.
-- Returns the commit to check out (the one measured, by SHA: a tag named like the base, or a
-- base that moves meanwhile, can't change it) and the ref's name for the summary and preamble.
local function start_ref(cfg)
  local remote = "origin/" .. cfg.base
  local function sha(ref)
    local r = util.run({ "git", "-C", cfg.root, "rev-parse", "--verify", "--quiet", ref .. "^{commit}" },
                       { stderr = false })
    local id = r.ok and util.strip_newlines(r.stdout) or ""
    if id == "" then return nil end
    return id
  end
  -- What the fetch just brought: with a narrow fetch refspec only FETCH_HEAD moves, and a stale
  -- origin/<base> could make the local base look ahead. The remote ref when FETCH_HEAD is missing.
  local theirs = sha("FETCH_HEAD") or sha("refs/remotes/" .. remote)
  if cfg.merge_target ~= "origin" and theirs then
    local ours = sha("refs/heads/" .. cfg.base)
    if ours then
      local r = util.run({ "git", "-C", cfg.root, "rev-list", "--left-right", "--count", theirs .. "..." .. ours },
                         { stderr = false })
      local behind, ahead = r.stdout:match("^(%d+)%s+(%d+)")
      behind, ahead = tonumber(behind), tonumber(ahead)
      if r.ok and behind == 0 and ahead and ahead > 0 then
        util.say(string.format("== Starting from %s (%d commit%s ahead of %s)", cfg.base, ahead,
                               ahead == 1 and "" or "s", remote))
        return ours, cfg.base
      end
    end
  end
  util.say("== Starting from " .. remote)
  -- Fetched just before, so it exists; the name is used only if it somehow doesn't (git then says why).
  return theirs or remote, remote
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
  -- Precedence: the flag, then AGENT_SESSION_AGENT_MODEL/_ADVISOR, then the config, then Claude Code's default.
  local default_model, default_advisor = config.agent_models(cfg)
  model, advisor = model or default_model, advisor or default_advisor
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
  -- than start from a stale one; start_ref then picks origin/<base> or a local base that is ahead.
  local start, start_at
  if brief then
    -- Detached at the start ref: no branch, so nothing is journalled as one and none is ever deleted.
    util.must({ "git", "-C", cfg.root, "fetch", "--quiet", "origin", cfg.base })
    start_at, start = start_ref(cfg)
    util.must({ "git", "-C", cfg.root, "worktree", "add", "--quiet", "--detach", wt, start_at })
  elseif branch ~= "" then
    util.run({ "git", "-C", cfg.root, "fetch", "--quiet", "origin", branch }, { stdout = false, stderr = false })
    util.must({ "git", "-C", cfg.root, "worktree", "add", "--quiet", wt, branch })
  else
    branch = "agent/" .. name
    util.must({ "git", "-C", cfg.root, "fetch", "--quiet", "origin", cfg.base })
    start_at, start = start_ref(cfg)
    -- --no-track: otherwise the branch's upstream becomes origin/<base> and a bare push goes there.
    util.must({ "git", "-C", cfg.root, "worktree", "add", "--quiet", "--no-track", "-b", branch, wt, start_at })
    made.branch = branch
    util.journal("branch", branch)
  end

  local sid, values
  local ok, err = pcall(function()
    -- The made-by-agent-session marker, first: a `new` that dies from here on (even with no rollback)
    -- leaves a worktree `done --force` can finish. A restored agent's Stop hook reads it too.
    -- The worktree's git dir is looked up once, here, for every file `new` keeps in it.
    local gd = util.git_dir(wt)
    local iok, ierr = rexids.save_inbox(wt, cfg.inbox, gd)
    if not iok then
      util.die("can't save the inbox path in " .. wt .. "'s git dir" .. (ierr and (": " .. ierr) or ""))
    end
    util.say("== Copying git-ignored files")
    for _, f in ipairs(cfg.copy_files) do
      local rel = f:gsub("/+$", "")
      if rel ~= "" and util.test("-d", cfg.root .. "/" .. rel) then
        -- A folder is copied whole, contents and modes (cp -R src/. dst/ also takes dotfiles).
        util.must({ "mkdir", "-p", wt .. "/" .. rel })
        util.must({ "cp", "-R", cfg.root .. "/" .. rel .. "/.", wt .. "/" .. rel .. "/" })
      elseif util.test("-f", cfg.root .. "/" .. f) then
        -- cp, not a Lua copy: it keeps the file's mode (a read-only .env stays read-only).
        util.must({ "mkdir", "-p", util.dirname(wt .. "/" .. f) })
        util.must({ "cp", cfg.root .. "/" .. f, wt .. "/" .. f })
      else
        util.warn("warning: " .. f .. " not found in " .. cfg.root .. ", not copied")
      end
    end
    local direnv = util.which("direnv")
    if direnv then util.run({ direnv, "allow", wt }, { stdout = false, stderr = false }) end
    if next(cfg.hooks) then values = run_setup(cfg, made, name, wt, gd, branch, server, brief) end
    sid = open_session(cfg, made, name, wt, branch, prompt, claude, values,
                       server and { name = name, wt = wt, branch = branch, mode = "agent", server = true,
                                    values_file = hooks.values_path(wt, gd) },
                       brief and start, model, advisor)
  end)
  if not ok then rollback(cfg, made, err) end
  -- Set up: from here a signal (say while the summary prints) must undo nothing, so tell the
  -- launcher before printing anything more.
  util.journal("finished")

  io.stdout:write("\n",
    "Ready.\n",
    "  worktree:  ", wt, "\n",
    "  branch:    ", brief and ("none (detached at " .. start .. ", read-only brief)") or branch, "\n")
  for _, r in ipairs(values and values.ready or {}) do
    io.stdout:write(string.format("  %-11s%s\n", r[1] .. ":", r[2]))
  end
  io.stdout:write(
    "  rex:       ", sid, " (", cfg.prefix, name, ")\n",
    "Tear down with: agent-session done ", name, "\n")
  io.stdout:flush()
  -- Last, after the summary, with every tab open: fold the session away in the Rex app's sidebar
  -- (the panel's boats show what each agent is doing). Best effort, silent, about 2 s at most (appclient).
  if cfg.collapse_agents == "1" then appclient.session_action("session.collapse", sid) end
  return 0
end


-- The path checks before anything in a worktree folder is stopped or removed (cmrails'
-- assert_inside_worktrees): <worktrees>/<name> must be a valid agent name, not a symlink, resolve
-- to exactly <real worktrees>/<name>, and not be the main checkout. Returns the real path, or nil
-- and why not.
local function check_path(cfg, name)
  local path = cfg.worktrees .. "/" .. name
  if not is_valid_name(name) then return nil, "'" .. name .. "' isn't a valid agent name; not touching " .. path end
  if util.test("-L", path) then return nil, path .. " is a symlink; not touching it" end
  local real, worktrees_real = util.realpath(path), util.realpath(cfg.worktrees)
  if not real or not worktrees_real then return nil, "can't resolve " .. path .. "; not touching it" end
  if real ~= worktrees_real .. "/" .. name then
    return nil, path .. " resolves to " .. real .. ", outside " .. cfg.worktrees .. "; not touching it"
  end
  if real == util.realpath(cfg.root) then return nil, path .. " is the main checkout; not touching it" end
  return real
end

-- Whether `git worktree list` names the worktree (by its path or its real path); nil when the
-- listing fails.
local function git_lists(cfg, path, real)
  local list = util.worktree_list(cfg.root)
  if not list then return nil end
  for _, w in ipairs(list) do
    if w.path == real or w.path == path then return true end
  end
  return false
end

-- check_path, plus: git lists it as a worktree of this repo. Dies with why not; returns the real path.
function M.assert_inside(cfg, name)
  local path = cfg.worktrees .. "/" .. name
  local real, err = check_path(cfg, name)
  if not real then util.die(err) end
  if not git_lists(cfg, path, real) then util.die(path .. " isn't a worktree of " .. cfg.root .. "; not touching it") end
  return real
end

-- This `rex do` and every process above it (the launcher, the shell that ran it, ...), so `done`
-- never stops its caller: a child shell's $PPID is this process, then up through one process-table
-- snapshot. Empty when that can't be read.
local function ancestor_pids()
  local r = util.run({ "/bin/sh", "-c", 'echo "$PPID"; exec ps -A -o pid= -o ppid='}, { stderr = false })
  local keep = {}
  if not r.ok then return keep end
  local parent, pid = {}, nil
  for line in util.lines(r.stdout) do
    if pid == nil then
      pid = tonumber(line)
    else
      local p, pp = line:match("^%s*(%d+)%s+(%d+)")
      if p then parent[tonumber(p)] = tonumber(pp) end
    end
  end
  local n = 0
  while pid and pid > 0 and not keep[pid] and n < 1000 do
    keep[pid] = true
    pid = parent[pid]
    n = n + 1
  end
  return keep
end

local function proc_name(pid)
  local r = util.run({ "ps", "-o", "comm=", "-p", tostring(pid) }, { stderr = false })
  local comm = r.ok and util.strip_newlines(r.stdout) or ""
  if comm == "" then return "?" end
  return comm
end

-- The pids in list still running (a zombie, already exited, doesn't count).
local function alive(list)
  if #list == 0 then return {} end
  local ids = {}
  for i, pid in ipairs(list) do ids[i] = tostring(pid) end
  local r = util.run({ "ps", "-o", "pid=", "-o", "stat=", "-p", table.concat(ids, ",") }, { stderr = false })
  local running = {}
  for line in util.lines(r.stdout) do
    local p, stat = line:match("^%s*(%d+)%s+(%S+)")
    if p and stat:sub(1, 1) ~= "Z" then running[tonumber(p)] = true end
  end
  local out = {}
  for _, pid in ipairs(list) do
    if running[pid] then out[#out + 1] = pid end
  end
  return out
end

-- TERM every process whose working directory is the worktree or inside it, never this `rex do` or
-- its ancestors. Never KILL: a shell tab or an editor with unsaved buffers must not be force-killed,
-- so after about 2 s the survivors are named and left to the removal retries.
local function stop_processes(wt, real)
  local keep = ancestor_pids()
  -- Without our own place in the process tree, signalling could hit the caller: stop nothing.
  if next(keep) == nil then return end
  local r = util.run({ "lsof", "-a", "-d", "cwd", "-F", "pn" }, { stderr = false })
  local targets, seen, pid = {}, {}, nil
  for line in util.lines(r.stdout) do
    local tag, rest = line:sub(1, 1), line:sub(2)
    if tag == "p" then
      pid = tonumber(rest)
    elseif tag == "n" and pid and (rest == real or rest:sub(1, #real + 1) == real .. "/") then
      if not seen[pid] and not keep[pid] then
        seen[pid] = true
        targets[#targets + 1] = pid
      end
    end
  end
  table.sort(targets)
  local stopped = {}
  for _, p in ipairs(targets) do
    local comm = proc_name(p)
    if util.run({ "kill", "-TERM", tostring(p) }, { stdout = false, stderr = false }).ok then
      util.say("== Stopped process " .. p .. " (" .. comm .. ")")
      stopped[#stopped + 1] = p
    else
      util.say("   couldn't stop process " .. p .. " (" .. comm .. ")")
    end
  end
  for _ = 1, 10 do
    stopped = alive(stopped)
    if #stopped == 0 then return end
    util.run({ "sleep", "0.2" })
  end
  for _, p in ipairs(stopped) do
    util.say("   still running in " .. wt .. ": pid " .. p .. " (" .. proc_name(p) .. ")")
  end
end

-- Delete what's left of a worktree folder after git let go of it: only what check_path accepts,
-- and only once git no longer lists it.
local function remove_leftover(cfg, name, wt)
  if not (util.test("-e", wt) or util.test("-L", wt)) then return end
  local real, err = check_path(cfg, name)
  if not real then
    util.warn(err)
    return
  end
  local listed = git_lists(cfg, wt, real)
  if listed == nil then
    util.say("   couldn't list worktrees; leaving " .. wt)
    return
  elseif listed then
    util.say("   git still lists " .. wt .. " as a worktree; leaving it")
    return
  end
  for try = 1, 3 do
    if util.run({ "rm", "-r", "-f", "--", real }, { stdout = false, stderr = false }).ok then break end
    if try < 3 then util.run({ "sleep", "1" }) end
  end
  if util.test("-e", real) then return end
  util.say("== Deleted leftover folder " .. real)
end

function M.done(args, cfg, usage)
  local name = args.argv[2]
  if name == nil or name == "" then usage() end
  local force = args.argv[3] == "--force"
  M.valid_name(name)
  local wt = cfg.worktrees .. "/" .. name
  if not util.test("-d", wt) then util.die("no worktree at " .. wt) end
  local real = M.assert_inside(cfg, name)
  -- The worktree's git dir, looked up once for the marker and the teardown's files.
  local gd = util.git_dir(wt)
  if not rexids.made_by_us(wt, gd) then
    util.die(name .. " wasn't made by agent-session; not touching it (remove it with: git worktree remove "
             .. wt .. ")")
  end
  -- Commands run from the main checkout from here on: the caller may be inside the worktree, and
  -- nothing can start in a folder that has been deleted.
  util.args.cwd = cfg.root

  if not force then config.require_opt_in(cfg) end
  local branch = util.strip_newlines(util.must_output({ "git", "-C", wt, "branch", "--show-current" }))
  local origin_mode = cfg.merge_target == "origin"
  if origin_mode then
    -- Branches merge through GitHub, which local trunk can lag; offline, use the last-known origin.
    if not util.run({ "git", "-C", cfg.root, "fetch", "--quiet", "origin", cfg.base }).ok then
      util.say("   (couldn't fetch origin/" .. cfg.base .. "; using the last-known one)")
    end
  end
  if not force then
    local status = util.must_output({ "git", "-C", wt, "status", "--porcelain" })
    if util.strip_newlines(status) ~= "" then
      util.die(wt .. " has uncommitted changes (use --force to discard)")
    end
    if branch ~= "" and origin_mode then
      local range = "origin/" .. cfg.base .. "..HEAD"
      if util.run({ "git", "-C", wt, "rev-parse", "--abbrev-ref", "@{u}" }).ok then range = "@{u}..HEAD" end
      local unpushed = util.strip_newlines(util.must_output({ "git", "-C", wt, "log", "--oneline", range }))
      if unpushed ~= "" then
        util.die(branch .. " has commits that aren't pushed or merged (use --force to abandon):\n" .. unpushed)
      end
    elseif branch ~= "" then
      local unmerged = util.strip_newlines(util.must_output({ "git", "-C", cfg.root, "log", "--oneline",
                                                              cfg.base .. ".." .. branch }))
      if unmerged ~= "" then
        util.die(branch .. " has commits that aren't merged into " .. cfg.base .. " (use --force to abandon):\n"
                 .. unmerged)
      end
    else
      -- A detached HEAD (a brief's checkout) has no branch to keep its commits once the worktree goes.
      -- Checked against the merge target: the local base, or origin/<base> (fetched above). A ref
      -- that doesn't exist (a repo with no origin) is a clean refusal, never git's own fatal. In
      -- local mode a commit on origin/<base> (when there is one) isn't lost either: a brief starts
      -- there unless the local base is ahead of it, and the local base can lag it.
      local function exists(ref)
        return util.run({ "git", "-C", wt, "rev-parse", "--verify", "--quiet", ref },
                        { stdout = false, stderr = false }).ok
      end
      local ref = origin_mode and ("origin/" .. cfg.base) or cfg.base
      if not exists(ref) then
        util.die(wt .. " is detached and " .. ref .. " doesn't exist to check it against (use --force to abandon)")
      end
      local log = { "git", "-C", wt, "log", "--oneline", ref .. "..HEAD" }
      if not origin_mode and exists("origin/" .. cfg.base) then
        log[#log + 1] = "--not"
        log[#log + 1] = "origin/" .. cfg.base
      end
      local lost = util.strip_newlines(util.must_output(log))
      if lost ~= "" then
        util.die(wt .. " has commits on a detached HEAD that would be lost (use --force to abandon):\n" .. lost)
      end
    end
  end

  -- With no saved ID and PREFIX= agent_sid finds nothing: a bare label is global, so a session
  -- holding it may be another repo's. Say so when one does, and close nothing.
  local sid = rexids.agent_sid(cfg, name)
  if not sid and cfg.prefix == "" and rexids.saved(wt) == nil and rexids.by_label(name) then
    util.warn("no saved Rex ID for " .. name .. "; not closing session '" .. name
              .. "' (close it by hand if it is this agent's)")
  end
  if sid then
    util.say("== Closing Rex session " .. sid)
    local ok, err = rexids.destroy(sid)
    if not ok then
      io.stderr:write(err, "\n")
      io.stderr:flush()
    end
  end

  -- Stop the worktree's processes before teardown: one still running (a `bin/test`) could recreate
  -- what teardown drops. Teardown still needs the worktree, so removal comes after. A failure here
  -- must not stop a later step: teardown, the prune and the branch step always run.
  local sok, serr = pcall(stop_processes, wt, real)
  if not sok then util.warn("warning: couldn't stop the worktree's processes: " .. tostring(serr)) end

  hooks.warn_unusable(cfg)
  if cfg.hooks.teardown then
    if cfg.run_hooks then
      util.say("== Running .agent-session/teardown")
      hooks.teardown_guarded(cfg, function()
        local launch = hooks.read_launch(wt, gd)
        return { name = name, wt = wt, branch = branch, mode = launch.mode, server = launch.server,
                 values_file = hooks.values_path(wt, gd) }
      end)
    else
      util.warn("warning: skipping .agent-session/teardown (not allowed: agent-session.runHooks isn't true)")
    end
  end

  util.say("== Removing worktree")
  for try = 1, 3 do
    local r = util.run({ "git", "-C", cfg.root, "worktree", "remove", "--force", wt }, { stderr = false })
    io.stdout:write(r.stdout)
    if r.ok or not util.test("-e", wt) then break end
    util.say("   (git worktree remove failed, try " .. try .. " of 3)")
    if try < 3 then util.run({ "sleep", "1" }) end
  end
  local function prune()
    io.stdout:write(util.sh({ "git", "-C", cfg.root, "worktree", "prune" }).stdout)
    io.stdout:flush()
  end
  prune()
  -- Its blocked episode is over: the inbox follower's marker goes (feat-9: markers are removed only when a read
  -- shows the agent unblocked, or here), with its report claims, so a missing ship never ends an episode.
  pcall(function()
    os.remove(cfg.state .. "/blocked/" .. name)
    local claims = cfg.state .. "/blocked/claims"
    if util.test("-d", claims) then
      for f in util.lines(util.sh({ "ls", "-A", claims }).stdout or "") do
        if f:sub(1, #name + 1) == name .. "@" then os.remove(claims .. "/" .. f) end
      end
    end
  end)
  local lok, lerr = pcall(remove_leftover, cfg, name, wt)
  if not lok then util.warn("warning: couldn't delete the leftover folder: " .. tostring(lerr)) end
  prune()
  if branch ~= "" and branch ~= cfg.base then
    local target = origin_mode and ("origin/" .. cfg.base) or cfg.base
    -- The tip and whether the branch holds work of its own, read before it is deleted, for the queue.
    local tip, worked = util.branch_work(cfg.root, branch)
    local merged = util.sh({ "git", "-C", cfg.root, "merge-base", "--is-ancestor", branch, target }).ok
      and util.sh({ "git", "-C", cfg.root, "branch", "-D", branch }).ok
    if merged then
      util.say("== Deleted merged branch " .. branch)
      if tip and worked then
        pcall(function() require("agent_session.queue").mark_merged(cfg, name, tip) end)
      end
    else
      util.say("== Kept branch " .. branch .. " (not merged into " .. target .. ")")
    end
  end
  if util.test("-e", wt) then
    util.warn("WARNING: " .. wt .. " is still on disk; delete it by hand (rm -r -f -- '" .. wt .. "')")
    return 1
  end
  return 0
end

return M
