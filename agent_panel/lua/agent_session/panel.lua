-- agent-panel in a split beside an Agent tab's Claude: 35% wide on the right, not focused,
-- following the checkout it was started for. `new`, `controller` and rexclaude --solo build it
-- into the session's first layout (M.beside); a missing agent-panel there is a note on stderr,
-- never a failure. The `panel` command adds one to an open session (M.split), where a failure is
-- fatal.
local rexids = require("agent_session.rexids")

local M = {}

M.FLAVOR = "com.superlogical.terminal.shell"
M.LABEL = "Agents"
-- The share of the split the Claude pane (the `before` side) keeps: the panel gets 35%.
M.RATIO = 0.65

-- The layout node for the panel block, running panel_bin in dir.
function M.block(panel_bin, dir, args)
  local command = { panel_bin }
  for _, a in ipairs(args or {}) do command[#command + 1] = a end
  return { block = { flavor = M.FLAVOR, label = M.LABEL, options = { command = command, cwd = dir } } }
end

-- A layout with the panel (running panel_bin in dir) split to the right of node.
function M.beside(node, panel_bin, dir, args)
  return { split = { direction = "horizontal", ratio = M.RATIO, before = node, after = M.block(panel_bin, dir, args) } }
end

-- Split panel_bin (running in dir) beside block_id of open session sid. Returns true, or nil and
-- the error.
function M.split(sid, block_id, panel_bin, dir, args)
  local ok, err = rexids.attach(sid)
  if not ok then return nil, err end
  local r, serr = rex.call("session.new_split", {
    session_id = sid, anchor_id = block_id, direction = "horizontal", side = "after",
    ratio = M.RATIO, focus = false, layout = M.block(panel_bin, dir, args),
  })
  if not r then return nil, serr end
  return true
end

return M
