-- agent-harbor's opt-in Rex actions. Load this file from your own rex/init.lua:
--
--   dofile(os.getenv("HOME") .. "/Code/claude_tools/agent-harbor/examples/rex/harbor-actions.lua")
--
-- then `rex config reload`. It defines one palette action, "Agents: Jump to Blocked Agent…"
-- (harbor_jump_blocked): a list of every session whose Claude is blocked (Rex program status,
-- OSC 7501), and choosing one switches the app to it. See examples/rex/README.md.
--
-- Lua 5.1. The file returns its module, so a script can also `dofile` it and call M.blocked().

local M = {}

local TERMINAL = "com.superlogical.terminal"
M.NONE_ID = "harbor:none"
M.SUBTITLE_BYTES = 120

-- Claude's block in a session.view, by agent-session's own rule (agent_panel/lua/agent_session/claudeblock.lua),
-- loaded from this checkout: the block labelled "Claude" in the window labelled exactly "Agent"; else, for sessions
-- made before that label, the first block there not labelled "Agents" (the panel). Never the focused block. The
-- palette scans every session and knows no worktree, so it passes no saved block ID.
local here = (debug.getinfo(1, "S").source or ""):gsub("^@", ""):match("^(.*)/[^/]*$") or "."
local rule = here .. "/../../agent_panel/lua/agent_session/claudeblock.lua"
local found, claudeblock = pcall(dofile, rule)
if not found or type(claudeblock) ~= "table" or type(claudeblock.find) ~= "function" then
  error("harbor-actions.lua: can't find claudeblock.lua (keep this file inside the agent-harbor checkout)", 0)
end

-- The block ID or nil.
M.claude_block_in = function(view) return claudeblock.find(view, nil, false) end

-- The root program_status record (the one with no id) of a block, or nil.
local function root_status(sid, block)
  local r = rex.block.call(TERMINAL, "program_status", { session_id = sid, block_id = block })
  for _, rec in ipairs(r and r.records or {}) do
    if rec.id == nil or rec.id == "" then return rec end
  end
  return nil
end

-- Every session, in session order, whose Claude block's root status is blocked, as
-- { session_id, label, kind, msg } (kind and msg may be nil). A session that can't be read (closed
-- mid-scan, say) is skipped.
--
-- Read-only, and it leaves the connection's attachments as it found them. From the palette these
-- calls ride the app's own connection, which can most likely already read every session, so each
-- session is first read without attaching. Only the sessions whose read fails with `conflict` (this
-- connection isn't attached to them) are attached, read, and detached again at the end. It never
-- calls session.attach_all or session.bootstrap (they replace the connection's scope).
--
-- Why all reads come first: on Rex 0.1.0-preview.25 a connection's first session.attach makes it
-- one of the clients of EVERY session (session.list_clients lists it on all of them, and all become
-- readable), while session.detach only leaves the one named. Reading everything before attaching
-- anything tells which sessions the connection wasn't on, so exactly those are detached, whichever
-- way attach behaves.

-- A script sees "... is not attached to session ... (status=409 code=conflict)"; a config action
-- sees the same message without the status suffix.
local function is_conflict(err)
  local text = tostring(err or "")
  return text:find("code=conflict", 1, true) ~= nil or text:find("not attached to session", 1, true) ~= nil
end

function M.blocked()
  local list = rex.call("session.list")
  local sessions = list and list.sessions or {}
  local views, attached = {}, {}
  for i, s in ipairs(sessions) do
    local view, err = rex.call("session.view", { session_id = s.session_id })
    views[i] = view
    if not view and is_conflict(err) then attached[#attached + 1] = i end
  end
  for _, i in ipairs(attached) do
    local att = rex.call("session.attach", { session_id = sessions[i].session_id })
    views[i] = att and att.view
  end
  local found = {}
  for i, s in ipairs(sessions) do
    local block = views[i] and M.claude_block_in(views[i])
    local rec = block and root_status(s.session_id, block)
    if rec and rec.state == "blocked" then
      found[#found + 1] = { session_id = s.session_id, label = s.label, kind = rec.kind, msg = rec.msg }
    end
  end
  for _, i in ipairs(attached) do
    rex.call("session.detach", { session_id = sessions[i].session_id })
  end
  return found
end

-- text cut to at most `max` bytes, on a UTF-8 character boundary, with "…" when it was cut.
function M.truncate(text, max)
  if #text <= max then return text end
  local cut = max - 3 -- room for the 3-byte "…"
  -- Back off while the byte after the cut is a continuation byte (0x80-0xBF).
  while cut > 0 do
    local nextb = text:byte(cut + 1)
    if nextb == nil or nextb < 0x80 or nextb > 0xBF then break end
    cut = cut - 1
  end
  return text:sub(1, cut) .. "…"
end

-- "kind: msg", or whichever of the two there is.
function M.subtitle(b)
  local kind = b.kind ~= "" and b.kind or nil
  local msg = b.msg ~= "" and b.msg or nil
  local text = (kind and msg) and (kind .. ": " .. msg) or kind or msg or "blocked"
  return M.truncate(text, M.SUBTITLE_BYTES)
end

-- The palette items for a blocked list; with none blocked, one informational item.
function M.items(blocked)
  local items = {}
  for _, b in ipairs(blocked) do
    local title = (b.label and b.label ~= "") and b.label or b.session_id
    items[#items + 1] = { id = b.session_id, title = title, subtitle = M.subtitle(b), icon = "terminal" }
  end
  if #items == 0 then
    items[1] = { id = M.NONE_ID, title = "No agent is blocked",
                 subtitle = "No session's Claude is waiting on you.", icon = "star" }
  end
  return items
end

-- The action. rex.ui.pick must not run under pcall (it would fail without asking), so errors are
-- handled by return values. When no app could show the list (no_client, unsupported, busy, failed),
-- the items are returned as the result instead, so `rex do harbor_jump_blocked` prints them.
function M.run(ctx, args)
  local items = M.items(M.blocked())
  local choice, why = rex.ui.pick{
    title = "Jump to Blocked Agent",
    placeholder = "Filter blocked agents",
    items = items,
  }
  if choice == nil then
    if why == "cancelled" or why == "timeout" then return nil end
    return { unanswered = why, items = items }
  end
  if choice == M.NONE_ID then return nil end
  local ok, err = pcall(rex.client.queue, "session.select", { session_id = choice })
  if not ok then error("can't switch to the chosen session: " .. tostring(err), 0) end
  return nil
end

if rex and rex.action then
  rex.action{
    name = "harbor_jump_blocked",
    title = "Agents: Jump to Blocked Agent…",
    description = "List the sessions whose Claude is blocked, waiting on you, and switch to one.",
    category = "Agents",
    keywords = "agent harbor claude blocked waiting question permission",
    run = M.run,
  }
end

return M
