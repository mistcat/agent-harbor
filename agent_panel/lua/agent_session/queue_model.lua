-- The fleet queue's pure model: ids, whole-token linking, order, suggestions and derived state. Tables in,
-- tables or strings out; no files, git or Rex here (queue.lua does that). A queue is
-- { version = 1, items = { ... } } with items kept in order and orders always 1..n.
-- Design: ai-ops/specs/2026-12-04-fleet-queue-design.md ("Revision 2026-12-07", seam 1 for linking).
local util = require("agent_session.util")

local M = {}

local DAY = 86400
local OVERLAY_DAYS = 7        -- an overlay entry whose card has been gone this long is ignored
local SEEN_EVERY = 3600       -- card_seen_at is moved at most this often, so reads rarely write
local MERGED_SHOWN = 3        -- landed items the plain list keeps showing...
local MERGED_FOR = DAY        -- ...for this long
local ID_MAX = 30
local OPS = { add = true, order = true, link = true, after = true, done = true }

function M.new()
  return { version = 1, items = {} }
end

-- Ids: lowercase letters, digits and dashes (the agent-name rule), or #<number> for issue and PR cards.
function M.valid_id(id)
  return type(id) == "string" and (id:match("^[a-z0-9][a-z0-9-]*$") ~= nil or id:match("^#%d+$") ~= nil)
end

local function valid_agent(name)
  return type(name) == "string" and #name <= 41 and name:match("^[a-z0-9][a-z0-9-]*$") ~= nil
end

local function check_agent(name)
  if name ~= nil and not valid_agent(name) then util.die("not an agent name: '" .. tostring(name) .. "'") end
end

-- A title's leading ABC-123 key, lowercased and capped, or nil. "Re-2fa" is no key: the digits must end a token.
function M.title_key(title)
  local word, num, after = (title or ""):match("^%s*(%a+)%-(%d+)(.?)")
  if not word or after:match("%w") then return nil end
  return ((word:lower() .. "-" .. num):sub(1, ID_MAX):gsub("%-+$", ""))
end

-- An id from a title: its key (title_key); else a slug of the title (at most 30 bytes, "item" when nothing is
-- left). Then -2, -3, ... until it isn't in `taken`.
function M.derive_id(title, taken)
  local base = M.title_key(title)
  if not base then
    base = (title or ""):lower():gsub("[^a-z0-9]+", "-"):gsub("^%-+", ""):gsub("%-+$", "")
    base = base:sub(1, ID_MAX):gsub("%-+$", "")
    if base == "" then base = "item" end
  end
  local id, n = base, 1
  while taken[id] do
    n = n + 1
    id = base .. "-" .. n
  end
  return id
end

function M.find(q, id)
  for i, item in ipairs(q.items) do
    if item.id == id then return item, i end
  end
  util.die("no queue item '" .. tostring(id) .. "'")
end

local function exists(q, id)
  for _, item in ipairs(q.items) do
    if item.id == id then return true end
  end
  return false
end

local function renumber(q)
  for i, item in ipairs(q.items) do item.order = i end
end

-- A position from the command line or a suggestion: a whole number (clamped to lo..hi), else a refusal.
local function position(n)
  local str = tostring(n)
  if type(n) == "number" then
    if n ~= math.floor(n) then util.die("position must be a whole number: '" .. str .. "'") end
    return n
  end
  if type(n) ~= "string" or not n:match("^%-?%d+$") then util.die("position must be a whole number: '" .. str .. "'") end
  return tonumber(n)
end

local function clamp(n, lo, hi)
  n = position(n)
  if n < lo then return lo end
  if n > hi then return hi end
  return n
end

