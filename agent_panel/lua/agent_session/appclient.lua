-- A session action (session.collapse, session.expand) on every connected Rex app, the way the CLI
-- runs a client action: `rex client ls --json`, then `rex -C <app> do <action> session_id=<id>` for
-- each app client. Every app, since each keeps its own sidebar. Best effort and silent: no app,
-- Remote Control off, a failed or slow call never fails (or prints from) the command. Each call
-- is cut off after TIMEOUT seconds.
local util = require("agent_session.util")

local M = {}

M.TIMEOUT = 2

-- The IDs of the connected app clients; none when the listing fails.
local function apps()
  local ids = {}
  pcall(function()
    local r = util.run({ "rex", "client", "ls", "--json" }, { stderr = false, timeout = M.TIMEOUT })
    if not r.ok then return end
    local data = rex.json.decode(r.stdout)
    local clients = type(data) == "table" and data.clients
    for _, c in ipairs(type(clients) == "table" and clients or {}) do
      if type(c) == "table" and type(c.info) == "table" and c.info.kind == "app"
          and c.connection_state == "connected" and type(c.client_id) == "string" then
        ids[#ids + 1] = c.client_id
      end
    end
  end)
  return ids
end

function M.session_action(action, session_id)
  for _, id in ipairs(apps()) do
    pcall(util.run, { "rex", "-C", id, "do", action, "session_id=" .. session_id },
          { stdout = false, stderr = false, timeout = M.TIMEOUT })
  end
end

return M
