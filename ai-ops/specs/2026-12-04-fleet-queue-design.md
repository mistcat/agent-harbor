# Fleet queue: what's next, and in what order it lands

Date: 2026-12-04, revised 2026-12-06 and 2026-12-07 (see "Revision 2026-12-06" and "Revision 2026-12-07").
Status: approved 2026-12-06; the 2026-12-07 revision is written up for review. Builds on the Rex-native rewrite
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

The panel shows the queue as the **Up next** box, the left half of a band of Textual widgets between the agent
table and the harbor, on the controller's panel only. The band, the widget, the row budget and the header are
specified in "Revision 2026-12-07" (seams 2 and 3), which replaces the hand-sized "Queue" block first designed
here. Unchanged from the first design: suggestions show dimmed with a marker and their op; git-fallback rows
are marked inferred; in the harbor, a coal barge or pile whose size reflects unstarted items (builder's visual
call, pirate theme, small); first run with no queue at all shows a one-time explanation with the command. The
panel reads the queue via `agent-session queue --json` (same bounded, non-autostarting call pattern as
`__ships`), never by reading files directly.

### Controller practice

`controller-practice.md` gains a short section: keep the queue current when the user states priorities;
use `queue suggest` for your own ideas and never apply them yourself; on the first queue use in a repo, run
`queue setup` with the user (ask, explain the deploy options and the order sources, record). Read an item's
`description` from `queue --json` as the start of its agent's brief.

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
   Squash/PR merges: see "Merge detection for squash/PR merges".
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
   rows. Recently merged rows come only from queue items (recorded SHAs). The panel shows the last 3 merged
   items for 24 h. There is no history mining.
6. **Setup:** `queue setup` prompts when stdin is a TTY; otherwise it takes `--deploy-ref R`, `--deploy-tag
   P` or `--manual`. The first `queue` use in a repo with no recorded choice prints a short notice with those
   commands and carries on; it never blocks. The choice is recorded as `DEPLOY_MODE=branch|tag|manual` (new
   config key) plus `DEPLOY_REF` or `DEPLOY_TAG_PATTERN`, so setup isn't re-asked.
7. **Suggestions:** each gets a short id. `apply` re-validates against the current queue and fails loudly
   ("item def-128 no longer exists"), then drops the suggestion. There is no expiry. The panel shows at most 3
   suggestions. `--at N` inserts and renumbers following items (orders stay 1..n).
8. **Deploy and merge checks:** if both `DEPLOY_REF` and `DEPLOY_TAG_PATTERN` are set, either one counts (OR).
   Only local refs are read; the queue never fetches, and the list output reminds the user to `git fetch`
   when refs look stale (older than a day). A done item with no merge is deployed only when marked by hand.
9. **Layout:** superseded by "Revision 2026-12-07", seam 2 (the band, its row budget). Still true: Up next
   appears only on the controller's panel, and agent panels show no queue.

## Merge detection for squash/PR merges (Nate, 2026-12-04: option c)

- **Detection:** merged = tip SHA reachable from base (as above), OR, when the GitHub check is enabled and `gh`
  works, a merged GitHub PR whose head branch is the item's branch (`gh pr list --state merged --head <branch>`;
  bounded timeout, cached per branch once merged). If `gh` is missing, signed out or offline, the check is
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
- **Panel:** source-backed rows carry no "inferred" mark, and Up next's source line names the source and its
  age ("Revision 2026-12-07", seam 2).

### Builder check on the revision (Claude's calls; check these)

1. **Refreshes never run inside the panel's call.** `queue` and `queue --json` always answer from the caches
   at once. When the source cache is over 60 s old, the call starts a detached refresh (one at a time, a lock
   file in `$STATE`) and returns. The same goes for `MERGE_CHECK=gh` PR checks: a merged result is cached for
   good, and an unmerged branch is rechecked at most every 5 minutes, in the same detached refresh. The 4 s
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
  the source (at most once a minute). PR data for open PRs refreshes at most every 5 minutes, and a merged or
  closed PR's data is kept as is. Stale or missing data shows as absent, not as an error.
