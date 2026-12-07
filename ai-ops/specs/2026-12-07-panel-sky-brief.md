# Brief: using the panel's empty sky (handoff to the controller)

Written 2026-12-07 at the end of a planning conversation, for the agent-harbor controller to pick up. This is
**not** the design doc. It records what Nate has decided and what the code already provides, so the design
conversation starts where that one stopped. Next step: brainstorm bundle A with Nate, write
`ai-ops/specs/YYYY-MM-DD-panel-focus-and-log-design.md`, get it approved, plan it, and start an agent on it.

The repo is public: every example in specs, plans, docs and PRs stays generic (`acme-shop`, `feat-23`,
`def-41`). A real repo's wiring lives in that repo's own `ai-ops/local-config/`.

## Outcome of the design conversation (2026-12-07, controller and Nate)

The brainstorm of bundle A changed the order. No design doc was written. What was decided:

- **Panel and Rex integration goes first** (approved plan, `ai-ops/plans/2026-12-06-panel-rex-integration.md`). It
  already covers the blocked question and time waited (its d2), the current tool and context fill (d5, d4, which is
  most of bundle B) and a check-in age per ship from the inbox (d7).
- **The fleet queue goes second.** Its Queue block is the Focus half of the band: it reads the GitHub Project through
  `agent-session queue` and shows each item with its linked ship. So `ai-ops/focus.json` is dropped unless the queue
  is shelved. Rank on boat labels, the top-3 pennant and an off-list line are small additions on top of the queue's
  data, left for bundle A.
- **Bundle A then shrinks** to the band layout, the ship's log and idle time. Decided for the log: build it from
  transcripts, Rex status and git, with no inbox reading of its own. Panel and Rex reads the inbox for check-in age
  anyway, which would also let the log fill after a restart.
- **Build the band as Textual widgets** (a `Horizontal` for the band, breakpoints at about 90 columns, a titled top
  border only), with the render logic in pure functions. The README still image does not need to match.
- **The `ships.py` extraction waits** until panel and Rex Phase 1 has merged, with the clash-label change in
  `ROADMAP.md` done alongside it.

## Why

With a small fleet, the panel's harbor gets every row below the table (`agent_panel/app.py:27-29`,
`#harbor { height: 1fr; }`), but boats only use the lanes near the water, so the top half of the harbor is
empty sky. Nate wants that space to tell him what needs him, and how the fleet lines up with his
priorities, without peeking into each agent.

## The three bundles, built in this order

1. **Bundle A: Focus, the ship's log, the blocked question and idle time.** Designed and built first.
2. **Bundle B: how full each agent's context is, and what it's doing now.** The context gauge is the latest turn's
   input + cache tokens against the model's window, which tells you when an agent is close to auto-compacting.
   "Doing now" is the open tool's name and a short argument, plus how long it has run (`Bash bin/test · 4m`).
   The transcript reader tracks open tool ids (`transcript.py`, `open_tools`) but not their names or inputs yet.
3. **Bundle C: weather and day/night** in the few rows just above the boats: a sun or moon by the clock, and a
   storm cloud over a blocked ship. Pure decoration, so it's the first thing to go when space is short.

Each bundle gets its own design doc, plan and agent.

## Bundle A: what Nate decided

**Layout, top to bottom:** header; the table (with the two additions below); a band holding **Focus** and the
**ship's log**; bundle C's weather band (later); the boats and the water.

- **Focus comes first and goes on the left**, because it's the more valuable of the two. The log goes on the right.
- **Narrow panel:** Focus and the log stack, Focus on top.
- **Too few rows:** drop the weather first (bundle C), then **hide the log**, and keep Focus. The table and the
  boats always keep their space (today the harbor hides below 8 rows: `MIN_HARBOR_ROWS`, `app.py:17`).
- **No focus file in the repo:** the log takes the band alone.

A sketch at about 100 columns:

