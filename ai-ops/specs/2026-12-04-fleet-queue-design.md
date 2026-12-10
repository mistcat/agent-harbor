# Fleet queue: what's next, and in what order it lands

Date: 2026-12-04, revised 2026-12-06 and 2026-12-07 (see "Revision 2026-12-06" and "Revision 2026-12-07").
Status: approved 2026-12-06; the 2026-12-07 revision approved by Nate on 2026-12-07. Builds on the Rex-native rewrite
(Lua subcommands under `agent_panel/lua/agent_session/`, `agent-session __ships --json`, agent-panel's tree and
harbor) and on panel-rex Phase 1, which is merged (`ROADMAP.md:5`).

The user-facing name is **Up next** (the panel block, the README, the nudges). The command stays
`agent-session queue`, and this doc says "queue" for the data and the command.

## Intent

When several features and defects are in flight, Nate wants to see, in the panel, the order things will be
worked and land in ("what's next", how agents' deliverables stack and merge, and whether they are deployed),
and to be told when the fleet is about to run out of work. His image: stoking a boiler. The queue is the coal
pile; the tool tells you when to throw more on, and teaches the habit of loading it.

## Goals

1. A per-repo queue of work items with an order the user sets, kept by `agent-session queue …` subcommands, or
   read from an order source the repo names (a GitHub Project or a roadmap file's table).
2. Each item shows live state derived from what the fleet already knows: linked agent and its Rex status,
   branch merged into base, deployed (per a repo setting), plus stacking/dependency.
3. With no queue loaded, the panel still shows useful order from git alone (agent branches, what stacks on
   what, merged/deployed marks).
4. The panel nudges: it says when Up next is empty or running low while agents are idle ("Up next is empty
   while 2 agents are idle"), then how to feed it, with one line on why that helps.
5. The controller may only suggest changes; suggestions are visible but have no effect until the user applies
   them.
6. A first-time setup asks the user how they deploy and where their order lives, explains the options, then
   records the choices.

## Non-goals

- Rewriting anyone's roadmap or tracker. The queue never writes to a roadmap file or to an external order
  source, `queue setup` included (it prints a starter table for the user to paste; see "Revision
  2026-12-07"). It may *read* an order source a repo names; with none named, it keeps its own order, so it
  still fits every workflow.
- Scheduling agents automatically: nothing starts, stops, or reassigns agents on its own.
- Deploying anything.

## Anti-goals

- The controller (or the panel) reordering or changing the queue without an explicit user apply.
- Nagging: nudges must be quiet when the fleet is busy or the user has opted out.
- The panel writing anything (it stays read-only; it reads the queue through `agent-session`).

## Decisions (from the conversation)

- **Source: approach 1**, a controller-kept queue via `agent-session queue …`, plus git inference as the
  fallback when nothing is queued (Nate: "most resilient for other people's workflows"). Revised since: a repo
  can name an order source instead (`gh-project`, 2026-12-06; `roadmap-file`, 2026-12-07).
- **Who orders:** the user. The controller runs `queue` commands on the user's instruction. The controller may
  `queue suggest …`; suggestions are stored separately, shown marked as suggestions, and change nothing until
  the user applies them (`queue apply <id>` or telling the controller "yes, apply that", which then runs
  `queue apply`).
- **Deployed:** a per-repo setting in `.agent-session/config`: `DEPLOY_REF=<ref>` (an item is deployed when its
  merge is reachable from that ref, e.g. `origin/production`) or `DEPLOY_TAG_PATTERN=<glob>` (reachable from a
  tag matching the pattern, e.g. `v*`). Neither set: items stop at "merged" unless marked by hand
  (`queue done <item> --deployed`).
- **First-time setup asks:** the first time the queue is used in a repo (and via `agent-session queue setup`),
  the tool explains the deploy options (branch, tag, or manual/none) and records the user's choice in
  `.agent-session/config`.
- **Nudges teach the habit:** an empty or low queue while agents are idle produces a short panel message with
  the exact next step for this repo's source and one line on why (idle agents always know what's next; merge
  order stays visible). Wording in "Revision 2026-12-07".

## Design

### Data

- Queue file: `$STATE/queue.json` (STATE as config.lua resolves it, per repo prefix), written atomically
  (tmp + rename) by `agent-session queue` only. Items: `id` (short slug, user-given or derived), `title`,
  `order` (integer), `agent` (optional agent name), `branch` (optional; when linked, the linked worktree's
  checked-out branch, which is `agent/<agent>` unless the agent was started on an existing branch,
  `worktree.lua:240-249`), `after` (optional list of item ids it stacks on / waits for), `state` overrides
  (`done`, `deployed` by hand), `created_at`. Suggestions: `$STATE/queue-suggestions.json`, same item shape
  plus `op` (add | reorder | link | after | done) and a suggestion id. With an order source, `queue.json`
  holds only the overlay (see the revisions).
- Config keys added to config.lua's known keys with validation: `DEPLOY_REF`, `DEPLOY_TAG_PATTERN`,
  `QUEUE_NUDGE` (1 default, 0 off), `QUEUE_LOW` (default 1: nudge when unstarted items ≤ this while an agent is
  idle), `QUEUE_SOURCE` (revisions).

### Commands (Lua, `agent_panel/lua/agent_session/queue.lua`, dispatched from agent-session.lua)

`agent-session queue` (list), `queue add "<title>" [--id x] [--agent a] [--after y] [--at N]`,
`queue order <id> <N>`, `queue link <id> <agent>`, `queue after <id> <other>`, `queue done <id> [--deployed]`,
`queue rm <id>`, `queue suggest <op …>` (controller), `queue suggestions`, `queue apply <sid>` /
`queue reject <sid>`, `queue setup`, `queue sync`. Plain list output is human-readable; `--json` gives the full
model for the panel. All writes are explicit user/controller commands; none from the panel.

### Derived state (computed on read, never stored)

For each item: `active` (linked agent session open; Rex status working/blocked/idle via the same rules as
`__ships`), `merged` (branch reachable from the base `MERGE_TARGET` names; see "Revision 2026-12-06"),
`deployed` (per DEPLOY_REF or DEPLOY_TAG_PATTERN, or hand-marked), `waiting` (an `after` dependency not
merged), `next` (the lowest-order unstarted item with no unmet dependency). An item links to an agent by an
explicit `queue link`, or else by the whole-token id match ("Revision 2026-12-07", seam 1). Git fallback when
the queue is empty: one row per agent worktree in an order inferred from branch ancestry (a branch based on
another agent branch sorts after it and shows "stacks on"), then merged order for recently merged agent
branches. (Some of this is cached, not recomputed: recorded tip SHAs and merged PR results. The plan keeps
those in their own state files, never in `queue.json`.)

### Panel

The panel shows the queue as **Up next**: its own full-width row of Textual widgets directly above the band
(Your turn and the ship's log, `ai-ops/specs/2026-12-07-panel-band-your-turn-design.md`), on the controller's
panel only. Up next, its row budget and the header are specified in "Revision 2026-12-07" (seams 2 and 3), which
replaces the hand-sized "Queue" block first designed here. Agent worktrees linked to no item show on an
`off-list` line (seam 2). Unchanged from the first design: in the harbor, a coal barge or pile whose size reflects unstarted items (builder's visual call,
pirate theme, small); first run with no queue at all shows a one-time explanation with the command. The panel
reads the queue via `agent-session queue --json` (same bounded, non-autostarting call pattern as `__ships`), never
by reading files directly.

### Controller practice

`controller-practice.md` gains a short section: keep the queue current when the user states priorities;
use `queue suggest` for your own ideas and never apply them yourself; on the first queue use in a repo, run
`queue setup` with the user (ask, explain the deploy options and the order sources, record). Read an item's
`description` from `queue --json` as the start of its agent's brief. With a `roadmap-file` source, when an item's
work is merged, mark its row `done <date>` in the roadmap file, fill `Done in` with the PR, the release or the
merge commit, and move it to the Done list.

## Approaches considered

1. Controller-kept queue + git fallback (chosen).
2. Parse each repo's roadmap file. Rejected on 2026-12-04 as the only source, because it would depend on each
   repo's own format. Adopted on 2026-12-07 as an opt-in source (`roadmap-file`) once the format was fixed: one
   Markdown table under one heading, with a numbered list as the only other shape accepted. Free prose
   elsewhere in the file is never parsed.
3. Git inference alone: free merge order and done-ness, but no "next up" for unstarted work; kept as fallback.

## Decisions from the builder check (Claude's calls; check these)

1. **Merged after `done` deletes the branch:** `queue` records each linked item's branch tip SHA whenever it
   reads the branch (list, link, panel reads), and `agent-session done` marks linked items merged (with that
   SHA) when it deletes a merged branch. Merged = tip SHA reachable from the base `MERGE_TARGET` names.
   Squash/PR merges: see "Merge detection for squash/PR merges". (Corrected 2026-12-08: ancestry counts, for a
   read and for `done`, only for a branch with work of its own. That is a branch whose reflog has an entry made
   by committing on it (`commit` or `cherry-pick`) and whose tip is not an ancestor of where it was created.
   So a fresh agent with no commits, or one that only fast-forwarded from the base, is not merged. Known limit:
   a branch that commits, resets that work away, then fast-forwards from the base reads as merged.)
2. **Idle comes from the panel**, which already owns running/idle (transcript rules plus Rex state). The
   queue JSON carries items and their agent links; the nudge logic lives in the panel. Which ships count as
   idle is the Phase 1 rule as re-checked against the merged code in "Revision 2026-12-07", seam 5. The
   controller never counts. No status means unknown, which doesn't trigger a nudge.
3. **Rex down:** every subcommand needs Rex (existing decision), so `queue` fails like the others. The panel
   keeps its last good queue result, as it does for `__ships`, and falls back to git-only rows after the
   60 s staleness bound.
4. **Separate call:** the panel calls `agent-session queue --json` off the UI thread, every 10 s (the queue
   changes slowly), with its own timeout of 5 s and the same last-good rule. The `__ships` reader starts a new
   daemon thread per refresh (`rexstatus.py:157-161`); the queue reader follows the same pattern with its own
   instance. Ship statuses keep coming from `__ships`. The queue is per repo; `--also-repo` repos are not shown.
5. **Git fallback:** agent worktrees not linked to a queue item appear after the queued items, marked
   "inferred", ordered by ancestry: `merge-base --is-ancestor` between agent branch tips, so a branch based on
   another agent's branch sorts after it and shows "stacks on". The controller and main checkout are never
   rows. Recently merged rows come only from queue items (recorded SHAs). The plain `queue` list shows the last
   3 merged items for 24 h; Up next shows only open items that aren't merged ("Revision 2026-12-07", seam 2).
   There is no history mining.
6. **Setup:** `queue setup` prompts when stdin is a TTY; otherwise it takes `--deploy-ref R`, `--deploy-tag
   P` or `--manual`. The first `queue` use in a repo with no recorded choice prints a short notice with those
   commands and carries on; it never blocks. The choice is recorded as `DEPLOY_MODE=branch|tag|manual` (new
   config key) plus `DEPLOY_REF` or `DEPLOY_TAG_PATTERN`, so setup isn't re-asked.
7. **Suggestions:** each gets a short id. `apply` re-validates against the current queue and fails loudly
   ("item def-128 no longer exists"), then drops the suggestion. There is no expiry. The plain list shows
   them all; Up next shows only their count (seam 2). `--at N` inserts and renumbers following items (orders stay 1..n).
8. **Deploy and merge checks:** if both `DEPLOY_REF` and `DEPLOY_TAG_PATTERN` are set, either one counts (OR).
   Only local refs are read; the queue never fetches, and the list output reminds the user to `git fetch`
   when refs look stale (older than a day). A done item with no merge is deployed only when marked by hand.
9. **Layout:** superseded by "Revision 2026-12-07", seam 2 (a full-width row above the band, in the band
   design's row budget). Still true: Up next appears only on the controller's panel, and agent panels show no
   queue.

## Merge detection for squash/PR merges (Nate, 2026-12-04: option c)

- **Detection:** merged = tip SHA reachable from base (as above), OR, when the GitHub check is enabled and `gh`
  works, a merged GitHub PR whose head branch is the item's branch (`gh pr list --state merged --head <branch>`;
  bounded timeout, cached per branch once merged, while the PR's head is the branch's tip). If `gh` is missing, signed out or offline, the check is
  silently skipped and items fall back to ancestry or hand-marking (`agent-session done` / `queue done`).
- **Setup asks about it.** `queue setup` (and the first-use notice) asks how the repo merges agent work:
  - "locally (fast-forward or merge commits)" → `MERGE_CHECK=git`.
  - "through GitHub PRs, possibly squashed" → it checks `gh` is installed and `gh auth status` succeeds for
    the repo's remote. If not, it explains what's needed (install `gh`, run `gh auth login`, network access)
    and offers to rely on hand-marking instead (option b). It records `MERGE_CHECK=gh` or `MERGE_CHECK=manual`
    accordingly.
- **Non-interactive form:** `queue setup --merge-check git|gh|manual`.
- **Config:** `MERGE_CHECK` is a new validated config key, default `git`.

## Revision 2026-12-06

Two changes after a second repo moved onto the shared tool (agent-harbor PRs #17-#20).

### Merged follows MERGE_TARGET

"Merged" (Derived state, builder decision 1, and the git fallback) means reachable from the base that `done`
already judges against: `origin/<base>` with `MERGE_TARGET=origin`, the local base with `MERGE_TARGET=local`
(`config.lua:88-92`, default `local` at `config.lua:152`). The queue still never fetches; with
`MERGE_TARGET=origin` the list output's stale-refs reminder names `git fetch`.

### External order source (Nate, 2026-12-06: "queue reads the source")

Some repos already keep a priority order elsewhere, for example a GitHub Project whose cards with
List=Focus, in board position order, are the priority, reordered by dragging. A second, hand-kept order
beside it would drift. So a repo can name an order source, and the queue reads it.

- **Config:** `QUEUE_SOURCE=<type> <settings>`. The first word names the type. Two types: `gh-project`
  (here) and `roadmap-file` ("Revision 2026-12-07", seam 4). For a Project:
  `QUEUE_SOURCE=gh-project <owner>/<number> [<field>=<value>]`, e.g. `QUEUE_SOURCE=gh-project acme/7 List=Focus`.
  The optional filter keeps cards whose single-select field has that value. Archived cards never count.
  Unset: the queue keeps its own order, as designed above.
- **What the source owns:** which items exist and their order (board position). Item titles come from the
  card titles. Item ids are derived from the title: a leading `ABC-123` style key becomes `abc-123`
  (e.g. cards titled `FEAT-nnn: title` or `DEF-nnn: title`); otherwise a slug of the title, made
  unique. The card's node id is kept as the item's stable identity, so a retitled card keeps its overlay.
- **What the local queue still owns (an overlay keyed by card id):** `agent` link, `branch`, `after`,
  and the hand-marked `done` / `deployed` overrides. `queue link`, `queue after` and `queue done` work as
  before. `queue add`, `queue order`, `queue rm` refuse with "this repo's order comes from <source>; change it
  there" (they would fight the source). Overlay entries whose card has left the source are kept for 7 days
  (so a card briefly moved out of Focus keeps its links) and then dropped.
- **Never writes.** The queue only reads the Project; it never moves, edits or archives cards. A controller
  `queue suggest` of an `order` op is still stored and shown; `queue apply` of it prints "move <title> in
  <source>" instead of changing anything. Other suggestion ops apply to the overlay as before.
- **Reading:** through `gh api graphql` (position order, paginated past 100 cards). The result is cached in
  `$STATE/queue-source.json` with its fetch time. `queue` and `queue --json` answer from the cache and start a
  detached refresh when it is over 60 s old (builder check 1 below); a failed or slow refresh keeps the last
  cache, marks the output stale (`source: stale, 12 min old`), and never fails the command. `queue sync`
  forces a refresh and reports errors plainly. The panel's 10 s call therefore costs one GitHub read a minute
  at most.
- **Auth:** needs `gh` signed in with the `project` scope. `queue setup` checks it (`gh auth status`) and
  explains the fix (`gh auth refresh -s project`). With no working `gh`, the queue shows the last cache if
  any, otherwise an empty queue with one line saying why, plus the git-fallback rows.
- **Auto-link:** an item with no `agent` link is linked to an agent whose name contains the item id as a
  whole token. The rule, which replaces the first version's "name equals id", is in "Revision 2026-12-07",
  seam 1. An explicit `queue link` wins. This applies with or without a source.
- **Setup:** `queue setup` also asks where the repo's order lives ("Feeding Up next" in "Revision
  2026-12-07"), and for a GitHub Project takes the owner, number and optional filter (`--source "gh-project
  acme/7 List=Focus"` non-interactively), then records `QUEUE_SOURCE`.
- **Panel:** source-backed rows carry no "inferred" mark, and Up next's title names the source and its age
  ("Revision 2026-12-07", seam 2).

### Builder check on the revision (Claude's calls; check these)

1. **Refreshes never run inside the panel's call.** `queue` and `queue --json` always answer from the caches
   at once. When the source cache is over 60 s old, the call starts a detached refresh (one at a time, a lock
   file in `$STATE`) and returns. The same goes for `MERGE_CHECK=gh` PR checks: a merged result is kept while
   its head is the branch's tip (live, else recorded; a reused branch name is looked up again; corrected 2026-12-08), and an unmerged branch is rechecked at most every 5 minutes, in the same detached refresh. The 4 s
   bound applies to each `gh` call inside the refresh, not to the panel's call. A refresh that times out,
   fails or returns a partial page set writes nothing, and never counts as cards leaving the source.
   `queue sync` runs the refresh in the foreground and reports errors. (Corrected 2026-12-07: `rex.exec` does
   take a `timeout`, `ai-ops/local-library/rex-docs/lua.md:487`, and `util.run` passes options through,
   `util.lua:112-116`; `rex.exec.start` takes `detach = true`, `lua.md:520`. ASSUMPTION until the plan's
   spike runs: a detached refresh outlives the `rex do` call that started it. If it can't, run it inline from
   `queue sync` and from a `--refresh` flag the panel passes at most once a minute with a longer timeout.)
2. **A card's departure doesn't end its row once work has landed.** The overlay stores each item's title and
   recorded tip SHA. An item whose card has left the source still shows while it is merged but not deployed
   (up to its 7-day overlay lifetime), and in the "last 3 merged" rows for 24 h. A repo that archives a card when
   its item is finished keeps "deployed" visible this way. A card that leaves with no merge
   simply drops out.
3. **A local queue meeting a new source:** `queue setup --source …` turns local items whose id matches an
   item id from the source into overlay entries (their links, `after` and hand marks carry over), lists the
   unmatched ones, and drops them. No repo has a local queue yet, so this is a safety net, not a migration
   project.
4. **Nudge text in source mode** names the source instead of `queue add`: "move a card into List=Focus in
   acme/7", using the configured filter (roadmap-file wording in "Revision 2026-12-07").

### Metadata from other sources (Nate, 2026-12-06)

Optional switches let a repo decorate queue items with metadata from third-party sources it already uses.
All are off by default, read-only, and best effort: a provider that isn't configured, signed in or
reachable simply adds nothing.

- **Config:** `QUEUE_META=<provider> [<provider> ...]`, one word per provider, each with optional settings after
  a colon. An unknown provider is an invalid value, so config loading dies (unknown *keys* only warn,
  `config.lua:115`; invalid values die, as `config.lua:88-90` does for `MERGE_TARGET`). A provider that fails at runtime is no
  error.
- **Providers built now (both GitHub, through `gh`):**
  - `project:<Field>,<Field>...`: the named fields of each item's GitHub Project card (single-select, text,
    number, date, iteration, assignees), e.g. `project:Kind,Status`. With `QUEUE_SOURCE=gh-project` set, the
    cards come from the same read (no extra calls). Otherwise, set `QUEUE_META_PROJECT=<owner>/<number>`, and
    items are matched to cards by derived id (`def-127` ↔ "DEF-127: ..."); unmatched items get nothing.
  - `pr`: for an item with a branch (linked or by name), its GitHub PR: number, state (open, draft, merged,
    closed), review decision, and the combined check result (passing, failing, pending). This shares the
    `MERGE_CHECK=gh` lookup, so with both on there is one `gh` call per branch, not two.
- **Reading:** in the same detached refresh as the source (Builder check decision 1): cached in
  `$STATE/queue-meta.json` with fetch times, never fetched inside the panel's call. Project fields refresh with
  the source (at most once a minute). PR data for open and closed PRs refreshes at most every 5 minutes, and a
  merged PR's data is kept as is while its head is the branch's tip; one with another head is checked hourly
  until the tip moves (corrected 2026-12-08). A closed PR whose head is the branch's tip is also checked hourly
  until the tip moves; a closed PR with another head stays on the 5-minute rule (corrected 2026-12-10, def-1:
  closed PRs only pile up, and each cost a lookup every 5 minutes). Stale or missing data shows as absent, not as
  an error.
- **Output:** `queue --json` gives each item a `meta` object keyed by provider (`meta.project.Kind`,
  `meta.pr.number`, `meta.pr.checks`), plus each provider's fetch time and error, if any. The plain list adds a
  short tag per item, e.g. `[Defect] PR #42 checks passing, approved`. `queue sync` reports each provider's
  result.
- **Panel:** an Up next item that has a line to itself shows compact tags after its title when they fit: the
  first configured project field (e.g. `Defect`), and for a PR its number with one mark for checks (passing,
  failing, pending) and one for review (approved, changes requested). At two items per line there is no room,
  and the tags show only in the plain list ("Revision 2026-12-07", seam 2). The panel draws only what `--json`
  gives it; it never calls a provider.
- **Setup:** `queue setup` offers the providers it can detect (a GitHub remote and a working `gh`; the
  `project` scope for project fields) and records `QUEUE_META`. Non-interactive: `--meta "project:Kind pr"`.
- **Later providers** (Linear, Jira, a CI system) slot in as new provider words with their own settings; none
  is built now.
- **A repo using both would set:** `QUEUE_SOURCE=gh-project acme/7 List=Focus` and `QUEUE_META=project:Kind pr`.

## Revision 2026-12-07

Folds in `ai-ops/specs/2026-12-07-up-next-and-roadmap-source.md` (Nate's decisions of 2026-12-07, "the Up next
note" below) and checks the design against panel-rex Phase 1 as merged. Five seams are settled here. Each lists
Nate's decisions apart from the calls made by the controller (to be confirmed by Nate) and by the queue agent
that wrote this revision ("my calls", also to be confirmed).

Nate reviewed the first draft of this revision the same day. His answers are recorded below as **Nate's
decision (2026-12-07)**: Up next is a full-width row above the band (seam 2), the header as written (seam 3),
linking as written (seam 1), one roadmap table whose order is the priority, with a Status column kept by a person
(seam 4), and the idle rule and setup printing the table as written (seams 5 and 4).

Every current-state claim cites a line opened on master at `03f8b25`. Lines marked **ASSUMPTION** were not
verified.

### Naming

- **Nate decided:** the block is **Up next**. The command stays `agent-session queue`. "Focus" is only a value
  on a user's own board (`List=Focus`), never one of our names. `ai-ops/focus.json` from the sky brief is
  dropped: Up next is the Focus box. It names its source and age: `from GitHub Project acme/7 · synced 3m ago`,
  `from ROADMAP.md · edited 2h ago`, or `from agent-session queue` (in its title, seam 2).
  The nudge reads "Up next is empty while 2 agents are idle", then how to feed it.
- **My calls:** the low form reads "Up next has 1 item left while 2 agents are idle". The "how to feed it"
  half, per source: `agent-session queue add "<title>"` (local); "move a card into List=Focus in acme/7"
  (gh-project); "add a row near the top of ROADMAP.md's table" (roadmap-file); `agent-session queue setup` (nothing
  set up yet). The "why" line (Decisions, "Nudges teach the habit") shows in the plain `queue` list and in the
  first-run explanation, and in Up next only when it has a spare line. The header's low-fuel cue keeps the word
  `coal` (`coal: low`, `coal: empty`), because it is short and is the boiler image; it shows only when Up next
  is hidden (seam 3).

### Feeding Up next

- **Nate decided:** the README gains a short section, "Feeding Up next", and `queue setup` asks which of three
  applies:
  - **A GitHub Project:** `QUEUE_SOURCE=gh-project owner/7 List=Focus` (needs `gh auth refresh -s project`).
  - **A roadmap file:** `QUEUE_SOURCE=roadmap-file ROADMAP.md` (seam 4). The default for a repo with no board.
  - **Neither:** the local queue, kept by `agent-session queue add`.
  An empty Up next says which of these to set up, instead of showing nothing. A starter file lives in
  `examples/`.
- **My calls:** setup asks where the repo's order lives, with those three answers, and offers
  roadmap-file first when the repo has no GitHub remote or `gh` doesn't work. Non-interactive:
  `--source "gh-project acme/7 List=Focus"`, `--source "roadmap-file ROADMAP.md"`, or `--source local`.
  An empty Up next with nothing set up shows one line, "Feed Up next: a GitHub Project, ROADMAP.md, or queue
  add · agent-session queue setup", in place of items.

### Seam 1: linking an agent to an item

The first design linked an agent whose name *equals* the item id. The README names agents
`feat-<issue>-<slug>` (`README.md:172`, `:179`), so `feat-23-csv-export` would never link to `feat-23`.

**The rule (whole token).** Split the agent name on `-` into tokens. Agent names are lowercase letters, digits
and dashes (`worktree.lua:13-15`). Item ids are compared lowercased.

- An id `<word>-<number>` (`<word>` letters only, e.g. `feat-23`, `def-41`, `abc-123`) matches when the
  name has the token `<word>` immediately followed by the token `<number>`, anywhere in the name.
- An id `#<number>` matches when the name has some token of letters immediately followed by the token
  `<number>`. So `#23` matches `feat-23-csv-export`.
- Any other id (a slug from a title) matches only a name equal to it.
- **Issue cards get `#<number>` ids.** With `gh-project`, an id is derived from the card title ("Revision
  2026-12-06"). An issue card titled "CSV export" would get the slug `csv-export`, which never links to the
  README's `feat-23-csv-export`. So a card that is an issue or a pull request takes the id `#<number>`, unless
  its title starts with a ticket key, which wins. Draft cards keep the title rule.
- Numbers compare as written: `feat-005` and `feat-5` are different ids.

| Item id   | Agent name             | Links  | Why                                   |
|-----------|------------------------|--------|---------------------------------------|
| `feat-23` | `feat-23-csv-export`   | yes    | tokens `feat`, `23` adjacent          |
| `feat-23` | `feat-23`              | yes    | the whole name                        |
| `def-109` | `x-def-109`            | yes    | anywhere in the name                  |
| `#23`     | `feat-23-csv-export`   | yes    | `23` follows a word token             |
| `#2`      | `feat-23`              | no     | `23` is not `2`                       |
| `feat-23` | `feat-230-bulk`        | no     | `230` is not `23`                     |
| `feat-23` | `myfeat-23`            | no     | `myfeat` is not `feat`                |
| `feat-5`  | `feat-005-fix`         | no     | numbers compare as written            |

- **Many to one:** if more than one agent matches an item and none is linked by hand, the item links to none.
  The list says "feat-23 matches 2 agents; `queue link` one", and Up next shows `2 ships` dim for the item.
- **One to many:** an agent may match several items (`feat-23-def-41-fix`); each item links to it.
- **Which agents:** every agent worktree of this repo, open session or not, so a closed session's branch still
  drives merged and stacked state. Never the controller or the main checkout. `--also-repo` worktrees never
  link (the queue is per repo).
- **Where:** linking happens in Lua (`queue.lua`), which knows the worktrees. `queue --json` gives each item
  its linked `agent`; the panel joins on `item.agent == a.worktree` for a ship root that passes seam 5's
  filters (not the controller, not the flagship, not an `--also-repo` ship). `fleet.py:89` sets `worktree` to
  the folder name; the folder is the agent name (`worktree.lua:220`).
- **`TICKET` is generalized as part of this work.** Today `TICKET = re.compile(r"(?:def|feat)-\d+(?=-|$)",
  re.IGNORECASE)` (`harbor.py:31`) knows only `def-` and `feat-`, and `_ship_word` uses it as a prefix match
  for boat labels (`harbor.py:149-155`). It becomes any `<letters>-<digits>` followed by `-` or the end. One
  side effect: a worktree named like `phase-2-tests` is labelled `phase-2` instead of `phase`. `#<number>` ids
  matter only for linking, since agent names can't contain `#`. Checked 2026-12-07 on master `2a4ea34`: the
  label code now lives in `agent_panel/labels.py` (`TICKET` at `labels.py:20`, used by `_ship_word`, `:38-44`), so
  the change lands there.

Decided by:
- **Nate:** whole-token matching (`#2` never matches `feat-23`); `TICKET` generalized to any `<word>-<number>`
  id and `#<number>` (the Up next note). **Nate's decision (2026-12-07): the rest of this seam is accepted as
  written:** the token rule and the table above; `#<number>` ids for issue and PR cards (changing the
  2026-12-06 id rule); numbers compared as written; no link when two agents match; closed sessions still link;
  one set of test cases shared by the Python label rule and the Lua link rule.
- **My calls:** none left open in this seam.

### Seam 2: Up next, a full-width row above the band

**Where it goes.** Nate decided this in the panel-band design (approved, on master,
`ai-ops/specs/2026-12-07-panel-band-your-turn-design.md:53-54`, `:146-148`). Up next is its own full-width row
directly above the band, on the controller's panel only. The band holds **Your turn** on the left and the
**ship's log** on the right, and that design builds it: a Textual `Horizontal`, side by side at 90 columns and
up, stacked below that, each box with a titled top border only (`:141-156`, settled in its builder check,
`:212-220`). This work adds only the Up next widget and its place in that design's row budget. It doesn't build
the band.

**What a line holds** (Nate's format, `panel-band-your-turn-design.md:147`):

```
1 feat-23: CSV export ◐ feat-23        2 def-41: Login redirect loop ⚑ def-41
3 feat-27: Dark mode · after feat-23   +2 more
```

- Each item: rank, id, `:`, the title cut to 30 characters, then the linked ship's state mark (the table's
  marks, `tree.py:87-96`: spinner, `⚑`, `·`, `✗`) and its short label.
- Two items per line at 100 columns and up, one per line when narrower. Up to 3 lines (8 since Nate's decision
  of 2026-12-08). Past that, `+k more` takes the last item's place.
- An item with no ship shows `no ship`, dim (since Nate's decision of 2026-12-08: no ship mark at all). A waiting
  item shows `after feat-23`, dim, in place of the ship. An item two agents match shows `2 ships`, dim (seam 1).
- **Only open items that aren't merged show.** A finished row (seam 4) never shows. An item whose branch is
  merged leaves Up next, since it is no longer next; the ship's log already says `⚓ merged` (band design
  `:166`), and the plain `queue` list keeps the merged and deployed rows (builder decision 5).
- **Off-list ships always show**, as one compact line at the bottom of Up next: agent worktrees linked to no
  item, each with its state mark in the same style as a linked ship's, e.g. `off-list: label-clash ◐ ·
  follower-heartbeat ·`. With an empty queue this line is the whole git fallback (Goal 3); the ancestry order
  and "stacks on" stay in the plain `queue` list (builder decision 5). The line is cut with `…` when it is too
  long. It takes Up next's last line; when Up next is down to 1 line, the items keep it and the off-list line
  goes.
- **Stale off-list worktrees** are marked `review & delete` on that line: `off-list: deps-gems review & delete`.
  Stale means no roadmap row (no linked item) and idle for more than **5 days**, so a weekend or a holiday
  doesn't trip it. Idle is measured from the ship's last activity: the newer of its transcript's last entry
  (`FileStats.last_entry_at`, `transcript.py:62`, which the panel-band build carries onto the root `Agent`,
  `panel-band-your-turn-design.md:225-227`) and Rex's record time (`rex_since`, `model.py:34`). A ship with
  neither is never stale. Each stale worktree is also a **Your turn** item, `▸ review & delete: deps-gems (idle
  6d)`; the panel-band design is being amended by the controller to add that source.
- **Tags** (the epic, the metadata tags) show after the title only when an item has a line to itself and they
  fit. The description never shows in Up next; it is for the controller (`queue --json`).

**The title.** Up next has a titled top border like the band's boxes. The title carries what the Up next note
put on a dim source line: `Up next · from ROADMAP.md · edited 2h ago`. A stale or failed source adds its
reason (`· stale 12m`, `· gh not signed in`, `· no table under Roadmap`), and pending suggestions add their
count (`· 2 suggestions`). So the source costs no item line. Checked 2026-12-07: the band build draws each box's
title as a text row (`band.title`, `─ Your turn · note ───`, on `agent/your-turn` at `dcea7e3`, not yet on
master), not with Textual's `border_title`. Up next draws its title the same way.

**The nudge** takes the last item line (above the off-list line) when the condition holds: "Up next is empty while 2 agents are idle ·
add a row near the top of ROADMAP.md's table". The "why" line uses a spare line, if there is one.

**The widget.** Up next is its own widget, `UpNext`, in its own module (e.g. `agent_panel/upnext.py`). All logic
is in pure functions; the widget only calls them and updates itself, as `tree.render_tree` does for the table
(`tree.py:152-190`, `app.py:154-157`):

- `parse_queue(stdout) -> UpNextView | None`: the `queue --json` object, or None if it isn't one.
- `up_next_lines(view, roots, width) -> int`: how many lines it wants, 1 to 3.
- `render_up_next(view, roots, width, lines, now) -> Text`: exactly `lines` lines (the title is the border's).

`roots` is the panel's ship roots that pass seam 5's filters, for each linked item's ship state.

**The row budget** is the band design's (`panel-band-your-turn-design.md:151-154`, `:216-220`), in priority
order: the header and the table's rows; the harbor's 8 rows; Your turn's minimum; the table's second lines; the
log's minimum; **Up next's first line**; then extra rows go to Your turn, the log and Up next, up to their caps
(Up next 3 lines). So Up next shrinks to 1 line before the band loses anything. Up next's border row comes with
its first line: it takes 2 rows at least and 4 at most. When it can't have its first line, it hides, and the
header carries the coal cue (seam 3). The current-state facts that budget rests on, verified for the first draft
of this seam: the header is 1 row (`app.py:45`); the table is capped at 60% (`app.py:19`, `:26-28`, `:162`); the
harbor hides below 8 rows (`app.py:17-18`, `:163-165`); Phase 1's second lines go first when the table runs past
its cap (`tree.py:177-184`).

Decided by:
- **Nate's decision (2026-12-07):** Up next is its own full-width row above the band; the band holds Your turn
  (left) and the ship's log (right); items read `1 feat-23: <title, up to 30 characters> ◐ feat-23`, two per
  line at 100 columns and up, one per line narrower, up to 3 lines, `+k more` past that; Up next shrinks to 1
  line before the band loses anything. Earlier: Textual widgets, a titled top border only, pure render
  functions.
- **Controller's calls** (in the band design, to confirm there): the band's 90-column breakpoint and stacking,
  and the budget's order beyond what Nate stated. This seam follows them.
- **Nate's decision (2026-12-07, final answers):** the border title carries the source, its age and the
  suggestion count; a merged item leaves Up next at once, and the plain list says "merged; mark it done in
  ROADMAP.md"; off-list agent worktrees always show, on one compact line at the bottom, with their states;
  off-list worktrees with no roadmap row and idle for more than 5 days are marked `review & delete` there and
  are also Your turn items, idle measured from the newer of the transcript's last entry and Rex's record time.
- **My calls:** the border row counted with the first line; `no ship`, `after …` and `2 ships`; tags only on a
  line of one item; the nudge on the last item line; the off-list line yielding to items at 1 line and being cut
  with `…`; a ship with no activity time never stale; the three pure functions.

### Seam 3: the header

Today the header is `agent-panel · <session id> · <repo> · N ships · K done` plus the Rex mark
(` · rex stale 40s` or ` · no rex`), as one `Static` line (`app.py:187-193`, `rex_mark` at `app.py:31-40`).
Checked 2026-12-07 on master `2a4ea34`: `fit_header` (`app.py:55-79`) already narrows it, keeping the Rex and
inbox marks and cutting the left part from the right, so the repo name goes before the session id. The drop
order below replaces that. Two marks are coming: the follower heartbeat and this work's coal cue.
Checked 2026-12-07 on master `2a4ea34`: the heartbeat mark reads `inbox ● watching` / `inbox ○ not watching`
(`inbox_mark`, `app.py:43-52`).

- **The coal and stale-source cues show only when Up next is hidden.** With Up next shown, its nudge line and
  title say the same thing, and the header doesn't repeat it.
- **Order:** marks are added after the Rex mark: heartbeat, then coal, then a stale source
  (`· acme/7 stale 12m`).
- **When the header is narrow, parts drop in this order** (first to go first): the session id; `K done`;
  `N ships`; the word `agent-panel`; the healthy heartbeat shortens to `inbox ●`; the repo name. Warnings never
  drop: `no rex` or `rex stale`, `inbox ○ not watching`, `coal: empty` or `coal: low`, and the stale source.
  If the warnings alone don't fit, the line is cut at the right with `…`.

This changes a frozen surface: the header has never dropped parts. Flagged for Nate.

Decided by:
- **Nate's decision (2026-12-07):** accepted as written: the cues only while Up next is hidden, the order, the
  drop order, warnings never dropping, and the frozen-surface change.
- **My calls:** none left open in this seam.

### Seam 4: the `roadmap-file` source

**One table of the open work** (Nate's decision, 2026-12-07). The roadmap file holds one table. Its row order is
the priority: the top open row is next, and moving a row changes its priority. **Up next is the top open rows of
that table.** There is no separate "Up next" section to move items into. Columns match by header name, in any
order, ignoring case; only `ID` and `Title` are required, and unknown columns are skipped. The file's other
sections are free prose and are never parsed.

```
# Roadmap

| ID      | Title               | Status    | Epic | After   | Description               |
|---------|---------------------|-----------|------|---------|---------------------------|
| feat-23 | CSV export          |           | csv  |         | Export the report as CSV. |
| def-41  | Login redirect loop |           |      |         | See docs/def-41.md.       |
| feat-19 | Bulk import         | done      | csv  |         | Waiting on the release.   |
| feat-27 | Dark mode           |           | ui   | feat-23 | Needs the new tokens.     |

## Done

| ID      | Title       | Status          | Done in |
|---------|-------------|-----------------|---------|
| feat-12 | Saved views | done 2026-12-01 | #312    |
```

Here Up next reads feat-23, def-41, feat-27. feat-19 is finished, and the Done table is never read.

- **`ID`:** `feat-23`, `def-41` or `#23`, never reused. It links to agents by seam 1.
- **`Title`:** the item's title.
- **`Status`:** optional. A person or the controller writes it, never the panel or the queue. It records the
  item's lifecycle, such as `in review` or `done`. It is not the fleet's live state (running, blocked, idle),
  which still comes from the fleet. **A row is finished**, so not open, only when the cell's first word is
  `done`, compared ignoring case and trailing punctuation (`Done.` and `done 2026-12-07` count). Anything else,
  or an empty cell, is open. Other finished words could become a setting later, if a project needs them; not
  now.
  Finished rows never show in Up next; the plain `queue` list shows them as finished.
- **A finished row may instead move to a separate Done section or table.** The source reads only the first table
  under its heading, so a later table is ignored. Both ways work.
- **`Done in`:** optional, for finished rows only (open rows leave it empty). Where the item was done: a PR
  (`#312` or its URL), a release (`v0.7.0`) or a merge commit. Read like any other optional column, and carried
  through by `queue --json` as `done_in` on finished items, such as the "recently merged" rows. The panel never
  shows it, since Up next never shows finished rows.
- **`After`:** "waits for", a light dependency note. Ids separated by commas or spaces; it maps to the queue's
  `after`. An item waits while any id it names is open and not merged. An id not in the table is ignored.
- **`Description`:** one or two sentences; longer text goes in a linked doc. `queue --json` gives it as
  `description`, and the controller reads it as the start of a brief.
- **`Epic`:** a tag only. `queue --json` gives it as `epic`; Up next shows it as seam 2 says; the controller can
  filter by it. It never reorders rows. An epic is done when all its rows are finished or merged (derived, never
  stored). Finished rows now stay in the file, so this can be computed.
- **Also accepted:** a numbered list (`1. FEAT-005: title`, a colon or a dash after the id), when the section
  has no table, for projects that keep a plain list. Ids are lowercased. A list has no Status: an item leaves
  the list when it is finished.

**Which heading.** The default is `Roadmap`: the first heading with that text, at any level, matched ignoring
case. The source reads the first table after it, before the next heading of the same or a higher level. Most
roadmap files open with `# Roadmap`, as this repo's does (`ROADMAP.md:1`), so a file whose table sits under its
title works with no setting. A repo can name another heading as a third word:
`QUEUE_SOURCE=roadmap-file ROADMAP.md "Next"`.

**Reading.** The path is relative to the repo's main checkout, and the file is read there, so a copy edited on
an agent's branch doesn't count until it is merged. The file is local, so there is no cache, no detached
refresh and no stale state: every `queue` and `queue --json` call reads it (it is small). Up next's age is the
file's modification time: `from ROADMAP.md · edited 2h ago`. A checkout or pull also sets the mtime, so
"edited" means "changed on disk".

**What the source owns, and the overlay.** As for `gh-project`: the file owns which items exist, their order,
titles, status, `after`, `epic` and `description`. The overlay in `queue.json` is keyed by item id (ids are
never reused) and keeps the `agent` link and `branch`. `queue add`, `queue order`, `queue rm` and `queue after`
refuse with "this repo's order comes from ROADMAP.md; change it there". `queue done` refuses with "mark it done
in ROADMAP.md". `queue apply` of an `order` suggestion prints "move feat-27 in ROADMAP.md". An open row whose
branch is merged is listed by `queue` as "feat-23 merged; mark it done in ROADMAP.md".

**Marking done is the controller's job.** The queue never writes the roadmap file (Non-goals). When an item's
work is merged, the controller marks its row `done <date>`, fills `Done in` with the PR, the release or the
merge commit, and moves the row to the Done list. This goes in
`controller-practice.md` (Controller practice, above).

**Malformed input** (open in the Up next note, settled here). A read never fails as a whole.
- A row with no `ID` or no `Title` is skipped. A row whose id repeats an earlier one is skipped. A row with
  more or fewer cells than the header uses the cells it has. `\|` inside a cell is a literal pipe.
- A table missing the `ID` or `Title` column gives no items, and Up next's title says
  `· table needs ID and Title`.
- `queue` (the plain list) names each skipped row with its line number; `queue --json` gives them under
  `source.warnings`.
- **No heading:** `from ROADMAP.md · no "Roadmap" heading`. **No table or list under it:**
  `from ROADMAP.md · no table under Roadmap`. **No file:** `from ROADMAP.md · file not found`. Each points to
  `agent-session queue setup`.

**Setup.** `queue setup` offers `roadmap-file`. If the heading or the table is missing it **prints** an empty
table (with `Status` and `Done in` columns) for the user to paste. It never writes the file. The starter file in `examples/`
has the table and a Done section.

Decided by:
- **Nate:** the `roadmap-file` source; its table; the `Description` and `Epic` columns; epic as a tag only;
  matching columns by header name with only `ID` and `Title` required.
- **Nate's decision (2026-12-07):** one table of the open work, whose row order is the priority; Up next is its
  top open rows, with no separate section; the first table under a configured heading; a `Status` column kept by
  a person or the controller, not the fleet's live state; finished rows are not open and never show in Up next;
  a finished row may move to a separate Done section, which the source ignores; the queue never writes the
  file, and marking done is the controller's job; an optional `Done in` column (a PR, a release or a merge
  commit) on finished rows, filled by the controller and carried by `queue --json`; the numbered-list fallback
  stays; `After` stays, as "waits
  for"; setup prints the table instead of writing it. This replaces "no Status column" and "a finished row is
  deleted". Final answers: only `done` (first word, ignoring case) marks a row finished; "epic done" is worked
  out from finished rows; a merged open row leaves Up next with the "mark it done" hint.
- **Controller's calls:** none left; the earlier ones were replaced or confirmed by Nate.
- **My calls:** the default heading `Roadmap` at any level, with an optional heading word; `queue done` and `queue after` refusing; reading in the main
  checkout; no cache; mtime as "edited"; the overlay keyed by id; the malformed-input rules.

### Seam 5: the Phase 1 contract, checked against the merged code

The contract ("Interfaces (what Phase 1 produces)", `ai-ops/plans/2026-12-06-panel-rex-integration.md:630-644`)
gives "idle and available" as `not a.controller and a.rex_open is True and a.status == "idle" and
a.state_from != "none"`.

**Still holds:**
- `rex_open`, `rex_state`, `rex_msg`, `rex_since`, `has_transcript`, `state_from` are on `Agent`
  (`model.py:31-36`). `rex_open` is the ship's `open` when it is a bool, else None (`fleet.py:117-120`).
- `state_from == "none"` is "unknown": only a ship with no transcript and no Claude record gets it
  (`fleet.py:124-125`, `:140-145`). A ship with a transcript and no record keeps `"transcript"` (the default,
  `model.py:36`).
- Task 7 was built: a fresh Claude record decides running and idle (`fleet.py:126-136`), so `state_from` is
  `"rex"` for more than blocked ships.
- `Snapshot.rex_age`, `rex_expected` (`session.py:121-122`), `RexStatus.read(root, every)`
  (`rexstatus.py:149`) and `rexstatus.claude_record(ship)` (`rexstatus.py:90`) exist as named.
- A closed controller row can appear (the main checkout as a ship when the panel runs elsewhere,
  `fleet.py:298-307`), with `controller` set (`fleet.py:89`); `not a.controller` excludes it.
- A ship that keeps watch stays `running`, never idle (`fleet.py:136`). So does a root whose Claude record
  says working while a child record is still working (`fleet.py:130-135`). Child records never decide a
  ship's state on their own (`rexstatus.py:93-95`).

**Changed or not covered:**
- **Rex's end-of-turn state is `done`, and it maps to idle**, as do `idle` and `error` (`fleet.py:136`,
  states at `rexstatus.py:29`). So a ship that just finished its turn counts as idle, which is right for the
  nudge.
- **An `error` record also maps to idle.** The table marks it `✗` (`tree.py:90-91`). An errored agent needs
  the user, not more work. My call: it does not count as idle and available (add `a.rex_state != "error"`).
- **`rex_open` can be up to 60 s old.** It comes from the last good read, kept until `STALE_S` (60 s,
  `rexstatus.py:27`, `:164`), while state decides only from a read up to 16 s old on a controller's panel
  (`rexstatus.py:83-87`). The contract's "None when no fresh read lists the ship" means "no read in the last
  60 s". Good enough for a nudge.
- **The controller's own row can pass the rule.** The flagship root gets `controller` only when there is
  another ship (`fleet.py:292-295`). On a controller's panel with no agent worktrees, the controller's own
  root has `controller == False`. My call: also require `a.ship != ""` (the flagship is never an agent on the
  panel that shows Up next, which is the controller's, `snap.controller`, `fleet.py:317`).
- **`--also-repo` ships pass the rule.** They are ship roots with Rex status (`fleet.py:224-231`,
  `:269-273`), and the queue is per repo. Their ship key is `<repo>:<worktree>` (`fleet.py:230`), and agent
  names can't contain `:` (`worktree.lua:13-15`). My call: also require `":" not in a.ship` for now. A
  cleaner fix is an explicit flag on the root (an Agent field such as `repo`), left to the plan.
- **Only roots count.** Subagents have `rex_open` None (the default, `model.py:31`), so the rule already
  excludes them. Stated so nobody relies on it by accident: require `a.parent_id is None`.

**The rule this design uses** (all of it, my calls included):

```
a.parent_id is None and a.ship != "" and ":" not in a.ship
and not a.controller and a.rex_open is True
and a.status == "idle" and a.state_from != "none" and a.rex_state != "error"
```

Decided by:
- **Nate:** the rule is Phase 1's contract. **Nate's decision (2026-12-07):** the additions are accepted as
  written: excluding `error`; excluding the flagship and `--also-repo` ships; requiring a root.
- **My calls:** none left open in this seam.

### What changed in the earlier sections

So that nothing above contradicts this revision: the header note names Up next; Goals 1, 4 and 6; the Non-goal
on writing roadmap files; the Decisions' source line; Data (branch from the worktree, `QUEUE_SOURCE`);
Derived state (linking); Panel (now a pointer to seam 2); Controller practice (descriptions, marking roadmap
rows done); Approaches considered 2; builder decisions 1, 2, 4, 5, 7 and 9; "Revision 2026-12-06" (config types, auto-link, panel, the
`rex.exec` timeout correction, `MERGE_TARGET` cites, unknown providers, where Up next shows metadata tags). The `Builder's discretion` section
no longer leaves panel visuals open where the seams settle them.

My calls in those earlier sections (to be confirmed): an item's branch is its worktree's checked-out branch, not
always `agent/<agent>` (Data); the 2026-12-06 "Reading" bullet now defers to builder check 1 instead of
describing an inline 4 s refresh, which the two contradicted; builder check 3 matches by id from any source,
not only cards; `QUEUE_META=project` shares the read only with `QUEUE_SOURCE=gh-project`; `queue sync` is
listed in Commands, where the 2026-12-06 revision had added it only in prose.

## Builder's discretion

Exact JSON field names beyond those listed, slug derivation for ids that aren't ticket ids, the band's exact
CSS, column widths inside Up next, glyphs and colours beyond those named, how `queue
setup` asks (interactive prompt when stdin is a TTY; a non-interactive `--deploy-ref/--deploy-tag/--manual`,
`--merge-check`, `--source` and `--meta` form for the controller).