- **Output:** `queue --json` gives each item a `meta` object keyed by provider (`meta.project.Kind`,
  `meta.pr.number`, `meta.pr.checks`), plus each provider's fetch time and error, if any. The plain list adds a
  short tag per item, e.g. `[Defect] PR #42 checks passing, approved`. `queue sync` reports each provider's
  result.
- **Panel:** each Up next row shows compact tags after the title: the first configured project field (e.g.
  `Defect`), and for a PR its number with one mark for checks (passing, failing, pending) and one for review
  (approved, changes requested). The row's squeeze order is in "Revision 2026-12-07", seam 2. The panel draws
  only what `--json` gives it; it never calls a provider.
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

Every current-state claim cites a line opened on master at `03f8b25`. Lines marked **ASSUMPTION** were not
verified.

### Naming

- **Nate decided:** the block is **Up next**. The command stays `agent-session queue`. "Focus" is only a value
  on a user's own board (`List=Focus`), never one of our names. `ai-ops/focus.json` from the sky brief is
  dropped: Up next is the Focus box. A dim source line sits under the title:
  `from GitHub Project acme/7 · synced 3m ago`, `from ROADMAP.md · edited 2h ago`, or `from agent-session queue`.
  The nudge reads "Up next is empty while 2 agents are idle", then how to feed it.
- **My calls:** the low form reads "Up next has 1 item left while 2 agents are idle". The "how to feed it"
  half, per source: `agent-session queue add "<title>"` (local); "move a card into List=Focus in acme/7"
  (gh-project); "add a row under ## Up next in ROADMAP.md" (roadmap-file); `agent-session queue setup` (nothing
  set up yet). The "why" line (Decisions, "Nudges teach the habit") shows in the plain `queue` list and in the
  first-run explanation, and in the band only when it has a spare row. The header's low-fuel cue keeps the word `coal` (`coal: low`, `coal: empty`), because it is
  short and is the boiler image; it shows only when the band is hidden (seam 3).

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
  add · agent-session queue setup", in place of item rows.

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
  The list says "feat-23 matches 2 agents; `queue link` one", and the Up next row shows `2 ships` dim.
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
  matter only for linking, since agent names can't contain `#`. ASSUMPTION: the label code is moving to
  `agent_panel/labels.py` (in flight; not on master at `03f8b25`), so the change lands there.

Decided by:
- **Nate:** whole-token matching (`#2` never matches `feat-23`); `TICKET` generalized to any `<word>-<number>`
  id and `#<number>` (the Up next note).
- **My calls:** the token rule and the table above; `#<number>` ids for issue and PR cards (changes the
  2026-12-06 id rule); numbers compared as written; no link when two agents
  match; closed sessions still link; the Python label rule and the Lua link rule share one set of test cases,
  so they can't drift.

### Seam 2: the band and the Up next widget

**The band.** Between the agent table and the harbor, on the controller's panel only, a band built from
Textual widgets: a `Horizontal` container with Up next on the left and the ship's log on the right. The log is
bundle A's work and does not exist yet, so this work builds the band with Up next as its only child, taking the
full width; the log slots in on the right later. At about 90 columns and up the two sit side by side; below
that they stack, Up next on top. Each box has a titled top border only (`Up next`), no side or bottom border.
ASSUMPTION: Textual's `border_title` and a top-only border work on the pinned version (`pyproject.toml:6`
requires `textual>=8.2.8`; not opened here).

**The widget.** Up next is its own widget, `UpNext`, in its own module (e.g. `agent_panel/upnext.py`), so the
band can host it and bundle A can place it. All logic is in pure functions; the widget only calls them and
updates itself, as `tree.render_tree` does for the table (`tree.py:152-190`, `app.py:154-157`):

