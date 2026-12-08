-- The roadmap-file order source (design "Revision 2026-12-07", seam 4): the first Markdown table under a
-- heading (default "Roadmap"), or a numbered list when that section has no table. `parse` is pure; `read`
-- reads the file in the repo's main checkout. The queue never writes the file.
local util = require("agent_session.util")
local model = require("agent_session.queue_model")

local M = {}

local COLUMNS = { id = "id", title = "title", status = "status", epic = "epic", after = "after",
                  description = "description", ["done in"] = "done_in" }

local function trim(s)
  return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

local function lines_of(text)
  local out = {}
  text = text:gsub("\r\n", "\n")
  if text:sub(-1) ~= "\n" then text = text .. "\n" end
  for line in text:gmatch("([^\n]*)\n") do out[#out + 1] = line end
  return out
end

-- Each line's number with its heading level and text (nil when it isn't one), skipping fenced lines.
local function scan(lines)
  local out, fence = {}, nil
  for n, line in ipairs(lines) do
    local mark = line:match("^%s*(```)") or line:match("^%s*(~~~)")
    if fence then
      if mark == fence then fence = nil end
    elseif mark then
      fence = mark
    else
      local hashes, rest = line:match("^(#+)%s+(.-)%s*$")
      local entry = { n = n, line = line }
      if hashes and #hashes <= 6 then
        entry.level = #hashes
        entry.heading = trim((rest:gsub("%s+#+$", "")))
      end
      out[#out + 1] = entry
    end
  end
  return out
end

-- A table line's cells: split on | not preceded by \, \| kept as |, each trimmed, the outer pipes' empty
-- cells dropped.
local function cells(line)
  local s = trim(line)
  local out, cur, i = {}, {}, 1
  while i <= #s do
    local c = s:sub(i, i)
    if c == "\\" and s:sub(i + 1, i + 1) == "|" then
      cur[#cur + 1] = "|"
      i = i + 2
    else
      if c == "|" then
        out[#out + 1] = table.concat(cur)
        cur = {}
      else
        cur[#cur + 1] = c
      end
      i = i + 1
    end
  end
  out[#out + 1] = table.concat(cur)
  for k, v in ipairs(out) do out[k] = trim(v) end
  if out[1] == "" then table.remove(out, 1) end
  if #out > 0 and out[#out] == "" and s:sub(-1) == "|" and s:sub(-2, -2) ~= "\\" then table.remove(out) end
  return out
end

local function is_row(line)
  return line:match("^%s*|") ~= nil
end

local function is_separator(line)
  if not is_row(line) then return false end
  local cs = cells(line)
  if #cs == 0 then return false end
  for _, c in ipairs(cs) do
    if not c:match("^:?%-+:?$") then return false end
  end
  return true
end

local function blank(s)
  if s == nil or s == "" then return nil end
  return s
end

-- A cell without its Markdown: [text](link) becomes text; backticks and * go; _ around a word goes.
local function plain(s)
  s = (s or ""):gsub("%[([^%]]*)%]%b()", "%1"):gsub("[`*]", "")
  return trim(s)
end

local function unwrap(word)
  return (word:gsub("^_+", ""):gsub("_+$", ""))
end

-- The After cell's ids, lowercased; words that aren't ids are dropped (unknown ids drop later, in derive).
local function after_ids(s)
  local out = {}
  for w in plain(s):gmatch("[^,%s]+") do
    local id = unwrap(w):lower()
    if model.valid_id(id) then out[#out + 1] = id end
  end
  return out
end

-- { cards, warnings, error }. cards in table order: { key, id, title, status, done_in, epic, after,
-- description, line }. warnings: { line, reason } for each skipped row.
function M.parse(text, heading)
  heading = heading or "Roadmap"
  local entries = scan(lines_of(text or ""))
  local want = heading:lower()
  local start, level
  for i, e in ipairs(entries) do
    if e.heading and e.heading:lower() == want then
      start, level = i, e.level
      break
    end
  end
  if not start then return { cards = {}, warnings = {}, error = 'no "' .. heading .. '" heading' } end
  local section = {}
  for i = start + 1, #entries do
    local e = entries[i]
    if e.level and e.level <= level then break end
    section[#section + 1] = e
  end

  local cards, warnings, taken = {}, {}, {}
  local function keep(card)
    if card.raw_id then
      local raw = unwrap(plain(card.raw_id))
      card.raw_id = nil
      card.id = raw:lower()
      if raw ~= "" and not model.valid_id(card.id) then
        warnings[#warnings + 1] = { line = card.line, reason = "bad ID '" .. raw .. "'" }
        return
      end
    end
    if card.id == "" then
      warnings[#warnings + 1] = { line = card.line, reason = "no ID" }
    elseif taken[card.id] then
      warnings[#warnings + 1] = { line = card.line, reason = "repeats " .. card.id }
    elseif card.title == nil or card.title == "" then
      warnings[#warnings + 1] = { line = card.line, reason = "no Title" }
    else
      taken[card.id] = true
      card.key = card.id
      cards[#cards + 1] = card
    end
  end

  -- The first table: a | line whose next (unfenced, adjacent) line is a separator.
  for i, e in ipairs(section) do
    local nxt = section[i + 1]
    if is_row(e.line) and nxt and nxt.n == e.n + 1 and is_separator(nxt.line) then
      local col = {}
      for k, name in ipairs(cells(e.line)) do
        local field = COLUMNS[unwrap(plain(name)):lower()]
        if field and not col[field] then col[field] = k end
      end
      if not col.id or not col.title then
        return { cards = {}, warnings = {}, error = "table needs ID and Title" }
      end
      local j, prev = i + 2, nxt.n
      while section[j] and section[j].n == prev + 1 and is_row(section[j].line) do
        local cs = cells(section[j].line)
        local function get(field) return col[field] and cs[col[field]] or nil end
        keep({ raw_id = get("id") or "", title = get("title"), status = blank(unwrap(plain(get("status")))),
               epic = blank(get("epic")), after = after_ids(get("after")), description = blank(get("description")),
               done_in = blank(get("done_in")), line = section[j].n })
        prev = section[j].n
        j = j + 1
      end
      return { cards = cards, warnings = warnings }
    end
  end

  -- No table: a numbered list, "1. FEAT-005: title" or "2. def-9 - title". Only top-level items (no indent),
  -- and only before the section's first subheading.
  local any = false
  for _, e in ipairs(section) do
    if e.level then break end
    local rest = e.line:match("^%d+%.%s+(.*)$")
    if rest then
      any = true
      rest = plain(rest)
      local id, tail = rest:match("^(%a+%-%d+)(.*)$")
      if not id then id, tail = rest:match("^(#%d+)(.*)$") end
      local title = tail and tail:match("^%s*[:%-]%s*(.-)%s*$")
      local bad = not id and rest:match("^([^%s:]+)%s*:")
      if id and title then
        keep({ id = id:lower(), title = title, after = {}, line = e.n })
      elseif id then
        warnings[#warnings + 1] = { line = e.n, reason = "no ':' or '-' after " .. id:lower() }
      elseif bad then
        warnings[#warnings + 1] = { line = e.n, reason = "bad ID '" .. unwrap(bad) .. "'" }
      else
        keep({ id = "", line = e.n })
      end
    end
  end
  if not any then return { cards = {}, warnings = {}, error = "no table under " .. heading } end
  return { cards = cards, warnings = warnings }
end

-- A file's modification time in epoch seconds, or nil (BSD stat, else GNU stat). The same helper is private in
-- todo.lua; move both to util when convenient.
local function mtime(path)
  local r = util.run({ "/usr/bin/stat", "-f", "%m", path }, { stderr = false })
  if not r.ok then r = util.run({ "stat", "-c", "%Y", path }, { stderr = false }) end
  if not r.ok then return nil end
  return tonumber(util.strip_newlines(r.stdout))
end

-- The source as it is on disk now, in the main checkout (never an agent's worktree): parse's result plus mtime.
-- src = { path, heading }.
function M.read(cfg, src)
  local path = cfg.root .. "/" .. src.path
  local text = util.read(path)
  if text == nil then return { cards = {}, warnings = {}, error = "file not found" } end
  local r = M.parse(text, src.heading or "Roadmap")
  r.mtime = mtime(path)
  return r
end

return M
