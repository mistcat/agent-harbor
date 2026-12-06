# agent-harbor

Tooling for watching and running Claude Code agents in [Rex](https://www.superlogical.com/rex/docs/installation)
panes. Rex is a terminal app by [Superlogical](https://www.superlogical.com/), currently in public testing
([announcement](https://www.superlogical.com/updates/public-testing-beginning)).

## What it does

- **`agent-panel`** follows a Claude Code session and its subagents (and, beside a controller, the whole fleet
  of worktree agents): a tree with model, effort and token burn, and a harbor where each agent is a boat.
- **`agent-session`** runs parallel agents, one git worktree and Rex session each, coordinated by a controller
  session that hears from them through an inbox.
- **`rexclaude`** starts Claude in Rex with the panel beside it.

Since v0.5 it is built on Rex itself. `agent-session` runs as Lua through `rex do`. Claude Code reports its own
status to Rex, so the tools know when an agent is blocked on a question or a permission prompt:
- the inbox gets a report;
- the panel flags the boat;
- the controller's panel fires a deep cannon.

Agents restored by Rex keep reporting, and an opt-in Rex palette action jumps to a blocked agent
(`examples/rex/`).

## Simple agent table with token burn, effort, etc.
The boring view...
![Key info about your agent situation at a glance](media/agent-harbor-agent-table.png)

But why not visit the harbor????!!???

## See the harbor in action

`agent-panel`'s harbor in four made-up scenarios. The panel plays sounds; here a caption says what you would hear.

**Busy morning:** the main session's ship (the captain on its stern) sails out, subagents put out after it, and
each one moors at the pier when it finishes.

![Busy morning: subagents sail out and moor at the pier](media/busy-morning.gif)

**Crowded harbor:** three worktree agents, each labeled with its ticket id; the main session's ship reads
Captain and its own subagents read crew. (The clip predates role labels: those subagents now read their role.)

![Crowded harbor: worktree ships labeled def-127, def-128 and feat-255, the Captain's ship and its crew](media/crowded-harbor.gif)

**Advisor call:** the captain fires the cannon.

![Advisor call: the captain fires the cannon](media/advisor-call.gif)

**Your turn:** the main session's turn ends, the ship stops and the captain dozes, and the attention call sounds.

![Your turn: the ship stops, the captain dozes and the attention call sounds](media/attention-call.gif)

The clips were made with v0.3. Since v0.4 each boat in the pier pile shows its own small hull (`\_/`), which the
clips don't show yet.

## Requirements

Developed and tested on macOS. I haven't tested other platforms.

- [Rex](https://www.superlogical.com/rex/docs/installation), a terminal app by
  [Superlogical](https://www.superlogical.com/) currently in public testing
  ([announcement](https://www.superlogical.com/updates/public-testing-beginning)). Install it first and make sure the
  `rex` command is on your PATH: `agent-panel` and `agent-session` open and control Rex panes through it.
- Claude Code (`claude` on PATH).
- Python 3.11+, `git` and `jq`.
- [uv](https://docs.astral.sh/uv/), for the `uv tool install` path below.
- Optional: `afplay` (built into macOS) plays agent-panel's sounds; where it is missing they are silently skipped.
  `direnv` is optional too.

- **`agent-panel`**: a live, read-only view of a Claude session's agents (below).
- **`agent-session`**: run parallel agents, one git worktree and Rex session each, coordinated by a controller
  session (below).
- **`rexclaude`**: start Claude in a Rex session with the panel beside it: the controller in a git repo, or a
  plain working session (below).

## rexclaude

```bash
rexclaude [prompt...]         # in a git repo: open (or switch to) the agent-session controller
rexclaude --solo [prompt...]  # a normal session "<dir>-solo" in the current directory
```

`rexclaude` is a small launcher: the work runs as Lua through `rex do`, so Rex is required for both forms.

Both run Claude on `AGENT_SESSION_CONTROLLER_MODEL` (default sonnet) with the advisor on
`AGENT_SESSION_ADVISOR_MODEL` (default fable), under the same `CLAUDE_CONFIG_DIR`, and open `agent-panel` beside
it (`AGENT_SESSION_PANEL=0` skips that). In controller mode the prompt words are appended to the controller's
prompt. Outside a git repo the default is `--solo`, with a note. A solo session that is already open is switched
to instead of duplicated.

**Using a repo's own `agent-session`.** If a repo ships its own `bin/agent-session` (say, one that also sets up a
database per agent), opt that repo in once, in your own checkout:

```bash
git config agent-session.useProjectScript true   # writes to the repo's local .git/config
```

From then on, plain `rexclaude [prompt...]` in that repo prints `rexclaude: using this repo's bin/agent-session`
and runs `<repo>/bin/agent-session controller [prompt...]` instead of the shared script (it errors if that file
isn't an executable regular file). `--solo` is unaffected. The opt-in is read only from local git config on
purpose: `.git/config` is never part of a clone, so a repo you clone can't opt itself in and get its script
run when you type `rexclaude`.

## agent-panel

A live, read-only terminal panel for a Rex pane. It follows a Claude Code session and shows its agents twice. Beside
an `agent-session` controller it shows the whole fleet: every other worktree's session sails in the same harbor as a
ship of its own, with its own flotilla.

- **Top, the tree:** one row per agent, nested by parent, with model, effort, token burn and status.
- **Bottom, the harbor:** the same agents as boats on the water. Running boats sail with a wake, idle ships anchor and snooze (see "Running and idle" below), finished subagents moor at a pier, and children sail behind their parent as a flotilla. An advisor call makes the main ship fire a cannon, with a sound.
- **The captain:** a small pirate in a white tricorn with a yellow skull stands on the main ship's deck, at any size of boat. Arms down while idle (with `zzz` when the whole flotilla is anchored), an arm raised while any subagent runs, and a "Fire!" call-out during the cannon flash. Subagent boats have no captain. It is dropped, not clipped, when it doesn't fit; `--no-captain` turns it off.
- **Blocked ships:** when a ship's Claude waits on you in Rex (a permission prompt, a question, a login), its row ends in a red signal flag and the kind, `⚑ permission`, and its boat anchors flying `⚑permission` where an idle boat shows `zzz` (the captain calls it on the main ship). The panel reads this from Rex through `agent-session __ships --json` every 2 seconds on the controller's panel (every 10 on a panel beside an agent, which plays no fleet sounds), matching ships by path, and never starts a Rex server for it. Only Rex's `blocked` changes a status; running, idle and done stay as the transcripts say. It runs the `agent-session` beside it (on PATH, else in the panel's own install). Without Rex or `agent-session`, the panel shows the transcripts alone. Ships from `--also-repo` show transcript status only. To jump to a blocked agent from Rex's command palette, see the opt-in action in [examples/rex/README.md](examples/rex/README.md).
- **The attention call:** when the main session ends a turn and is waiting on you, a deeper, longer cannon booms once. Only the main session ending a turn arms it, at most one call per turn. It waits until nothing else has run for 6 seconds (no subagent, no other worktree's session), so a controller that is about to carry on by itself stays quiet; a new turn cancels it. Calls are at least 30 seconds apart, and a call that comes sooner is delayed, not dropped. It never sounds on the first look at a session that is already idle. A turn that ends without `end_turn`, such as one you interrupt, doesn't call.
- **Fleet sounds:** only a panel whose main session is the controller (in the repo's main checkout) plays them; a panel beside an agent keeps to its own session's cannon and attention call.
  - **Blocked, the deep cannon:** any ship turns blocked in Rex, the controller included, once each time Claude reports it's blocked (a new Rex `updated_at`). A ship blocked in Rex no longer holds the controller's own turn-end call (its open prompt used to read as running); it rings its own deep cannon instead.
  - **Checking in, the cannon:** another ship's session ends a turn (the same moment its Stop hook reports).
  - **Task complete, "Ahoy, matey":** an agent's worktree leaves `git worktree list` with its work merged into base (origin's default branch, else `master`), as `agent-session done` does after a merge. Tearing down unmerged work with `done --force` stays silent.

  A ship seen for the first time never sounds. Each sound has its own minimum gap (cannon 2 s, deep cannon 30 s, ahoy 10 s), so a burst plays once. The deep cannon's gap delays a blocked call (it sounds once the gap passes, if a ship is still waiting) and the attention call alike; neither drops the other. `--no-sound` silences everything; `--attention-sound` is gone.

## Read-only promise

agent-panel only reads transcript files under the Claude config dir. It never writes there, installs hooks, edits settings, sends input to a session or touches the network. It runs these commands:

- `git worktree list`, read-only, every few seconds to find the fleet. A controller's panel also reads each worktree's branch and commit from it, and when one leaves, checks with read-only git (`symbolic-ref`, `rev-parse --verify`, `merge-base --is-ancestor`) whether its work was merged.
- `agent-session __ships --json`, at most every 2 seconds on a controller's panel and every 10 on an agent's, never on the drawing thread, with `AGENT_SESSION_NO_AUTOSTART=1` so it never starts a Rex server, a 2-second limit and its errors discarded. It only lists Rex sessions and reads their program status (read-only Rex API calls); it creates, closes, focuses and types into nothing. The launcher makes and removes its own temp files.
- `afplay` to play the bundled WAVs (`--no-sound` turns all sound off).

Playing sound is its one side effect besides drawing.

## Install

**To use it:**

```bash
uv tool install git+https://github.com/mistcat/agent-harbor
uv tool upgrade agent-harbor   # later, to update
```

This puts `agent-panel`, `agent-session`, `rexclaude` and `agent-stop-hook` on your PATH (via uv's tool bin
directory; `uv tool update-shell` adds it to your PATH if needed). `agent-session-inbox`, a helper `agent-session`
runs, is linked there too; ignore it. `agent-session` and `rexclaude` run as Lua through `rex do`, so Rex must be
installed and running. The Lua files ship inside the package.

To install from a local checkout instead, clear setuptools' build cache first, or install from a fresh clone:
a leftover `build/` dir can put scripts that have since been deleted on your PATH.

```bash
rm -rf build && uv tool install .
```

**To hack on it:**

```bash
git clone https://github.com/mistcat/agent-harbor && cd agent-harbor
./install.sh   # makes .venv, installs editable, links the four commands into ~/.local/bin
```

Edits to the clone take effect immediately. Run `install.sh` from the main clone, never from a worktree: the links
in `~/.local/bin` point at wherever you run it, and a worktree gets deleted. Dependencies: textual, rich (pytest for tests).

## Launch beside a Claude session

```bash
rex split -s "$REX_SESSION" -b "$REX_BLOCK" --split=right --ratio 35 --label Agents --focus=false -- agent-panel
```

Run it from the project directory you are working in, or pass `--cwd`.

**The fleet.** That directory's session is the flagship (the one with the captain). If it is in a git repo,
agent-panel also runs `git worktree list` every few seconds and follows the newest session in each other worktree
of the repo, the main checkout included: beside the controller you see every agent, beside an agent you see the
controller and the other agents. Worktrees appear and leave as `agent-session new` and `done` add and remove them;
a worktree with no Claude session yet adds nothing. Outside a git repo, or in a repo with no other worktrees (a
`--solo` session, say), it shows the one session exactly as before. Reading the worktree list changes nothing; the
read-only promise is unchanged.

A controller working across two repos adds the other with `--also-repo PATH` (repeatable; any folder in that repo
will do). Each of that repo's worktrees adds a ship labelled `<repo>:<worktree>`, for example `agent-harbor:harbor-prune`,
so a worktree name both repos use stays unambiguous. Its main checkout is left out, since that is usually the
other repo's own controller. A path that is not a git repo, or can't be read, adds nothing.

Rex split panes do not inherit `CLAUDE_CONFIG_DIR`. When it is unset, agent-panel looks in `~/.claude` and every `~/.claude-*` folder and follows the one whose copy of the project has the most recently written transcript. Pin one with `--config-dir PATH`; an explicit `--config-dir` beats the environment variable, which beats the search.

## Options

| Flag | Meaning |
| --- | --- |
| `--cwd PATH` | project directory to follow (default: current directory) |
| `--session ID` | pin one session instead of following the newest |
| `--also-repo PATH` | also show the worktree sessions of another git repo (repeatable) |
| `--config-dir PATH` | Claude config dir to read |
| `--no-sound` | no sound at all |
| `--no-captain` | no pirate captain on the main ship |
| `--keep-done SECONDS` | how long a finished subagent stays on screen (default 180) |

Without `--session` it follows the newest session in the project and only switches away from one that has been quiet for 60 seconds. A pinned session never switches; while its transcript doesn't exist the panel says so and names the session, instead of waiting. `--session` and `--config-dir` apply to the flagship; each other ship follows its worktree's newest session, in the config dir found the same way (the flag, then `CLAUDE_CONFIG_DIR`, then the newest of `~/.claude*`).

## Reading the display

Works at 50 columns. With a fleet the tree has one top-level row per ship: the flagship first as `main`, then each
other ship labelled with its worktree folder name, each followed by its own subagents, and the header adds
`· N ships`. A worktree folder named `main` is labelled `main-2`, and two folders with the same name get `-2`, `-3`
in worktree-list order. Other ships are plain boats (no captain, no Jolly Roger), and their sessions don't raise
the captain's arm. Only the flagship fires the cannon; its advisor line closes the flagship's rows, before the
other ships. Boats never overlap: one that meets another boat in its lane turns around (a follower holds
its place instead; a child that shares its leader's lane, as in the top lane, sails on its own), and every lane keeps a row of clear water above its tallest boat. The bottom lane is the
flagship's own, so nothing sails over the captain or into the cannon's arc; other boats use it only when the
harbor has a single lane. When space runs out the label is cut first (`…`), then the effort, then the burn bar; model and burn always stay. The harbor hides when it would get fewer than 8 rows. More sailing boats than fit show as `+N more` (top right); the flagship is placed first, then every running agent and its leaders, then the rest in tree order. That order holds on every frame: a boat keeps its place from the last frame only while no higher-priority boat needs the water.

Finished subagents (ones not leading a running one) stop sailing and moor at a pier at the right end of the bottom lane, fanned like a deck of cards with the most recently finished on top: each boat under another shows a small closed hull, `\_/`, and the top one its whole hull. The pile shows 5 boats at 80 columns and up, 3 from 40 columns, and the rest as `+N` over the pier. Below 40 columns there is no pier, only `+N docked` at the top left (shortened to `+N`, or left out, when `+N more` needs the row). So there are three counts: `+N more` for sailing boats with no room, `+N` at the pier for finished boats under the pile, and `· N done` in the header for retired ones.

With more than one ship on screen, every boat carries a dim label under its hull saying who it is. The controller, the session in the repo's main checkout, reads `Captain`; so does the flagship when it runs there or outside any worktree. Every other ship's own session reads the ticket id its worktree name starts with, `def-<digits>` or `feat-<digits>` in any case, kept whole (`def-127-grading` becomes `def-127`, `feat-255-wizard` becomes `feat-255`), or else the name up to its first `-` when that is 8 characters or fewer (`harbor-ahoy` becomes `harbor`), or else the fixed label `agent`; a label is never cut short with `…`. A subagent reads its role, from the first fitting word of its description, then its agent type: `review` ("Opus review of the diff", a code-reviewer agent), `plan`, `fix`, `test`, `explore` ("Find the callers", an Explore agent), `docs` or `build`, and `crew` when nothing fits. So an agent and its reviewer read `def-197` and `review`. Two ships never share a label, ignoring case: ones that still would (the same worktree name in two repos, or `def-127-a` beside `def-127-b`) are numbered instead, `harbor-1` and `harbor-2` (a ticket id keeps all its digits, `def-127-1`), and no ship reads `Captain`, `crew` or a role unless it is that (a worktree named `crew-x` or `review-fixes` gets a numbered label). A label counts as part of its boat, so labels never touch another boat or label, and the pile is named once under it when its boats' labels fit. Labels are the first thing to go: none below 50 columns, and none when their extra row per lane would cost the harbor one of its first two lanes. With a single ship nothing changes.

**Running and idle.** A session is running while it is busy, however quiet its transcript is: a tool call is open (a long test run, a long shell command, a foreground subagent), the model owes a reply (a tool result or a prompt came in and it is thinking), or a watch it started is live (a Monitor or a background command it will be woken by, as a controller waiting on its inbox is). It also runs for 10 seconds after any write. It is idle, and its boat anchors and snoozes, when its turn has ended (or you interrupted it) and nothing it started is still live. Each busy state has a bound so a crash or a killed tool can't keep a boat sailing forever: an open tool call or a background command counts for 30 minutes with no write and no result, a reply owed for 5 minutes, and a Monitor until its own timeout, at most 30 minutes. A subagent follows the same rule; the `finished` mark in its meta file stays authoritative, and without one it is done once it is busy with nothing and its file has been quiet 30 seconds. A main session whose foreground subagent is still running runs too, past any bound. A controller ship that only keeps watch doesn't hold the attention call. The transcript can't show a permission prompt; Rex can, so a session waiting on one shows blocked (see "Blocked ships" above). Without Rex it shows running until you answer it, or for 30 minutes.

A finished subagent leaves both the tree and the harbor 180 seconds after its last transcript entry (`--keep-done` changes this), and the header counts them, e.g. `· 20 done`. Ships never leave, and neither does a subagent that is running, leads a running one, or has a finished subagent of its own still on screen.

Model colors: **opus** purple, **sonnet** orange, **haiku** blue, everything else (fable, unknown) green. Yellow is reserved for the captain's skull. The main ship's sail carries a white Jolly Roger (crossed bones, plus a skull on the bigger sails).

Boat size follows token burn (input + cache creation + output, counted once per message). Cache reads are collected but not shown or counted in the burn:

| Burn | Boat |
| --- | --- |
| under 50k | rowboat |
| 50k to 300k | sloop |
| 300k and up | galleon |

Row marks: `✓` done, a spinner for running, `·` idle, `⚑ <kind>` blocked (just `⚑` when the row is too narrow). A `?` after a label means the subagent could not be matched to a parent call and is shown under main; so is one of two subagents whose transcripts each name the other as parent.

Quit with ctrl+q.

## Tests

```bash
.venv/bin/pytest -q
```

Fixtures are synthetic; no real transcript content is committed. The cannon and the deeper attention call are generated by `scripts/make_cannon.py`. `ahoy.wav` comes from `scripts/make_ahoy.sh`, which needs macOS `say` with the Daniel voice and ffmpeg; `say` output can differ between macOS versions, so the committed take is the reference.

## agent-session

Run parallel Claude agents on one repo from any git repo. Each agent gets its own worktree
(`../<repo>-worktrees/<name>`, branch `agent/<name>` off origin's default branch) and Rex session; a
controller session coordinates them.

Every subcommand runs as Lua through `rex do`, so Rex must be running. Only `inbox` is still bash. For where the
Lua differs from the old bash version, see `ai-ops/local-config/agent-session-lua.md`.

```bash
agent-session new <name> [--branch B | --brief] [--server] [--prompt TEXT | --prompt-file FILE] [--model M] [--advisor M]
agent-session done <name> [--force]
agent-session ls
agent-session peek <name> [lines]
agent-session inbox [--wait [--timeout SECONDS] | --follow [--interval SECONDS] | --peek | --count]
agent-session controller [--fresh] [--model M] [--advisor M] [prompt...]
agent-session panel [name]
```

`new --brief` makes a read-only analysis session instead of a coding one. It needs `--prompt` or `--prompt-file`
and can't be combined with `--branch` or `--server`. The worktree is a detached checkout of `origin/<base>` (fetched
first), with no branch. Its preamble tells the agent to write only the files its task names, under
`<repo>/<BRIEF_DIR>/` (default `docs/briefs`), to revert any experiments so `git status --porcelain` is empty, and not to commit, push, open a PR or
comment on GitHub. Put project rules for briefs in `.agent-session/brief-rules.md`. A brief's report leaves the main
checkout's tree dirty until the controller commits or moves it. `done` on a brief skips the merge check and the
branch step, but refuses a detached HEAD that has commits that would be lost unless you pass `--force` (see What
`done` does).

`new --model M` and `--advisor M` start that agent's Claude on that model, with that advisor (`--settings
{"advisorModel":"..."}`); each applies only when given. `--server` needs a `.agent-session/server` script (see
Hooks); without one it prints usage. `controller` takes `--model` and `--advisor` too, which override the
environment and the config, and any other word starting with `-` is a usage error rather than prompt text.

`new` and `controller` also open `agent-panel` in a split beside the Agent tab's Claude, following that
checkout. Turn it off with `AGENT_SESSION_PANEL=0` or `PANEL=0` in `.agent-session/config`; if `agent-panel`
isn't on PATH it is skipped with a note, and a panel problem never fails the command. `agent-session panel`
opens one by hand beside the controller, or beside agent session `<name>`.
`controller` records its Rex session's ID beside the inbox (`controller-rex-id`), so `controller` and `panel`
still find the controller after something renames its session; they fall back to the `CONTROLLER_LABEL` label (default
`<prefix>controller`), except with an empty `PREFIX`, where only the recorded ID counts.
Agent sessions work the same way, since Rex renames sessions: `new` saves the agent's Rex session ID as
`AGENT_SESSION_REX_ID` in the worktree's `.env` (creating it when there was none to copy), or, in a repo that
doesn't git-ignore `.env`, in the worktree's own git dir (`agent-session-rex-id`), so the tree stays clean. `done`,
`ls`, `peek` and `panel <name>` look the session up by that ID; a saved session that has closed counts as closed,
whatever now holds its label. Only a worktree with no saved ID falls back to the `<prefix><name>` label, and only when
`PREFIX` isn't empty. A bare label is global in Rex, so it may be another repo's session: with `PREFIX=` and no saved ID,
`ls` shows the agent as closed, `peek` and `panel` find no session, and `done` closes nothing. When a session does hold the
bare name, `done` warns `no saved Rex ID for <name>; not closing session '<name>' (close it by hand if it is this
agent's)` and tears down the rest.

Agents report back through a Claude Code Stop hook. `agent-stop-hook` does nothing unless `agent-session`
started the Claude, so wire it once in your user-level Claude settings:

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "f=\"$HOME/.local/bin/agent-stop-hook\"; [ -x \"$f\" ] || f=\"$(command -v agent-stop-hook)\"; [ -n \"$f\" ] && \"$f\" || true",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

The command names `~/.local/bin` in full because Rex starts pane commands in your login environment, which
doesn't read `~/.zshrc`: if only `~/.zshrc` adds `~/.local/bin` to PATH, the agent's Claude can't find the hook
by name and every report is silently lost. (Adding `~/.local/bin` in `~/.zprofile` also fixes it, and lets
panes find `mise` and the other tools there.)

Agents restored by Rex keep reporting. After a Rex server restart, Rex's resume rule for Claude should bring
an agent's Claude back in the same conversation (`claude --resume <id>`). That depends on Rex trusting the
way `new` launches Claude (through `env`), which hasn't been checked with a real Claude yet; the one-time
check is in `ai-ops/local-config/rex-lua-notes.md` ("Not verified"). When it does resume, it comes back in a fresh login environment: the `AGENT_SESSION_NAME` and
`AGENT_SESSION_INBOX` that `new` launched it with are gone. So `new` also saves the resolved inbox path in the
worktree's git dir (`agent-session-inbox`), and when the env vars are missing the hook takes the name from the
worktree (`<repo>-worktrees/<name>`) and the inbox from that file. It does this only in a worktree `new` made:
one holding a saved Rex ID and a saved inbox. Env vars, when set, still win.
So any Claude you start by hand inside such a worktree (e.g. in its Tests tab) also reports to the inbox as that agent.

One thing a restore can't keep is the Claude profile. A resumed Claude gets the `CLAUDE_CONFIG_DIR` your
login shell sets (e.g. in `~/.zshrc`), not the one the agent was started with; Rex's resume rule for Claude
has no way to carry it. An agent started under another profile comes back under the login shell's, and its
Stop hook only fires if that profile's settings wire `agent-stop-hook`. Wire the hook in every Claude profile
you run agents under.

A project whose `.claude/settings.json` or `.claude/settings.local.json` runs its own copy of the hook from
its `hooks` keeps it: the user-level hook stands down there, so each stop reports once. Only commands under
`hooks` count, and only ones that run a different file: a bare `agent-stop-hook`, `~/.local/bin/agent-stop-hook`
and any path that resolves to the installed hook are the user-level install, not a copy, and a `permissions`
entry or any other mention never counts. So a `bin/agent-stop-hook` that the project's settings don't run,
such as the one in each of this repo's worktrees, changes nothing. Two layouts still report twice per stop:
project settings that run the installed hook (by `~/.local/bin` or by its real path) on top of the user-level
wiring, and a project copy that is only a symlink to the installed hook. Both wire the same hook twice; drop
one of the two wirings.

`<state>` below means `${XDG_STATE_HOME:-~/.local/state}/agent-session/<state dir>`, where `<state dir>` is the prefix without its trailing dash (the repo directory's name for an empty prefix).

Reports land in `${XDG_STATE_HOME:-~/.local/state}/agent-session/<state dir>/inbox` (override with
`AGENT_SESSION_INBOX`); `agent-session inbox` prints and archives them, oldest first, moving each to
`inbox/read/`. To watch them arrive, run `agent-session inbox --follow` once, in the background, for the
whole session: it prints each report as it lands (checking every `--interval` seconds, default 2), prints
nothing while the inbox is empty, and runs until SIGINT or SIGTERM. `agent-session inbox --wait` is the
one-shot form: it blocks until there is a report, prints that batch and exits (exit 2 after `--timeout`
seconds, default 3600). `--follow` and `--wait` can't be combined. `agent-session inbox --peek` prints the
unread reports without archiving them and `--count` prints how many there are; use these for anything that
only checks the inbox, so it never eats a report meant for the controller.

`--follow` also reports agents that are waiting on someone. Whenever an agent's Claude turns `blocked` in Rex
(a question or a permission prompt), the follower writes a report into the inbox whose body is
`blocked (<kind>): <the question or prompt text>`. It reports once per time Claude reports it's
blocked (Rex's `updated_at`): the same record read again isn't reported twice, a new one is, even with the same
question, and a restarted follower doesn't repeat one it already reported (it records the `updated_at` in
`<state>/blocked/<name>`, and removes it when it sees the agent not blocked). The controller's own Claude is
never reported.
These are ordinary report files, so plain `inbox`, `--peek` and `--count` see them too, though only a
running `--follow` writes them. While Rex is down the follower skips this check and never starts Rex.

The controller is told to run its one `inbox --follow` under Claude Code's Monitor tool, which wakes it on
each report. A plain background command wakes Claude only when it exits, and `--follow` never exits. A
monitor expires after 30 minutes at most, so the controller starts it again each time it expires.

A report holds the agent's last message, from the hook input or, failing that, the last assistant text in
its transcript (so a stop that ends on a tool call repeats the last thing the agent said). A stop with no
message at all writes no report.

Read the output with something that keeps reading until the command ends, such as a terminal or
Claude Code's Monitor tool, not `| head`. A report counts as read once it is written to the output: if the
reader has already gone, that write fails, the report goes back to the inbox and the command exits 1. But
reports already accepted by a pipe's buffer when the reader quits are archived unseen.

**Controller resume.** Run `agent-session controller` again after the controller's Claude has exited and it resumes
the saved conversation instead of reporting "already open". The controller's Claude runs with
`AGENT_SESSION_ROLE=controller`, and `agent-stop-hook` then writes the current conversation id (it follows a `/clear`)
to `<state>/controller-claude-id` at the end of each turn. "Open" means a live Claude: the session exists and its Agent
tab has a block labelled `Claude`. A pane you split into the Agent tab yourself doesn't count. The cases:

- Session open with a live Claude: switch to it. Extra words or flags you gave are ignored, with a warning.
- Session open but its Claude has exited, and it still carries the controller's label: Claude resumes in it
  (`claude --resume <id> [prompt...]`, beside the panel in the Agent tab, or in a new Agent tab if that is gone) and it
  prints `Controller wasn't running; resumed conversation <id>.`
- The recorded session has been renamed (reused for other work): with a live Claude it is switched to as before; with
  none, it is left alone and a new controller session opens.
- No session at all: a fresh controller starts, with a new conversation. It does not resume the old conversation
  into a new session.
- `--fresh` starts a new conversation when the controller's Claude isn't running. With a live Claude it only switches, and `--fresh` is listed as ignored. With no saved conversation id, a new one starts anyway.
  Either way, a new conversation in a session that was already open prints
  `Controller wasn't running; started a new conversation <id>.` A brand-new session prints
  `Controller ready in Rex session <id> (tabs: Agent, Shell).`

A session that can't be read dies rather than start a second Claude.

The controller runs on Sonnet with a Fable advisor. Override with `AGENT_SESSION_CONTROLLER_MODEL` and
`AGENT_SESSION_ADVISOR_MODEL`, or set `CONTROLLER_MODEL` / `ADVISOR_MODEL` in the project config. Its standing
practice is [agent_panel/assets/controller-practice.md](agent_panel/assets/controller-practice.md).

### Per-project config

Everything is optional, in `<repo root>/.agent-session/`:

| File | Purpose |
| --- | --- |
| `config` | Plain `KEY=value` lines (never executed; unknown keys warn). The keys are in the table below. |
| `agent-rules.md` | Bullets inserted into every agent's preamble (live-write rules, the project's test commands). `{{KEY}}` is replaced by a value setup saved |
| `brief-rules.md` | The same for `new --brief`, inserted into the brief preamble |
| `controller-rules.md` | Text added to the controller's prompt |
| `setup`, `teardown`, `server` | Hooks, see below. They need a local opt-in |

Config keys. A value with no default listed behaves as if the key were absent.

| Key | Meaning | Default |
| --- | --- | --- |
| `PREFIX` | Prefix of every session label (`<prefix><name>`). Lowercase letters, digits, dashes, starting with a letter or digit, at most 21 characters. May be empty (`PREFIX=`) for bare labels, which then requires `CONTROLLER_LABEL` (`config: CONTROLLER_LABEL is required when PREFIX is empty`). Bare labels are global in Rex, so with `PREFIX=` sessions are found by their saved IDs only, never by label. The state directory (`<state dir>` above) is the prefix without its trailing dash, or the repo directory's name when the prefix is empty | `<repo dir>-` |
| `CONTROLLER_LABEL` | The controller session's label. Same rules as an agent name: lowercase letters, digits and dashes, starting with a letter or digit. Required when `PREFIX` is empty | `<prefix>controller` |
| `COPY_FILES` | Space-separated git-ignored files copied into each new worktree. Relative paths, no `..`. An entry that is a directory (or ends in `/`) is copied whole, modes kept | `.env` |
| `INBOX` | Inbox directory. Relative means relative to the main checkout, no `..`; absolute is allowed. `AGENT_SESSION_INBOX` still wins | `${XDG_STATE_HOME:-~/.local/state}/agent-session/<state dir>/inbox`, e.g. `agent-session/repo/inbox` for `PREFIX=repo-` |
| `PRACTICE_DOC` | The controller's practice doc, relative path | `ai-ops/local-config/agent-sessions.md` if present, else the shipped doc |
| `CONTROLLER_MODEL`, `ADVISOR_MODEL` | Models for the controller and its advisor (`AGENT_SESSION_CONTROLLER_MODEL` / `AGENT_SESSION_ADVISOR_MODEL` and the `--model` / `--advisor` flags override) | `sonnet`, `fable` |
| `PANEL` | `0` or `1`: open `agent-panel` beside Claude | `1` |
| `PANEL_ARGS` | Extra words for `agent-panel` (a leading `~/` is expanded) | none |
| `PUSH` | `never`: the preamble says "Don't push." `task`: "Don't push or open a PR unless the task says to." | `never` |
| `MERGE_TARGET` | `local` or `origin`: what `done` checks merges against (see below) | `local` |
| `BRIEF_DIR` | Where a brief writes its report: a relative path in the main checkout, no `..` | `docs/briefs` |
| `LAUNCH_WRAPPER` | Words put before every pane command (Claude, Tests, Shell, Server) and before every hook. A leading `~/` is expanded. The first word is resolved to an absolute path at launch, and `new` dies if it isn't found. Needs the opt-in. A restored agent loses the wrapper, as it loses the Claude profile | none |
| `LS_VALUES` | Extra `ls` columns from setup's values: space-separated `label:KEY` entries, e.g. `port:AGENT_SESSION_PORT` | none |

`MERGE_TARGET=origin` is for repos whose branches merge through GitHub, where local trunk lags. `done` first runs
`git fetch origin <base>` (even with `--force`; if it fails it says it is using the last-known `origin/<base>`).
Unmerged work is then commits not on the branch's upstream (`@{u}..HEAD`), or on `origin/<base>` when there is no
upstream: it refuses with `<branch> has commits that aren't pushed or merged (use --force to abandon)` and the list.
The branch is deleted only if it is an ancestor of `origin/<base>`; otherwise `done` prints
`== Kept branch <branch> (not merged into origin/<base>)`. With `local`, the checks and messages are the same as
before the key existed.

`examples/crm/.agent-session/` is a worked example, and `examples/hooks/.agent-session/` has sample `setup` and
`teardown` scripts. The base branch is detected from `origin/HEAD`, falling back to `master`.

### Hooks

A repo can run its own commands around an agent's life: `.agent-session/setup` (in `new`, after the git-ignored files
are copied and before the Rex session opens), `.agent-session/teardown` (in `done`, and when `new` fails or is
interrupted after setup started) and `.agent-session/server` (the Server tab, with `new --server`). Typical uses are a
per-agent test database and a dev-server port. Each hook is read from the **main checkout's** `.agent-session/`, never
the worktree's copy, and must be an executable regular file (not a symlink); one that isn't is ignored. Only `new` warns about it; `done` and `controller` skip it silently.

**Opt-in.** Hooks and `LAUNCH_WRAPPER` run repo code, so a repo has to be allowed, per clone:

```bash
git config --local agent-session.runHooks true
```

A clone can't opt itself in. Without it, a repo that has any hook or a wrapper makes `new` refuse before it
creates anything, and `done` refuse too, because skipping teardown would leak what setup made. The message names the
cause: `this repo has .agent-session hooks; allow them with: ...` when there are hooks, and `this repo's
.agent-session/config sets LAUNCH_WRAPPER; allow it with: ...` when there is only a wrapper. `done --force` skips
teardown with a warning. The controller never runs hooks, so `controller` needs the opt-in only when `LAUNCH_WRAPPER`
is set: then it refuses to open a new session, but still switches to an open one. A repo with no hooks and no wrapper
is unaffected.

**What a hook gets.** Your environment, plus `AGENT_SESSION_NAME`, `AGENT_SESSION_ROOT` (the main checkout),
`AGENT_SESSION_WORKTREE`, `AGENT_SESSION_BRANCH` (empty for a brief), `AGENT_SESSION_MODE` (`agent` or `brief`),
`AGENT_SESSION_SERVER` (`1` with `--server`, else `0`) and `AGENT_SESSION_VALUES`. The working directory is the
worktree, and the command runs through `LAUNCH_WRAPPER`. Output is shown as progress. `new` records `mode=` and
`server=` in `<git-dir>/agent-session-launch`, so teardown in `done` gets the same `AGENT_SESSION_MODE` and
`AGENT_SESSION_SERVER` that setup got.

**Values.** `AGENT_SESSION_VALUES` is a file, `<git-dir>/agent-session-values` in the worktree's own git dir, which
`new` creates empty before setup runs. Setup writes `KEY=VALUE` lines to it (`KEY` matches `[A-Z][A-Z0-9_]*`, one-line
value) and may write `ready <label>=<text>` lines. The values are then:

- added to the environment of the Claude, Tests and Server panes;
- substituted for `{{KEY}}` in `agent-rules.md` and `brief-rules.md` (an unknown `{{KEY}}` is left as is, with a warning);
- shown as extra lines in the `Ready.` block (after `branch:`, before `rex:`), from the `ready` lines;
- shown as `ls` columns, with `LS_VALUES`.

Teardown gets each saved value as an environment variable too. Any other line in the file is ignored with a warning.

**Rules for hooks.**

- Values before resources. Write each value to `$AGENT_SESSION_VALUES` before you create the thing it names (write the
  suffix, then create the database). That file is the final one, so a teardown after a setup that failed or was
  interrupted halfway still finds what exists.
- Setup must not prompt or read the terminal (`sudo`, password prompts, `mise trust`). It runs in its own process
  group with no terminal input, and one that waits for input stalls `new`.
- Teardown must be idempotent and cope with missing values. It can run twice (a signal can land during a rollback),
  and after a setup that stopped before writing anything. A non-zero exit from teardown only warns.
- A non-zero exit from setup fails `new` into its normal rollback, which runs teardown.

**Interrupts.** Ctrl-C (SIGINT or SIGTERM) during setup: the launcher stops setup's process group (TERM, then CONT, then
KILL after about 2 seconds), then runs teardown with the saved values, then removes the worktree. A signalled `new`
leaves no half-made worktree behind.

**`server`** is optional: `new --server` opens a third tab, `Server` (kept open, not focused), running
`LAUNCH_WRAPPER /usr/bin/env <values> <root>/.agent-session/server` in the worktree.

### Which worktrees count

Right after `git worktree add`, `new` saves the inbox path in the worktree's own git dir (`agent-session-inbox`), so
even a `new` killed during setup leaves a worktree `done --force` can finish. A worktree whose git dir holds that file or
a saved Rex ID (`agent-session-rex-id`) counts as made by `agent-session`. A `.env` doesn't count, because it can be
copied from an agent's worktree; nothing a user copies reaches the git dir. `ls` and `done` leave other worktrees alone (a hand-made `release-*` one,
say), and `done` on one says `<name> wasn't made by agent-session; not touching it (remove it with: git worktree remove
<path>)`. `done` also refuses a name whose path isn't
exactly `<worktrees>/<name>`, is a symlink, or isn't a linked worktree of this repo.

### What `done` does

In order, each step surviving the failure of the one before: the checks (uncommitted changes, unmerged or unpushed
commits, a detached HEAD with commits that would be lost; `--force` skips them); closes the Rex session; sends TERM
(never KILL) to every process whose working directory is inside the worktree, then names any survivor after about 2
seconds; runs teardown (after the processes, so a test run still going can't recreate what teardown drops); `git worktree remove --force` (up to 3 tries, 1 second apart); `git worktree prune`; a
guarded `rm -r -f` of a leftover folder git no longer lists; prune again; the branch step (deleted only if merged). If
the folder is still on disk it prints `WARNING: <path> is still on disk; delete it by hand` and exits 1.

A teardown that fails, or can't even be built (say the `LAUNCH_WRAPPER` program is gone from PATH), is only a warning:
`warning: .agent-session/teardown failed: ...`. The removal goes on.

A detached HEAD is checked against the merge target. With `MERGE_TARGET=local` that is the local `<base>`; commits
already on `origin/<base>` (when it exists) count as kept too, since a brief starts there and the local base can lag it.
With `MERGE_TARGET=origin` it is `origin/<base>`. When the ref to check against doesn't exist (a repo with no origin and
no local `<base>`), `done` refuses: `<path> is detached and <ref> doesn't exist to check it against (use --force to
abandon)`.

## License

MIT. See `LICENSE`.
