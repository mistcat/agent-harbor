# agent-harbor

Run several Claude Code agents on one repo at once, and watch them work.

It's for one person driving a small fleet: a controller Claude plans and merges, each agent works in its own git
worktree, and a live panel shows what every agent is doing, what's up next, and what's waiting on you.

agent-harbor runs inside [Rex](https://www.superlogical.com/rex), a terminal app for macOS by
[Superlogical](https://www.superlogical.com/). It gives you:

- **`rexclaude`**: one command that opens a *controller* Claude in your repo, with a live panel beside it.
- **`agent-session`**: what the controller uses to start agents, each in its own git worktree and Rex session,
  and to hear back from them through an inbox.
- **`agent-panel`**: a live view of every agent: a table with model, effort and token burn, and a harbor where each
  agent is a boat.

![agent-panel beside a controller: the table of every agent and subagent above, the harbor below, one ship blocked on a permission prompt](media/agent-panel.png)

![Busy morning: subagents sail out and moor at the pier](media/busy-morning.gif)

## Quick start

Developed and tested on macOS.

**1. Install Rex and the tools you need:** [Rex](https://www.superlogical.com/rex/docs/installation) with `rex`
on your PATH, Claude Code (`claude`), Python 3.11+, `git`, `jq` and [uv](https://docs.astral.sh/uv/).

**2. Install agent-harbor:**

```bash
uv tool install git+https://github.com/mistcat/agent-harbor
```

This puts `rexclaude`, `agent-session`, `agent-panel` and `agent-stop-hook` on your PATH (run
`uv tool update-shell` if uv's tool directory isn't on it yet).

**3. Wire the Stop hook, once.** Agents report back to the controller through a Claude Code Stop hook. Add this to
your user-level Claude settings (`~/.claude/settings.json`, and to every other Claude profile you run agents under).
It does nothing in a Claude that `agent-session` didn't start.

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

Rex starts panes in your login environment, which doesn't read `~/.zshrc`. If your PATH additions live only in
`~/.zshrc`, move them to `~/.zprofile` so panes find your tools.

**4. Open the controller.** In Rex, `cd` into a git repo and run:

```bash
rexclaude
```

A Rex session opens with the controller's Claude on the left and `agent-panel` on the right. The controller
checks the repo, lists any agents already running, and waits for you.

**5. Ask for work.** Tell the controller what you want, for example "start an agent on the CSV export bug". It runs
`agent-session new`, and a new boat sails out in the panel. When the agent stops, its report lands in the
controller's inbox and the controller tells you. When you're happy, the controller merges the branch and runs
`agent-session done` to clean up. In the panel, watch for **Your turn** turning into a red banner: that's an
agent's question or an approval the controller is waiting on.

Not in a git repo, or just want one Claude with the panel? `rexclaude --solo`.

## How it fits together

```mermaid
flowchart LR
  you([You]) <--> controller["Controller<br/>main checkout"]
  controller -- "agent-session new" --> a1["Agent<br/>own worktree + Rex session"]
  controller -- "agent-session new" --> a2["Agent<br/>own worktree + Rex session"]
  a1 -- "Stop hook" --> inbox[("Inbox")]
  a2 -- "Stop hook" --> inbox
  inbox -- "inbox --follow" --> controller
  panel["agent-panel"] -. "reads transcripts, Rex's event stream, the queue and todo" .-> controller
  panel -.-> a1
  panel -.-> a2
```

- **The controller** runs in your repo's main checkout. It plans, starts agents, reads their reports and merges
  their work. It doesn't write feature code itself.
- **Each agent** gets a worktree (`../<repo>-worktrees/<name>`), a branch (`agent/<name>`) and its own Rex
  session, so agents never edit the same checkout.
- **The inbox** is how agents talk back. Each stop becomes a report. An agent that's blocked on a question or a
  permission prompt is reported too, because Rex knows when Claude is waiting on you.
- **The panel** only reads. It never writes to your Claude config or sends input, and makes no network call itself;
  with a GitHub Project as the queue's source, the queue command it runs refreshes from GitHub in the background
  ([read-only promise](docs/agent-panel.md#read-only-promise)).

## Day to day

| I want | Type |
| --- | --- |
| The controller (plans, starts agents, merges) | `rexclaude` or `rexclaude "first instruction"` |
| A fresh controller conversation | quit the controller's Claude, then `rexclaude --fresh` |
| A normal working session with the panel | `rexclaude --solo` or `rexclaude --solo "task"` |
| To see what's running | `agent-session ls`, or `agent-session peek <name>` for an agent's screen |
| The panel beside a session I already have | `agent-session panel` (controller) or `agent-session panel <name>`; add `--restart` to replace one that is open |
| To finish an agent after its work is merged | `agent-session done <name>` |
| What's next to work on | `agent-session queue` (the same list as the panel's Up next) |
| What's waiting on me | `agent-session todo` (the same list as the panel's Your turn) |

You rarely type the `agent-session` commands yourself. The controller runs them, and its standing practice is in
[controller-practice.md](agent_panel/assets/controller-practice.md).

## Features

**Watch**
- A table of every agent and subagent: model, effort, token burn and status.
- A harbor where each agent is a boat. Boat size follows token burn, finished subagents moor at a pier, and the
  captain fires a cannon when the controller calls its advisor. Reading it at a glance:
  - **Sailing with a wake:** working. **Anchored and snoozing:** idle. **A red flag:** blocked on a question or a
    permission prompt.
  - **The pier** at the right end of the bottom lane: finished subagents moor there, stacked like a deck of cards
    with the newest on top, and `+N` counts the ones under the pile.
  - **The coal pile** on the quay (controller's panel, with a queue): the fuel left for the fleet. It grows in three
    sizes with the queue's unstarted items (1 or 2, 3 to 5, 6 or more). When it runs low, Up next says how to feed
    it.
- The whole fleet beside the controller: every worktree agent sails as its own ship, labelled with its ticket id
  (`feat-23`, `def-127`) or its name's first word. When two ships' names start alike, each label adds words until
  it is unique (`deps-gems`, `deps-playwr`), so each boat reads like its Rex session. `--also-repo` adds another
  repo's agents.
- Second lines under each agent's row: what it's doing right now (Rex's activity line, or the tool it's running),
  its git progress (`+3 · 2 dirty · 12m`: commits ahead, changed or untracked files, age of the newest commit), when it last
  checked in, and how full its context is (`ctx 84k`). `Claude exited (0)` shows when an agent's Claude quits, and
  `session closed` when its Rex session is gone.
- The controller's panel shows whether its inbox follower is running: `inbox ● watching` in the header, or
  `inbox ○ not watching` once the follower has stopped or never started.
- **Your turn**, on a controller's panel, in a band between the table and the harbor. It lists what waits on you,
  oldest first: each agent blocked on a question, and each ask the controller added with `agent-session todo add`.
  When something waits, its title becomes a red banner, `⚑ YOUR TURN · 2 waiting`. When nothing waits it hides, and
  the harbor keeps its rows. `agent-session todo` prints the full list with every detail.
- **The ship's log**, the band's other half: the fleet's last events, newest first, each with its time. Check-ins
  (with the first line of the ship's last message), blocked questions (red while they wait), merges, launches and
  advisor calls. From 90 columns it sits beside Your turn; narrower, it stacks below. It never takes the harbor's
  rows.
- **Weather that means something:** a storm cloud over a blocked ship, lightning when it blocks (and every 15
  seconds while it waits), fog while Rex is stale, and a sun or moon by the clock.
- **Gulls:** a ship that checks in sends a gull to the flagship's mast, on a controller's panel.
- **Rank pennants:** the ships on Up next's top three items fly a gold, silver or bronze pennant behind their
  stern, on a controller's panel.
- **A lighthouse:** its beam turns while the inbox follower is watching and goes dark when nothing watches, on a
  controller's panel.
- An idle agent's row ends with how long it has been idle, such as `idle 12m`.
- Sounds: a cannon when an agent checks in, thunder when one is blocked, "Ahoy, matey" when merged work lands.
  `--no-sound` turns them off.

**Run**
- One worktree, branch and Rex session per agent, started and torn down by the controller.
- Briefs (`new --brief`): read-only analysis agents that write a report and change nothing else.
- `new` starts from the local base branch when it is ahead of origin, so work you merged but haven't pushed is
  there. `ls` lists hand-made worktrees too, marked `(not managed)`.
- An agent's full report is kept on disk. The inbox prints up to 80 lines and 16 KiB of it, then the file's path.
- Per-repo setup and teardown hooks, for a test database or dev-server port per agent, and a Server tab.
- Each agent gets a Tests tab, a shell in its worktree with setup's values in its environment. Set `TESTS_TAB=0` in
  `.agent-session/config` to skip it.
- Models: the controller runs on Opus with a Fable advisor by default. `CONTROLLER_MODEL` and `ADVISOR_MODEL` in the
  config change that, and `--model` and `--advisor` set them per session, agents included. Agents run on Claude Code's
  own models unless `AGENT_MODEL` and `AGENT_ADVISOR` in the config (or `AGENT_SESSION_AGENT_MODEL` and
  `AGENT_SESSION_AGENT_ADVISOR`) set defaults for them.
- The controller resumes its conversation after it exits, and agents keep reporting after Rex restores them.
- `MERGE_TARGET=origin` for repos that merge through GitHub pull requests.

**Rex integration**
- Claude reports its own status to Rex, so blocked agents are known, not guessed.
- The panel follows Rex's live event stream, so a check-in or a new question shows within a moment; if the stream
  drops (Rex restarting, say), it falls back to polling and reconnects on its own.
- Each agent's transcript is pinned by its Stop hook, so the panel follows the right conversation after `/clear`
  and never mistakes another Claude in the same worktree (a Tests tab, a `claude -p`) for the agent.
- New agent sessions start collapsed in the Rex sidebar, since the panel's boats show what each agent is doing. It
  needs the Rex app with Remote Control on. Set `COLLAPSE_AGENTS=0` to keep them expanded.
- While the controller follows its inbox, a blocked agent's session unfolds in the sidebar and folds away again once
  the agent is unblocked.
- An opt-in palette action, "Agents: Jump to Blocked Agent…" ([examples/rex/](examples/rex/README.md)).

**On `main` since 0.6 (not yet in a tagged release):** Up next and the fleet queue, Your turn, the ship's log, the
Rex event stream, agents' second lines, the coal pile, the weather, thunder, gulls, rank pennants and the
lighthouse. Installing from GitHub, as above, gets them. See
[all releases](https://github.com/mistcat/agent-harbor/releases).

## Feeding Up next

The controller's panel shows **Up next** above Your turn: the repo's queue, its top open items in order, each with
the ship working on it. Ships linked to no item show on an `off-list` line below. It shows up to 8 lines when the
pane has room, and shrinks to 1 before it takes rows from anything else. A small coal pile on the harbor's quay
grows with the unstarted items. When agents sit idle and the queue runs low, Up next says so and how to feed it.

### 1. Pick where the order lives

- **A roadmap file** in the repo: a Markdown table whose row order is the priority. Start from
  [examples/ROADMAP.md](examples/ROADMAP.md): `ID`, `Title`, `Status`, `Done in`, `Epic`, `After` and `Description`
  columns. The ID is a ticket-style id such as `feat-23` or `def-41`. `After` names an id the row waits for.
- **A GitHub Project:** the cards in board order, optionally only those whose single-select field has a value (such
  as `List=Focus`). Drag cards to change the order. It needs `gh auth refresh -s project`.
- **Neither:** the queue keeps its own list, with `agent-session queue add "<title>"` and `queue order <id> <N>`.

### 2. Run setup in the repo

In a terminal, `agent-session queue setup` asks its questions. From a Claude prompt (`! ...`) there is no terminal to
ask in, so give the answers as flags:

```sh
# a table under the "Next" heading of ROADMAP.md
agent-session queue setup --manual --merge-check git --source 'roadmap-file ROADMAP.md "Next"'

# a GitHub Project's Focus cards, with PR checks
agent-session queue setup --manual --merge-check gh --source "gh-project acme/7 List=Focus"
```

- `--source`: where the order lives. A roadmap file reads the first table under the heading you name (`Roadmap`
  when you name none).
- `--merge-check`: when an item counts as merged.
  - `git`: its branch is in the base branch locally. Makes no GitHub calls.
  - `gh`: also asks GitHub about each linked branch's pull request, so squash merges count, and items carry PR tags
    such as `PR #42 checks passing, approved`.
  - `manual`: you mark the rest with `agent-session queue done <id>`.
- Deploys: `--deploy-ref <branch>` or `--deploy-tag <glob>` when the repo deploys from a branch or tag, or
  `--manual` to mark deploys by hand (or never).

Setup records the answers in `.agent-session/config`; commit that file so every controller in the repo uses the same
queue. Run setup again any time to change them; links carry over. Then restart the panel (`agent-session panel
--restart`) and Up next fills in within about 10 seconds.

### 3. Work the queue

- **Name agents after items.** An agent started as `feat-23` or `feat-23-csv-export` links to `feat-23` by itself and
  shows on that line. `agent-session queue link <id> <agent>` links one by hand.
- **Watch an item move:** `next`, then `working` with its ship, `waiting` while its `After` item is open, then
  `merged` once its branch lands (`agent-session done` marks it too).
- **Finish it at the source.** With a roadmap file, set the row's Status to start with `done` (for example
  `done 2026-12-08`) and put the commit or PR in `Done in`; the queue says so when a merged row still needs it. With
  a GitHub Project, move the card out of the filter. With the local list, `agent-session queue done <id>`.
- **Reorder** by moving rows or cards; the panel follows on its next read.
- `agent-session queue` prints the whole list in the terminal, and `agent-session queue --json` the same as data.

### With a GitHub Project as the board

A [GitHub Project](https://docs.github.com/en/issues/planning-and-tracking-with-projects) makes a good outboard
brain: a board you can see and rearrange at a glance, which Up next reads in board order.

![A sketch of a roadmap board: Backlog, Ready, In progress, In review and Done columns, each card with a Priority, and the in-progress cards tagged with the agents working on them](media/project-board.png)

- **The board is yours.** Give it a single-select field to filter on, such as `Status` (Backlog, Ready, In progress,
  In review, Done) or a `List` with a `Focus` value, and point the queue at the cards you want next:
  `--source "gh-project <owner>/<number> Status=Ready"`. Drag cards to change the order.
- **The issue number follows the work.** Make each piece of work an issue, and name its agent after it:
  `feat-23-csv-export` sails labelled `feat-23`, links to the card, works on branch `agent/feat-23-csv-export`, and
  opens a pull request that says `Closes #23`. The Project's built-in workflows move the card to Done when the pull
  request merges. `PUSH=task` in `.agent-session/config` lets an agent push and open that pull request, and
  `MERGE_TARGET=origin` makes `done` check merges against GitHub ([project config](docs/project-config.md)).
- `gh` needs the project scope: `gh auth refresh -s project`.

See [agent-session.md](docs/agent-session.md#up-next-and-the-queue) for every queue command.

## More

| Doc | What's in it |
| --- | --- |
| [docs/agent-panel.md](docs/agent-panel.md) | Launching the panel by hand, its options, reading the display, the read-only promise |
| [docs/agent-session.md](docs/agent-session.md) | Every command, briefs, the Stop hook, the inbox, controller resume, `done`, `rexclaude` |
| [docs/project-config.md](docs/project-config.md) | `.agent-session/` config keys, setup and teardown hooks, the opt-in |
| [examples/](examples/) | A worked `.agent-session/` setup, sample hooks, the Rex palette action |

## Install details

```bash
uv tool install git+https://github.com/mistcat/agent-harbor
uv tool upgrade agent-harbor   # later, to update
```

`agent-session-inbox`, a helper `agent-session` runs, is linked too; ignore it. `agent-session` and `rexclaude` run
as Lua through `rex do`, so Rex must be installed and running. The Lua files ship inside the package. Optional:
`afplay` (built into macOS) plays the panel's sounds; where it's missing they are skipped.

To install from a local checkout instead, clear setuptools' build cache first, or install from a fresh clone: a
leftover `build/` dir can put scripts that have since been deleted on your PATH.

```bash
rm -rf build && uv tool install .
```

**To hack on it:**

```bash
git clone https://github.com/mistcat/agent-harbor && cd agent-harbor
./install.sh   # makes .venv, installs editable, links the four commands into ~/.local/bin
scripts/run-tests -q   # the whole suite: 4 pytest-xdist workers, then the load-sensitive tests serially
.venv/bin/pytest -q tests/test_tree.py   # a few files: plain pytest, serial
```

Edits to the clone take effect immediately. Run `install.sh` from the main clone, never from a worktree: the links
in `~/.local/bin` point at wherever you run it, and a worktree gets deleted. Dependencies: textual, rich (pytest and
pytest-xdist for tests).

Tests marked `load_sensitive` check a wall-clock bound (a follower stops within 3 s, say), so `scripts/run-tests` runs
them on their own after the parallel phase. Without pytest-xdist it runs everything serially, as plain `pytest` does.

Fixtures are synthetic; no real transcript content is committed. The cannon and the deeper attention call are
generated by `scripts/make_cannon.py`, and the blocked ship's thunder by `scripts/make_thunder.py`. `ahoy.wav`
comes from `scripts/make_ahoy.sh`, which needs macOS `say` with the Daniel voice and ffmpeg; `say` output can
differ between macOS versions, so the committed take is the reference.
The images in `media/` are drawn from made-up fleets by `scripts/make_harbor_gifs.py`, `scripts/make_panel_still.py`
and `scripts/make_board_mock.py` (macOS fonts, ffmpeg, and Pillow in the venv).

## License

MIT. See `LICENSE`.
