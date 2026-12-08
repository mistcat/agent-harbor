-- Shared helpers for the agent-session Lua scripts (run by `rex do`, Lua 5.1).
--
-- Errors: util.die raises a Die error that util.main turns into "<prog>: <msg>" on stderr and exit
-- 1, so a caller can pcall a step, clean up, and re-raise. Any other error is reported the same way
-- on one line, never as a traceback.
--
-- Pure helpers (no rex calls): die/warn/exit objects, getenv, read, is_file, write_atomic, lines,
-- dirname/basename, strip_newlines. util.run and util.repo_root call rex.exec.
local M = {}

M.prog = "agent-session"

-- The launcher's JSON: { argv = {...}, cwd = "<PWD>", env = { NAME = value, ... }, bin_dir = "..." }.
-- util.main fills it from rex.args; tests set it directly.
M.args = { argv = {}, env = {} }

local Die = {}
local Exit = {}

function M.die(msg)
  error(setmetatable({ msg = msg }, Die), 0)
end

-- Leave with this exit code, after whatever was printed (usage is printed, then exit 1).
function M.exit(code)
  error(setmetatable({ code = code }, Exit), 0)
end

function M.is_die(err)
  return getmetatable(err) == Die
end

function M.die_message(err)
  if getmetatable(err) == Die then return err.msg end
  return nil
end

function M.warn(msg)
  io.stderr:write(M.prog, ": ", msg, "\n")
end

-- An environment value from the launcher, with "" counting as unset (as `${VAR:-default}` does).
function M.getenv(name)
  local v = M.args.env and M.args.env[name]
  if v == nil or v == "" then return nil end
  return v
end

-- `CLAUDE_CONFIG_DIR=<dir>` for an `env` argv: the caller's value, else ~/.claude. Rex panes don't see
-- the caller's environment, so it goes on the command line.
function M.claude_config_env()
  local home = M.args.env.HOME or ""
  -- Kept as a local, never inlined into the concat: Rex's Lua miscompiles `"a" .. (x or (y .. z))`,
  -- giving "a" alone when x is set, so every pane got an empty CLAUDE_CONFIG_DIR and Claude
  -- couldn't save its login.
  local dir = M.getenv("CLAUDE_CONFIG_DIR") or (home .. "/.claude")
  return "CLAUDE_CONFIG_DIR=" .. dir
end

-- Report an error object on stderr and return the exit code for it. A die message is printed as
-- given (some, like done's list of unmerged commits, are meant to span lines); anything else is
-- a bug, said on one line.
function M.report(err)
  local mt = getmetatable(err)
  if mt == Exit then return err.code end
  local msg
  if mt == Die then
    msg = err.msg
  else
    msg = tostring(err):gsub("%s*\n%s*", " ")
  end
  io.stderr:write(M.prog, ": ", msg, "\n")
  return 1
end

-- One line in the launcher's journal (args.journal), opened, appended and closed each time so a
-- line is on disk the moment it is written. `new` records what it is about to make there; if
-- `rex do` is stopped by a signal (no Lua runs after one), the launcher reads the journal and rolls
-- back. Lines: "<key> <value>", or a bare key; a "finished" line means there is nothing to undo
-- (util.main writes it, and `new` writes it as soon as setup succeeds, before printing the
-- summary). Best effort: no journal, no record.
function M.journal(key, value)
  local path = M.args and M.args.journal
  if not path or path == "" then return end
  local f = io.open(path, "ab")
  if not f then return end
  f:write(key, value and (" " .. value) or "", "\n")
  f:close()
end

-- Run fn(args) and exit with its result (a number, or 0), or report its error. Either way the
-- journal gets "finished": Lua ended on its own, so the launcher has nothing to undo.
function M.main(fn)
  M.args = rex.args or {}
  M.args.argv = M.args.argv or {}
  M.args.env = M.args.env or {}
  local result
  local ok, err = xpcall(function() result = fn(M.args) end, function(e) return e end)
  local code = 0
  if not ok then
    code = M.report(err)
  elseif type(result) == "number" then
    code = result
  end
  M.journal("finished")
  io.stdout:flush()
  io.stderr:flush()
  os.exit(code)
end

-- rex.exec with cwd defaulting to the caller's directory. Never raises: a command that could not
-- start comes back as code 127 with the reason in stderr.
function M.run(argv, opts)
  local o = {}
  for k, v in pairs(opts or {}) do o[k] = v end
  if o.cwd == nil then o.cwd = M.args.cwd end
  local r, err = rex.exec(argv, o)
  if not r then
    return { ok = false, code = 127, stdout = "", stderr = tostring(err) }
  end
  return { ok = r.ok and true or false, code = r.code, signal = r.signal, timed_out = r.timed_out and true or false,
           stdout = r.stdout or "", stderr = r.stderr or "" }
end

local SIGNALS = { SIGHUP = 1, SIGINT = 2, SIGQUIT = 3, SIGKILL = 9, SIGUSR1 = 30, SIGUSR2 = 31, SIGPIPE = 13,
                  SIGALRM = 14, SIGTERM = 15 }  -- macOS numbers

-- A finished command's exit status as the shell reports it: its code, or 128+n when signal n
-- ended it; a failure is never 0.
function M.status(r)
  if r.code and r.code > 0 then return r.code end
  local n = r.signal and SIGNALS[r.signal]
  if n then return 128 + n end
  if r.ok then return 0 end
  return 1
end

-- A line on stdout, flushed (the `== …` progress lines go out as each step starts).
function M.say(line)
  io.stdout:write(line, "\n")
  io.stdout:flush()
end

-- util.run, with the command's stderr passed through to ours as it is (git's own messages, as
-- the bash showed them). The result's stdout is left to the caller.
function M.sh(argv, opts)
  local r = M.run(argv, opts)
  if r.stderr ~= "" then
    io.stderr:write(r.stderr)
    io.stderr:flush()
  end
  return r
