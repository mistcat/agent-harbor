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

-- The worktree_names that `new` made (rexids.made_by_us): the agents `__ships` lists.
function M.agent_names(cfg)
  local names = {}
  for _, name in ipairs(M.worktree_names(cfg)) do
    if rexids.made_by_us(cfg.worktrees .. "/" .. name) then names[#names + 1] = name end
  end
  return names
end

-- The repo's linked worktrees, from one `git worktree list --porcelain` (the newline form: `-z`
-- needs git 2.36): { path, branch } each, less the main checkout (git lists it first), bare
-- entries and any whose folder is gone. branch is "" when detached, as `branch --show-current` says.
local function linked_worktrees(cfg)
  local list = {}
  local r = util.run({ "git", "-C", cfg.root, "worktree", "list", "--porcelain" }, { stderr = false })
  if not r.ok then return list end
  local first, entry = true, {}
  local function finish()
    if entry.path then
      if first then
        first = false
      elseif not entry.bare and not entry.prunable and util.test("-d", entry.path) then
        list[#list + 1] = { path = entry.path, branch = entry.branch or "" }
      end
    end
    entry = {}
  end
  for line in (r.stdout .. "\n"):gmatch("([^\n]*)\n") do
    if line == "" then
      finish()
    else
      local key, val = line:match("^(%S+) ?(.*)$")
      if key == "worktree" then
        entry.path = val
      elseif key == "branch" then
        entry.branch = (val:gsub("^refs/heads/", ""))
      elseif key == "bare" or key == "prunable" then
        entry[key] = true
      end
    end
  end
  finish()
  return list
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

-- Every linked worktree: the agents `new` made (rexids.made_by_us) with their Rex state, and any
-- other (a hand-made one) marked "(not managed)" in place of it. Those directly in cfg.worktrees,
-- named by folder and sorted by name, then any elsewhere, by path.
function M.ls(args, cfg)
  local home = util.realpath(cfg.worktrees)
  local inside, outside = {}, {}
  for _, w in ipairs(linked_worktrees(cfg)) do
    -- git prints the path as it saved it; resolve it only when it doesn't match as written.
    local dir = util.dirname(w.path)
    if home and (dir == home or dir == cfg.worktrees or util.realpath(dir) == home) then
      local name = util.basename(w.path)
      local wt = cfg.worktrees .. "/" .. name
      inside[#inside + 1] = { name = name, branch = w.branch, wt = wt, managed = rexids.made_by_us(wt) }
    else
      outside[#outside + 1] = { name = w.path, branch = w.branch }
    end
  end
  table.sort(inside, function(a, b) return a.name < b.name end)
  table.sort(outside, function(a, b) return a.name < b.name end)
  for _, e in ipairs(outside) do inside[#inside + 1] = e end
  for _, row in ipairs(inside) do
    if row.managed then
      local state = rexids.agent_sid(cfg, row.name) and "open" or "closed"
      io.stdout:write(string.format("%-28s %-36s %srex %s\n", row.name, row.branch, value_cols(cfg, row.wt), state))
    else
      io.stdout:write(string.format("%-28s %-36s %s(not managed)\n", row.name, row.branch, value_cols(cfg, nil)))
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
