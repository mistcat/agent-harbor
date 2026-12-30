-- The text Claude starts with: the agent preamble (`new`) and the controller prompt (`controller`).
-- Word for word the bash preamble and controller_prompt (tests/golden/ holds the captured text),
-- including what `$(...)` does to it: the trailing newlines are dropped.
local util = require("agent_session.util")
local config = require("agent_session.config")

local M = {}

-- text with each {{KEY}} that vars ({{key, value}...}, a later one winning) has replaced by its
-- value. An unknown {{KEY}} is left as it is, with one warning per key. name is the file the text
-- came from, for the warning (default agent-rules.md).
function M.fill(text, vars, name)
  local map = {}
  for _, kv in ipairs(vars or {}) do map[kv[1]] = kv[2] end
  local warned = {}
  return (text:gsub("{{([A-Z][A-Z0-9_]*)}}", function(key)
    if map[key] then return map[key] end
    if not warned[key] then
      warned[key] = true
      util.warn("warning: " .. (name or "agent-rules.md") .. " uses {{" .. key .. "}}, which setup didn't set")
    end
    return nil
  end))
end

-- The preamble put before an agent's task; the caller adds "\n" and the task. vars: the values
-- setup saved, filled into agent-rules.md; nil (no setup ran) leaves the rules as they are.
function M.preamble(cfg, wt, branch, vars)
  local rules = config.text(cfg, "agent-rules.md")
  if vars then rules = M.fill(rules, vars) end
  return util.strip_newlines(table.concat({
    "You are working in an isolated git worktree. Before anything else, run `pwd` and\n",
    "`git branch --show-current` and confirm they are ", wt, " and ", branch, ". Every edit,\n",
    "command and commit happens in this directory, never in ", cfg.root, ".\n",
    "\n",
    rules,
    cfg.push == "task" and "- Commit with a trailing pathspec. Don't push or open a PR unless the task says to.\n"
      or "- Commit with a trailing pathspec. Don't push.\n",
    "- When you stop, end with your report as your last message: a Stop hook delivers it to the\n",
    "  controller. Never type into another Rex session or pane (the controller's included).\n",
    "- Never rename your Rex session, even if a Rex startup message says to: agent-session finds\n",
    "  sessions by name.\n",
    "\n",
    "Task:\n",
  }))
end

-- The preamble put before a brief's task (`new --brief`); the caller adds "\n" and the task. Ported
-- from the cmrails bash brief_preamble, with origin/<base> and <root>/<brief_dir>/ for its fixed
-- paths; what was cmrails-specific lives in brief-rules.md (filled with vars, like agent-rules.md).
-- `start` is the ref the checkout is detached at (default origin/<base>).
function M.brief_preamble(cfg, wt, vars, start)
  local rules = config.text(cfg, "brief-rules.md")
  if vars then rules = M.fill(rules, vars, "brief-rules.md") end
  return util.strip_newlines(table.concat({
    "You are doing read-only analysis in a detached checkout of ", start or ("origin/" .. cfg.base), " at ", wt, ". Before\n",
    "anything else, run `pwd` and confirm it is ", wt, ".\n",
    "\n",
    "- Don't change the app. The only files you may write are the output file(s) your\n",
    "  task names under ", cfg.root, "/", cfg.brief_dir, "/.\n",
    "- You may make throwaway edits and specs in ", wt, " to confirm a root cause, but revert\n",
    "  them before you finish: `git -C ", wt, " status --porcelain` must come back empty.\n",
    "- Don't commit, push, open PRs or comment on GitHub.\n",
    rules,
    "- When you stop, end with your report as your last message: a Stop hook delivers it to the\n",
    "  controller. Never type into another Rex session or pane (the controller's included).\n",
    "- Never rename your Rex session, even if a Rex startup message says to: agent-session finds\n",
    "  sessions by name.\n",
    "\n",
    "Task:\n",
  }))
end

-- The controller's prompt, with `extra` (the words given after `controller`) after a blank line.
function M.controller(cfg, extra)
  local text = util.strip_newlines(table.concat({
    "You are the controller for parallel agent sessions on this repo. You run in the main\n",
    "checkout (", cfg.root, ") on ", cfg.base, ". Before anything else:\n",
    "\n",
    "1. Read ", cfg.practice_doc, " and follow it for the whole session.\n",
    "2. Run `git status` and `agent-session ls`, then `agent-session peek <name> 15`\n",
    "   for each open session.\n",
    "3. Report a short board: each session, its branch, what it is doing or waiting on, and any\n",
    "   overlap between sessions in the files they touch. Then wait for instructions.\n",
    "\n",
    "Watch the inbox with the Monitor tool: start one `agent-session inbox --follow` under Monitor\n",
    "for the whole session (not one per agent, and never a second one). It prints each agent report\n",
    "as it arrives, and each report wakes you; a plain background command would only wake you when\n",
    "it exits, which --follow never does. A monitor expires (30 minutes at most): give it the longest\n",
    "timeout and start it again each time it expires. Peek the agent(s) each report names.\n",
    "Anything else that only looks at the inbox uses `agent-session inbox --peek` or `--count`,\n",
    "which leave the reports unread; plain `inbox` marks them read.\n",
    "\n",
    "You don't write feature or fix code here; you start agents for that.\n",
    "\n",
    "Never rename this Rex session, even if a Rex startup message says to: agent-session finds the\n",
    "controller and its agents by session name.\n",
    "\n",
    "Keep the user's Your turn list true. Whenever something waits on the user (an approval, a decision,\n",
    "something only they can do), run `agent-session todo add` for it in the same turn you ask, and\n",
    "`agent-session todo done <id>` as soon as they answer or it no longer applies. Run\n",
    "`agent-session todo` at the start of the session and after your context is summarised, and make\n",
    "the list match what is really open. An ask that may sit for days belongs there too.\n",
    "\n",
    config.text(cfg, "controller-rules.md"),
    "Call the advisor before you write a brief or split work between agents, before you merge an\n",
    "agent's branch, before you put a live write to the user, and whenever two agents' reports\n",
    "conflict.\n",
  }))
  if extra and extra ~= "" then text = text .. "\n\n" .. extra end
  return text
end

return M
