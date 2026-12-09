# Panel and Rex integration: see every ship, its state and what it is doing

Date: 2026-12-06. Status: draft for Nate's approval. Source: the Fable review
`agent-harbor-worktrees/rex-integration-review.md` (sections c, d and e), which cites the code and Rex docs
for every claim below. Nate asked for its improvements 1-8, its panel metadata woven into our plans, and
its risks assessed for the roadmap.

## Intent

The panel should show the fleet as Rex knows it: every ship with an open session, what each one is doing
right now, how long it has been waiting, and whether its Claude is still alive. Today it builds its roster
from transcripts and keeps only "blocked" from Rex, so it misses ships, guesses running/idle from quiet
times, and polls the whole fleet through a chain of processes several times a second.

## Goals

1. Every ship `__ships` reports has a row, transcript or not (review c1).
2. Running/idle comes from Rex's status record when it has a fresh one; the transcript rules are the
   fallback (c2, after a live check).
3. One event stream per panel replaces the 2 s / 10 s polling, with the current `__ships` call as the
   snapshot at start and after a reconnect (c3).
4. Each ship's transcript is pinned by its Claude session ID, not guessed (c4).
5. Closed sessions and exited Claudes show, with the exit code when known (c5).
6. The status record is read whole (owner, title, progress, child records) and the Tests/Server tabs are
   read too (c6).
7. `--also-repo` ships get Rex status (c7).
8. The Claude block is found by a saved block ID first, its label second, in one place (c8).

## Non-goals

- Sub-agent records in Rex (review c10). Transcripts stay the sub-agent source.
- Palette actions beyond what exists (c9). Roadmap candidate.
- Changing what the inbox follower reports, beyond reading the same stream (see Risks).

## Anti-goals

- The panel writing to Rex or to a ship. It stays read-only; the stream is read-only.
- A daemon. Each panel runs its own child stream, so there is no shared process to keep alive.
- Losing the transcript view when Rex is down or the stream dies: the panel falls back to today's
  behaviour.

## Panel metadata woven in

The tree row is full at 50 columns (review d, after its table). A dim second line under a ship's root row,
shown only when the pane is wide enough, carries the new metadata. It is dropped first when space is short.

Built in this work (data is free or comes with the goals above):

| Review d | What the panel shows | Comes with |
| --- | --- | --- |
| 1 | Activity line: Rex's `working` message ("Writing …/probe.txt") | Goal 1 |
| 2 | Blocked question text and time waited | Goal 1 |
| 6 | "session closed" / "Claude exited (code)" | Goal 5 |
| 12 | Header mark when Rex status is stale or missing | Goal 3 |
| 3 | Git progress per ship: commits ahead of base, dirty files, last-commit age | Read-only git, 5 s cadence |
| 7 | Last check-in per ship: the age of its newest inbox report, read ones included ("checked in 12m ago") | Directory listing of the inbox `__ships` returns, and its `read/` folder |
| 9 | Setup values marked for `ls` (`LS_VALUES`, e.g. the port) | The values file, as `ls` reads it |
| 8 | Tests tab running or last exit; Server tab port | Goal 6 |
| 5 | Current tool of each agent and subagent (name and a short target) | Transcript `tool_use` blocks |
| 4 | Context fill of the last turn | The last assistant message's `usage` |

Woven into the fleet queue (its plan, not this one): the queue's "idle agents" nudge uses goal 2's state;
a queue row whose agent is linked shows that ship's activity line (d1) instead of repeating it in the tree.

