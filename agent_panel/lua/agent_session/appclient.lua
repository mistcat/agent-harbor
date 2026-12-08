-- A session action (session.collapse, session.expand) on every connected Rex app, the way the CLI
-- runs a client action: `rex client ls --json`, then `rex -C <app> do <action> session_id=<id>` for
-- each app client. Every app, since each keeps its own sidebar. Best effort and silent: no app,
-- Remote Control off, a failed or slow call never fails (or prints from) the command.
-- Bounded to about 2 s in all: the listing gets LIST_TIMEOUT, then the apps' calls run side by side,
-- each waited for up to WAIT seconds (they started together) and killed if still running.
-- The listing's shape was checked against a live server on 2026-12-07 (Rex 1.0.2-preview.1, API 37):
-- clients[] with client_id and connection_state, and `info` (with kind "app" for the app) only on
-- clients that sent it; tests/lua/test_appclient.lua feeds that shape.
local util = require("agent_session.util")

local M = {}

M.LIST_TIMEOUT = 1
M.TIMEOUT = 1 -- each app's call: Rex TERMs it after this
M.WAIT = 1.2  -- how long to wait for each; past it the call is killed

-- The IDs of the connected app clients; none when the listing fails.
local function apps()
  local ids = {}
  pcall(function()
    local r = util.run({ "rex", "client", "ls", "--json" }, { stderr = false, timeout = M.LIST_TIMEOUT })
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

local function discard() end

-- "done" when at least one app did it, "failed" when apps were there but none did (a refusal, Remote
-- Control off, a hang), "none" when no app is connected (or the listing failed).
function M.session_action(action, session_id)
  local started = {}
  local ids = apps()
  if #ids == 0 then return "none" end
  for _, id in ipairs(ids) do
    local ok, h = pcall(rex.exec.start, { "rex", "-C", id, "do", action, "session_id=" .. session_id },
                        { cwd = util.args.cwd, stdout = discard, stderr = discard, timeout = M.TIMEOUT })
    if ok and h then started[#started + 1] = h end
  end
  local done = false
  for _, h in ipairs(started) do
    local ok, r = pcall(h.wait, h, M.WAIT)
    if ok and type(r) == "table" and r.ok then
      done = true
    elseif ok and r == nil then
      pcall(h.kill, h, "SIGKILL")
    end
  end
  return done and "done" or "failed"
end

return M
