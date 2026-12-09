-- Which block in a session is Claude's, from its session.view: one rule for every reader (rexids.lua for
-- agent-session, examples/rex/harbor-actions.lua for the palette action, which loads this file with dofile).
-- Pure: no `require`, no Rex calls, so it loads anywhere.
--
-- 1. The window labelled exactly "Agent". No such window: nil.
-- 2. The saved block ID (`new` and `controller` save it in the checkout's git dir), when a block with that ID is in
--    that window. It survives the user renaming the block. One outside the window (a Claude run in the Tests tab)
--    never counts.
-- 3. Else the block labelled "Claude" there (layers in order, blocks in order).
-- 4. Else, unless strict, the first block there not labelled "Agents" (the panel): sessions made before the label.
-- Never the window's focused block: the user may have clicked into the panel.
local M = {}

M.AGENT_WINDOW = "Agent"
M.CLAUDE_LABEL = "Claude"
M.PANEL_LABEL = "Agents"

-- The block ID, or nil. saved_id: the saved block ID, or nil (or "") for none. strict: only rules 2 and 3 count (the
-- controller's liveness check: a pane the user split into the window is not a live Claude).
function M.find(view, saved_id, strict)
  for _, w in ipairs(type(view) == "table" and type(view.windows) == "table" and view.windows or {}) do
    if w.label == M.AGENT_WINDOW then
      local labelled, fallback
      for _, layer in ipairs(w.layers or {}) do
        for _, b in ipairs(layer.blocks or {}) do
          if b.block_id then
            if saved_id and saved_id ~= "" and b.block_id == saved_id then return b.block_id end
            if labelled == nil and b.label == M.CLAUDE_LABEL then labelled = b.block_id end
            if fallback == nil and b.label ~= M.PANEL_LABEL then fallback = b.block_id end
          end
        end
      end
      if labelled or strict then return labelled end
      return fallback
    end
  end
  return nil
end

return M
