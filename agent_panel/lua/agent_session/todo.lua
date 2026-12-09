-- `todo`: what waits on the user, for the controller to keep and the user to read in a shell.
--
--   agent-session todo [--json]
--   agent-session todo add "<line>" [--detail <text> | --detail-file <path>] [--where <text>]
--   agent-session todo done <id>
--
-- The store is <state>/todo.json, { next_id, items = [ { id, added_at, line, detail, where } ] }, written only
-- here, through a temp file and a rename, under a lock (an atomic mkdir of todo.json.lock beside it). Ids are t1, t2, ... and never reused within a store. Only the controller
-- writes it: `add` and `done` refuse when AGENT_SESSION_NAME is set (every agent's Claude has it). The listing puts
-- this repo's blocked agents first (from Rex, as `__ships` reads them), then the controller's asks, oldest first.
-- A missing store is an empty list; one that can't be parsed is reported and never overwritten. agent-panel reads
-- the same file for its Your turn box (read-only). Last come the stale off-list worktrees (fleet queue Phase B):
-- agent worktrees no queue item links or matches, idle for more than 5 days, each "review & delete". This source
-- never fails the listing: any error leaves it out with one warning.
local util = require("agent_session.util")

local M = {}

M.FILE = "todo.json"
M.DETAIL_MAX_BYTES = 65536  -- a longer detail is cut, with a note (the panel reads at most 1 MiB of the store)
M.LOCK_WAIT_S = 5  -- how long a write waits for another to finish
M.REX_FAILED = 2  -- `todo`'s exit code when Rex couldn't be read for blocked agents (an unparseable store is 1)
M.LOCK_STALE_S = 60  -- a lock older than this was left by a write that died: it is cleared
M.STALE_AFTER_S = 5 * 86400  -- an off-list worktree idle longer than this is listed to review and delete

-- Seconds since 1970 for a UTC calendar date (Howard Hinnant's days_from_civil).
local function days_from_civil(y, m, d)
  if m <= 2 then y = y - 1 end
  local era = math.floor(y / 400)
  local yoe = y - era * 400
  local mp = (m + 9) % 12
  local doy = math.floor((153 * mp + 2) / 5) + d - 1
  local doe = yoe * 365 + math.floor(yoe / 4) - math.floor(yoe / 100) + doy
  return era * 146097 + doe - 719468
end

-- An ISO 8601 timestamp ("2026-12-07T18:40:00Z", fractions and a +hh:mm offset allowed) as epoch seconds, or nil.
function M.iso_epoch(s)
  if type(s) ~= "string" then return nil end
  local y, mo, d, h, mi, sec, rest = s:match("^(%d%d%d%d)-(%d%d)-(%d%d)[T ](%d%d):(%d%d):(%d%d)(.*)$")
  if not y then return nil end
  rest = rest:gsub("^%.%d+", "")
  local offset = 0
  if rest ~= "Z" and rest ~= "" then
    local sign, oh, om = rest:match("^([+-])(%d%d):?(%d%d)$")
    if not sign then return nil end
    offset = (tonumber(oh) * 3600 + tonumber(om) * 60) * (sign == "-" and -1 or 1)
  end
  local days = days_from_civil(tonumber(y), tonumber(mo), tonumber(d))
  return days * 86400 + tonumber(h) * 3600 + tonumber(mi) * 60 + tonumber(sec) - offset
end

-- How long, floored to one unit: 45s, 3m, 2h, 4d (as the panel says it).
function M.fmt_age(seconds)
  local s = math.max(math.floor(seconds), 0)
  if s < 60 then return s .. "s" end
  if s < 3600 then return math.floor(s / 60) .. "m" end
  if s < 86400 then return math.floor(s / 3600) .. "h" end
  return math.floor(s / 86400) .. "d"
end

-- The panel's one line: control characters (newlines, tabs) become spaces, runs of spaces one, ends trimmed.
-- Text as valid UTF-8: each byte that doesn't start a valid sequence (a stray byte, a cut, overlong or surrogate
-- sequence) becomes U+FFFD, so the store stays JSON the panel can read.
function M.utf8_clean(s)
  if not s:find("[\128-\255]") then return s end
  local out, i, n = {}, 1, #s
  while i <= n do
    local c = s:byte(i)
    local len = 0
    if c < 0x80 then len = 1
    elseif c >= 0xC2 and c <= 0xDF then len = 2
    elseif c >= 0xE0 and c <= 0xEF then len = 3
    elseif c >= 0xF0 and c <= 0xF4 then len = 4 end
    local ok = len > 0 and i + len - 1 <= n
    if ok and len > 1 then
      for k = i + 1, i + len - 1 do
        local b = s:byte(k)
        if b < 0x80 or b > 0xBF then ok = false end
      end
      local b2 = s:byte(i + 1)
      if (c == 0xE0 and b2 < 0xA0) or (c == 0xED and b2 > 0x9F) or (c == 0xF0 and b2 < 0x90)
          or (c == 0xF4 and b2 > 0x8F) then
        ok = false
      end
    end
    if ok then
      out[#out + 1] = s:sub(i, i + len - 1)
      i = i + len
    else
      out[#out + 1] = "\239\191\189"
      i = i + 1
    end
  end
  return table.concat(out)
end

-- A detail of at most DETAIL_MAX_BYTES, cut with a note saying how long it was.
function M.cap_detail(s)
  if #s <= M.DETAIL_MAX_BYTES then return s end
  return s:sub(1, M.DETAIL_MAX_BYTES) .. "\n[cut: the detail was " .. #s .. " bytes; the first "
    .. M.DETAIL_MAX_BYTES .. " are kept]"
end

function M.clean_line(s)
  return (s:gsub("%c", " "):gsub("  +", " "):gsub("^ ", ""):gsub(" $", ""))
end

-- Whether a decoded store has the shape this file writes.
function M.valid(data)
  if type(data) ~= "table" or type(data.items) ~= "table" then return false end
  for _, item in ipairs(data.items) do
    if type(item) ~= "table" or type(item.id) ~= "string" or type(item.line) ~= "string" then return false end
  end
  return true
end

-- The number for the next id: past next_id and past every id the store holds, so none is reused.
function M.next_number(data)
  local n = tonumber(data.next_id) or 1
  for _, item in ipairs(data.items) do
    local k = tonumber(item.id:match("^t(%d+)$") or "")
    if k and k >= n then n = k + 1 end
  end
  return math.floor(n)
end

local function str(v)
  if type(v) == "string" then return v end
  return nil
end

-- A worktree's Claude transcript dir: <config>/projects/<its path, every byte outside [A-Za-z0-9] as "-"> (the
-- panel's mapping, agent_panel/session.py).
function M.transcript_dir(config, path)
  return config .. "/projects/" .. path:gsub("[^A-Za-z0-9]", "-")
end

-- A worktree's last activity (epoch seconds): the newer of its newest transcript's mtime and, when Rex's root record
-- says idle or done, that record's time (the user's decision 9). nil with neither, and nil while its Claude is
-- working, blocked or errored: that agent isn't idle, so it is never stale (as the panel's tree.idle_for).
function M.last_activity(mtime, rec)
  local at = mtime
  if type(rec) == "table" and rec.state ~= nil and rec.state ~= "idle" and rec.state ~= "done" then return nil end
  if type(rec) == "table" and (rec.state == "idle" or rec.state == "done") then
    local t = M.iso_epoch(rec.updated_at)
    if t and (at == nil or t > at) then at = t end
  end
  return at
end

-- The agent worktrees (`names`, in order) that no item links or matches (an inferred row, the git fallback's own,
-- is not a link) and whose last activity, `last_of(name)`, is more than STALE_AFTER_S before `now`:
-- { { name, idle_s } }. A worktree with no activity time is never stale.
function M.stale_from(items, names, last_of, now)
  local known = {}
  for _, it in ipairs(items or {}) do
    if not it.inferred then
      if it.agent then known[it.agent] = true end
      for _, m in ipairs(it.matches or {}) do known[m] = true end
    end
  end
  local out = {}
  for _, name in ipairs(names) do
    if not known[name] then
      local last = last_of(name)
      if last and now - last > M.STALE_AFTER_S then
        out[#out + 1] = { name = name, idle_s = math.floor(now - last) }
      end
    end
  end
  return out
end

-- The newest *.jsonl file's mtime in a transcript dir, or nil.
local function newest_transcript(dir)
  local r = util.run({ "sh", "-c", 'ls -t "$1"/*.jsonl 2>/dev/null | head -n 1', "sh", dir }, { stderr = false })
  local path = r.ok and util.strip_newlines(r.stdout) or ""
  if path == "" then return nil end
  return util.mtime(path)
end

-- Each open agent session's Claude root record, by name, from one Rex listing; {} when Rex can't be read.
local function rex_records(cfg, names)
  local out = {}
  pcall(function()
    local rexids, ships = require("agent_session.rexids"), require("agent_session.ships")
    local open = rexids.sessions()
    local attached = rex.call("session.attach_all", { event_scope = "session" }) ~= nil
    for _, name in ipairs(names) do
      local sid = rexids.agent_sid(cfg, name, open)
      local block = sid and rexids.agent_block(sid, nil, { attached = attached,
                                                           saved = rexids.saved_block(cfg.worktrees .. "/" .. name) })
      if block then
        local _, _, raw = ships.program_status(sid, block, attached)
        if raw and ships.is_claude(raw) then out[name] = raw end
      end
    end
  end)
  return out
end

-- This repo's stale off-list worktrees, from the queue as `queue --json` reads it (never changed here).
function M.stale_off_list(cfg, now)
  local v = require("agent_session.queue").view(cfg)
  -- A source whose rows couldn't be read can't say which ships have a row: nothing is stale.
  if v.source and not v.source.cached then return {} end
  local names = require("agent_session.inspect").agent_names(cfg)
  local config = util.getenv("CLAUDE_CONFIG_DIR") or ((util.getenv("HOME") or "") .. "/.claude")
  local recs = rex_records(cfg, names)
  return M.stale_from(v.items, names, function(name)
    return M.last_activity(newest_transcript(M.transcript_dir(config, cfg.worktrees .. "/" .. name)), recs[name])
  end, now)
end

-- The store: the decoded data, or an empty list when the file is missing; nil and a message when it can't be parsed.
local function load(path)
  local text = util.read(path)
  if text == nil then
    if util.test("-e", path) then return nil, path .. " can't be read" end
    return { next_id = 1, items = {} }
  end
  local ok, data = pcall(rex.json.decode, text)
  if not ok or not M.valid(data) then return nil, path .. " can't be read as a todo list" end
  return data
end

local function item_object(item)
  return util.json_object({ { "id", item.id }, { "added_at", str(item.added_at) }, { "line", item.line },
                            { "detail", str(item.detail) }, { "where", str(item.where) } })
end

local function save(path, data)
  local items = {}
  for i, item in ipairs(data.items) do items[i] = item_object(item) end
  local text = util.json(util.json_object({ { "next_id", data.next_id }, { "items", items } })) .. "\n"
  local ok, err = util.write_atomic(path, text)
  if not ok then util.die("can't write " .. path .. ": " .. tostring(err)) end
end

-- Agents never write the store. An agent's Claude has AGENT_SESSION_NAME, but one Rex restored after a restart has
-- lost it, so a checkout that is a linked worktree in <repo>-worktrees/ counts as an agent's too (as the Stop hook
-- tells). The controller runs in the main checkout.
local function refuse_agents(cfg)
  local name = util.getenv("AGENT_SESSION_NAME")
  if name then
    util.die("agents don't write todo items (AGENT_SESSION_NAME is " .. name .. "); ask the controller")
  end
  local r = util.run({ "git", "rev-parse", "--show-toplevel" }, { stderr = false })
  local top = r.ok and util.strip_newlines(r.stdout) or ""
  if top ~= "" and top ~= cfg.root and util.dirname(top) == cfg.worktrees then
    util.die("agents don't write todo items (this is agent worktree " .. util.basename(top) .. "); ask the controller")
  end
end

-- Run fn holding the store's lock (util.with_lock), so two writes can't both read the same next_id.
local function with_lock(path, fn)
  return util.with_lock(path .. ".lock", { wait_s = M.LOCK_WAIT_S, stale_s = M.LOCK_STALE_S,
    busy = function(dir)
      return "the todo list is locked (" .. dir .. "); try again, or remove that directory if no todo command runs"
    end }, fn)
end

-- The store for writing: dies when it can't be parsed, so it is never overwritten.
local function load_for_write(path)
  local data, err = load(path)
  if not data then util.die(err .. "; refusing to overwrite it") end
  return data
end

local function add(argv, cfg, usage, path)
  local line, detail, detail_file, where
  local i = 3
  while argv[i] ~= nil do
    local a = argv[i]
    if a == "--detail" or a == "--detail-file" or a == "--where" then
      local v = argv[i + 1]
      if v == nil then usage() end
      if a == "--detail" then detail = v elseif a == "--detail-file" then detail_file = v else where = v end
      i = i + 2
    elseif a:sub(1, 2) == "--" or line ~= nil then
      usage()
    else
      line = a
      i = i + 1
    end
  end
  if line == nil or (detail and detail_file) then usage() end
  line = M.clean_line(M.utf8_clean(line))
  if line == "" then util.die("todo add: the line is empty") end
  if detail_file then
    local p = detail_file
    if p:sub(1, 1) ~= "/" then p = (util.args.cwd or ".") .. "/" .. p end
    detail = util.read(p)
    if detail == nil then util.die("can't read " .. detail_file) end
  end
  if detail then detail = M.utf8_clean(M.cap_detail(detail)) end
  if where then
    where = M.clean_line(M.utf8_clean(where))
    if where == "" then where = nil end
  end
  refuse_agents(cfg)
  util.must({ "mkdir", "-p", cfg.state })
  local id = with_lock(path, function()
    local data = load_for_write(path)
    local n = M.next_number(data)
    data.items[#data.items + 1] = { id = "t" .. n, added_at = os.date("!%Y-%m-%dT%H:%M:%SZ"), line = line,
                                     detail = detail, where = where }
    data.next_id = n + 1
    save(path, data)
    return "t" .. n
  end)
  io.stdout:write(id, "\n")
  return 0
end

local function done(argv, cfg, path, usage)
  local id = argv[3]
  if id == nil or argv[4] ~= nil then usage() end
  refuse_agents(cfg)
  util.must({ "mkdir", "-p", cfg.state })  -- for the lock; a missing store is then "no todo item"
  local found = with_lock(path, function()
    local data = load_for_write(path)
    local kept, hit = {}, nil
    for _, item in ipairs(data.items) do
      if item.id == id then hit = item else kept[#kept + 1] = item end
    end
    if not hit then util.die("no todo item " .. id .. " (see agent-session todo)") end
    data.items = kept
    data.next_id = M.next_number({ next_id = data.next_id, items = { hit } })
    save(path, data)
    return hit
  end)
  io.stdout:write(id, " done: ", found.line, "\n")
  return 0
end

-- Items oldest first (added_at, then id number); one without a good added_at last, as the panel puts it.
local function sorted(items)
  local list = {}
  for i, item in ipairs(items) do list[i] = item end
  local function key(item)
    return M.iso_epoch(item.added_at) or math.huge, tonumber(item.id:match("^t(%d+)$") or "") or 0
  end
  table.sort(list, function(a, b)
    local at, an = key(a)
    local bt, bn = key(b)
    if at ~= bt then return at < bt end
    return an < bn
  end)
  return list
end

local function indent(text)
  local out = {}
  for line in util.lines(text) do out[#out + 1] = "    " .. line end
  return table.concat(out, "\n")
end

local function list(argv, cfg, usage, path)
  local as_json = argv[2] == "--json"
  if (argv[2] ~= nil and not as_json) or argv[3] ~= nil then usage() end
  local repo = util.basename(cfg.root)
  local blocked = {}
  local ok, got = pcall(function() return require("agent_session.ships").blocked(cfg) end)
  local rex_err = nil
  if ok then
    blocked = got
  else  -- a die message, an exit's status, or the error itself
    rex_err = util.die_message(got)
      or (type(got) == "table" and got.code and ("exit status " .. tostring(got.code)))
      or tostring(got)
  end
  local data, err = load(path)
  local items = sorted(data and data.items or {})
  local now = os.time()
  local stale, stale_err = {}, nil
  local stale_ok, stale_got = pcall(M.stale_off_list, cfg, now)
  if stale_ok then
    stale = stale_got
  else
    stale_err = util.die_message(stale_got) or tostring(stale_got)
  end

  if as_json then
    local b, it = {}, {}
    for i, s in ipairs(blocked) do
      local since = M.iso_epoch(s.updated_at)
      b[i] = util.json_object({ { "name", s.name }, { "kind", str(s.kind) }, { "question", str(s.msg) },
                                { "since", str(s.updated_at) }, { "waited_s", since and math.max(now - since, 0) } })
    end
    for i, item in ipairs(items) do it[i] = item_object(item) end
    local st = {}
    for i, w in ipairs(stale) do st[i] = util.json_object({ { "name", w.name }, { "idle_s", w.idle_s } }) end
    io.stdout:write(util.json(util.json_object({ { "repo", repo }, { "blocked", b }, { "blocked_read", rex_err == nil },
                                               { "items", it }, { "items_read", data ~= nil }, { "stale", st } })), "\n")
  else
    local out = { "Your turn in " .. repo .. " (this repo only)" }
    if rex_err then
      out[#out + 1] = ""
      out[#out + 1] = "blocked agents couldn't be read from Rex: " .. rex_err
    end
    for _, s in ipairs(blocked) do
      local since = M.iso_epoch(s.updated_at)
      local head = "⚑ " .. s.name .. " · " .. (str(s.kind) or "blocked")
      if since then head = head .. " · waited " .. M.fmt_age(now - since) end
      out[#out + 1] = ""
      out[#out + 1] = head
      if str(s.msg) then out[#out + 1] = indent(s.msg) end
    end
    for _, item in ipairs(items) do
      local at = M.iso_epoch(item.added_at)
      out[#out + 1] = ""
      out[#out + 1] = item.id .. " · " .. (at and M.fmt_age(now - at) or "?") .. " · " .. item.line
      if str(item.where) then out[#out + 1] = "    where: " .. item.where end
      if str(item.detail) and item.detail ~= "" then out[#out + 1] = indent(item.detail) end
    end
    for _, w in ipairs(stale) do
      out[#out + 1] = ""
      out[#out + 1] = "▸ review & delete: " .. w.name .. " (idle " .. M.fmt_age(w.idle_s) .. ")"
    end
    if #blocked == 0 and #items == 0 and #stale == 0 and data and not rex_err then
      out[#out + 1] = ""
      out[#out + 1] = "nothing waits on you"
    end
    io.stdout:write(table.concat(out, "\n"), "\n")
  end
  if rex_err then util.warn("couldn't read Rex, so blocked agents aren't listed: " .. rex_err) end
  if stale_err then util.warn("couldn't list stale worktrees: " .. stale_err) end
  if not data then
    util.warn(err .. "; left as it is")
    return 1
  end
  if rex_err then return M.REX_FAILED end
  return 0
end

function M.todo(args, cfg, usage)
  local argv = args.argv
  local path = cfg.state .. "/" .. M.FILE
  if argv[2] == "add" then return add(argv, cfg, usage, path) end
  if argv[2] == "done" then return done(argv, cfg, path, usage) end
  return list(argv, cfg, usage, path)
end

return M
