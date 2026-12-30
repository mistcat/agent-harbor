# Roadmap

## Next

The open work, in the order to do it. `agent-session queue` reads this table: the top rows are Up next in the
panel. A row is finished when its Status starts with `done`. Reorder rows to change the priority; new
features and defects go into this table too.

| ID | Title | Status | Done in | Epic | After | Description |
|---|---|---|---|---|---|---|
| feat-1 | Panel and Rex integration, Phases 2 to 4 | done 2026-12-08 | 8ef6c2a | panel-rex | | See `ai-ops/specs/2026-12-06-panel-rex-integration-design.md` and `ai-ops/plans/2026-12-06-panel-rex-integration.md`. Phase 1 merged 2026-12-07. The later phases still cite README lines that moved to `docs/agent-panel.md`; re-check cites before briefing each phase. |
| feat-15 | Split harbor.py and slim rexstatus.py before the sky work | done 2026-12-09 | 7186e19 | panel | | Split `agent_panel/harbor.py` into boats, quay (pier and coal pile) and sky parts, drop the names it re-exports from `labels.py`, and slim `rexstatus.py`. A cleanup with no behaviour change, so the sky items each land in a small file. |
| feat-2 | Weather that means something | done 2026-12-10 | 0d456e5 | sky | feat-15 | The first sky item (`ai-ops/specs/2026-12-07-panel-band-your-turn-design.md`): a storm over a blocked ship with a flash when it first blocks, fog when Rex status is stale, sun or moon by the clock. |
| feat-17 | Thunder for a blocked ship | done 2026-12-10 | d2ab9db | sky | feat-2 | Replace the deep cannon (`attention.wav`) that rings when a ship blocks with a thunderclap, so a blocked ship sounds like its storm and the cannon means only check-ins. Generate it in the repo like `scripts/make_cannon.py` (a crack, then a low rumble). It sounds once, with the first lightning flash, never on the 15 s repeats. Same rules as today: the controller's panel only, the same gap and mute. |
| feat-3 | Gulls | done 2026-12-10 | b1d6c24 | sky | feat-2 | A gull flies from a ship to the flagship when it checks in. |
| feat-4 | Rank pennants | done 2026-12-11 | 8c2e5e3 | sky | feat-3 | The top three Up next items' ships fly a pennant, and boats carry their rank in their label. |
| def-12 | The inbox follower's signal test fails under heavy load | done 2026-12-11 | a60521f | inbox | | `test_follow_exits_promptly_on_signal[2]` (SIGINT) timed out on its 5 s wait for the follower to exit in two full runs on 2026-12-08, both under heavy machine load (one at load average about 26), and passed in every rerun on its own (17, 15 of them under CPU load). Find which step can hold a signalled follower that long (a `$(...)` or `jq` running when the trap fires, `end_ships_call`'s `ps` walk, an app action), then bound it. |
| def-14 | The test suite takes about 15 minutes and flakes under load | done 2026-12-11 | a60521f | tests | | The whole suite runs about 15 minutes, which every merge check and every agent pays. Under load it also throws one-offs (def-12's signal test; a `cp437` LookupError from zipfile on 2026-12-11 that passed alone). Measure where the time goes (`--durations`), find which tests share state, and make the suite fast and steady: run in parallel where safe, bound slow steps, and mark load-sensitive tests. |
| feat-8 | A transcript-format canary | done 2026-12-11 | 0a00247 | panel | | When Claude Code changes its transcript fields, the panel says "transcript format not recognised" instead of showing a frozen fleet. Add fixture tests from real transcripts, one set per Claude Code version. |
| def-10 | A ship whose Claude exited still counts as idle and available | done 2026-12-11 | 443b369 | panel-rex | | Up next's "idle and available" (`upnext.available`, the Phase 1 contract) doesn't look at `claude_gone`, so an open session whose Claude has exited can be offered for new work. Add `not a.claude_gone`. |
| def-13 | A panel outlives its hand-closed session for minutes | done 2026-12-11 | 443b369 | panel-rex | | After a session was closed by hand in Rex, its own panel process and stream child kept running for 1 to 3 minutes at about 7% CPU before exiting on their own (`done` stops them at once). The panel should exit promptly when its terminal goes away: for example, exit when Textual's output fails, or when `__ships`/the stream says its own session is gone. |
| def-9 | `agent-session panel` opens a second panel | done 2026-12-11 | 8bdfcbd | panel | | Run while a panel is already open, it opens another beside the Agent tab instead of focusing or replacing the open one. |
| feat-13 | A default model and advisor for agents | done 2026-12-11 | 8bdfcbd | launcher | | `AGENT_MODEL` and `AGENT_ADVISOR`, next to `CONTROLLER_MODEL`. Today only the controller gets a default; an agent gets Claude Code's own unless `--model` or `--advisor` is passed. |
| def-15 | A galleon's mast hides a blocked flagship's flag | done 2026-12-11 | 443b369 | harbor | | A blocked flagship sailing as a galleon can lose its `⚑permission` call-out, because the mast top sits in that row (`vessels.py`). Weather's A+ lift fixes it only where the cloud has room; with weather off or no room, the flag is still dropped. |
| def-16 | A folder-trust prompt thunders as a blocked ship | done 2026-12-11 | closed, no change | panel-rex | | Claude's "trust this folder?" dialog reports to Rex as `blocked` (permission), so a new agent started in an untrusted folder thunders and flashes once (found by the def-5 probe, 2026-12-11). The prompt really holds the agent, so the thunder is right. Nate's call (2026-12-11): avoid the prompt instead. Find out whether `agent-session new` can mark a new worktree as trusted before Claude starts (Claude Code's trust store or a setting), so the prompt never appears. Closed 2026-12-11 after the check: Claude records trust once, for the repo's main checkout, and that covers every linked worktree, so agents only see the prompt when the main checkout was never opened in Claude (the def-5 sighting was a scratch repo). Writing Claude's config from outside isn't safe (its lock doesn't cover its start-up writes), and parent-folder trust doesn't cover worktrees. Nate's call: leave it. |
| def-5 | Re-check that Claude never re-sends blocked | done 2026-12-11 | checked, no change | panel | | The episode rule rests on one 60 s observation; re-check it on the current Claude Code. |
| def-11 | The Stop hook's block guard can outlive a Rex restore | done 2026-12-11 | checked, no change | panel-rex | | Unchecked: whether block IDs survive a server restart with restore. If they change, `agent-session-claude-block` names a dead block and the hook stops pinning (REX_BLOCK differs) until `new` or `controller` runs again. Check on a private server with `--restore`; if IDs change, accept REX_BLOCK when the saved block is in no open session, or have `controller` heal the file on switch. |
| feat-9 | Inbox follower on the Rex event stream | done 2026-12-11 | 1a14170 | inbox | | Move the inbox follower onto the panel's Rex event stream (after the stream has run for a while), so one detector decides "blocked". |
| feat-6 | A lighthouse | done 2026-12-11 | 13c8898 | sky | | Lit with a turning beam while the inbox follower's heartbeat is fresh, dark when nothing watches. |
| feat-11 | Palette actions | | | panel | | "Jump to Agent" and "Peek" lists with state and message (`rex.ui.pick` subtitles). |
| feat-18 | The README GIFs show the sky | | | sky | feat-6 | The README's harbor GIFs predate the weather, thunder, gulls and rank pennants. Add sky scenes to `scripts/make_harbor_gifs.py` (a storm over a blocked ship, a gull on a check-in, pennants on a queue) and regenerate the GIFs once the sky series settles. |
| feat-7 | Boat placement as one rule | | | harbor | | Try a boat's old place, then the nearest clear spot in its lane without passing a neighbour, then a fresh spot, for grown boats before newcomers. Two attempts on 2026-12-07 each brought regressions and were taken out. Today a wider label just makes a wider boat. |
| feat-5 | Idle boats drift toward the pier | | | sky | feat-4 | A long-idle boat drifts slowly toward the pier. |
| def-6 | Panel cost per poll | | | panel | | `ship_at` and `_strays` call `os.path.samefile` on every ship every 0.5 s (about N squared stats), and a change in stray ships can run a second `git worktree list` inside one poll. Match paths once per Rex read. Not urgent at today's fleet sizes. |
| feat-10 | A shared fleet snapshot | | | panel | | So each of N+1 panels stops reading every ship's transcripts. Not urgent at today's fleet sizes. |
| def-7 | Cleanups in the inbox follower and `new` | | | inbox | | The collapse setting costs an extra `rex do` round trip when it could ride on the existing `inbox` step; the `__ships` and `__app` calls each carry a copy of the same kill-the-child loop; the follower's job and ownership state is held in delimited strings; `new` waits up to about 2 s after its summary for the collapse. |
| def-8 | Reap finished sound players promptly | | | panel | | They linger as zombies until that sound plays again; harmless now that the launchers don't use pgrep. |
| feat-12 | More panel metadata | | | panel | | Burn rate and session age, mode and advisor per ship, task name from the terminal title, restore health, subagent type in the tree. |
| feat-16 | Context fill as a share of the window | | | panel-rex | | `ctx 84k` is an absolute count, because the transcript fields the panel reads hold no window size. Once Claude Code writes the model's window (or a per-model table is kept), show `ctx 42%`. The live check also showed `ctx` can't reveal a `/clear` (a fresh session starts near 59k). |
| feat-19 | Keep the controller's Rex label | | | controller | | Rex's SessionStart hook tells every Claude that starts in a pane to rename its Rex session after its first task, and a Rex session is the whole container. So a second Claude started in a new window of the controller's session renames it (seen twice on 2026-12-30 in campaignmonitor-rails: `captains-chair` became `Captains Chair`, then `battletech-bex-launch`). `ls`, `peek`, `panel` and `done` still find the controller by its saved ID, but `agent-session controller` resumes only into a session still labelled `CONTROLLER_LABEL`, so after a rename it opens a second controller and leaves the conversation behind. Wanted: the inbox follower, which already runs beside the controller, checks the label of the session in `controller-rex-id` each cycle and renames it back to `CONTROLLER_LABEL` when it differs (one `rex session rename`, logged once in the ship's log; never starts a Rex server; does nothing when the ID is gone). Also consider resuming by the saved ID whatever the label says. Tests: a renamed controller session is restored within one cycle; a missing session is left alone. |
| def-2 | Ship's log loose ends | done 2026-12-11 | 496ed1d | panel | | A check-in seen only through Rex `done` logs a line but rings no cannon; an `--also-repo` ship already blocked when its first Rex read lands is logged as a new event. |
| def-3 | Label edge cases | done 2026-12-11 | f021e31 | harbor | | A worktree named exactly `deps-playwr` beside `deps-playwright` gets a number though its own name is unique; a one-word name longer than 11 characters reads `agent` and clashes with a real `agent` worktree. |
| def-4 | Heartbeat loose ends | done 2026-12-11 | b10532a | inbox | | The path rule lives in bash and in Python (a test pins them together); the file sits beside the inbox, so a configured inbox inside a repo gets a file next to it; a follower killed between writing its temp file and the `mv` leaves a temp file behind; an inbox override the panel doesn't share shows "not watching" for good. |
| def-1 | Closed PRs are rechecked every 5 minutes for good | done 2026-12-10 | 7802507 | queue | | Known limit from the queue's PR lookups: a closed PR is never final, so each one is looked up every 300 s, and their number only grows. Cap it like merged PRs (hourly). |
| feat-14 | A coal pile with shades of grey | done 2026-12-08 | ebc0141 | harbor | | Three or four greys mixed per cell, in a fixed pattern, so the pile reads as a heap of coal rather than a grey hat. |

## Known minor issues

None open.

## Done

- The fleet queue, Phase A: `agent-session queue` (2026-12-08, merged, not yet released). Release notes to paste:
  - New: `agent-session queue` keeps a repo's ordered list of work and shows each item's state, read live from git
    and Rex: open, waiting, next, merged, deployed. `queue add`, `order`, `link`, `after`, `done` and `rm` change it;
    `queue --json` gives the whole model. An item links to an agent by `queue link`, or by a ticket id (`feat-23`)
    in the agent's name. With an empty queue, the list shows each agent worktree instead, in stacking order.
  - New: `queue suggest`, `queue suggestions`, `queue apply` and `queue reject`, so a controller can propose a
    change and someone else accepts it.
  - New: the order can come from elsewhere. `QUEUE_SOURCE=roadmap-file <path>` reads a table in a Markdown file,
    fresh on every call. `QUEUE_SOURCE=gh-project <owner>/<number> [<field>=<value>]` reads a user-owned GitHub
    Project in a background refresh, at most once a minute; `queue sync` refreshes it now. The queue never writes
    to either; links and marks live beside them.
  - New: `MERGE_CHECK=gh` also counts a merged GitHub PR, for squash merges. `QUEUE_META=project:<Field> pr` adds a
    card's fields and the branch's PR, review and checks to each item.
  - New: `queue setup` asks how the repo merges and deploys and where the order lives, then records it in
    `.agent-session/config` (`DEPLOY_MODE`, `DEPLOY_REF` or `DEPLOY_TAG_PATTERN`, `MERGE_CHECK`, `QUEUE_SOURCE`,
    `QUEUE_META`). With no terminal it takes flags. Until it runs, the first plain `queue` command prints a short
    notice. `examples/ROADMAP.md` is a starter table.
  - Changed: `agent-session done` marks the agent's linked queue items merged. Its output is unchanged.
  - Changed: any `<letters>-<digits>` id in a worktree name is a ticket id for harbor labels, not only `def-` and
    `feat-`. One wider than 11 characters falls back to the first word.
  - Known limit: a branch that commits, resets that work away, then fast-forwards from the base reads as merged.
- The panel's band: Your turn, `agent-session todo`, idle time and the ship's log (Your turn 2026-12-07, the ship's
  log 2026-12-08; merged, not yet released). Release notes to paste:
  - New: on a controller's panel, a band between the table and the harbor. Its left half, **Your turn**, lists what
    waits on you, oldest first: each agent blocked on a question, and each ask the controller added. With items, its
    title is a red banner, `⚑ YOUR TURN · N waiting`. It takes rows from the harbor only when it has items; empty, it
    hides and the harbor keeps its 8 rows.
  - New: `agent-session todo` lists the same, with every detail. `todo add LINE [--detail TEXT | --detail-file FILE]
    [--where TEXT]` and `todo done ID` change the controller's asks; agents can't. It exits 2 when Rex couldn't be read.
  - New: the **ship's log**, the band's right half: check-ins (with the first line of the ship's last message),
    blocked questions (red while they wait), merges, launches and advisor calls, newest first with their times. Side
    by side from 90 columns, stacked below that. It never takes the harbor's rows.
  - New: an idle agent's row ends with `idle 12m`. The header's `not watching` is red.
- Launcher fixes (2026-12-07, merged, not yet released). Release notes to paste:
  - Changed: `new` branches from the local base when it is strictly ahead of `origin/<base>`, and prints which one it
    used. Otherwise, and always with `MERGE_TARGET=origin`, it uses `origin/<base>` as before.
  - Changed: `ls` lists every linked worktree; ones `agent-session` didn't make say `(not managed)`.
  - Changed: the Stop hook keeps an agent's whole report (up to 2000 lines and 1 MiB). `inbox`, `--wait`, `--follow`
    and `--peek` print up to 80 lines and 16 KiB, then the path of the file that holds all of it.
- Readable boat labels and the follower's heartbeat (2026-12-07, merged, not yet released). Release notes to paste:
  - Harbor labels now read like Rex session names when worktree names clash: `deps-gems` and `deps-playwright` show
    `deps-gems` and `deps-playwr` instead of `deps-1` and `deps-2`. A ship with a unique name keeps its short label.
    Only ships that can't be told apart by their names (the same worktree in two repos) get a number. A clashing
    ship's wider label makes its boat wider, so a crowded harbor may show fewer boats before `+N more`. The naming
    code moved from `harbor.py` to `labels.py`.
  - The controller's panel header now shows whether `agent-session inbox --follow` is running (`inbox ● watching` or
    `inbox ○ not watching`), from a heartbeat file the follower writes in the state dir. The panel checks the
    follower's pid with signal 0, which sends nothing.
  Checked live on 2026-12-07: `live-a` and `live-b` read as such; the mark turned red a few seconds after the
  follower stopped.
- Tests tab switch, collapsed agent sessions and an Opus controller (2026-12-07, merged, not yet released).
  Release notes to paste:
  - New: `TESTS_TAB=0` in `.agent-session/config` skips the Tests tab. Nothing changes without it.
  - New: `COLLAPSE_AGENTS` (default 1). `new` collapses each agent's session in the Rex app's sidebar, after its
    summary. It needs the Rex app with Remote Control on, and does nothing without it. Set it to 0 to keep sessions
    expanded.
  - New: `inbox --follow` expands a blocked agent's collapsed session and collapses it again once the agent is
    unblocked. A session you opened by hand also folds after the block clears, because Rex can't report whether a
    session is open.
  - Changed: the controller's default model is now `opus` instead of `sonnet`. The advisor stays `fable`. A
    controller that is already running keeps its model until it is restarted or switched by hand.
  - Changed: agent sessions start collapsed in the sidebar, and a collapsed session shows no activity dot. Watch the
    panel's boats instead, or set `COLLAPSE_AGENTS=0`.
  - Changed: `new` can take up to about 2 s longer to exit, after it prints "Ready.", while it collapses the session.
  - Unchanged: the Tests tab is still on by default.
  Checked live on 2026-12-07: a new session starts collapsed, a blocked one unfurls, and it folds after the answer.
- Panel and Rex integration, Phase 1 (2026-12-07). Every ship Rex lists has a row, with or without a transcript. A dim second line under a ship shows what Rex knows (the blocked question, time waited, `session closed`), and the header marks Rex status as stale or missing. Rex's `working` and `done` decide running and idle when its read is fresh, and the transcript is the fallback and wins when a `working` record outlived its Claude. `__ships --json` returns the whole status record, with child records, and reads through one `session.attach_all`. A ship that joins after the panel starts sounds once; one already blocked or ended at start stays silent. `--also-repo` ships get Rex status. The live check of Claude's status record, the Stop hook input and the event stream is in `ai-ops/local-config/rex-lua-notes.md`.
- README images (2026-12-07). The harbor GIFs are re-rendered with the current pier hulls and role labels. A still of
  the whole panel and a sketch of a roadmap board are drawn from a made-up fleet by scripts, replacing a screenshot
  of a real session.
- README rewrite (2026-12-07). A quick start, a diagram of how the pieces fit, a day-to-day table, a feature list and
  a worked example of a GitHub Project as the roadmap the controller reads. The reference moved to `docs/`.
- A second repo with its own setup moved onto the shared `agent-session` (v0.6): hooks and the opt-in, briefs,
  `--server`, `--model`/`--advisor`, controller resume, a hardened `done` and `MERGE_TARGET=origin`. Follow-ups: the launchers walk processes with the system `ps` (Homebrew's procps `pgrep -P` matches every process while a zombie exists), `LAUNCH_WRAPPER` expands `~/`, and the Stop hook command names `~/.local/bin` in full.
- Rex-native rewrite (2026-12-03). `agent-session` and `rexclaude` are Lua scripts run by `rex do`, written behind outcome tests that ran first against the old shell, on a private Rex server only. Agents keep their identity across a Rex restart (saved session IDs, the inbox path in the worktree's git dir). `inbox --follow` reports agents whose Claude is blocked (Rex program status, OSC 7501), agent-panel shows blocked ships and plays the fleet sounds, and an opt-in palette action, "Agents: Jump to Blocked Agent…" (`examples/rex/harbor-actions.lua`), lists blocked sessions and asks the app to switch to the one chosen. The palette pick and the switch haven't been checked in the real app yet: the private server has no app (`examples/rex/README.md`, "Check once").
- The 2026-11-13 review's minor issues (fixed 2026-11-17). The pier pile fans its cards three columns apart from a common edge, so each covered card shows a closed `\_/` hull whatever its size, and the top card shows its whole hull. Two subagents that claim each other as parent show up: one goes under main, unlinked, and the other hangs from it. `--session` with a missing transcript names the session instead of the generic waiting text. A boat that grows at the right edge moves left just enough instead of re-slotting at x=0. A transcript replaced by another file, even a larger one, is re-read from the start (checked by inode). The header goes through the unchanged-update cache. `config_dir()`/`project_dir()` are gone (`FileStats.last_entry_at` is used now, for a finished subagent's time). The README mentions ctrl+q and that cache reads are collected but not shown. The clips are still the v0.3 ones (the README says so); the phone clips moor two boats, a workaround for the old pile, and three would read fine if they are remade.
- The controller hears when an agent stops (2026-11-17). It runs its one `inbox --follow` under the Monitor tool, which wakes it on each report (a plain background command never wakes it, because `--follow` never exits). `inbox --peek` and `inbox --count` let a watcher look without eating reports. The Stop hook falls back to the transcript's last assistant text and writes no report when there is no message. `controller` records its Rex session ID (`controller-rex-id` beside the inbox), so a renamed controller is still found. Typing into the controller's pane with `rex send` was not built: its Enter would answer a permission prompt or submit whatever the user was typing.
- crm uses the shared `agent-session`: its `bin/agent-session` is a thin wrapper, and `crm/.agent-session/` matches `examples/crm/.agent-session/`.
- Finished subagents leave the tree and harbor 180s after they finish (`--keep-done`), counted in the header; running boats are laid out first.
- Boats never overlap each other or the captain; finished subagents moor in a fanned pile at a pier.
- Watch several Claude sessions at once: the whole fleet a controller is running (agent-panel follows every worktree of the repo).
