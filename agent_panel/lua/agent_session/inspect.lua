-- `ls` and `peek`: look at the agents without changing anything. Same output as cmd_ls/cmd_peek
-- in bin/agent-session-legacy.
local util = require("agent_session.util")
local rexids = require("agent_session.rexids")

local M = {}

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
  local r, ferr = rex.block.call("com.superlogical.terminal", "format",
                                 { session_id = sid, block_id = block, trim = true, unwrap = true })
  if not r then util.die("can't read the Agent tab of Rex session " .. sid .. ": " .. tostring(ferr)) end
  return (r.content or "") .. "\n"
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
  if not r.ok then return r.code > 0 and r.code or 1 end
  return 0
end

return M
