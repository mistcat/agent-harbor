-- Finding Rex sessions by the IDs agent-session saved, since Rex and agents rename sessions. Same
-- rules as the bash agent-session: a saved session that has closed is closed, whatever now holds
-- its label; only a worktree (or controller) with no saved ID falls back to the label, and only
-- under a PREFIX. A bare label (PREFIX=) is global, so it may be another repo's: never a fallback.
local util = require("agent_session.util")

local M = {}

-- Every open session. A failed listing dies rather than look like "none open" (which could, for
-- one, start a second controller).
--
-- The lookups below (session_open, by_label, agent_sid, controller_sid) list the sessions
-- themselves, once per call; a caller making many of them (`__ships`) lists once with
-- M.sessions() and passes that list as their last argument.
function M.sessions()
  local r, err = rex.call("session.list")
  if not r then util.die("can't list Rex sessions: " .. tostring(err)) end
  return r.sessions or {}
end

function M.session_open(id, list)
  for _, s in ipairs(list or M.sessions()) do
    if s.session_id == id then return true end
  end
  return false
end

-- The first open session with this label, or nil.
function M.by_label(label, list)
  for _, s in ipairs(list or M.sessions()) do
    if s.label == label then return s.session_id end
  end
  return nil
end

-- Attach this script to a session: every call on a session (view, new_window, destroy, block
-- methods) needs it. Returns true, or nil and the error.
function M.attach(id)
  local r, err = rex.call("session.attach", { session_id = id })
  if not r then return nil, err end
  return true
end

-- Close a session and every program in it. Returns true, or nil and the error. session.destroy
-- needs this script attached to the session; when attaching or destroying fails, `rex kill <id>`
-- (which attaches on its own) has a second go, so a rollback after a failed attach still closes it.
function M.destroy(id)
  local ok, err = M.attach(id)
  if ok then
    local r, derr = rex.call("session.destroy", { session_id = id })
    if r then return true end
    err = derr
  end
  local r = util.run({ "rex", "kill", id }, { stdout = false })
  if r.ok then return true end
  if r.stderr ~= "" then return nil, util.strip_newlines(r.stderr) end
  return nil, tostring(err)
end

-- A file in the worktree's own git dir (never shared with other worktrees), or nil. gd: that git
-- dir when the caller has already looked it up.
local function git_dir_file(worktree, name, gd)
  gd = gd or util.git_dir(worktree)
  if not gd then return nil end
  return gd .. "/" .. name
end

local function id_file(worktree)
  return git_dir_file(worktree, "agent-session-rex-id")
end

-- The last AGENT_SESSION_REX_ID= value in a .env's text, without \r, quotes or spaces, or nil.
function M.parse_env_id(text)
  local id
  for line in util.lines(text or "") do
    local v = line:match("^AGENT_SESSION_REX_ID=(.*)$")
    if v then id = v end
  end
  if id == nil then return nil end
  id = id:gsub("[\r\"' ]", "")
  if id == "" then return nil end
  return id
end

-- The Rex session ID `new` saved for the worktree, or nil.
function M.saved(worktree)
  local id = M.parse_env_id(util.read(worktree .. "/.env"))
  if id then return id end
  local f = id_file(worktree)
  local text = f and util.read(f)
  if not text then return nil end
  id = text:match("^([^\n]*)")
  if id == "" then return nil end
  return id
end

-- Save the ID: in the worktree's .env when git ignores it (appended in place, on a line of its
-- own), else in the worktree's git dir, else warn that the label is all that is left.
function M.save(worktree, id)
  local env = worktree .. "/.env"
  if util.run({ "git", "-C", worktree, "check-ignore", "-q", ".env" }).ok then
    local old = util.read(env)
    local f, err = io.open(env, "ab")
    if not f then util.die(tostring(err)) end
    local text = "AGENT_SESSION_REX_ID=" .. id .. "\n"
    if old and old ~= "" and old:sub(-1) ~= "\n" then text = "\n" .. text end
    local ok, werr = f:write(text)
    local cok, cerr = f:close()
    if not ok or not cok then util.die(tostring(werr or cerr)) end
    return
  end
  local ok, err = M.save_in_git_dir(worktree, id)
  if ok then return end
  if err then util.die(err) end
  util.warn("warning: couldn't save the Rex session ID; it will be found by its label")
end

-- Write the ID to the checkout's own git dir (agent-session-rex-id, as M.saved reads it). Returns
-- true; or nil and nil when there is no git dir to find; or nil and the write error.
function M.save_in_git_dir(checkout, id)
  local f = id_file(checkout)
  if not f then return nil, nil end
  local ok, err = util.write_atomic(f, id .. "\n")
  if not ok then return nil, tostring(err) end
  return true
end

-- Save the resolved inbox path for the agent-stop-hook of a Claude that Rex restored without the
-- env `new` launched it with: always in the worktree's own git dir (agent-session-inbox, one line),
-- never in .env. Returns true; or nil and nil when there is no git dir; or nil and the write error.
-- gd: as git_dir_file's.
function M.save_inbox(worktree, inbox, gd)
  local f = git_dir_file(worktree, "agent-session-inbox", gd)
  if not f then return nil, nil end
  local ok, err = util.write_atomic(f, inbox .. "\n")
  if not ok then return nil, tostring(err) end
  return true