- `parse_queue(stdout) -> UpNextView | None`: the `queue --json` object, or None if it isn't one.
- `up_next_rows(view, roots, width) -> int`: how many rows it wants, at most `BAND_MAX`.
- `render_up_next(view, roots, width, rows, now) -> Text`: exactly `rows` lines (the title is the border's).

`roots` is the panel's ship roots (`a.parent_id is None`), for each linked item's ship state.

**What it draws, top to bottom:**
1. The source line, dim: `from ROADMAP.md · edited 2h ago`, `from GitHub Project acme/7 · synced 3m ago`,
   `from agent-session queue`. A stale or failed source adds its reason: `· stale 12m`, `· gh not signed in`,
   `· no "## Up next" section`.
2. Item rows in queue order: rank, id, title, tags, then the linked ship's short label and its state mark
   (the table's marks, `tree.py:87-96`: spinner, `⚑`, `·`, `✗`). An item with no ship says `nobody on it`,
   dim. A waiting item says `after feat-23`, dim. Merged and deployed items (24 h, builder decision 5) end in
   `✓ merged` or `⚓ deployed`. Suggestions are dim with a `?` and their op. Unlinked agent worktrees follow
   as inferred rows (builder decision 5), and with an empty queue they are the only rows.
3. One last line, only when there is something to say: the nudge, else `+k more`.

**Sharing the item rows** (at most 6): queued items that aren't merged come first, in order. If there are
suggestions, one row is kept for them: each suggestion gets its own row while rows last (at most 3, builder
decision 7), else one dim line `? 2 suggestions`. Merged and deployed rows (at most 3) and then inferred rows
take what is left. Everything that doesn't fit is counted in `+k more`.

**A row's squeeze order** (first to go): the description, the metadata tags, the epic tag, then the title is
cut with `…`. Rank, id and the ship mark always stay.

**The description** (seam 4) shows dim after the title only when the row has room left. It never takes a row
of its own.

**The row budget.** Today the header takes 1 row (`app.py:45`); the table takes its lines up to 60% of the pane
(`app.py:19`, `:26-28`, `:162`); the harbor gets the rest and hides below 8 rows (`app.py:17-18`,
`:163-165`). Phase 1 added a dim second line under a ship root that has something to say: session closed,
blocked with its question, a Rex error, or a working ship's activity (`tree.py:46-61`, `:171-174`). Not every
ship has one, but a busy fleet mostly does (a working ship with a Rex message). When the table runs past its
cap, second lines go first, from the bottom up (`tree.py:177-184`).

The band takes rows in this order of priority:
1. the header, then the table's ship rows (up to 60%), then the harbor's minimum of 8;
2. the band's minimum, `BAND_MIN = 4` (source line, 2 items, last line), taken from the table's second
   lines, bottom up, if it has to be;
3. the band up to `BAND_MAX = 8` (source line, up to 6 item rows, last line), plus its border row;
4. the harbor gets the rest.

If the harbor can't have its 8 rows anyway, it hides as today and the band takes up to its maximum. If the
band can't have its minimum, it hides and the header carries the coal cue (seam 3). Worked examples, for a
controller and four agents with two subagents: 12 table lines (controller, advisor line, four ships, four
second lines, two subagents):

| Pane rows | Table | Band (with border) | Harbor            |
|-----------|-------|--------------------|-------------------|
| 40        | 12    | 9                  | 18                |
| 30        | 12    | 9                  | 8                 |
| 24        | 10    | 5                  | 8 (2 second lines given up) |
| 20        | 12    | 7                  | hidden (7 rows < 8) |

Decided by:
- **Nate:** Textual widgets; a `Horizontal`; a titled top border only; pure
  render functions; Up next on the left and the ship's log on the right (sky brief, `2026-12-07-panel-sky-brief.md:25-26`,
  `:54`).
- **Controller's calls:** the 90-column breakpoint and the squeeze order (stack when narrow, Up next on top;
  when rows are short, hide the log first and keep Up next). The sky brief records these as decided with Nate
  (`panel-sky-brief.md:55-56`); the queue brief calls them the controller's. Listed for Nate to confirm.
- **My calls:** the three pure functions; how the item rows are shared; `BAND_MIN`, `BAND_MAX` and the
  priority above (the band outranks the
  table's second lines but never its rows, nor the harbor's minimum while the harbor can show); a row's
  squeeze order; the description on the title's line, never its own row; showing the ship's mark, not
  repeating the table's second line in Up next.