end

-- A step that must work (bash's `set -e`): run it with its stdout and stderr passed through, and
-- on failure leave with its exit status.
function M.must(argv, opts)
  local r = M.sh(argv, opts)
  if r.stdout ~= "" then
    io.stdout:write(r.stdout)
    io.stdout:flush()
  end
  if not r.ok then M.exit(M.status(r)) end
  return r
end

-- `x="$(cmd)"` under `set -e`: the command's stdout, its stderr passed through, and on failure
-- leave with its exit status.
function M.must_output(argv, opts)
  local r = M.sh(argv, opts)
  if not r.ok then M.exit(M.status(r)) end
  return r.stdout
end

-- `test <flag> <path>` (-e, -f, -d: these follow symlinks, as bash's [[ ]] does).
function M.test(flag, path)
  return M.run({ "/bin/test", flag, path }, { stdout = false, stderr = false }).ok
end

-- `command -v <name>` on the caller's PATH, as an absolute path, or nil. Rex panes start with Rex's
-- own fresh environment, so the programs they run are found here and launched by full path.
-- (`rex.exec` children do inherit the caller's environment; PATH is passed explicitly anyway, from
-- the launcher's args.)
function M.which(name)
  local opts = { stderr = false }
  local path = M.args.env and M.args.env.PATH
  if path then opts.env = { PATH = path } end
  local r = M.run({ "/bin/sh", "-c", 'command -v "$1"', "sh", name }, opts)
  if not r.ok then return nil end
  local found = M.strip_newlines(r.stdout)
  if found == "" or found:find("\n", 1, true) then return nil end
  if found:sub(1, 1) ~= "/" then
    if not found:find("/", 1, true) then return nil end -- a builtin or function, not a program
    found = (M.args.cwd or ".") .. "/" .. found
  end
  return found
end

-- argv, started through cfg.launch_wrapper when the repo has one: {<abs wrapper program>, <its
-- args>..., argv...}. Every pane command goes through it, so the wrapper sees all of them. Dies when
-- the wrapper program isn't on PATH.
function M.wrap(cfg, argv)
  local wrapper = cfg.launch_wrapper
  if not wrapper or #wrapper == 0 then return argv end
  local prog = M.which(wrapper[1])
  if not prog then M.die("LAUNCH_WRAPPER program not found: " .. wrapper[1]) end
  local out = { prog }
  for i = 2, #wrapper do out[#out + 1] = wrapper[i] end
  for _, a in ipairs(argv) do out[#out + 1] = a end
  return out
end

-- A local branch's tip, or nil, and whether it holds work of its own: its reflog has an entry made by committing
-- on it (a subject starting "commit" or "cherry-pick"), and its tip is not an ancestor of where it was created (the
-- oldest reflog entry). Updating from the base (a fast-forward, a pull) is no work, and neither is work reset away.
-- The queue's reads and `done` both use this, so they agree on what "merged" can mean.
function M.branch_work(root, branch)
  local ref = "refs/heads/" .. branch
  local r = M.run({ "git", "-C", root, "rev-parse", "--verify", "-q", ref }, { stderr = false })
  local sha = r.ok and M.strip_newlines(r.stdout) or ""
  if sha == "" then return nil, false end
  local log = M.run({ "git", "-C", root, "reflog", "show", "--format=%H %gs", ref }, { stderr = false })
  local committed, created = false, nil
  for line in M.lines(log.ok and log.stdout or "") do
    local h, subject = line:match("^(%x+) ?(.*)$")
    if h then
      created = h
      if subject:match("^commit") or subject:match("^cherry%-pick") then committed = true end
    end
  end
  if not committed or not created then return sha, false end
  local back = M.run({ "git", "-C", root, "merge-base", "--is-ancestor", sha, created }, { stderr = false })
  return sha, not back.ok
end

-- A checkout's own git dir (a worktree's is private to it), absolute, or nil when git can't say.
function M.git_dir(checkout)
  local r = M.run({ "git", "-C", checkout, "rev-parse", "--absolute-git-dir" }, { stderr = false })
  if not r.ok then return nil end
  local dir = M.strip_newlines(r.stdout)
  if dir == "" then return nil end
  return dir
end

-- The main checkout of the repo the caller is in (first `git worktree list` entry), or nil.
function M.repo_root()
  local r = M.run({ "git", "worktree", "list", "--porcelain" }, { stderr = false })
  if not r.ok then return nil end
  local first = r.stdout:match("^([^\n]*)")
  local root = first and first:match("^worktree (.+)$")
  return root
end

-- A file's whole contents, or nil if it can't be read (missing, unreadable, a directory).
function M.read(path)
  local f = io.open(path, "rb")
  if not f then return nil end
  local text = f:read("*a")
  f:close()
  return text
end

-- A path's modification time in epoch seconds, or nil. BSD stat first; GNU stat reads `-f` as "filesystem"
-- and can exit 0 printing "?", so a result counts only when it is a number, else the GNU form is tried.
function M.mtime(path)
  local tries = { { "/usr/bin/stat", "-f", "%m", path }, { "stat", "-c", "%Y", path } }
  for _, argv in ipairs(tries) do
    local r = M.run(argv, { stderr = false })
    local out = r.ok and M.strip_newlines(r.stdout) or ""
    if out:match("^%d+$") then return tonumber(out) end
  end
  return nil
end

local function lock_stale(path, stale_s)
  local t = M.mtime(path)
  return t ~= nil and os.time() - t > stale_s
end

-- Clear the lock at dir if it is stale. Only one waiter does this at a time: it holds a second lock, dir.break, and
-- checks the lock's age again under it, so a lock another waiter took a moment ago is never removed. A breaker that
-- is itself stale (its waiter died) is removed, for the next pass.
local function break_stale(dir, stale_s)
  local breaker = dir .. ".break"
  if not M.run({ "mkdir", breaker }, { stderr = false }).ok then
    if lock_stale(breaker, stale_s) then M.run({ "rmdir", breaker }, { stderr = false }) end
    return
  end
  if lock_stale(dir, stale_s) then M.run({ "rm", "-rf", dir }, { stderr = false }) end
  M.run({ "rmdir", breaker }, { stderr = false })
end

-- Run fn holding the lock dir: a directory made with mkdir (atomic) holding its owner's token file. A caller waits
-- up to opts.wait_s for it (0: no wait), checking at most once a second whether it is older than opts.stale_s (by
-- its mtime) and, if so, clearing it (break_stale) and trying again at once; then it dies with opts.busy(dir).
-- Afterwards it removes its own token and then the directory, whether fn returned or died; that rmdir can't remove a
-- lock someone else holds now, since theirs has their token in it. The lock's parent directory must exist.
function M.with_lock(dir, opts, fn)
  local deadline = os.time() + opts.wait_s
  local checked = nil
  while not M.run({ "mkdir", dir }, { stderr = false }).ok do
    local now = os.time()
    local cleared = false
    if checked ~= now then
      checked = now
      if lock_stale(dir, opts.stale_s) then
        break_stale(dir, opts.stale_s)
        cleared = true  -- try mkdir again at once, even with no wait left
      end
    end
    if not cleared then
      if now >= deadline then M.die(opts.busy(dir)) end
      M.run({ "sleep", "0.1" })
    end
  end
  local token = dir .. "/" .. M.basename(M.tmp_name("owner"))
  M.write_atomic(token, "")
  local ok, result = pcall(fn)
  os.remove(token)
  M.run({ "rmdir", dir }, { stderr = false })
  if not ok then error(result, 0) end
  return result
end

-- `[[ -f path ]]`: a readable regular file (a directory opens but can't be read).
function M.is_file(path)
  local f = io.open(path, "rb")
  if not f then return false end
  local data, err = f:read(1)
  f:close()
  return data ~= nil or err == nil
end

local tmp_count = 0

-- A temp name beside path that no other write (in this process or another) picks: a per-process
-- counter, the time and CPU clock, and a fresh table's address (unique while it lives), with no
-- reliance on how math.random is seeded.
function M.tmp_name(path)
  tmp_count = tmp_count + 1
  local addr = tostring({}):match("0x(%x+)") or tostring({}):gsub("%W", "")
  return string.format("%s.tmp.%d.%d.%d.%s", path, os.time(), math.floor(os.clock() * 1000000), tmp_count, addr)
end

-- Write text to path through a temp file and a rename. Returns true, or nil and an error.
function M.write_atomic(path, text)
  local tmp = M.tmp_name(path)
  local f, err = io.open(tmp, "wb")
  if not f then return nil, err end
  local ok, werr = f:write(text)
  local cok, cerr = f:close()
  if not ok or not cok then
    os.remove(tmp)
    return nil, werr or cerr
  end
  local rok, rerr = os.rename(tmp, path)
  if not rok then
    os.remove(tmp)
    return nil, rerr
  end
  return true
end

-- Each line of text, as `while read -r line || [[ -n $line ]]` sees them: split on \n, a final line
-- without a newline included, no empty line after a final newline.
function M.lines(text)
  local list = {}
  local pos = 1
  local len = #text
  while pos <= len do
    local nl = text:find("\n", pos, true)
    if not nl then
      list[#list + 1] = text:sub(pos)
      break
    end
    list[#list + 1] = text:sub(pos, nl - 1)
    pos = nl + 1
  end
  local i = 0
  return function()
    i = i + 1
    return list[i]
  end
end

-- What `$(...)` does to output: drop every trailing newline.
function M.strip_newlines(s)
  return (s:gsub("\n+$", ""))
end

-- A directory's real path (`cd <path> && pwd -P`), or nil when it can't be resolved.
function M.realpath(path)
  local r = M.run({ "/bin/sh", "-c", 'cd "$1" 2>/dev/null && pwd -P', "sh", path }, { stderr = false })
  local real = r.ok and M.strip_newlines(r.stdout) or ""
  if real == "" then return nil end
  return real
end

-- The repo's worktrees, from `git -C <root> worktree list --porcelain` (the newline form: `-z` needs
-- git 2.36), in git's order, so the main checkout first: { path, branch, bare, prunable } each, branch
-- "" when detached. nil when the listing fails.
function M.worktree_list(root)
  local r = M.run({ "git", "-C", root, "worktree", "list", "--porcelain" }, { stderr = false })
  if not r.ok then return nil end
  local list, entry = {}, nil
  for line in M.lines(r.stdout) do
    local key, val = line:match("^(%S+) ?(.*)$")
    if key == "worktree" then
      entry = { path = val, branch = "" }
      list[#list + 1] = entry
    elseif entry and key == "branch" then
      entry.branch = (val:gsub("^refs/heads/", ""))
    elseif entry and (key == "bare" or key == "prunable") then
      entry[key] = true
    end
  end
  return list
end

function M.dirname(path)
  local p = path:gsub("/+$", "")
  if p == "" then return "/" end
  local d = p:match("^(.*)/[^/]*$")
  if d == nil then return "." end
  if d == "" then return "/" end
  return (d:gsub("/+$", ""))
end

function M.basename(path)
  local p = path:gsub("/+$", "")
  if p == "" then return "/" end
  return p:match("([^/]*)$")
end

-- JSON text for value, written here rather than with rex.json.encode, which leaves out nil fields
-- (consumers need an explicit null) and gives keys in no fixed order. nil is null; a table made by
-- util.json_object is an object with its keys in the order given; any other table is an array.
local Object = {}

-- An ordered JSON object from a list of { key, value } pairs (a nil value is null).
function M.json_object(pairs_list)
  return setmetatable(pairs_list, Object)
end

local function json_string(s)
  return '"' .. s:gsub('[%c"\\]', function(c)
    if c == '"' then return '\\"' end
    if c == "\\" then return "\\\\" end
    if c == "\n" then return "\\n" end
    if c == "\r" then return "\\r" end
    if c == "\t" then return "\\t" end
    return string.format("\\u%04x", c:byte())
  end) .. '"'
end

function M.json(value)
  local t = type(value)
  if value == nil then return "null" end
  if t == "boolean" then return tostring(value) end
  if t == "number" then
    if value == math.floor(value) and value > -2^53 and value < 2^53 then return string.format("%d", value) end
    return string.format("%.17g", value)
  end
  if t == "string" then return json_string(value) end
  if t ~= "table" then error("can't encode a " .. t .. " as JSON") end
  local parts = {}
  if getmetatable(value) == Object then
    for _, kv in ipairs(value) do parts[#parts + 1] = json_string(kv[1]) .. ":" .. M.json(kv[2]) end
    return "{" .. table.concat(parts, ",") .. "}"
  end
  for i = 1, #value do parts[i] = M.json(value[i]) end
  return "[" .. table.concat(parts, ",") .. "]"
end

-- The directory holding agent-session.lua (this file is in its agent_session/ subdirectory).
function M.lua_dir()
  local src = debug.getinfo(1, "S").source
  src = src:gsub("^@", "")
  return M.dirname(M.dirname(src))
end

return M
