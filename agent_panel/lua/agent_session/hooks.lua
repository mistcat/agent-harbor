-- The per-repo hooks (.agent-session/setup and teardown in the main checkout, never a worktree's
-- copy) and the values file they share. A hook runs through LAUNCH_WRAPPER, with cwd = the worktree
-- and the AGENT_SESSION_* variables (M.env) in its environment; teardown also gets each saved value.
--
-- Values file (<git dir of the worktree>/agent-session-values, made empty before setup runs, so a
-- setup cut short leaves what it wrote for the teardown): `KEY=VALUE` lines (KEY ^[A-Z][A-Z0-9_]*$)
-- and `ready <label>=<text>` lines for the Ready. block. Anything else is ignored.
local util = require("agent_session.util")

local M = {}

-- The variables every hook gets, as "K=V" words for /usr/bin/env.
-- ctx = { name, wt, branch, mode ("agent"|"brief"), server (true: --server), values_file }.
function M.env(cfg, ctx)
  return {
    "AGENT_SESSION_NAME=" .. ctx.name,
    "AGENT_SESSION_ROOT=" .. cfg.root,
    "AGENT_SESSION_WORKTREE=" .. ctx.wt,
    "AGENT_SESSION_BRANCH=" .. (ctx.branch or ""),
    "AGENT_SESSION_MODE=" .. (ctx.mode or "agent"),
    "AGENT_SESSION_SERVER=" .. ((ctx.server and ctx.server ~= "0") and "1" or "0"),
    "AGENT_SESSION_VALUES=" .. ctx.values_file,
  }
end