```
 opus 5.5 · feat-23-csv-export medium ▮▮▮▮▯ 310k ◐
 sonnet 5.5 · def-41-login-redirect medium ▮▮▮▯▯ 120k ⚑ permission
   ⚑ wants to run: bin/rails db:migrate                          <- the blocked question
 haiku 4.5 · feat-27-dark-mode medium ▮▮▮▯▯ 60k · idle 12m       <- idle time

 Focus · synced 12m ago                    │ Ship's log
  1 #23 CSV export          feat-23 ◐      │ 14:46 ⚑ def-41 permission: bin/rails db:…
  2 #41 Login redirect      def-41 ⚑       │ 14:44 ✓ feat-23 checked in: specs green
  3 #31 Bulk invoice import nobody on it   │ 14:31 ⚓ feat-19 merged, ahoy
  4 #27 Dark mode           feat-27 · idle │ 14:20 ◆ advisor call
    off-list: deps-update                  │ 14:02 ⛵ feat-27 launched

       ▲           ⚑permission                    zzz
 \_____/ ~~.        \_____/                     \_____/
 feat-23 #1         def-41 #2                   feat-27 #4
```

**The blocked question.** A blocked ship's row gets a line under it with what Claude is asking or wants to run,
cut to fit. The text is already fetched from Rex and stored on the agent (`agent_panel/fleet.py:94`,
`blocked_msg`); today only the kind is shown.

**Idle time.** An idle ship's row ends with how long since its last activity (`idle 12m`). The transcript
reader already records the last entry time (`agent_panel/transcript.py:62`, `last_entry_at`).

**Focus.** Your priority list beside what the fleet is doing:
- The top items in board order: rank, id, short title.
- For each item, the ship working on it and that ship's state (running, blocked, idle), matched by the item's id
  appearing anywhere in the ship's worktree name. An item with no ship says "nobody on it".
- Ships that match no item are listed as off-list.
- Boats carry their rank in their label (`feat-23 #1`), and the top 3 fly a pennant.
- "Synced N ago" from the file's timestamp, dimmed once it's old.
- **The data comes from a local file the repo's controller writes** when it reads its roadmap board, for example
  during a start-of-session sync. The panel never calls GitHub: its read-only promise includes no network.
  Sketch of the file (the design settles the name, location and fields):

  ```json
  { "synced_at": "2026-12-07T14:02:00Z", "source": "acme-shop roadmap",
    "items": [ { "id": "#23", "title": "CSV export" },
               { "id": "FEAT-005", "title": "trigger coverage gaps" } ] }
  ```

  Ids can be issue numbers (`#23`, matching a worktree named `feat-23-…`) or a repo's own ticket ids
  (`FEAT-005`, `DEF-109`, matching `feat-005-…` or `x-def-109`). The README's "GitHub Project as your outboard
  brain" example gains one line telling the controller to write the file.

**The ship's log.** The last few fleet events, newest first, with the time:
- checked in (another ship's turn ended), with the first line of its inbox report;
- blocked, with the question; it stays red until the ship is unblocked;
- merged ("Ahoy");
- launched (a new worktree ship appeared);
- the flagship's advisor calls.

The panel already detects most of these for its sounds (`agent_panel/sound.py:111`, `FleetCalls`: blocked,
checkin, landed). On start the log fills from the last few inbox reports, so it isn't empty after a restart.

## Open for the design (not yet decided)

- **The read-only promise.** Reading inbox reports and the focus file is still read-only and local, but the
  promise in `docs/agent-panel.md` says the panel reads only transcripts. Ask Nate to confirm the wider wording.
- **How the panel finds the inbox and the focus file.** It doesn't know the state dir today. One option: have
  `agent-session __ships --json`, which the panel already runs, also report the inbox path and the focus file.
- **The focus file's name, location and schema**, and how stale counts as old.
- **Width and row thresholds** for stacking, hiding the log and the narrowest Focus that's still useful.
- **How many log lines and Focus items to show**, and whether a log line can be selected or expanded (the panel
  is read-only, so probably not).
- **Whether `scripts/make_panel_still.py` gains the band** (yes, probably, so the README image shows it).
