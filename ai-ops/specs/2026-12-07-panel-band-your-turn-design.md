# The panel's band: Your turn, the ship's log, and what the sky shows

Date: 2026-12-07. Status: draft for Nate's approval. Source: the controller's brainstorm with Nate on 2026-12-07,
which picked up `ai-ops/specs/2026-12-07-panel-sky-brief.md` (bundle A) and folded in what was built and decided the
same day. Examples stay generic: the repo is public.

## Intent

The panel is now Nate's main attention surface. New agent sessions start collapsed in Rex's sidebar, and a collapsed
session shows no activity dot, so the boats and the rows have to say who needs him. The empty sky above the boats
should answer three things at a glance, in this order:

1. **What do I owe right now?** (Your turn)
2. **What's next to work on?** (Up next, from the fleet queue)
3. **What just happened?** (the ship's log)

The panel is the glanceable "go look" surface. Full detail lives in a shell command (`agent-session todo`).

## Goals

1. A **Your turn** box listing only actions that wait on Nate, worded as instructions: "answer def-41: run
   db:migrate?", "approve merge: label-clash". Oldest first, each with its age.
2. Its items come from two sources: **blocked agents** (from Rex, automatically) and **the controller's asks**
   (written by the controller with a new `agent-session todo` command).
3. `agent-session todo` prints the full list in a shell, with each item's whole detail: what is asked, why, where to
   answer, and the controller's recommendation.
4. A **band** between the table and the harbor that holds Your turn and the ship's log side by side, built from
   Textual widgets, with Up next as a full-width row above it once the queue lands.
5. A **ship's log**: the last few fleet events, newest first, with times.
6. **Idle that ages**: an idle ship's row ends with `idle 12m`.

## Non-goals

- "Report ready" items. Reading agent reports is the controller's job, not Nate's (Nate, 2026-12-07).
- Clicking or answering from the panel. It stays read-only.
- Detecting the controller's questions automatically from its messages (unreliable, and it can't tell when they
  were answered).
- The Up next row's content. That is the fleet queue's work (`ai-ops/specs/2026-12-04-fleet-queue-design.md`,
  revised 2026-12-07); this design only places it.

## Anti-goals

- The panel writing anything, or reaching the network.
- Your turn growing into a general task list. Every item is something only Nate can do.
- A todo store in the repo. It holds real questions and must never be committed to a public repo.

## Decisions

