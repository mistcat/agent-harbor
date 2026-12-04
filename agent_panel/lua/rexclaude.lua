-- rexclaude's solo session, run by the bin/rexclaude launcher as
--   rex do <real path of this file> --args @<json>
-- with { argv (the prompt words), cwd, env, bin_dir }, as bin/agent-session passes them. The launcher
-- keeps --help, the repo check and the useProjectScript opt-in (it may exec another repo's script),
-- and sends the in-repo default to `agent-session controller`; only the solo session runs here.
local function load(name)
  local ok, mod = pcall(require, name)
  if ok then return mod end
  io.stderr:write("rexclaude: can't load ", name, ": ", (tostring(mod):gsub("%s*\n%s*", " ")), "\n")
  os.exit(1)
end

local util = load("agent_session.util")
util.prog = "rexclaude"
local controller = load("agent_session.controller")

util.main(function(args)
  return controller.solo(args)
end)