function M.add(q, fields, now)
  local title = fields.title and fields.title:gsub("^%s+", ""):gsub("%s+$", "") or ""
  if title == "" then util.die("a queue item needs a title") end
  local id = fields.id
  if id ~= nil then
    if not M.valid_id(id) then util.die("id must be lowercase letters, digits and dashes: '" .. tostring(id) .. "'") end
    if exists(q, id) then util.die("queue item '" .. id .. "' already exists") end
  else
    local taken = {}
    for _, item in ipairs(q.items) do taken[item.id] = true end
    id = M.derive_id(title, taken)
  end
  check_agent(fields.agent)
  if fields.at ~= nil then position(fields.at) end
  local after = {}
  for _, other in ipairs(fields.after or {}) do
    M.find(q, other)
    after[#after + 1] = other
  end
  local item = { key = id, id = id, title = title, agent = fields.agent, after = after, done = false,
                 deployed = false, created_at = now }
  local at = fields.at == nil and #q.items + 1 or clamp(fields.at, 1, #q.items + 1)
  table.insert(q.items, at, item)
  renumber(q)
  return item
end

function M.order(q, id, n)
  local item, i = M.find(q, id)
  position(n)                       -- refuse before anything moves
  table.remove(q.items, i)
  table.insert(q.items, clamp(n, 1, #q.items + 1), item)
  renumber(q)
end

function M.link(q, id, agent)
  local item = M.find(q, id)
  check_agent(agent)
  item.agent = agent
end

-- Does `from` wait on `to`, directly or through others?
local function waits_on(q, from, to, seen)
  seen = seen or {}
  if seen[from] then return false end
  seen[from] = true
  for _, item in ipairs(q.items) do
    if item.id == from then
      for _, a in ipairs(item.after or {}) do
        if a == to or waits_on(q, a, to, seen) then return true end
      end
    end
  end
  return false
end

function M.after(q, id, other)
  local item = M.find(q, id)
  if id == other then util.die("an item can't wait on itself") end
  M.find(q, other)
  if waits_on(q, other, id) then util.die(other .. " and " .. id .. " would wait on each other") end
  item.after = item.after or {}
  for _, a in ipairs(item.after) do
    if a == other then return end
  end
  item.after[#item.after + 1] = other
end

function M.done(q, id, deployed, now)
  local item = M.find(q, id)
  item.done = true
  item.deployed = item.deployed or deployed and true or false
  item.done_at = now
end

function M.rm(q, id)
  local _, i = M.find(q, id)
  table.remove(q.items, i)
  for _, item in ipairs(q.items) do
    local keep = {}
    for _, a in ipairs(item.after or {}) do
      if a ~= id then keep[#keep + 1] = a end
    end
    item.after = keep
  end
  renumber(q)
end

-- Suggestions: { version = 1, suggestions = { { sid, op, id, title, order, agent, other, deployed, after,
-- created_at } } }. They change nothing until applied.

-- What each op needs, checked when the suggestion is made so a stored one can always be listed.
local function check_suggestion(op, f)
  local function need(v, what) if v == nil or v == "" then util.die("suggest " .. op .. ": needs " .. what) end end
  local function id_ok(id) if not M.valid_id(id) then util.die("id must be lowercase letters, digits and dashes: '" .. tostring(id) .. "'") end end
  if op == "add" then
    need(type(f.title) == "string" and f.title:match("%S") and f.title or nil, "a title")
    if f.id ~= nil then id_ok(f.id) end
    check_agent(f.agent)
    if f.at ~= nil or f.order ~= nil then position(f.order or f.at) end
    for _, a in ipairs(f.after or {}) do id_ok(a) end
    return
  end
  need(f.id, "an item")
  id_ok(f.id)
  if op == "order" then
    need(f.order, "a position")
    position(f.order)
  elseif op == "link" then
    need(f.agent, "an agent")
    check_agent(f.agent)
  elseif op == "after" then
    need(f.other, "another item")
    id_ok(f.other)
  end
end

-- Suggestion ids come from s.next_sid, which only grows (an id is never reused once rejected or applied).
function M.suggest(s, op, f, now)
  if not OPS[op] then util.die("unknown suggestion '" .. tostring(op) .. "'") end
  check_suggestion(op, f)
  local high = 0
  for _, sug in ipairs(s.suggestions) do
    local n = tonumber((tostring(sug.sid or "")):match("^s(%d+)$"))
    if n and n > high then high = n end
  end
  local n = math.max(tonumber(s.next_sid) or 1, high + 1)
  s.next_sid = n + 1
  local sid = "s" .. n
  s.suggestions[#s.suggestions + 1] = { sid = sid, op = op, id = f.id, title = f.title, order = f.order or f.at,
                                        agent = f.agent, other = f.other, deployed = f.deployed and true or false,
                                        after = f.after or {}, created_at = now }
  return sid
end

local function take(s, sid)
  for i, sug in ipairs(s.suggestions) do
    if sug.sid == sid then
      table.remove(s.suggestions, i)
      return sug
    end
  end
  util.die("no suggestion '" .. tostring(sid) .. "'")
end

function M.reject(s, sid)
  take(s, sid)
end

function M.suggestion_text(sug)
  local t = tostring
  if sug.op == "add" then return 'add "' .. t(sug.title) .. '"' end
  if sug.op == "order" then return "order " .. t(sug.id) .. " " .. t(sug.order) end
  if sug.op == "link" then return "link " .. t(sug.id) .. " " .. t(sug.agent) end
  if sug.op == "after" then return "after " .. t(sug.id) .. " " .. t(sug.other) end
  return t(sug.op) .. " " .. t(sug.id) .. (sug.deployed and " --deployed" or "")
end

-- `source` is nil (the local queue), a source spec string (a GitHub Project, e.g. "gh-project acme/7"), or
-- { type = "gh-project" | "roadmap-file", name = <what to name it> }. Ops the source owns are refused.
local function source_of(source)
  if source == nil then return nil end
  if type(source) == "string" then return { type = "gh-project", name = source } end
  return source
end

function M.refusal(source)
  return "this repo's order comes from " .. source.name .. "; change it there"
end

-- Apply a suggestion: re-validated against the queue as it is now; dropped whether it applies or dies.
function M.apply(q, s, sid, source, now)
  local sug = take(s, sid)
  local src = source_of(source)
  local function present(id)
    if not exists(q, id) then util.die("item " .. tostring(id) .. " no longer exists") end
    return M.find(q, id)
  end
  if sug.op == "add" then
    if src then util.die(M.refusal(src)) end
    M.add(q, { title = sug.title, id = sug.id, agent = sug.agent, after = sug.after, at = sug.order }, now)
  else
    local item = present(sug.id)
    if sug.op == "order" then
      if src then
        return "move " .. (src.type == "roadmap-file" and item.id or item.title) .. " in " .. src.name
      end
      M.order(q, sug.id, sug.order)
    elseif sug.op == "link" then
      M.link(q, sug.id, sug.agent)
    elseif sug.op == "after" then
      if src and src.type == "roadmap-file" then util.die(M.refusal(src)) end
      present(sug.other)
      M.after(q, sug.id, sug.other)
    else
      if src and src.type == "roadmap-file" then util.die("mark it done in " .. src.name) end
      M.done(q, sug.id, sug.deployed, now)
    end
  end
  return "Applied " .. sid .. ": " .. M.suggestion_text(sug)
end

-- Items from a source's cards, in card order, with the local overlay (agent, branch, after, hand marks) merged
-- by key. A card is { key, id, title, status, epic, after, description, done_in, fields }; a card with no id
-- gets one from its title, and keeps it while its title is unchanged (seen[key].id), so duplicates don't swap
-- ids when cards move. `cards` must come from a successful read. `seen` (key -> { id, title, card_seen_at,
-- missing_since, overlay_expired }) is updated in place; the second result says whether it changed.
-- An overlay entry (and a card record) expires once its card has been missing from every read for over 7 days
-- (counted from the first read that missed it); after that it stays ignored, even if the card comes back, until a
-- write command drops the entry and clears overlay_expired. A card that was never read missing never expires.
function M.from_source(cards, overlay_items, seen, now)
  local overlay = {}
  for _, o in ipairs(overlay_items or {}) do overlay[o.key] = o end
  local items, changed, present, ids = {}, false, {}, {}
  local taken = {}
  for i, card in ipairs(cards) do
    present[card.key] = true
    if card.id then
      ids[i] = card.id
      taken[card.id] = true
    end
  end
  for i, card in ipairs(cards) do                       -- a remembered id, for an unchanged title, if still free
    local last = seen[card.key]
    if not ids[i] and last and last.id and last.title == card.title and not taken[last.id] then
      ids[i] = last.id
      taken[last.id] = true
    end
  end
  for pos, card in ipairs(cards) do
    local id = ids[pos] or M.derive_id(card.title, taken)
    taken[id] = true
    local last = seen[card.key]
    if not last then
      last = {}
      seen[card.key] = last
    end
    if last.missing_since and not last.overlay_expired then
      last.missing_since = nil
      changed = true
    end
    local o = (not last.overlay_expired) and overlay[card.key] or {}
    local after = card.after
    if after == nil or #after == 0 then after = o.after or {} end
    items[#items + 1] = { key = card.key, id = id, title = card.title, order = pos, status = card.status,
                          epic = card.epic, description = card.description, done_in = card.done_in,
                          fields = card.fields, after = after, agent = o.agent, branch = o.branch,
                          done = o.done or false, deployed = o.deployed or false, done_at = o.done_at,
                          merged_sha = o.merged_sha, created_at = o.created_at, merged_at = last.merged_at }
    if last.id ~= id or last.title ~= card.title or not last.card_seen_at or now - last.card_seen_at >= SEEN_EVERY then
      last.id, last.title, last.card_seen_at = id, card.title, now
      changed = true
    end
  end
  -- Gone from this read: an overlay entry's card, or a card a read saw before (card_seen_at), which a departed row may
  -- still need (an auto-linked card that left after its merge).
  local gone = {}
  for key in pairs(overlay) do gone[key] = true end
  for key, rec in pairs(seen) do
    if rec.card_seen_at then gone[key] = true end
  end
  for key in pairs(gone) do
    if not present[key] then
      local last = seen[key]
      if not last then
        last = {}
        seen[key] = last
      end
      if not last.missing_since then
        last.missing_since = now
        changed = true
      elseif not last.overlay_expired and now - last.missing_since > OVERLAY_DAYS * DAY then
        last.overlay_expired = true
        changed = true
      end
    end
  end
  return items, changed
end

-- A read saves queue-seen.json without the lock, so it applies only what it changed (before -> now, field by
-- field) onto `fresh`, the file as it is now; a mark a write cleared meanwhile stays cleared. Returns whether
-- fresh changed.
function M.merge_seen(fresh, before, now)
  local changed = false
  for key, rec in pairs(now) do
    local b = before[key] or {}
    local fields = {}
    for f in pairs(rec) do fields[f] = true end
    for f in pairs(b) do fields[f] = true end
    for f in pairs(fields) do
      if rec[f] ~= b[f] then
        local target = fresh[key]
        if not target then
          target = {}
          fresh[key] = target
        end
        if target[f] ~= rec[f] then
          target[f] = rec[f]
          changed = true
        end
      end
    end
  end
  return changed
end

-- Linking (seam 1). tickets: every <letters>-<digits> token pair in an agent name, in order, lowercased.
function M.tickets(name)
  local tokens = {}
  for t in ((name or ""):lower() .. "-"):gmatch("([^-]*)%-") do tokens[#tokens + 1] = t end  -- "" kept: "a--1" is no pair
  local out = {}
  for i = 1, #tokens - 1 do
    if tokens[i]:match("^%a+$") and tokens[i + 1]:match("^%d+$") then
      out[#out + 1] = tokens[i] .. "-" .. tokens[i + 1]
    end
  end
  return out
end

function M.links(id, name)
  id, name = (id or ""):lower(), (name or ""):lower()
  if id:match("^%a+%-%d+$") then
    for _, t in ipairs(M.tickets(name)) do
      if t == id then return true end
    end
    return false
  end
  local n = id:match("^#(%d+)$")
  if n then
    for _, t in ipairs(M.tickets(name)) do
      if t:match("%-(%d+)$") == n then return true end
    end
    return false
  end
  return id == name
end

-- A shallow copy of each item: what auto_link and derive return, so derived values (an auto link, a derived
-- deployed) never land on the items a write command saves.
local function copies(items)
  local out = {}
  for i, item in ipairs(items) do
    local c = {}
    for k, v in pairs(item) do c[k] = v end
    out[i] = c
  end
  return out
end

-- Copies of the items, each with no explicit agent linked to the one agent whose name matches its id
-- (auto_linked = true); with two or more matches, none is linked and they are listed in matches.
function M.auto_link(items, agents)
  items = copies(items)
  for _, item in ipairs(items) do
    item.matches = {}
    if item.agent == nil then
      local found = {}
      for _, a in ipairs(agents) do
        if M.links(item.id, a.name) then found[#found + 1] = a.name end
      end
      if #found == 1 then
        item.agent, item.auto_linked = found[1], true
      elseif #found > 1 then
        item.matches = found
      end
    end
  end
  return items
end

-- A Status cell finishes its row when its first word is "done", ignoring case and trailing punctuation.
function M.finished(status)
  if type(status) ~= "string" then return false end
  local word = status:match("^%s*(%S+)")
  if not word then return false end
  return word:gsub("%p+$", ""):lower() == "done"
end

local function landed(item)
  return item.finished or item.merged or item.deployed or item.done
end

-- Each epic: true when every item tagged with it is finished, merged, deployed or done.
function M.epics(items)
  local out = {}
  for _, item in ipairs(items) do
    if item.epic and item.epic ~= "" then
      if out[item.epic] == nil then out[item.epic] = true end
      if not landed(item) then out[item.epic] = false end
    end
  end
  return out
end

-- Derived state, never stored. facts = { merged = {key -> sha|true}, deployed = {key -> true},
-- open = {agent -> true}, worktree = {agent -> true}, rex = {agent -> state}, deploy_tracked = bool,
-- seen = queue-seen.json's items table (optional) }.
-- Returns copies of the items with state, finished, open, merged, merged_at, deployed, waiting, waits_for, next and
-- hidden set (the items passed in are not changed), and whether `seen` changed: the first read that finds an item
-- merged records seen[key].merged_at.
function M.derive(items, facts, now)
  items = copies(items)
  local seen, seen_changed = facts.seen, false
  local by_id = {}
  for _, item in ipairs(items) do
    item.finished = M.finished(item.status)
    -- An inferred row is an agent, not an item: it never takes an item's facts through a shared key.
    local own = not item.inferred
    item.merged = (own and facts.merged[item.key] ~= nil) or item.merged_sha ~= nil
    -- merged_at: when a read first saw the item merged, kept in seen (queue-seen.json), never in queue.json.
    if seen and item.merged and not item.inferred then
      local entry = seen[item.key]
      if not entry then
        entry = {}
        seen[item.key] = entry
      end
      if not entry.merged_at then
        entry.merged_at = now
        seen_changed = true
      end
      item.merged_at = entry.merged_at
    end
    item.deployed = ((own and facts.deployed[item.key]) or item.deployed) and true or false
    item.open = item.agent ~= nil and facts.open[item.agent] == true
    if not item.inferred then by_id[item.id] = item end
  end
  local next_given = false
  for _, item in ipairs(items) do
    local rex = item.agent and facts.rex[item.agent]
    item.waiting, item.waits_for, item.next = false, {}, false
    if not item.inferred then
      for _, a in ipairs(item.after or {}) do
        local other = by_id[a]
        if other and not landed(other) then item.waits_for[#item.waits_for + 1] = a end
      end
    end
    if item.finished then
      item.state = "finished"
    elseif item.deployed then
      item.state = "deployed"
    elseif item.merged then
      item.state = "merged"
    elseif item.done then
      item.state = "done"
    elseif rex == "working" or rex == "blocked" or rex == "idle" then
      item.state = rex
    elseif item.open then
      item.state = "open"
    elseif item.agent and facts.worktree[item.agent] then
      item.state = "closed"
    elseif item.inferred then
      item.state = "closed"
    elseif #item.waits_for > 0 then
      item.state, item.waiting = "waiting", true
    elseif not next_given then
      item.state, item.next, next_given = "next", true, true
    else
      item.state = "queued"
    end
  end
  -- Landed items stay visible only while among the 3 most recent of the last day; a merged item waiting for a
  -- tracked deploy is never hidden by age.
  local recent = {}
  for _, item in ipairs(items) do
    item.hidden = false
    if item.merged or item.done or item.deployed then
      local t = item.merged_at or item.done_at
      if item.merged and not item.deployed and facts.deploy_tracked then
        item.hidden = false
      elseif t and now - t < MERGED_FOR then
        recent[#recent + 1] = { item = item, t = t }
        item.hidden = true
      else
        item.hidden = true
      end
    end
  end
  table.sort(recent, function(a, b) return a.t > b.t end)
  for i = 1, math.min(MERGED_SHOWN, #recent) do recent[i].item.hidden = false end
  return items, seen_changed
end

-- Rows for agents linked to no item, ordered so a branch built on another sorts after it.
-- agents: { { name, branch, sha } }; contains[a][b]: b's tip contains a's tip (and they differ).
function M.infer(agents, contains)
  local function on(a, b) return contains[a] ~= nil and contains[a][b] == true end
  local left, rows = {}, {}
  for _, a in ipairs(agents) do left[#left + 1] = a end
  while #left > 0 do
    local pick = 1
    for i, a in ipairs(left) do
      local blocked = false
      for _, b in ipairs(left) do
        if b ~= a and on(b.name, a.name) then blocked = true end
      end
      if not blocked then pick = i; break end
    end
    local a = table.remove(left, pick)
    local base
    for _, b in ipairs(agents) do
      if b ~= a and on(b.name, a.name) then
        local nearer = false
        for _, c in ipairs(agents) do
          if c ~= a and c ~= b and on(b.name, c.name) and on(c.name, a.name) then nearer = true end
        end
        if not nearer then base = b.name; break end
      end
    end
    rows[#rows + 1] = { key = a.name, id = a.name, title = a.branch or a.name, agent = a.name, branch = a.branch,
                        sha = a.sha, after = {}, inferred = true, stacks_on = base, done = false, deployed = false,
                        matches = {} }
  end
  return rows
end

-- The tags after a title in the plain list: each named project field's value in brackets, in the order the config
-- names them, then the PR: "[Defect] PR #42 checks passing, approved". "" when there is nothing.
function M.tags(item, fields)
  local meta = item.meta or {}
  local out = {}
  if type(meta.project) == "table" then
    for _, f in ipairs(fields or {}) do
      local v = meta.project[f]
      if v ~= nil and v ~= "" then out[#out + 1] = "[" .. tostring(v) .. "]" end
    end
  end
  local pr = meta.pr
  if type(pr) == "table" and pr.number then
    local words = { "PR #" .. tostring(pr.number) }
    if pr.state and pr.state ~= "open" then words[#words + 1] = pr.state end
    if pr.checks then words[#words + 1] = "checks " .. pr.checks end
    local text = table.concat(words, " ")
    if pr.review then text = text .. (#words > 1 and ", " or " ") .. pr.review end
    out[#out + 1] = text
  end
  return table.concat(out, " ")
end

-- One line of the plain list.
function M.row(item)
  local hint = ""
  if item.waiting and item.waits_for and #item.waits_for > 0 then
    hint = "  -> waits for " .. table.concat(item.waits_for, ", ")
  end
  if item.stacks_on then hint = hint .. "  -> stacks on " .. item.stacks_on end
  if item.inferred then hint = hint .. "  (inferred)" end
  local title = item.title .. ((item.tags and item.tags ~= "") and (" " .. item.tags) or "")
  return table.concat({ item.order and tostring(item.order) or "-", item.id, title, item.agent or "-",
                        (item.state or "") .. hint }, "  ")
end

-- The plain list's notes, after the rows. With a roadmap file (`roadmap_name`), an open row whose work is merged
-- says to mark it done there.
function M.notes(items, roadmap_name)
  local out = {}
  for _, item in ipairs(items) do
    if item.matches and #item.matches > 1 then
      out[#out + 1] = item.id .. " matches " .. #item.matches .. " agents; queue link one"
    end
    if roadmap_name and not item.inferred and item.merged and not item.finished then
      out[#out + 1] = item.id .. " merged; mark it done in " .. roadmap_name
    end
  end
  return out
end

local function stored(item)
  return util.json_object({ { "key", item.key }, { "id", item.id }, { "title", item.title }, { "order", item.order },
    { "agent", item.agent }, { "branch", item.branch }, { "after", item.after or {} },
    { "done", item.done and true or false }, { "deployed", item.deployed and true or false },
    { "done_at", item.done_at }, { "merged_sha", item.merged_sha }, { "created_at", item.created_at } })
end

-- queue.json's text: only what the user's commands set, never derived state.
function M.encode(q)
  local items = {}
  for i, item in ipairs(q.items) do items[i] = stored(item) end
  return util.json(util.json_object({ { "version", 1 }, { "items", items } })) .. "\n"
end

function M.encode_suggestions(s)
  local out = {}
  for i, sug in ipairs(s.suggestions) do
    out[i] = util.json_object({ { "sid", sug.sid }, { "op", sug.op }, { "id", sug.id }, { "title", sug.title },
      { "order", sug.order }, { "agent", sug.agent }, { "other", sug.other },
      { "deployed", sug.deployed and true or false }, { "after", sug.after or {} }, { "created_at", sug.created_at } })
  end
  return util.json(util.json_object({ { "version", 1 }, { "next_sid", s.next_sid or (#out + 1) },
                                     { "suggestions", out } })) .. "\n"
end

return M