**Nate's (2026-12-07):**
- Your turn is the strongest new idea and is built first.
- Your turn holds only things that wait on Nate: answer an agent's question, approve a merge or a PR.
- `agent-session todo` prints the detailed list in a shell; the panel is the "go look" summary.
- Layout: Up next on its own full-width row; Your turn and the ship's log side by side below it. Not three columns.
- Up next items carry more detail: `feat-23: <title, up to 30 characters>`.
- Approach 1 (below): Your turn first, as its own feature, creating the band.
- Order of the other new ideas: weather that means something (folded into bundle C's weather), then gulls for
  check-ins, rank pennants, idle that ages, and last the lighthouse.
- Earlier the same day: the band is built from Textual widgets; the README still image doesn't need to match the
  live panel; the log is built from transcripts, Rex status and git, not the inbox.

**The controller's calls (to confirm):**
- Your turn on the left, the log on the right; side by side at 90 columns and up, stacked below that with Your turn
  on top; when rows are short the log goes first, then Your turn shrinks.
- A titled top border only (`─ Your turn ───`), one row, no full box.
- The todo store lives in the repo's agent-session state directory, as `todo.json`.
- Item ids are short and sequential (`t1`, `t2`), never reused within a store.
- The panel reads `todo.json` directly (read-only), finding the state directory through the `state` key that
  `agent-session __ships --json` already returns.

## Approaches

1. **Your turn first, as its own feature (chosen).** The `todo` command and store, plus the band container with the
   Your turn widget. The log, and later Up next, slot into that band. Independent of the queue, so the highest-value
   piece lands first, and the band's layout code is written once.
2. **The whole band in one go after the queue lands.** One design and review, but Your turn waits behind the
   biggest piece of work in flight.
3. **Fold Your turn into the queue build.** Fewest pieces on paper, but makes the largest branch larger, and Your
   turn has nothing to do with queue items.

## Design

### Current state (verified on master at `03f8b25`)

- The app composes three `Static` widgets, `#header`, `#tree`, `#harbor` (`agent_panel/app.py:75-78`), with CSS at
  `app.py:44-47` (`#tree` is `height: auto; max-height: 60%`, `#harbor` is `1fr`). `paint` draws the header and the
  table (`app.py:135-156`); `paint_harbor` hides the harbor below `MIN_HARBOR_ROWS = 8` (`app.py:18`, `:160-164`).
- A ship's dim second line (Phase 1) can be dropped to fit (`tree_max_lines`, `app.py:26`).
- `agent-session __ships --json` returns top-level keys `inbox`, `prefix`, `ships`, `state` and `worktrees`
  (observed on the live server 2026-12-07). `state` is the repo's state directory, the same one config resolves
  (`config.lua:174`).
- Subcommands are Lua functions in `agent_panel/lua/agent-session.lua` (`COMMANDS.<name>`, e.g. `:70`, `:76`,
  `:83`).
- The panel already reads Rex status through `RexStatus.read` (`agent_panel/rexstatus.py`) on a background
  thread, never on the drawing thread.

### The todo store and command

**Store:** `<state>/todo.json`, written only by `agent-session todo`, atomically (temp file in the same directory,
then rename). Shape:

```json
{ "next_id": 4,
  "items": [ { "id": "t3", "added_at": "2026-12-07T18:40:00Z", "line": "approve merge: label-clash",
               "detail": "What it merges, why, what I recommend...", "where": "controller chat" } ] }
```

- `line` is the panel's one line (required, at most about 60 characters; longer is cut in the panel, not refused).
- `detail` is free text for the shell (optional, any length).
- `where` says where to answer (optional): a pane, "controller chat", a URL.

**Command** (a new `COMMANDS.todo` in `agent-session.lua`):
- `agent-session todo`: prints the list, oldest first. Each item: id, age, line, where, then its detail indented.
  Blocked agents are listed first, from `__ships` (name, kind, the whole question text as Rex has it, how long it
  has waited), then the controller's asks.
- `agent-session todo add "<line>" [--detail <text> | --detail-file <path>] [--where <text>]`: adds an item, prints
  its id.
- `agent-session todo done <id>`: removes it. An unknown id is an error with a clear message.
- `agent-session todo --json`: the same list as JSON, blocked agents included, for scripts.

A store that is missing is an empty list. A store that can't be parsed is reported plainly by `todo` and left
untouched; `add` refuses to overwrite it.

**Controller practice** (`agent_panel/assets/controller-practice.md`) gains a short section: whenever the controller
asks Nate something that waits on him (an approval, a decision, a live action), it adds a todo item with the line,
the detail and its recommendation; it marks it done as soon as he answers. Agents never write todo items.

### The Your turn widget

- Sources, merged and sorted oldest first:
  - **Blocked ships** from the snapshot (root agents with `status == "blocked"`): `⚑ answer <ship>: <question>`,
    aged from `blocked_at`. They leave as soon as the ship is no longer blocked.
  - **The controller's asks** from `todo.json`: `▸ <line>`, aged from `added_at`.
  - **Stale off-list worktrees** (amended 2026-12-07, Nate): an agent worktree with no roadmap row, idle for more
    than 5 days, is `▸ review & delete: <ship> (idle 6d)`, aged from its last activity (the newer of its
    transcript's last entry and Rex's record time). This source needs the fleet queue (it knows which ships have a
    roadmap row), so it arrives with the queue build, not in this design's first build. `agent-session todo` lists
    these too.
- Each row: mark, text cut to fit, age right-aligned (`4m`, `2h`, `1d`).
- When there are more items than rows: the oldest ones show, and a last row says `+3 more · agent-session todo`.
- Empty: one dim line, `nothing waits on you`.
- Shown on a **controller's** panel only (`snap.controller`). An agent's panel has no Your turn.
- The panel reads `todo.json` on its background refresh (with the Rex read), at most every 2 seconds, and keeps the
  last good read when a read fails. A missing file is an empty list. The read-only promise in
  `docs/agent-panel.md` gains this file.

### The band

- A Textual container between `#tree` and `#harbor`. Inside it, a `Horizontal` with two widgets: Your turn (left) and
  the ship's log (right). Each has a titled top border only.
- Side by side at 90 columns and up; below that they stack, Your turn on top.
- **Up next**, when the queue lands, is a separate full-width widget directly above the band: up to 8
  lines (3 until Nate's decision of 2026-12-08), two items per line at 100 columns and up
  (`1 feat-23: <title, 30 characters> ◐ feat-23`), one per line when narrower, `+k more` past that. It shrinks to 1 line before the band loses anything.
- Each widget's content comes from a **pure render function** (snapshot and width in, `Text` out), so tests need no
  terminal. Textual does the stacking; the row budget below decides what shows.
- **Row budget**, in priority order: the header and the table's rows; the harbor's 8 rows; Your turn's minimum (its
  title and 2 items); the table's second lines; the log's minimum (title and 2 events); Up next's first line; then
  any extra rows go to Your turn, the log and Up next, up to their caps (Your turn 6 items, the log 6 events, Up
  next 8 lines; it was 3 until Nate's decision of 2026-12-08, after a live check showed 2 items, `+6 more` and an
  empty pane below). When the band would get fewer rows than its minimum, it hides and the harbor keeps its 8.
- **The band rule (Nate's decision, 2026-12-07):** Your turn wins over the harbor only when it has items. An empty
  Your turn hides and the harbor keeps its 8 rows. The ship's log never takes the harbor's rows: it gets rows only
  from what Your turn's budget already left the band. Up next must keep this rule.
- **The harbor before second lines (Nate's decision, 2026-12-08):** the harbor's 8 rows come before the table's
  second lines whether or not Your turn has items, and on an agent's panel too. Only the table's rows can hide the
  harbor.
- Weather (bundle C) sits in the rows just above the boats and is the first thing to go when space is short, as the
  sky brief decided.

### The ship's log

Events, newest first, each with a time and a short line, from sources the panel already has:

| Event | Source | Line |
|---|---|---|
| Checked in | a ship's turn ended (`FleetCalls`, transcripts) | `14:44 ✓ feat-23 checked in: <first line of its last message>` |
| Blocked | Rex `blocked` | `14:46 ⚑ def-41 blocked: <question>`, shown red until unblocked |
| Merged | a landed worktree (`snap.landed`) | `14:31 ⚓ feat-19 merged` |
| Launched | a worktree that appears | `14:02 ⛵ feat-27 launched` |
| Advisor call | the flagship's advisor calls | `14:20 ◆ advisor call` |

- It keeps the last 50 events in memory and shows as many as fit.
- After a restart it starts with whatever the snapshot already shows (ships blocked now); events before the panel
  started are not reconstructed in this design. Phase 3 of the panel and Rex plan reads the inbox for check-in
  age; once that lands, the log may backfill check-ins from it (a later change).
- The transcript reader keeps the first line of a ship's last assistant message on each turn end, so the log can
  show it. This is the one change the log needs outside the panel's drawing code.
- Logged events follow the same baseline rule as the sounds: a ship already blocked or ended when the panel starts
  is not logged as a new event.

As built (merged 2026-12-08), where it differs from the above:

- Several advisor calls in one poll show as one line, `◆ advisor call ×3`.
- Ships blocked at startup are listed, timed from when they blocked, but make no sound and aren't new events. They
  stay red while still blocked, as any blocked line does.
- Your turn keeps the band's full width until the log's first event; only then do the two sit side by side.
- The flagship's own blocks and turn ends are not logged, as Your turn leaves it out.
- When stacked and short of rows, the numbered budget holds: the log's minimum comes before Your turn's extra rows,
  so the log gives way first only below its minimum.
- A check-in is one line per turn, from the transcript's turn end or Rex `done`, whichever comes first.

### Idle that ages

- An idle ship's row ends with `idle 12m`, from the time of its transcript's last entry (`last_entry_at`).
- Later (the sky list below), a long-idle boat drifts slowly toward the pier.

### The sky, in Nate's order (each a later piece of work)

1. **Weather that means something**, folded into bundle C: a storm cloud over a blocked ship with a lightning flash
   when it first blocks; fog when Rex status is stale; sun or moon by the clock.
2. **Gulls**: a gull flies from a ship to the flagship when it checks in.
3. **Rank pennants**: the top three Up next items' ships fly a pennant, and boats carry their rank in their label.
4. **Idle that ages**, the drifting part.
5. **A lighthouse**: lit with a turning beam while the inbox follower's heartbeat is fresh, dark when nothing watches.

## Build order

1. **This design's first build:** the todo store and command, the controller-practice section, the band container
   and the Your turn widget, idle time on rows. One agent. **Built and merged.**
2. The ship's log, in the band's right half. One agent, after 1 merges. **Built and merged 2026-12-08.**
3. Up next as a full-width row (part of the fleet queue build, which must target this band).
4. The sky items, in Nate's order.

## Constraints

- The panel stays read-only and local: it reads one more small file and writes nothing.
- macOS bash 3.2 and Lua 5.1 under `rex do` (no `goto`, no `//`, no `utf8`), as for every other command.
- Tests run against private Rex servers and fake Claude only.
- The repo is public: no real questions or names in tests or examples.

## Builder check: settled (the controller's calls, to confirm)

A fresh reviewer read this as a builder would. Its questions, and how they are settled:

1. **Build 1 has no log yet.** The band container is built with its final structure (a `Horizontal` with a left and
   a right slot, the stacking rule and the budget), but while the right slot is empty, Your turn takes the full
   width. Build 2 only fills the right slot. **An agent's panel has no band at all:** Your turn is the
   controller's, and the ship's log is about the fleet, so the log is controller-only too.
2. **The table keeps its 60% cap.** `TREE_MAX_FRAC` and `tree_max_lines` (`app.py:20`, `:26`) and the CSS
   `max-height: 60%` (`app.py:45`) stay as they are. The band takes its rows from what is left below the table, after
   the harbor's 8. So "the table's second lines" in the budget above means: when the band would hide, the second
   lines give way first, as `tree_max_lines` already allows; the table's rows never do. This keeps today's tests
   and behavior for the table and the harbor, and the band never squeezes the table. **Band or harbor (Nate's
   decision, 2026-12-07):** when the band's minimum and the harbor's 8 rows don't both fit below the table, Your turn
   wins only when it has items: then the band takes the rows and the harbor hides. An empty box (`nothing waits on
   you`, or `todo list not read` with nothing blocked) hides and the harbor keeps its 8 rows, unless the pane is too
   short for the harbor anyway, when the empty box takes the rows left.
3. **`--also-repo`.** The panel's Your turn shows every blocked ship in the snapshot, other repos' included (each
   is a real ask), but reads only the main repo's `todo.json` (the controller writes there). `agent-session todo`
   lists its own repo only, and says so in its output's first line. Teaching `todo` about other repos is a later
   change.
4. **`idle 12m`.** On agent ship roots only (not the flagship, not subagents). Timed from the newer of the
   transcript's last entry (`FileStats.last_entry_at`, `transcript.py:62`, carried onto the root `Agent`) and Rex's
   `rex_since` when Rex decides idle. A ship with neither shows no idle time. In the row's truncation order it goes
   first, before anything that exists today.
5. **The controller's own blocked state** is not a Your turn item: its pane is beside the panel. And when the
   controller passes an agent's question on to Nate, it does **not** add a todo item for it, since the `⚑` item is
   already there; the practice doc says so.

## Left to the builder

The exact column widths and truncation inside each widget, the colours (matching the header's Rex mark and the
table's styles), the store's locking beyond an atomic rename, and the wording of the empty and overflow lines.
