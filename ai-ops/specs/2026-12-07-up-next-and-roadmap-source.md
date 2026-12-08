# Up next: naming, and a `roadmap-file` source (decisions for the fleet queue design)

**Superseded.** These notes were folded into the fleet queue design's "Revision 2026-12-07" (on `agent/queue`,
approved the same day), which changed several of them: one table whose order is the priority (no `## Up next`
section), a `Status` column where only `done` finishes a row, finished rows kept with a `Done in` column, and
off-list ships always shown. Read the design, not this note.

Written 2026-12-07 from the controller's conversation with Nate. This is **not** a design doc. It records decisions
to fold into `ai-ops/specs/2026-12-04-fleet-queue-design.md` (on `agent/queue`, not yet merged) as a revision
section, when the queue agent is briefed. Examples stay generic: the repo is public.

## Naming

- The panel block is called **Up next**, not "Queue". It says what it is: what to work on next.
- A dim line under its title names the source and its age: `from GitHub Project acme/7 · synced 3m ago`,
  `from ROADMAP.md · edited 2h ago`, or `from agent-session queue`.
- The nudge says "Up next is empty while 2 agents are idle", then how to feed it.
- The command stays `agent-session queue`. "Focus" is only a value on a user's own board (`List=Focus`), never one
  of our names.
- `ai-ops/focus.json` from the earlier sky brief is dropped: Up next is the Focus box.

## Feeding it, per kind of project

The README gains a short section, "Feeding Up next", and `queue setup` asks which applies:

- **A GitHub Project:** `QUEUE_SOURCE=gh-project owner/7 List=Focus` (needs `gh auth refresh -s project`).
- **A roadmap file:** `QUEUE_SOURCE=roadmap-file ROADMAP.md` (below). The default for a repo with no board.
- **Neither:** the local queue, kept by `agent-session queue add`.

An empty Up next says which of these to set up, instead of showing nothing.

## The `roadmap-file` source

The file's `## Up next` section holds a Markdown table. Row order is the queue order. Everything else in the file is
free prose.

```
## Up next

| ID      | Title               | Epic | After   | Description                       |
|---------|---------------------|------|---------|-----------------------------------|
| feat-23 | CSV export          | csv  |         | Export the report as CSV.         |
| def-41  | Login redirect loop |      |         | See docs/def-41.md.               |
| feat-27 | Dark mode           | ui   | feat-23 | Needs the new tokens.             |
```

- **Columns match by header name, in any order.** Only `ID` and `Title` are required. Unknown columns are skipped, so
  a repo can add its own without breaking the parse.
- **`ID`:** `feat-23`, `def-41` or `#23`, never reused. It matches a worktree name by whole token, so `#2` never
  matches `feat-23`. The current `TICKET` pattern (`harbor.py:31`) only knows `def-` and `feat-`; matching has to be
  generalized to any `<word>-<number>` id and `#<number>`.
- **`After`:** optional, maps to the queue's existing `after` field.
- **`Description`:** one or two sentences; longer text goes in a linked doc. The controller reads it from
  `queue --json` as the start of a brief. The panel shows it dim and cut to fit, only when there is room.
- **`Epic`:** a **tag only** (Nate's decision). It is shown as a small dim tag when width allows, and the controller
  can filter by it. It never reorders rows: the row order stays the single global order, so there is no second
  ordering to drift. An epic counts as done when all its items are merged (derived, never stored). Grouping rows by
  epic could be added later as a display option without changing the file format.
- **No Status column.** In progress, blocked and idle come from the fleet. A person writes only what a machine can't
  know: order and dependencies. A parked item leaves the table; a finished one has its row deleted (the queue keeps
  showing a merged item for 24 hours).
- **Also accepted:** a numbered list (`1. FEAT-005: title`, with a colon or a dash after the id), so an existing hand-kept file works unchanged.
- **Setup:** `queue setup` offers `roadmap-file`. If the section is missing it offers to add the empty table. A
  starter file lives in `examples/`.

## What the existing hand-kept roadmaps taught

Stable never-reused ids that double as worktree names; one ordered list mixing features and defects as the single
source of truth for order, with detail in each item's own entry; a separate "now, in flight" line. Their weakness:
the order sits in prose among very long files, which a program can't read reliably. The table is the fixed shape that
fixes that.

## Open for the queue agent

The exact parse rules for a malformed table (skip the row and say so, never fail the whole read), and how the source
line shows when the file has no `## Up next` section.
