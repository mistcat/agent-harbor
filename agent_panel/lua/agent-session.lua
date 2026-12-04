-- agent-session, run by the bin/agent-session launcher as
--   rex do <real path of this file> --args @<json>
-- with { argv, cwd, env, bin_dir } (see agent_session/util.lua). Usage text and subcommand dispatch
-- live here; the command surface is the one documented in bin/agent-session-legacy.
--
-- `inbox` is special: this script only loads the config and prints the resolved inbox path, and
-- the launcher then execs bin/agent-session-inbox with it, so Monitor's SIGTERM reaches bash (a
-- `rex do` script can't finish a report it is printing when signalled).
-- Loaded before util.main can report errors, so a broken install still gets one line, not Rex's
-- multi-line "Error: … module not found".
local function load(name)
  local ok, mod = pcall(require, name)
  if ok then return mod end
  io.stderr:write("agent-session: can't load ", name, ": ", (tostring(mod):gsub("%s*\n%s*", " ")), "\n")
  os.exit(1)
end

local util = load("agent_session.util")
local config = load("agent_session.config")

local USAGE = [[
agent-session new <name> [--branch <existing-branch>] [--prompt <text> | --prompt-file <path>]
agent-session done <name> [--force]
agent-session ls
agent-session peek <name> [lines]
agent-session inbox [--wait [--timeout <seconds>] | --follow [--interval <seconds>] | --peek | --count]
agent-session controller [extra prompt...]
agent-session panel [name]
]]

local function usage()
  io.stdout:write(USAGE)
  util.exit(1)
end

local SIGNALS = { SIGHUP = 1, SIGINT = 2, SIGQUIT = 3, SIGKILL = 9, SIGUSR1 = 30, SIGUSR2 = 31, SIGPIPE = 13,
                  SIGALRM = 14, SIGTERM = 15 }  -- macOS numbers

-- Not yet ported: run the old bash body with the same arguments, streaming its output, and exit
-- with its status.
local function legacy(args)
  local argv = { args.bin_dir .. "/agent-session-legacy" }
  for _, a in ipairs(args.argv) do argv[#argv + 1] = a end
  local h, err = rex.exec.start(argv, {
    cwd = args.cwd,
    stdout = function(s) io.stdout:write(s); io.stdout:flush() end,
    stderr = function(s) io.stderr:write(s); io.stderr:flush() end,
  })
  if not h then util.die("can't run agent-session-legacy: " .. tostring(err)) end
  local r = h:wait()
  if r.code >= 0 then return r.code end
  local n = SIGNALS[r.signal]
  return n and 128 + n or 1
end

local COMMANDS = { controller = legacy, panel = legacy }

function COMMANDS.new(args, root)
  return load("agent_session.worktree").new(args, config.load(root), usage)
end

function COMMANDS.done(args, root)
  return load("agent_session.worktree").done(args, config.load(root), usage)
end

function COMMANDS.ls(args, root)
  return load("agent_session.inspect").ls(args, config.load(root))
end

function COMMANDS.peek(args, root)
  return load("agent_session.inspect").peek(args, config.load(root), usage)
end

function COMMANDS.inbox(args, root)
  local cfg = config.load(root)
  io.stdout:write(cfg.inbox, "\n")
  return 0
end

util.main(function(args)
  local cmd = COMMANDS[args.argv[1] or ""]
  if not cmd then usage() end
  -- Subcommands need a repo; usage doesn't.
  local root = util.repo_root()
  if not root then util.die("not inside a git repository") end
  return cmd(args, root)
end)