Left for the roadmap: d10 burn rate and session age, d11 mode and advisor per ship, d13 task name from the
terminal title, d14 restore health (unverified API), d15 progress (Claude doesn't send it), d16 subagent type
in the tree.

## Decisions (Claude's calls; check these)

1. **Order: c1 first, then c2, then the metadata lines, then c3.** c1 and the d1/d2 lines are cheap and
   remove the worst gap (invisible ships). c3 is the largest change and depends on the Rex version (below).
2. **Rex version gate.** The server here runs preview.21 (API 18); the review's verified behaviour is
   preview.25 (API 24); the new app ships 1.0.2. The plan's first task records `rex version` and refreshes
   `ai-ops/local-library/rex-api/` from the running server. c2's live check and c3's spike run against the
   server actually in use. If Nate has not updated the server by then, c3 waits.
3. **c2 needs a live check first:** one long turn with a foreground subagent and one Monitor wait, showing
   Claude reports `working` throughout. If it doesn't, c2 is dropped and the transcript rules stay.
4. **c3's stream:** each panel starts `rex --autostart=false do --all watch.lua`, which prints one JSON line
   per status change, status removal, session created/destroyed, label change and child exit. The panel
   takes a `__ships` snapshot at start and after any stream restart, respawns with backoff, and falls back
   to polling if the stream can't start. The follower keeps its own poll in this work (see Risks). The stream
   replaces only the `__ships` poll: the panel's other reads (the inbox heartbeat, `todo.json`, `queue --json`)
   keep their own cadence (2026-12-08).
5. **c4:** the Stop hook writes the agent's `session_id` and `transcript_path` to the worktree's git dir
   (as it does for the controller), and the panel prefers that file over the newest-file guess. The pin always
   wins while its transcript exists, so a second Claude in the worktree never takes the ship's row; after a
   `/clear` it moves at the next turn end (2026-12-08).
6. **c8:** `new` saves the Claude block ID beside the session ID; `rexids.lua` and the palette action share
   one lookup (saved ID, then label).
7. **c6 owner check:** a status record counts only when its `owner` is Claude's, so a `done` left by an
   exited process can't drive state once c2 lands.
8. **Tests:** private Rex servers and fake Claude only, as now. The stream gets a test that a status change
   on a private server reaches the panel model without a poll.
9. **Sounds for a ship that joins after the panel started (Nate, 2026-12-06):** a ship that becomes
   blocked after the panel started rings the deep cannon, also when the panel first sees it already
   blocked (a new agent stuck at the trust prompt before it has a transcript). Check-ins ring the same
   way: a ship that joins with its turn already ended rings the cannon once. Only the panel's first
   snapshot is a baseline, for both. This replaces "a ship seen for the first time never sounds".

## Risks (review e) and where each goes

| Risk | Where it goes |
| --- | --- |
| Server older than the docs | This work, task 1 (version check and docs refresh). Nate updates the server. |
| Two guesses choose the transcript | This work (goal 4). |
| Quiet-time rules stand in for state | This work (goal 2). |
| Status poll budget | This work (goal 3). |
| Attach side effect on every poll | This work: the stream and snapshot use `session.attach_all` where the running server has it. |
| Label-based block lookup in two files | This work (goal 8). |
| Root record only, no owner check | This work (decision 7). |
| Two rosters joined by path | This work (goal 1). |
| Transcript format is undocumented | **Roadmap:** a canary that shows "transcript format not recognised" instead of a frozen fleet, plus fixture tests from real transcripts per Claude Code version. |
| Two blocked detectors (follower and panel) | **Roadmap:** move the follower onto the same stream once c3 has run for a while. |
| Episode identity rests on one observation | **Roadmap (small):** re-check that Claude never re-sends its blocked status, on the current Claude. |
| Restore loses the launch env and profile | **Roadmap:** partly eased by goal 4; the profile itself can't be carried by Rex's resume rule. |
| Every panel reads the whole fleet | **Roadmap, not urgent:** a shared snapshot once fleets grow. |
| Protocol maturity | No item. Standing practice: ignore unknown states and fields. Recorded in `rex-lua-notes.md`. |

## Builder's discretion

The second line's exact layout and colours, the JSON line format of `watch.lua`, the backoff numbers, how
git progress is batched, and the cadence of inbox and values reads.
