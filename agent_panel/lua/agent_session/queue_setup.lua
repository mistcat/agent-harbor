-- `agent-session queue setup`: records how this repo deploys, merges and orders its work in .agent-session/config
-- (the only writer of that file). Flags, or questions when stdin is a TTY and no flag is given:
--   --deploy-ref <ref> | --deploy-tag <glob> | --manual     DEPLOY_MODE plus DEPLOY_REF or DEPLOY_TAG_PATTERN
--   --merge-check git|gh|manual                             MERGE_CHECK (gh must work: `gh auth status`)
--   --source "<spec>" | --source local                     QUEUE_SOURCE (local removes it)
--   --meta "<providers>"                                    QUEUE_META
-- Moving to a source carries local queue items over by id; one with no matching card or row is dropped and named.
-- It never writes a roadmap file: with no table there, it prints one to paste.
local util = require("agent_session.util")
local config = require("agent_session.config")
local model = require("agent_session.queue_model")

local M = {}

M.TABLE = "| ID | Title | Status | Done in | Epic | After | Description |\n|---|---|---|---|---|---|---|"

local function gh_signed_in()
  local qs = require("agent_session.queue_source")
  local gh = qs.gh()
  if not gh then return false end
  local r = qs.bounded({ gh, "auth", "status" }, qs.GH_TIMEOUT_S, { stdout = false, stderr = false })
  return r.ok and not r.timed_out
end

local function github_origin(cfg)
  local r = util.run({ "git", "-C", cfg.root, "remote", "get-url", "origin" }, { stderr = false })
  return r.ok and r.stdout:find("github%.com") ~= nil
end

local function parse_flags(argv, usage)
  local f = {}
  local i = 3
  while argv[i] ~= nil do
    local a = argv[i]
    if a == "--manual" then
      if f.deploy then usage() end
      f.deploy = { mode = "manual" }
      i = i + 1
    elseif a == "--deploy-ref" or a == "--deploy-tag" or a == "--merge-check" or a == "--source" or a == "--meta" then
      local v = argv[i + 1]
      if v == nil then usage() end
      if a == "--deploy-ref" or a == "--deploy-tag" then
        if f.deploy then usage() end
        f.deploy = a == "--deploy-ref" and { mode = "branch", ref = v } or { mode = "tag", pattern = v }
      elseif a == "--merge-check" then
        f.merge_check = v
      elseif a == "--source" then
        f.source = v
      else
        f.meta = v
      end
      i = i + 2
    else
      usage()
    end
  end
  return f
end

