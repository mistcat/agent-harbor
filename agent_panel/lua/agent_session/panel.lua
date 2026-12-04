-- agent-panel in a split beside an Agent tab's Claude: 35% wide on the right, not focused,
-- following the checkout it was started for. Best effort, like open_panel in
-- bin/agent-session-lib.sh: a missing agent-panel or a failed split is a note on stderr, never a
-- failure of the command.
local util = require("agent_session.util")
local rexids = require("agent_session.rexids")

local M = {}

M.FLAVOR = "com.superlogical.terminal.shell"
M.LABEL = "Agents"
-- The share of the split the Claude pane (the `before` side) keeps: the panel gets 35%.
M.RATIO = 0.65

-- The layout node for the panel block, running panel_bin in dir.
function M.block(panel_bin, dir)
  return { block = { flavor = M.FLAVOR, label = M.LABEL, options = { command = { panel_bin }, cwd = dir } } }
end

-- agent-panel's full path, or nil with the note that the panel is skipped.
function M.find()
  local bin = util.which("agent-panel")
  if not bin then util.warn("agent-panel not on PATH, skipping the panel") end
  return bin
end

-- Open the panel beside block_id of session sid. Never raises; returns true if a panel opened.
function M.open(sid, block_id, dir)
  local ok, opened = pcall(function()
    local bin = M.find()
    if not bin then return false end
    if not block_id or block_id == "" then
      util.warn("couldn't find the Agent pane, skipping the panel")
      return false
    end
    rexids.attach(sid)
    local r = rex.call("session.new_split", {
      session_id = sid, anchor_id = block_id, direction = "horizontal", side = "after",
      ratio = M.RATIO, focus = false, layout = M.block(bin, dir),
    })
    if not r then
      util.warn("couldn't open the panel (rex split failed)")
      return false
    end
    return true
  end)
  if not ok then
    util.warn("couldn't open the panel (rex split failed)")
    return false
  end
  return opened
end

return M
