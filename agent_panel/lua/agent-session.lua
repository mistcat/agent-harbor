-- agent-session, run by the bin/agent-session launcher as
--   rex do <real path of this file> --args @<json>
-- with { argv, cwd, env, bin_dir } (see agent_session/util.lua). Usage text and subcommand dispatch
-- live here; the command surface is the one documented in bin/agent-session.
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
agent-session new <name> [--branch <b> | --brief] [--server] [--prompt <text> | --prompt-file <path>] [--model <m>] [--advisor <m>]
agent-session done <name> [--force]
agent-session ls
agent-session peek <name> [lines]
agent-session inbox [--wait [--timeout <seconds>] | --follow [--interval <seconds>] | --peek | --count]
agent-session controller [--fresh] [--model <m>] [--advisor <m>] [prompt...]
agent-session panel [name]
agent-session todo [--json | add "<line>" [--detail <text> | --detail-file <path>] [--where <text>] | done <id>]
agent-session queue [add|order|link|after|done|rm|suggest|suggestions|apply|reject|setup|sync|help] ...
]]

local function usage()
  io.stdout:write(USAGE)
  util.exit(1)
end

local COMMANDS = {}

function COMMANDS.controller(args, root)
  return load("agent_session.controller").controller(args, config.load(root), usage)
end

function COMMANDS.panel(args, root)
  return load("agent_session.controller").panel(args, config.load(root))
end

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

function COMMANDS.todo(args, root)
  return load("agent_session.todo").todo(args, config.load(root), usage)
end

function COMMANDS.queue(args, root)
  return load("agent_session.queue").queue(args, config.load(root))
end

function COMMANDS.inbox(args, root)
  local cfg = config.load(root)
  io.stdout:write(cfg.inbox, "\n")
  return 0
end

-- Hidden (not in usage): COLLAPSE_AGENTS, for `inbox --follow` (bin/agent-session passes it to the
-- follower, which unfurls a blocked agent's session only with 1).
COMMANDS.__collapse_agents = function(args, root)
  io.stdout:write(config.load(root).collapse_agents, "\n")
  return 0
end

-- Hidden (not in usage): the follower's heartbeat path (config's cfg.heartbeat), for `inbox --follow`
-- (bin/agent-session hands it to the follower in AGENT_SESSION_HEARTBEAT).
COMMANDS.__heartbeat = function(args, root)
  io.stdout:write(config.load(root).heartbeat, "\n")
  return 0
end

-- Hidden (not in usage): phase 3's read-only snapshot, see agent_session/ships.lua.
COMMANDS.__ships = function(args, root)
  return load("agent_session.ships").ships(args, config.load(root), usage)
end

-- Hidden (not in usage): `__app expand|collapse <session id>`, the inbox follower's client action on
-- every connected Rex app. Silent (agent_session/appclient.lua). Exits 0 when an app did it, 1 when
-- apps were there but none did, 3 when no app is connected (the follower doesn't retry that).
COMMANDS.__app = function(args, root)
  local action, sid = args.argv[2], args.argv[3]
  if (action ~= "expand" and action ~= "collapse") or not sid or sid == "" or args.argv[4] ~= nil then usage() end
  local result = load("agent_session.appclient").session_action("session." .. action, sid)
  return ({ done = 0, none = 3 })[result] or 1
end

util.main(function(args)
  local cmd = COMMANDS[args.argv[1] or ""]
  if not cmd then usage() end
  -- Subcommands need a repo; usage doesn't.
  local root = util.repo_root()
  if not root then util.die("not inside a git repository") end
  return cmd(args, root)
end)