-- One question: prints it with a line per option, reads an answer from stdin, asks again on a bad one.
local function ask(question, options)
  for _ = 1, 5 do
    io.stdout:write(question, "\n")
    for n, o in ipairs(options) do io.stdout:write("  ", n, "  ", o[2], "\n") end
    io.stdout:write("> ")
    io.stdout:flush()
    local line = io.read("*l")
    if line == nil then util.die("queue setup: no answer") end
    local n = tonumber(line:match("^%s*(%d+)%s*$") or "")
    if n and options[n] then return options[n][1] end
    io.stdout:write("Answer with a number from 1 to ", #options, ".\n")
  end
  util.die("queue setup: no usable answer")
end

local function ask_text(question, default)
  io.stdout:write(question, default and (" [" .. default .. "]") or "", ": ")
  io.stdout:flush()
  local line = io.read("*l")
  if line == nil then util.die("queue setup: no answer") end
  line = line:match("^%s*(.-)%s*$")
  if line == "" then
    if default == nil then util.die("queue setup: no answer to \"" .. question .. "\"; nothing was written") end
    return default
  end
  return line
end

-- The questions, turned into the same fields the flags give.
local function questions(cfg)
  local f = {}
  local gh_ok = gh_signed_in()
  local github = github_origin(cfg)
  local deploy = ask("How does this repo deploy?", {
    { "branch", "a branch: merged work is deployed once a ref such as origin/production contains it" },
    { "tag", "a tag pattern: merged work is deployed once a tag such as v* contains it" },
    { "manual", "manual or none: mark deploys by hand (agent-session queue done <id> --deployed)" } })
  if deploy == "branch" then
    f.deploy = { mode = "branch", ref = ask_text("Which ref (such as origin/production)") }
  elseif deploy == "tag" then
    f.deploy = { mode = "tag", pattern = ask_text("Which tag pattern (such as v*)") }
  else
    f.deploy = { mode = "manual" }
  end
  local merge = ask("How does this repo merge agent work?", {
    { "git", "locally: fast-forward or merge commits, which git shows" },
    { "gh", "through GitHub PRs, possibly squashed: asks GitHub through gh" },
    { "manual", "by hand: agent-session done and queue done mark items merged" } })
  if merge == "gh" and not gh_ok then
    io.stdout:write("Checking PRs needs gh installed and signed in (gh auth login), with network access.\n")
    merge = ask("How should this repo's merges be seen instead?", {
      { "manual", "by hand: agent-session done and queue done mark items merged (also git ancestry)" },
      { "git", "locally only: git ancestry" } })
  end
  f.merge_check = merge
  local roadmap = { "roadmap", "a roadmap file: a table in a Markdown file in this repo, read fresh each time" }
  local project = { "gh-project", "a GitHub Project: its cards in board order, read through gh" }
  local options = (github and gh_ok) and { project, roadmap } or { roadmap, project }
  options[3] = { "local", "neither: the local queue (agent-session queue add)" }
  local where = ask("Where does this repo's order live?", options)
  if where == "roadmap" then
    local path = ask_text("Which file", "ROADMAP.md")
    local heading = ask_text("Under which heading", "Roadmap")
    f.source = "roadmap-file " .. path .. (heading ~= "Roadmap" and (' "' .. heading .. '"') or "")
  elseif where == "gh-project" then
    local owner = ask_text("Project owner (a GitHub user)")
    local number = ask_text("Project number")
    local filter = ask_text("Only cards with a field value, such as List=Focus (empty for all)", "")
    f.source = "gh-project " .. owner .. "/" .. number .. ((filter and filter ~= "") and (" " .. filter) or "")
  end
  if github and gh_ok then
    local meta = ask("Show details from GitHub next to items?", {
      { "pr", "the PR of each item's branch: its state, review and checks" },
      { "project", "fields of each item's GitHub Project card" },
      { "both", "both" },
      { "none", "none" } })
    if meta == "project" or meta == "both" then
      local fields = ask_text("Which project fields, separated by commas (such as Kind,Status)")
      f.meta = "project:" .. (fields or ""):gsub("%s", "") .. (meta == "both" and " pr" or "")
    elseif meta == "pr" then
      f.meta = "pr"
    end
  end
  return f
end

-- Local items carried over to a source's items by id, with their links, after ids and marks: { entries
-- (overlay), dropped ids }.
local function carry_over(q, items)
  local by_id = {}
  for _, it in ipairs(items) do by_id[it.id] = it end
  local entries, dropped = {}, {}
  for _, o in ipairs(q.items) do
    local it = by_id[o.id]
    if it then
      local after = {}
      for _, a in ipairs(o.after or {}) do
        if by_id[a] then after[#after + 1] = a end            -- a link to an item that has no card goes with it
      end
      entries[#entries + 1] = { key = it.key, id = it.id, title = it.title, agent = o.agent, branch = o.branch,
                                after = after, done = o.done, deployed = o.deployed, done_at = o.done_at,
                                merged_sha = o.merged_sha, created_at = o.created_at }
    else
      dropped[#dropped + 1] = o.id
    end
  end
  return entries, dropped
end

function M.setup(args, cfg, usage)
  local queue = require("agent_session.queue")
  local f = parse_flags(args.argv, usage)
  if next(f) == nil then
    if not args.stdin_tty then usage() end
    f = questions(cfg)
  end
  local set, removed = {}, {}
  local function put(k, v) set[#set + 1] = { k, v } end
  if f.deploy then
    put("DEPLOY_MODE", f.deploy.mode)
    if f.deploy.mode == "branch" then
      put("DEPLOY_REF", config.validate("DEPLOY_REF", f.deploy.ref or ""))
      removed[#removed + 1] = "DEPLOY_TAG_PATTERN"
    elseif f.deploy.mode == "tag" then
      put("DEPLOY_TAG_PATTERN", config.validate("DEPLOY_TAG_PATTERN", f.deploy.pattern or ""))
      removed[#removed + 1] = "DEPLOY_REF"
    else
      removed[#removed + 1] = "DEPLOY_REF"
      removed[#removed + 1] = "DEPLOY_TAG_PATTERN"
    end
  end
  if f.merge_check then
    put("MERGE_CHECK", config.validate("MERGE_CHECK", f.merge_check))
    if f.merge_check == "gh" and not gh_signed_in() then
      util.die("MERGE_CHECK=gh needs gh installed and signed in: run gh auth login (with network access), "
               .. "or choose --merge-check manual")
    end
  end
  local out, warnings, overlay = {}, {}, nil
  if f.source == "local" then
    removed[#removed + 1] = "QUEUE_SOURCE"
  elseif f.source then
    local src = config.validate("QUEUE_SOURCE", f.source)
    put("QUEUE_SOURCE", src.spec)
    local q = queue.load(cfg)
    local now = os.time()
    local cfg2 = {}
    for k, v in pairs(cfg) do cfg2[k] = v end
    cfg2.queue_source = src
    local items, err = nil, nil
    if src.type == "gh-project" then
      local ok, report = pcall(require("agent_session.queue_source").refresh, cfg2, 5)
      if not ok then err = util.die_message(report) or tostring(report)
      elseif report.source.error then err = report.source.error end
      if not err then
        local cards = queue.source_cards(cfg2, now)
        items = cards and model.from_source(cards, {}, {}, now) or nil
      end
      if err then
        if #q.items > 0 and not (cfg.queue_source and cfg.queue_source.spec == src.spec) then
          util.die("source: " .. err .. "; nothing changed, since the local items couldn't be carried over")
        end
        warnings[#warnings + 1] = "source: " .. err
        warnings[#warnings + 1] = gh_signed_in() and "fix it with: gh auth refresh -s project"
                                  or "gh needs to be installed and signed in: gh auth login"
      end
    else
      local r = require("agent_session.roadmap").read(cfg, src)
      if r.error then
        out[#out + 1] = src.path .. ": " .. r.error .. ". Paste this under a \"# " .. (src.heading or "Roadmap")
                        .. "\" heading in " .. src.path .. ":"
        out[#out + 1] = ""
        out[#out + 1] = M.TABLE
        out[#out + 1] = ""
      else
        items = r.cards
      end
    end
    -- The same source as now: its overlay already belongs to it (departed cards and their merges included).
    local same = cfg.queue_source and cfg.queue_source.spec == src.spec
    if items and #q.items > 0 and not same then
      local entries, dropped = carry_over(q, items)
      for _, id in ipairs(dropped) do out[#out + 1] = "dropped local item '" .. id .. "' (no matching card)" end
      overlay = entries
    end
  end
  if f.meta then
    config.validate("QUEUE_META", f.meta)
    put("QUEUE_META", f.meta)
  end
  local pairs_list, shown = {}, {}
  for _, kv in ipairs(set) do
    pairs_list[#pairs_list + 1] = kv
    shown[#shown + 1] = kv[1] .. "=" .. kv[2]
  end
  for _, k in ipairs(removed) do pairs_list[#pairs_list + 1] = { k, false } end
  util.must({ "mkdir", "-p", cfg.config_dir })
  local ok, err = config.set_keys(cfg.config_dir .. "/config", pairs_list)
  if not ok then util.die(tostring(err)) end
  if overlay then
    queue.with_lock(cfg, function()
      local q = queue.load(cfg)
      q.items = overlay
      queue.save(cfg, q)
    end)
  end
  if #removed > 0 and f.source == "local" then shown[#shown + 1] = "QUEUE_SOURCE removed" end
  for _, line in ipairs(out) do io.stdout:write(line, "\n") end
  io.stdout:write("Recorded in .agent-session/config: ", table.concat(shown, " "), "\n")
  for _, w in ipairs(warnings) do util.warn(w) end
  return 0
end

return M
