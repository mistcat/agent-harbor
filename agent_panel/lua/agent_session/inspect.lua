-- `ls` and `peek`: look at the agents without changing anything. Same output as cmd_ls/cmd_peek
-- in the bash agent-session they replace.
local util = require("agent_session.util")
local rexids = require("agent_session.rexids")
local hooks = require("agent_session.hooks")

local M = {}

-- The most a format or blob_read reply may carry (the server's own cap, 960 KiB).
local MAX_BYTES = 983040

-- The worktree names under cfg.worktrees, as `"$WORKTREES"/*/` lists them: directories (or links
-- to them), no dotfiles, sorted. find, NUL-separated, not `ls`: nothing in the caller's environment
-- (CLICOLOR_FORCE, LS_COLORS) dresses up its output, and a name can hold any character.
function M.worktree_names(cfg)
  local r = util.run({ "find", "-L", cfg.worktrees, "-mindepth", "1", "-maxdepth", "1", "-type", "d", "-print0" },
                     { stderr = false })
  local names = {}
  -- Not r.ok: find also fails over an entry it can't follow (a link loop), after listing the rest.
  for path in r.stdout:gmatch("([^%z]+)%z") do
    local name = path:match("([^/]*)$")
    if name ~= "" and name:sub(1, 1) ~= "." then names[#names + 1] = name end
  end
  table.sort(names)
  return names
end

-- The worktree_names that `new` made (rexids.made_by_us): the agents `ls` and `__ships` list.
function M.agent_names(cfg)
  local names = {}
  for _, name in ipairs(M.worktree_names(cfg)) do
    if rexids.made_by_us(cfg.worktrees .. "/" .. name) then names[#names + 1] = name end
  end
  return names
end

-- A directory's real path (`cd <path> && pwd -P`), or nil when it can't be resolved.
local function real(path)
  local r = util.run({ "/bin/sh", "-c", 'cd "$1" 2>/dev/null && pwd -P', "sh", path }, { stderr = false })
  local p = r.ok and util.strip_newlines(r.stdout) or ""
  if p == "" then return nil end
  return p
end

-- The repo's other linked worktrees, the ones `new` didn't make (`git worktree list`, less the main
-- checkout, the agents and any whose folder is gone): { name, branch } each. Two lists: those directly
-- in cfg.worktrees, named by folder, and those elsewhere, named by path.
local function unmanaged(cfg, agents)
  local inside, outside = {}, {}
  local r = util.run({ "git", "-C", cfg.root, "worktree", "list", "--porcelain", "-z" }, { stderr = false })
  if not r.ok then return inside, outside end
  local skip = {}
  for _, name in ipairs(agents) do
    local p = real(cfg.worktrees .. "/" .. name)
    if p then skip[p] = true end
  end
  local home = real(cfg.worktrees)
  local first, entry = true, {}
  local function finish()
    if entry.path then
      if first then
        first = false -- git lists the main checkout first
      elseif not entry.bare then
        local p = real(entry.path)
        if p and not skip[p] then
          local dir, base = p:match("^(.*)/([^/]+)$")
          if home and dir == home then
            inside[#inside + 1] = { name = base, branch = entry.branch or "" }
          else
            outside[#outside + 1] = { name = entry.path, branch = entry.branch or "" }
          end
        end
      end
    end
    entry = {}
  end
  for field in r.stdout:gmatch("([^%z]*)%z") do
    if field == "" then
      finish()
    else
      local key, val = field:match("^(%S+) ?(.*)$")
      if key == "worktree" then
        entry.path = val
      elseif key == "branch" then
        entry.branch = (val:gsub("^refs/heads/", ""))
      elseif key == "bare" then
        entry.bare = true
      end
    end
  end
  finish()
  table.sort(outside, function(a, b) return a.name < b.name end)
  return inside, outside
end

-- LS_VALUES columns, "<label> <value>" each, from the values setup saved ("-" when missing).
local function value_cols(cfg, wt)
  local cols = ""
  if #cfg.ls_values > 0 then
    local saved = {}
    if wt then
      local ok, values = pcall(hooks.read_values, wt)
      for _, kv in ipairs(ok and values.vars or {}) do saved[kv[1]] = kv[2] end
    end
    for _, c in ipairs(cfg.ls_values) do
      cols = cols .. string.format("%s %-5s ", c.label, saved[c.key] or "-")
    end
  end
  return cols
end

-- Every linked worktree: the agents `new` made with their Rex state, and any other (a hand-made one)
-- marked "(not managed)" in place of it. Sorted by name in cfg.worktrees, then any elsewhere by path.
function M.ls(args, cfg)
  local agents = M.agent_names(cfg)
  local rows = {}
  for _, name in ipairs(agents) do rows[#rows + 1] = { name = name, managed = true } end
  local inside, outside = unmanaged(cfg, agents)
  for _, e in ipairs(inside) do rows[#rows + 1] = e end
  table.sort(rows, function(a, b) return a.name < b.name end)
  for _, e in ipairs(outside) do rows[#rows + 1] = e end
  for _, row in ipairs(rows) do
    local name = row.name
    if row.managed then
      local wt = cfg.worktrees .. "/" .. name
      local branch = util.strip_newlines(util.sh({ "git", "-C", wt, "branch", "--show-current" }).stdout)
      local state = rexids.agent_sid(cfg, name) and "open" or "closed"
      io.stdout:write(string.format("%-28s %-36s %srex %s\n", name, branch, value_cols(cfg, wt), state))
    else
      io.stdout:write(string.format("%-28s %-36s %s(not managed)\n", name, row.branch, value_cols(cfg, nil)))
    end
  end
  return 0
end

-- Claude's screen (rexids.agent_block) as `rex capture --trim --unwrap` prints it: soft-wrapped lines joined,
-- no trailing blanks, ending in a newline.
local function agent_screen(sid)
  local block, err = rexids.agent_block(sid)
  if err then util.die("can't read Rex session " .. sid .. ": " .. err) end
  if not block then util.die("no Agent tab in Rex session " .. sid) end
  local function fail(err) util.die("can't read the Agent tab of Rex session " .. sid .. ": " .. tostring(err)) end
  -- A long-running agent's scrollback can be megabytes, more than one reply holds (the server
  -- refuses it as too_large), so take it in parts: format's first part, then blob_read the rest.
  local r, ferr = rex.block.call("com.superlogical.terminal", "format",
                                 { session_id = sid, block_id = block, trim = true, unwrap = true,
                                   max_bytes = MAX_BYTES })
  if not r then fail(ferr) end
  local parts = { r.content or "" }
  if r.id then
    local offset = #parts[1]
    while true do
      local b, berr = rex.block.call("com.superlogical.terminal", "blob_read",
                                     { session_id = sid, block_id = block, id = r.id, offset = offset,
                                       max_bytes = MAX_BYTES })
      if not b then fail(berr) end
      local data = b.data or ""
      parts[#parts + 1] = data
      offset = offset + #data
      if b.eof then break end
      if data == "" then fail("the screen text stopped short") end
    end
  end
  return table.concat(parts) .. "\n"
end

function M.peek(args, cfg, usage)
  local name = args.argv[2]
  local lines = args.argv[3] or "40"
  if name == nil or name == "" then usage() end
  local sid = rexids.agent_sid(cfg, name)
  if not sid then
    util.die("no open Rex session for '" .. name .. "' (saved ID or label '" .. cfg.prefix .. name .. "')")
  end
  -- tail itself keeps the last lines, so `lines` means exactly what it did (and a bad count is
  -- tail's own complaint).
  local r = util.sh({ "tail", "-n", lines }, { stdin = agent_screen(sid) })
  io.stdout:write(r.stdout)
  if not r.ok then return util.status(r) end
  return 0
end

return M
