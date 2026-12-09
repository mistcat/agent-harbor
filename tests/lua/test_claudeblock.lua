-- claudeblock.find: Claude's block in a session.view, by the saved block ID first, its label second. Pure: no Rex.
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
require("helper")
local lu = require("luaunit")
local claudeblock = require("agent_session.claudeblock")

-- A view with an Agent window holding these blocks ({id, label} pairs, one layer), plus a Tests window.
local function view(blocks, tests_block)
  local list = {}
  for _, b in ipairs(blocks) do list[#list + 1] = { block_id = b[1], label = b[2] } end
  local windows = { { label = "Agent", layers = { { blocks = list } } } }
  if tests_block then windows[#windows + 1] = { label = "Tests", layers = { { blocks = { { block_id = tests_block } } } } } end
  return { windows = windows }
end

TestClaudeBlock = {}

function TestClaudeBlock:test_saved_id_wins_over_a_renamed_label()
  -- The user renamed Claude's block to "x": the label rule would fall back to the first block, the saved ID doesn't.
  local v = view({ { "blk-other", "notes" }, { "blk-claude", "x" }, { "blk-panel", "Agents" } })
  lu.assertEquals(claudeblock.find(v, "blk-claude", false), "blk-claude")
  lu.assertEquals(claudeblock.find(v, "blk-claude", true), "blk-claude")
  lu.assertEquals(claudeblock.find(v, nil, false), "blk-other")
end

function TestClaudeBlock:test_saved_id_not_in_the_view_falls_back_to_the_label()
  local v = view({ { "blk-new", "Claude" }, { "blk-panel", "Agents" } })
  lu.assertEquals(claudeblock.find(v, "blk-gone", false), "blk-new")
  lu.assertEquals(claudeblock.find(v, "blk-gone", true), "blk-new")
  lu.assertNil(claudeblock.find(view({ { "blk-panel", "Agents" } }), "blk-gone", true))
end

function TestClaudeBlock:test_saved_id_outside_the_agent_window_is_not_used()
  -- A second Claude run in the Tests tab is never the ship's Claude, even if its ID were saved.
  local v = view({ { "blk-claude", "Claude" }, { "blk-panel", "Agents" } }, "blk-tests")
  lu.assertEquals(claudeblock.find(v, "blk-tests", false), "blk-claude")
end

function TestClaudeBlock:test_no_saved_id_is_todays_rule()
  lu.assertEquals(claudeblock.find(view({ { "blk-panel", "Agents" }, { "blk-c", "Claude" } }), nil, true), "blk-c")
  lu.assertEquals(claudeblock.find(view({ { "blk-panel", "Agents" }, { "blk-legacy" } }), nil, false), "blk-legacy")
  lu.assertNil(claudeblock.find(view({ { "blk-panel", "Agents" }, { "blk-legacy" } }), nil, true))
  lu.assertEquals(claudeblock.find(view({ { "blk-panel", "Agents" }, { "blk-legacy" } }), "", false), "blk-legacy")
  lu.assertNil(claudeblock.find({ windows = { { label = "Agents", layers = {} } } }, nil, false))
  lu.assertNil(claudeblock.find(nil, "blk", false))
end

function TestClaudeBlock:test_needs_nothing_but_itself()
  -- harbor-actions.lua dofile's it from a Rex config, where agent_session.* isn't on package.path.
  local src = debug.getinfo(claudeblock.find, "S").source:gsub("^@", "")
  local f = assert(io.open(src, "rb"))
  local text = f:read("*a")
  f:close()
  lu.assertNil(text:find("require%s*[(\"]"))
end

os.exit(lu.LuaUnit.run())