end

-- Whether `new` made this worktree: a non-empty agent-session-inbox (every `new` writes it, right
-- after `git worktree add`) or agent-session-rex-id in the worktree's own git dir. Git-dir files
-- only: a .env can be copied from an agent's worktree, the private git dir can't. A worktree made
-- by hand (a release-* one) has neither: `__ships` leaves it out, `ls` marks it "(not managed)" and
-- `done` refuses it. gd: as
-- git_dir_file's; either way the git dir is looked up once for both files.
function M.made_by_us(worktree, gd)
  gd = gd or util.git_dir(worktree)
  if not gd then return false end
  for _, name in ipairs({ "agent-session-inbox", "agent-session-rex-id" }) do
    local text = util.read(gd .. "/" .. name)
    if text ~= nil and text:match("%S") ~= nil then return true end
  end
  return false
end

-- The agent's open Rex session, by saved ID (else by label, under a PREFIX only), or nil.
function M.agent_sid(cfg, name, list)
  local id = M.saved(cfg.worktrees .. "/" .. name)
  if id == nil then
    if cfg.prefix == "" then return nil end
    return M.by_label(cfg.prefix .. name, list)
  end
  if M.session_open(id, list) then return id end
  return nil
end

-- Which block in a session is Claude's, from its session.view: the block labelled "Claude" in the
-- window labelled exactly "Agent"; in a session made before that label, the first block in that
-- window (layers in order, blocks in order) not labelled "Agents" (the panel). Never the focused
-- block: the user may have clicked into the panel. Returns the block ID, or nil.
-- strict: only the block labelled "Claude" counts, no legacy fallback. The controller's liveness
-- check uses it, since a pane the user split into the window is not a live Claude.
M.AGENT_WINDOW = "Agent"
M.CLAUDE_LABEL = "Claude"

function M.claude_block_in(view, strict)
  for _, w in ipairs(type(view) == "table" and view.windows or {}) do
    if w.label == M.AGENT_WINDOW then
      local fallback
      for _, layer in ipairs(w.layers or {}) do
        for _, b in ipairs(layer.blocks or {}) do
          if b.block_id then
            if b.label == M.CLAUDE_LABEL then return b.block_id end
            -- "Agents" is panel.LABEL (not required here: panel requires this module).
            if not strict and fallback == nil and b.label ~= "Agents" then fallback = b.block_id end
          end
        end
      end
      return fallback
    end
  end
  return nil
end

-- Claude's block in open session id (see claude_block_in). Returns the block ID; or nil and nil
-- when the session has no such block; or nil and the error when attaching or reading it failed.
-- A read that worked also returns the view it read, third. Read-only: attaches this script and
-- reads the view, nothing else. strict: as claude_block_in's.
-- opts.attached: the caller already ran session.attach_all, so the view is read without attaching
-- first; only if that read fails does it attach and read once more (as harbor-actions.lua treats
-- a conflict). Without opts it attaches first, as before.
function M.agent_block(id, strict, opts)
  local view, verr
  if opts and opts.attached then view = rex.call("session.view", { session_id = id }) end
  if not view then
    local ok, err = M.attach(id)
    if not ok then return nil, tostring(err) end
    view, verr = rex.call("session.view", { session_id = id })
  end
  if not view then return nil, tostring(verr) end
  return M.claude_block_in(view, strict), nil, view
end

-- Bring a session up in the first connected Rex app, if there is one, the way the CLI does it:
-- `rex client ls --json`, then `rex -C <app> do session.select session_id=<id>`. Best effort and
-- silent: no app, a failed listing or a failed select never fails (or prints from) the command.
function M.show_in_app(id)
  pcall(function()
    local r = util.run({ "rex", "client", "ls", "--json" }, { stderr = false })
    if not r.ok then return end
    local data = rex.json.decode(r.stdout)
    for _, c in ipairs(type(data) == "table" and data.clients or {}) do
      if c.info and c.info.kind == "app" and c.connection_state == "connected" and c.client_id then
        util.run({ "rex", "-C", c.client_id, "do", "session.select", "session_id=" .. id },
                 { stdout = false, stderr = false })
        return
      end
    end
  end)
end

-- The controller's Rex session: the ID `controller` recorded, while that session is open (it
-- survives a rename), else the one labelled CONTROLLER_LABEL (default <prefix>controller). With an
-- empty PREFIX the recorded ID only: CONTROLLER_LABEL is then a bare, global label.
function M.controller_sid(cfg, list)
  list = list or M.sessions()
  local id = util.read(cfg.controller_id_file)
  id = id and util.strip_newlines(id) or ""
  if id ~= "" and M.session_open(id, list) then return id end
  if cfg.prefix == "" then return nil end
  return M.by_label(cfg.controller, list)
end

return M