### Seam 3: the header

Today the header is `agent-panel · <session id> · <repo> · N ships · K done` plus the Rex mark
(` · rex stale 40s` or ` · no rex`), as one `Static` line with no narrowing logic (`app.py:149-153`,
`rex_mark` at `app.py:31-40`). Two marks are coming: the follower heartbeat and this work's coal cue.
ASSUMPTION: the heartbeat reads `inbox ● watching` / `inbox ○ not watching` (the queue brief's wording;
`ROADMAP.md:7` says `inbox watching` / `inbox not watching`). Nothing of it is on master at `03f8b25`.

- **The coal and stale-source cues show only when the band is hidden.** With the band shown, its nudge line
  and source line say the same thing, and the header doesn't repeat it.
- **Order:** marks are added after the Rex mark: heartbeat, then coal, then a stale source
  (`· acme/7 stale 12m`).
- **When the header is narrow, parts drop in this order** (first to go first): the session id; `K done`;
  `N ships`; the word `agent-panel`; the healthy heartbeat shortens to `inbox ●`; the repo name. Warnings never
  drop: `no rex` or `rex stale`, `inbox ○ not watching`, `coal: empty` or `coal: low`, and the stale source.
  If the warnings alone don't fit, the line is cut at the right with `…`.

This changes a frozen surface: the header has never dropped parts. Flagged for Nate.

Decided by:
- **Nate:** nothing yet on the header beyond the heartbeat being on the roadmap (`ROADMAP.md:7`).
- **My calls:** all of the above (the cues only while the band is hidden, the order, the drop order, warnings
  never dropping).

### Seam 4: the `roadmap-file` source

**The format** (the Up next note): a Markdown table under one heading. Row order is the queue order.
Columns match by header name, in any order, ignoring case; only `ID` and `Title` are required, and unknown
columns are skipped. Everything else in the file is free prose and is never parsed.

```
## Up next

| ID      | Title               | Epic | After   | Description                       |
|---------|---------------------|------|---------|-----------------------------------|
| feat-23 | CSV export          | csv  |         | Export the report as CSV.         |
| def-41  | Login redirect loop |      |         | See docs/def-41.md.               |
| feat-27 | Dark mode           | ui   | feat-23 | Needs the new tokens.             |
```

- **`ID`:** `feat-23`, `def-41` or `#23`, never reused. It links to agents by seam 1.
- **`Title`:** the item's title.
- **`After`:** maps to the queue's `after` field. Ids separated by commas or spaces.
- **`Description`:** one or two sentences; longer text goes in a linked doc. `queue --json` gives it as
  `description`, and the controller reads it as the start of a brief. The panel shows it as seam 2 says.
- **`Epic`:** a tag only. `queue --json` gives it as `epic`; Up next shows it as a small dim tag when width
  allows; the controller can filter by it. It never reorders rows. An epic counts as done when all its items
  are merged (derived, never stored).
- **No Status column.** In progress, blocked and idle come from the fleet. A parked item leaves the table; a
  finished one has its row deleted (the queue keeps showing a merged item for 24 hours).
- **Also accepted:** a numbered list (`1. FEAT-005: title`, a colon or a dash after the id), so an existing
  hand-kept file works unchanged. Ids are lowercased.

**Which heading.** The default is `## Up next`, matched ignoring case. This repo's `ROADMAP.md` has `## Next`
(`ROADMAP.md:3`), but that section is prose bullets (`ROADMAP.md:3-7`): reading it would find neither a table
nor a numbered list. `## Up next` matches the block's name, so the file and the panel say the same thing, and
it can sit beside an existing `## Next` without taking it over. A repo can name another heading as a third
word: `QUEUE_SOURCE=roadmap-file ROADMAP.md "Next"`. The section ends at the next heading of the same or a
higher level.

**Reading.** The path is relative to the repo's main checkout, and the file is read there, so a copy edited on
an agent's branch doesn't count until it is merged. The file is local, so there is no cache, no detached
refresh and no stale state: every `queue` and `queue --json` call reads it (it is small). The source line's
age is the file's modification time: `from ROADMAP.md · edited 2h ago`. A checkout or pull also sets the
mtime, so "edited" means "changed on disk".

