-- prompts.lua against the golden prompt text captured from the bash (tests/golden/).
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
local H = require("helper")
local lu = require("luaunit")
local util = H.util
local prompts = require("agent_session.prompts")

local GOLDEN = here .. "/../golden/"

-- The golden file with each {PLACEHOLDER} replaced (plain text, no pattern magic).
local function golden(name, subs)
  local text = assert(util.read(GOLDEN .. name), "missing golden " .. name)
  for key, value in pairs(subs) do
    local token = "{" .. key .. "}"
    local out, pos = {}, 1
    while true do
      local s, e = text:find(token, pos, true)
      if not s then break end
      out[#out + 1] = text:sub(pos, s - 1)
      out[#out + 1] = value
      pos = e + 1
    end
    out[#out + 1] = text:sub(pos)
    text = table.concat(out)
  end
  return text
end

local ROOT = "/tmp/my proj"
local WT = "/tmp/my proj-worktrees/a1"
local DOC = "/opt/agent_panel/assets/controller-practice.md"

TestPrompts = {}

function TestPrompts:setUp()
  H.reset()
  self.dir = H.tmpdir()
  self.cfg = { root = ROOT, config_dir = self.dir, base = "trunk", practice_doc = DOC }
end

function TestPrompts:tearDown() H.rmtree(self.dir) end

function TestPrompts:test_agent_prompt()
  local got = prompts.preamble(self.cfg, WT, "agent/a1") .. "\n" .. "GOLDEN-TASK: do the thing.\nSecond line."
  lu.assertEquals(got, golden("agent-prompt.txt", { WORKTREE = WT, ROOT = ROOT }))
end

function TestPrompts:test_agent_prompt_with_rules()
  H.write(self.dir .. "/agent-rules.md", "- RULE ONE: never touch the moon.\n- RULE TWO: or the sun.\n")
  local got = prompts.preamble(self.cfg, WT, "agent/a1") .. "\n" .. "GOLDEN-TASK"
  lu.assertEquals(got, golden("agent-prompt-with-rules.txt", { WORKTREE = WT, ROOT = ROOT }))
end

function TestPrompts:test_brief_preamble_text()
  self.cfg.brief_dir = "docs/briefs"
  H.write(self.dir .. "/brief-rules.md", "- RULE {{PORT}}: be careful.\n")
  local got = prompts.brief_preamble(self.cfg, WT, { { "PORT", "3101" } })
  lu.assertEquals(got, table.concat({
    "You are doing read-only analysis in a detached checkout of origin/trunk at ", WT, ". Before\n",
    "anything else, run `pwd` and confirm it is ", WT, ".\n",
    "\n",
    "- Don't change the app. The only files you may write are the output file(s) your\n",
    "  task names under ", ROOT, "/docs/briefs/.\n",
    "- You may make throwaway edits and specs in ", WT, " to confirm a root cause, but revert\n",
    "  them before you finish: `git -C ", WT, " status --porcelain` must come back empty.\n",
    "- Don't commit, push, open PRs or comment on GitHub.\n",
    "- RULE 3101: be careful.\n",
    "- When you stop, end with your report as your last message: a Stop hook delivers it to the\n",
    "  controller. Never type into another Rex session or pane (the controller's included).\n",
    "- Never rename your Rex session, even if a Rex startup message says to: agent-session finds\n",
    "  sessions by name.\n",
    "\n",
    "Task:",
  }))
end

function TestPrompts:test_brief_preamble_without_rules()
  self.cfg.brief_dir = "docs/defects"
  local got = prompts.brief_preamble(self.cfg, WT)
  lu.assertStrContains(got, ROOT .. "/docs/defects/.\n- You may make")
  lu.assertStrContains(got, "come back empty.\n- Don't commit, push, open PRs or comment on GitHub.\n- When you stop")
end

function TestPrompts:test_brief_preamble_names_its_start_ref()
  self.cfg.brief_dir = "docs/briefs"
  local got = prompts.brief_preamble(self.cfg, WT, nil, "trunk")
  lu.assertStrContains(got, "You are doing read-only analysis in a detached checkout of trunk at " .. WT .. ". Before\n")
end

function TestPrompts:test_controller_prompt()
  lu.assertEquals(prompts.controller(self.cfg, ""),
                  golden("controller-prompt.txt", { ROOT = ROOT, PRACTICE_DOC = DOC }))
end

function TestPrompts:test_controller_prompt_with_rules_and_extra()
  H.write(self.dir .. "/controller-rules.md", "PROJECT RULE: never merge on Fridays.\n")
  lu.assertEquals(prompts.controller(self.cfg, "and also check the CI"),
                  golden("controller-prompt-with-rules-and-extra.txt", { ROOT = ROOT, PRACTICE_DOC = DOC }))
end

function TestPrompts:test_controller_prompt_without_extra_ends_at_conflict()
  lu.assertStrContains(prompts.controller(self.cfg, nil), "reports\nconflict.")
  lu.assertEquals(prompts.controller(self.cfg, nil):sub(-9), "conflict.")
end

function TestPrompts:test_push_task_line()
  local never = prompts.preamble(self.cfg, WT, "agent/a1")
  lu.assertStrContains(never, "- Commit with a trailing pathspec. Don't push.\n")
  self.cfg.push = "never"
  lu.assertEquals(prompts.preamble(self.cfg, WT, "agent/a1"), never)
  self.cfg.push = "task"
  local task = prompts.preamble(self.cfg, WT, "agent/a1")
  lu.assertStrContains(task, "- Commit with a trailing pathspec. Don't push or open a PR unless the task says to.\n")
  lu.assertNil(task:find("Don't push.\n", 1, true))
end

function TestPrompts:test_fill_replaces_known_and_warns_unknown()
  local vars = { { "PORT_X", "3101" }, { "DB", "a%1" }, { "PORT_X", "3102" } }
  local out
  local err = H.stderr_of(function()
    out = prompts.fill("port {{PORT_X}} db {{DB}} {{NOPE}} again {{NOPE}} {{lower}} {{PORT_X}}\n", vars)
  end)
  lu.assertEquals(out, "port 3102 db a%1 {{NOPE}} again {{NOPE}} {{lower}} 3102\n")
  lu.assertEquals(err, "agent-session: warning: agent-rules.md uses {{NOPE}}, which setup didn't set\n")
end

function TestPrompts:test_preamble_fills_rules_only_with_values()
  H.write(self.dir .. "/agent-rules.md", "- use port {{PORT_X}}\n")
  lu.assertStrContains(prompts.preamble(self.cfg, WT, "agent/a1"), "- use port {{PORT_X}}\n")
  lu.assertStrContains(prompts.preamble(self.cfg, WT, "agent/a1", { { "PORT_X", "3101" } }), "- use port 3101\n")
end

os.exit(lu.LuaUnit.run())
