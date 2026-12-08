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
-- the same file for its Your turn box (read-only).
local util = require("agent_session.util")

local M = {}

M.FILE = "todo.json"
M.DETAIL_MAX_BYTES = 65536  -- a longer detail is cut, with a note (the panel reads at most 1 MiB of the store)
M.LOCK_WAIT_S = 5  -- how long a write waits for another to finish
M.REX_FAILED = 2  -- `todo`'s exit code when Rex couldn't be read for blocked agents (an unparseable store is 1)
M.LOCK_STALE_S = 60  -- a lock older than this was left by a write that died: it is cleared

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

-- A directory's modification time in epoch seconds, or nil (BSD stat, else GNU stat).
local function mtime(path)
  local r = util.run({ "/usr/bin/stat", "-f", "%m", path }, { stderr = false })
  if not r.ok then r = util.run({ "stat", "-c", "%Y", path }, { stderr = false }) end
  if not r.ok then return nil end
  return tonumber(util.strip_newlines(r.stdout))
end

local function stale(path)
  local t = mtime(path)
  return t ~= nil and os.time() - t > M.LOCK_STALE_S
end

-- Clear the lock at dir if it is stale. Only one waiter does this at a time: it holds a second lock, dir.break, and
-- checks the lock's age again under it, so a lock another waiter took a moment ago is never removed. A breaker that
-- is itself stale (its waiter died) is removed, for the next pass.
local function break_stale(dir)
  local breaker = dir .. ".break"
  if not util.run({ "mkdir", breaker }, { stderr = false }).ok then
    if stale(breaker) then util.run({ "rmdir", breaker }, { stderr = false }) end
    return
  end
  if stale(dir) then util.run({ "rm", "-rf", dir }, { stderr = false }) end
  util.run({ "rmdir", breaker }, { stderr = false })
end

-- Run fn holding the store's lock, so two writes can't both read the same next_id. The lock is a directory made
-- with mkdir (atomic) holding its owner's token file. A write waits up to LOCK_WAIT_S for it, checking at most once a
-- second whether it is older than LOCK_STALE_S and, if so, clearing it (break_stale). Afterwards it removes its own
-- token and then the directory, whether fn returned or died; that rmdir can't remove a lock someone else holds now,
-- since theirs has their token in it.
local function with_lock(path, fn)
  local dir = path .. ".lock"
  local deadline = os.time() + M.LOCK_WAIT_S
  local checked = nil
  while not util.run({ "mkdir", dir }, { stderr = false }).ok do
    local now = os.time()
    if checked ~= now then
      checked = now
      if stale(dir) then break_stale(dir) end
    end
    if now >= deadline then
      util.die("the todo list is locked (" .. dir .. "); try again, or remove that directory if no todo command runs")
    end
    util.run({ "sleep", "0.1" })
  end
  local token = dir .. "/" .. util.basename(util.tmp_name("owner"))
  util.write_atomic(token, "")
  local ok, result = pcall(fn)
  os.remove(token)
  util.run({ "rmdir", dir }, { stderr = false })
  if not ok then error(result, 0) end
  return result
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

  if as_json then
    local b, it = {}, {}
    for i, s in ipairs(blocked) do
      local since = M.iso_epoch(s.updated_at)
      b[i] = util.json_object({ { "name", s.name }, { "kind", str(s.kind) }, { "question", str(s.msg) },
                                { "since", str(s.updated_at) }, { "waited_s", since and math.max(now - since, 0) } })
    end
    for i, item in ipairs(items) do it[i] = item_object(item) end
    io.stdout:write(util.json(util.json_object({ { "repo", repo }, { "blocked", b }, { "blocked_read", rex_err == nil },
                                               { "items", it }, { "items_read", data ~= nil } })), "\n")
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
    if #blocked == 0 and #items == 0 and data and not rex_err then
      out[#out + 1] = ""
      out[#out + 1] = "nothing waits on you"
    end
    io.stdout:write(table.concat(out, "\n"), "\n")
  end
  if rex_err then util.warn("couldn't read Rex, so blocked agents aren't listed: " .. rex_err) end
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
