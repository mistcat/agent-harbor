-- `ls` and `peek`: look at the agents without changing anything. Same output as cmd_ls/cmd_peek
-- in the bash agent-session they replace.
local util = require("agent_session.util")
local rexids = require("agent_session.rexids")

local M = {}

-- The most a format or blob_read reply may carry (the server's own cap, 960 KiB).
local MAX_BYTES = 983040

-- The worktree names under cfg.worktrees, as `"$WORKTREES"/*/` lists them: directories (or links
-- to them), no dotfiles, sorted.
local function worktree_names(cfg)
  local r = util.run({ "ls", "-1", cfg.worktrees }, { stderr = false })
  local names = {}
  if not r.ok then return names end
  for name in util.lines(r.stdout) do
    if name ~= "" and name:sub(1, 1) ~= "." and util.test("-d", cfg.worktrees .. "/" .. name) then
      names[#names + 1] = name
    end
  end
  table.sort(names)
  return names
end

function M.ls(args, cfg)
  for _, name in ipairs(worktree_names(cfg)) do
    local wt = cfg.worktrees .. "/" .. name
    local branch = util.strip_newlines(util.sh({ "git", "-C", wt, "branch", "--show-current" }).stdout)
    local state = rexids.agent_sid(cfg, name) and "open" or "closed"
    io.stdout:write(string.format("%-28s %-36s rex %s\n", name, branch, state))
  end
  return 0
end

-- The Agent window's screen as `rex capture --trim --unwrap` prints it: soft-wrapped lines joined,
-- no trailing blanks, ending in a newline.
local function agent_screen(sid)
  local ok, err = rexids.attach(sid)
  if not ok then util.die("can't read Rex session " .. sid .. ": " .. tostring(err)) end
  local view, verr = rex.call("session.view", { session_id = sid })
  if not view then util.die("can't read Rex session " .. sid .. ": " .. tostring(verr)) end
  local block
  for _, w in ipairs(view.windows or {}) do
    if (w.label or ""):lower() == "agent" then
      block = w.focused_block_id
      break
    end
  end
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