**What the source owns, and the overlay.** As for `gh-project`: the file owns which items exist, their order,
titles, `after`, `epic` and `description`. The overlay in `queue.json` is keyed by item id (ids are never
reused) and keeps the `agent` link, `branch`, and the hand marks. `queue add`, `queue order` and `queue rm`
refuse with "this repo's order comes from ROADMAP.md; change it there". `queue apply` of an `order` suggestion
prints "move feat-27 in ROADMAP.md". `queue after` refuses too, since `After` lives in the file.

**Malformed input** (open in the Up next note, settled here). A read never fails as a whole.
- A row with no `ID` or no `Title` is skipped. A row whose id repeats an earlier one is skipped. A row with
  more or fewer cells than the header uses the cells it has. `\|` inside a cell is a literal pipe.
- A table missing the `ID` or `Title` column gives no items, and the source line says
  `· table needs ID and Title`.
- An `After` id not in the table is ignored (its row was most likely deleted when it finished).
- `queue` (the plain list) names each skipped row with its line number; `queue --json` gives them under
  `source.warnings`.
- **No section:** the source line reads `from ROADMAP.md · no "## Up next" section`, and the last line points
  to `agent-session queue setup`. **No file:** `from ROADMAP.md · file not found`.
- If the section has a table, a numbered list in it is ignored.

**Setup.** `queue setup` offers `roadmap-file`. If the section is missing it **prints** the empty table for the
user to paste. It never writes the file, because the queue never writes a roadmap file (Non-goals). The
starter file in `examples/` has the table.

Decided by:
- **Nate:** the `roadmap-file` source; its table; the `Description` and `Epic` columns; epic as a tag only;
  matching columns by header name with only `ID` and `Title` required.
- **Controller's calls:** no Status column; a finished row is deleted; the numbered-list fallback; the
  `After` column mapping to the queue's `after`.
- **My calls:** `## Up next` as the default heading, with an optional heading word; reading in the main
  checkout; no cache; mtime as "edited"; the overlay keyed by id; `queue after` refusing; the malformed-input
  rules; setup printing the table instead of writing it (the Up next note said "offers to add the empty
  table", which the Non-goals forbid).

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
- **Nate:** nothing new; the rule is Phase 1's contract.
- **My calls:** excluding `error`; excluding the flagship and `--also-repo` ships; requiring a root.

### What changed in the earlier sections

So that nothing above contradicts this revision: the header note names Up next; Goals 1, 4 and 6; the Non-goal
on writing roadmap files; the Decisions' source line; Data (branch from the worktree, `QUEUE_SOURCE`);
Derived state (linking); Panel (now a pointer to seam 2); Controller practice (descriptions); Approaches
considered 2; builder decisions 1, 2, 4 and 9; "Revision 2026-12-06" (config types, auto-link, panel, the
`rex.exec` timeout correction, `MERGE_TARGET` cites, unknown providers). The `Builder's discretion` section
no longer leaves panel visuals open where the seams settle them.

My calls in those earlier sections (to be confirmed): an item's branch is its worktree's checked-out branch, not
always `agent/<agent>` (Data); the 2026-12-06 "Reading" bullet now defers to builder check 1 instead of
describing an inline 4 s refresh, which the two contradicted; builder check 3 matches by id from any source,
not only cards; `QUEUE_META=project` shares the read only with `QUEUE_SOURCE=gh-project`; `queue sync` is
listed in Commands, where the 2026-12-06 revision had added it only in prose.

## Builder's discretion

Exact JSON field names beyond those listed, slug derivation for ids that aren't ticket ids, the band's exact
CSS and the split of width between Up next and the log, glyphs and colours beyond those named, how `queue
setup` asks (interactive prompt when stdin is a TTY; a non-interactive `--deploy-ref/--deploy-tag/--manual`,
`--merge-check`, `--source` and `--meta` form for the controller).
