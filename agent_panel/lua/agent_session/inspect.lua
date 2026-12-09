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

-- LS_VALUES entries for a worktree, in config order: { label, value } each, value the one setup saved, or nil (wt nil,
-- no file, or no such key). `ls` prints them; `__ships --wide` passes them to the panel.
function M.ls_values(cfg, wt)
  local saved = {}
  if wt and #(cfg.ls_values or {}) > 0 then
    local ok, values = pcall(hooks.read_values, wt)
    for _, kv in ipairs(ok and values.vars or {}) do saved[kv[1]] = kv[2] end
  end
  local out = {}
  for _, c in ipairs(cfg.ls_values or {}) do out[#out + 1] = { label = c.label, value = saved[c.key] } end
  return out
end

-- LS_VALUES columns, "<label> <value>" each ("-" when missing).
local function value_cols(cfg, wt)
  local cols = ""
  for _, v in ipairs(M.ls_values(cfg, wt)) do
    cols = cols .. string.format("%s %-5s ", v.label, v.value or "-")
  end
  return cols
end

-- Every worktree but the main checkout. The agents are agent_names' (the folders `__ships` lists, so
-- the two always agree, even where git's record of a folder is stale), with their Rex state. Then
-- every other worktree git lists (less bare ones and those git marks prunable, their folder gone):
-- one directly in cfg.worktrees is "(not managed)" (`new` never made it there, or __ships would list
-- it); one elsewhere is an agent if made_by_us says so (moved, say: named by its path, its Rex state
-- from its saved ID), else "(not managed)". Sorted by name in cfg.worktrees, then by path.
function M.ls(args, cfg)
  local home = util.realpath(cfg.worktrees)
  local function in_home(path)
    local dir = util.dirname(path)
    return home ~= nil and (dir == home or dir == cfg.worktrees or util.realpath(dir) == home)
  end
  local inside, outside, agents = {}, {}, {}
  for _, name in ipairs(M.agent_names(cfg)) do
    local wt = cfg.worktrees .. "/" .. name
    agents[name] = { name = name, wt = wt, managed = true, state = rexids.agent_sid(cfg, name) and "open" or "closed" }
    inside[#inside + 1] = agents[name]
  end
  local list = util.worktree_list(cfg.root) or {}
  for i = 2, #list do -- git lists the main checkout first
    local w = list[i]
    if not w.bare and not w.prunable then
      if in_home(w.path) then
        local name = util.basename(w.path)
        if agents[name] then
          agents[name].branch = w.branch
        else
          inside[#inside + 1] = { name = name, branch = w.branch }
        end
      elseif rexids.made_by_us(w.path) then
        local id = rexids.saved(w.path)
        outside[#outside + 1] = { name = w.path, branch = w.branch, wt = w.path, managed = true,
                                  state = id and rexids.session_open(id) and "open" or "closed" }
      else
        outside[#outside + 1] = { name = w.path, branch = w.branch }
      end
    end
  end
  table.sort(inside, function(a, b) return a.name < b.name end)
  table.sort(outside, function(a, b) return a.name < b.name end)
  for _, e in ipairs(outside) do inside[#inside + 1] = e end
  for _, row in ipairs(inside) do
    if row.managed then
      -- An agent git's listing didn't match (its record is stale): its branch from the folder itself.
      local branch = row.branch
        or util.strip_newlines(util.sh({ "git", "-C", row.wt, "branch", "--show-current" }).stdout)
      io.stdout:write(string.format("%-28s %-36s %srex %s\n", row.name, branch, value_cols(cfg, row.wt), row.state))
    else
      io.stdout:write(string.format("%-28s %-36s %s(not managed)\n", row.name, row.branch, value_cols(cfg, nil)))
    end
  end
  return 0
end

-- Claude's screen (rexids.agent_block) as `rex capture --trim --unwrap` prints it: soft-wrapped lines joined,
-- no trailing blanks, ending in a newline.
local function agent_screen(sid, wt)
  local block, err = rexids.agent_block(sid, nil, { saved = rexids.saved_block(wt) })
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
  local r = util.sh({ "tail", "-n", lines }, { stdin = agent_screen(sid, cfg.worktrees .. "/" .. name) })
  io.stdout:write(r.stdout)
  if not r.ok then return util.status(r) end
  return 0
end

return M