-- The command that runs hook `which`, in the two parts around its values slot: pre is
-- {[wrapper...], /usr/bin/env}, post is {env..., <hook>}. `new` journals them as they are, and the
-- launcher's replay puts the saved values between them, as M.command does.
function M.command_parts(cfg, which, ctx)
  local post = M.env(cfg, ctx)
  post[#post + 1] = cfg.hooks[which]
  return util.wrap(cfg, { "/usr/bin/env" }), post
end

-- The command that runs hook `which`: {[wrapper...], /usr/bin/env, [values...], env..., <hook>}.
-- values ("K=V" words) come after the wrapper, so a value beats one the wrapper exports, and before
-- the AGENT_SESSION_* variables, so those win over a value of the same name.
function M.command(cfg, which, ctx, values)
  local pre, post = M.command_parts(cfg, which, ctx)
  local argv = {}
  for _, w in ipairs(pre) do argv[#argv + 1] = w end
  for _, kv in ipairs(values or {}) do argv[#argv + 1] = kv end
  for _, w in ipairs(post) do argv[#argv + 1] = w end
  return argv
end

-- A file in a worktree's own git dir (gd when the caller has already looked it up), so it goes with
-- `worktree remove`. Dies when there is no git dir to find.
local function git_dir_path(wt, gd, name)
  gd = gd or util.git_dir(wt)
  if not gd then util.die("can't find the git dir of " .. wt) end
  return gd .. "/" .. name
end

-- The values file of a worktree.
function M.values_path(wt, gd)
  return git_dir_path(wt, gd, "agent-session-values")
end

-- How `new` launched this worktree, in its git dir: two lines, `mode=agent|brief` and `server=0|1`.
-- `done`'s teardown reads it to get the AGENT_SESSION_MODE/SERVER setup got.
function M.launch_path(wt, gd)
  return git_dir_path(wt, gd, "agent-session-launch")
end

function M.write_launch(wt, ctx, gd)
  return util.write_atomic(M.launch_path(wt, gd),
    "mode=" .. (ctx.mode or "agent") .. "\nserver=" .. ((ctx.server and ctx.server ~= "0") and "1" or "0") .. "\n")
end

-- { mode, server } from the launch record; agent / false when there is none (or it's unreadable).
function M.read_launch(wt, gd)
  local out = { mode = "agent", server = false }
  for line in util.lines(util.read(M.launch_path(wt, gd)) or "") do
    local k, v = line:match("^(%a+)=(.*)$")
    if k == "mode" and (v == "agent" or v == "brief") then out.mode = v end
    if k == "server" and v == "1" then out.server = true end
  end
  return out
end

-- A values file's text, parsed: { vars = {{key, val}...}, ready = {{label, text}...}, bad = {line...} }.
function M.parse_values(text)
  local out = { vars = {}, ready = {}, bad = {} }
  for line in util.lines(text or "") do
    local key, val = line:match("^([A-Z][A-Z0-9_]*)=(.*)$")
    local label, ready = line:match("^ready ([^=]+)=(.*)$")
    if key then
      out.vars[#out.vars + 1] = { key, val }
    elseif label then
      out.ready[#out.ready + 1] = { label, ready }
    elseif line ~= "" then
      out.bad[#out.bad + 1] = line
    end
  end
  return out
end

-- The values a worktree's setup saved (empty when there is no file).
function M.read_values(wt, gd)
  return M.parse_values(util.read(M.values_path(wt, gd)))
end

-- "K=V" words for parsed values ({vars = {{key, val}...}}).
function M.value_words(values)
  local words = {}
  for _, kv in ipairs(values.vars) do words[#words + 1] = kv[1] .. "=" .. kv[2] end
  return words
end

-- A job-control shell that runs its arguments as a background job, so the hook and everything it
-- starts share a process group of their own, then waits for it and exits with its status. A
-- signalled `rex do` TERMs only the command it started (this shell), and the hook's children, re-
-- parented to launchd, can't be found from that pid any more; the group still can, so the shell
-- appends "setup_pgid <pgid>" to the launcher's journal ($1, if not empty) for the launcher to TERM.
-- (/bin/bash, not /bin/sh, which may be a shell without job control; `set +m` once the job has
-- started, or bash reports it "Done" on stderr.)
local GROUP_SH = 'j=$1; shift; set -m; "$@" & p=$!; set +m; [ -z "$j" ] || echo "setup_pgid $p" >>"$j"; wait "$p"'

-- Run hook `which` and wait for it, its output passed on as it comes (stdout to ours, or to our
-- stderr with opts.to_stderr). Teardown gets the saved values too. opts.started(pid) is called once
-- it runs. opts.group: run it in a process group of its own, journalled as above (setup does).
-- Returns ok, exit status (127 and a reason when it couldn't start).
function M.run(cfg, which, ctx, opts)
  opts = opts or {}
  local values = which == "teardown" and M.value_words(M.parse_values(util.read(ctx.values_file))) or nil
  local out = opts.to_stderr and io.stderr or io.stdout
  local argv = M.command(cfg, which, ctx, values)
  if opts.group then
    local sh = { "/bin/bash", "-c", GROUP_SH, "agent-session-" .. which, (util.args and util.args.journal) or "" }
    for _, a in ipairs(argv) do sh[#sh + 1] = a end
    argv = sh
  end
  local h, err = rex.exec.start(argv, {
    cwd = ctx.wt,
    stdout = function(s) out:write(s); out:flush() end,
    stderr = function(s) io.stderr:write(s); io.stderr:flush() end,
  })
  if not h then return false, 127, tostring(err) end
  if opts.started then opts.started(h.pid) end
  local r, werr = h:wait()
  if not r then return false, 1, tostring(werr) end
  local code = util.status({ ok = r.ok, code = r.code, signal = r.signal })
  return code == 0, code
end

-- Run teardown, never fatally: a failure is a warning.
function M.teardown(cfg, ctx, opts)
  local ok, code, err = M.run(cfg, "teardown", ctx, opts)
  if not ok then
    util.warn("warning: .agent-session/teardown failed (" .. (err and err or ("exit " .. code)) .. ")")
  end
  return ok
end

-- Teardown that never stops the caller, even when it can't be built or started (a LAUNCH_WRAPPER
-- gone from PATH, no git dir to find): ctx_fn() makes the ctx inside the guard, and any error is
-- a warning. `done` and the rollback carry on either way.
function M.teardown_guarded(cfg, ctx_fn, opts)
  local ok, err = pcall(function() M.teardown(cfg, ctx_fn(), opts) end)
  if not ok then
    util.warn("warning: .agent-session/teardown failed: " .. (util.die_message(err) or tostring(err)))
  end
end

-- A setup/teardown/server file that isn't usable (not executable, a symlink, not a regular file)
-- is ignored, with a warning so it isn't silently skipped.
function M.warn_unusable(cfg)
  for _, name in ipairs({ "setup", "teardown", "server" }) do
    local path = cfg.config_dir .. "/" .. name
    if not cfg.hooks[name] and (util.test("-e", path) or util.test("-L", path)) then
      util.warn("warning: .agent-session/" .. name .. " isn't an executable regular file; ignoring it")
    end
  end
end

return M
