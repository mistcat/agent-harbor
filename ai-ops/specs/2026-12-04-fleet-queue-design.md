# Fleet queue: what's next, and in what order it lands

Date: 2026-12-04, revised 2026-12-06 (see "Revision 2026-12-06"). Status: agreed in conversation with Nate; written up for review. Builds on the Rex-native
rewrite (branch `agent/rex-lua-rewrite`, PR #16): Lua subcommands under `agent_panel/lua/agent_session/`,
`agent-session __ships --json`, agent-panel's tree and harbor.

## Intent

When several features and defects are in flight, Nate wants to see, in the panel, the order things will be
worked and land in ("what's next", how agents' deliverables stack and merge, and whether they are deployed),
and to be told when the fleet is about to run out of work. His image: stoking a boiler. The queue is the coal
pile; the tool tells you when to throw more on, and teaches the habit of loading it.

## Goals

1. A per-repo queue of work items with an order the user sets, kept by `agent-session queue …` subcommands.
2. Each item shows live state derived from what the fleet already knows: linked agent and its Rex status,
   branch merged into base, deployed (per a repo setting), plus stacking/dependency.
3. With no queue loaded, the panel still shows useful order from git alone (agent branches, what stacks on
   what, merged/deployed marks).
4. The panel nudges: it says when the queue is empty or running low while agents are idle, with the exact
   command to load it and one line on why that helps.
5. The controller may only suggest changes; suggestions are visible but have no effect until the user applies
   them.
6. A first-time setup asks the user how they deploy and explains the options, then records the choice.

## Non-goals

- Rewriting anyone's roadmap or tracker. The queue never writes to a roadmap file or to an external order
  source. It may *read* an external order source a repo names (see "Revision 2026-12-06"); with none named,
  it keeps its own order, so it still fits every workflow.
- Scheduling agents automatically: nothing starts, stops, or reassigns agents on its own.
- Deploying anything.

## Anti-goals

- The controller (or the panel) reordering or changing the queue without an explicit user apply.
- Nagging: nudges must be quiet when the fleet is busy or the user has opted out.
- The panel writing anything (it stays read-only; it reads the queue through `agent-session`).

## Decisions (from the conversation)

- **Source: approach 1**, a controller-kept queue via `agent-session queue …`, plus git inference as the
  fallback when nothing is queued (Nate: "most resilient for other people's workflows").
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
  the exact command and one line on why (idle agents always know what's next; merge order stays visible).

## Design

### Data

- Queue file: `$STATE/queue.json` (STATE as config.lua resolves it, per repo prefix), written atomically
  (tmp + rename) by `agent-session queue` only. Items: `id` (short slug, user-given or derived), `title`,
  `order` (integer), `agent` (optional agent name), `branch` (optional; default `agent/<agent>` when linked),
  `after` (optional list of item ids it stacks on / waits for), `state` overrides (`done`, `deployed` by hand),
  `created_at`. Suggestions: `$STATE/queue-suggestions.json`, same item shape plus `op`
  (add | reorder | link | after | done) and a suggestion id.
- Config keys added to config.lua's known keys with validation: `DEPLOY_REF`, `DEPLOY_TAG_PATTERN`,
  `QUEUE_NUDGE` (1 default, 0 off), `QUEUE_LOW` (default 1: nudge when unstarted items ≤ this while an agent is
  idle).

### Commands (Lua, `agent_panel/lua/agent_session/queue.lua`, dispatched from agent-session.lua)

`agent-session queue` (list), `queue add "<title>" [--id x] [--agent a] [--after y] [--at N]`,
`queue order <id> <N>`, `queue link <id> <agent>`, `queue after <id> <other>`, `queue done <id> [--deployed]`,
`queue rm <id>`, `queue suggest <op …>` (controller), `queue suggestions`, `queue apply <sid>` /
`queue reject <sid>`, `queue setup`. Plain list output is human-readable; `--json` gives the full model for the
panel. All writes are explicit user/controller commands; none from the panel.

### Derived state (computed on read, never stored)

For each item: `active` (linked agent session open; Rex status working/blocked/idle via the same rules as
`__ships`), `merged` (branch reachable from origin/<base> or local base), `deployed` (per DEPLOY_REF or
DEPLOY_TAG_PATTERN, or hand-marked), `waiting` (an `after` dependency not merged), `next` (the lowest-order
unstarted item with no unmet dependency). Git fallback when the queue is empty: one row per agent worktree
in an order inferred from branch ancestry (a branch based on another agent branch sorts after it and shows
"stacks on"), then merged order for recently merged agent branches.

### Panel

A "Queue" block between the agent tree and the harbor: up to N rows (fits height; truncates with "+k more"),
each `order id title agent state → hint`, suggestions shown dimmed with a marker and their op, the git-fallback
rows marked as inferred. A low-fuel cue in the header (e.g. `coal: low`) and, in the harbor, a coal barge or
pile whose size reflects unstarted items (builder's visual call, pirate theme, small). The nudge line(s) appear
in the Queue block when the condition holds; first run with no queue at all shows a one-time explanation with
the command. The panel reads the queue via `agent-session queue --json` (same bounded, non-autostarting call
pattern as `__ships`, on the same background thread/cadence), never by reading files directly.

### Controller practice

`controller-practice.md` gains a short section: keep the queue current when the user states priorities;
use `queue suggest` for your own ideas and never apply them yourself; on the first queue use in a repo, run
`queue setup` with the user (ask, explain the deploy options, record).

## Approaches considered

1. Controller-kept queue + git fallback (chosen).
2. Parse each repo's roadmap file: zero new habits but depends on each repo's format; rejected.
3. Git inference alone: free merge order and done-ness, but no "next up" for unstarted work; kept as fallback.

## Decisions from the builder check (Claude's calls; check these)

1. **Merged after `done` deletes the branch:** `queue` records each linked item's branch tip SHA whenever it
   reads the branch (list, link, panel reads), and `agent-session done` marks linked items merged (with that
   SHA) when it deletes a merged branch. Merged = tip SHA reachable from origin/<base> or local base.
   Squash/PR merges: see "Merge detection for squash/PR merges".
2. **Idle comes from the panel**, which already owns running/idle (transcript rules plus Rex blocked). The
   queue JSON carries items and their agent links; the nudge logic lives in the panel. An agent counts toward
   "idle" only if its session is open and the panel shows it idle. The controller never counts. No status means
   unknown, which doesn't trigger a nudge.
3. **Rex down:** every subcommand needs Rex (existing decision), so `queue` fails like the others. The panel
   keeps its last good queue result, as it does for `__ships`, and falls back to git-only rows after the
   60 s staleness bound.
4. **Separate call:** the panel calls `agent-session queue --json` on the same background thread, every 10 s
   (the queue changes slowly), with its own timeout of 5 s and the same last-good rule. Ship statuses keep
   coming from `__ships`. The queue is per repo; `--also-repo` repos are not shown.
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
9. **Layout:** the Queue block appears only on the controller's panel, sized after the tree (at most 8 rows plus
   nudge lines). The harbor gets the rest and is hidden below its minimum, as today. Agent panels show no
   queue.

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
(config.lua, default `local`). The queue still never fetches; with `MERGE_TARGET=origin` the list output's
stale-refs reminder names `git fetch`.

### External order source (Nate, 2026-12-06: "queue reads the source")

Some repos already keep a priority order elsewhere, for example a GitHub Project whose cards with
List=Focus, in board position order, are the priority, reordered by dragging. A second, hand-kept order
beside it would drift. So a repo can name an order source, and the queue reads it.

- **Config:** `QUEUE_SOURCE=gh-project <owner>/<number> [<field>=<value>]`, e.g.
  `QUEUE_SOURCE=gh-project acme/7 List=Focus`. `gh-project` is the only source type for now; the first
  word names the type so others can be added. The optional filter keeps cards whose single-select field has
  that value. Archived cards never count. Unset: the queue keeps its own order, as designed above.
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
- **Reading:** through `gh api graphql` (the repo's existing query pattern: position order, paginated past
  100 cards). The result is cached in `$STATE/queue-source.json` with its fetch time. `queue` and
  `queue --json` use the cache when it is under 60 s old, and otherwise refresh with a 4 s bound; a failed or
  slow refresh uses the last cache, marks the output stale (`source: stale, 12 min old`), and never fails the
  command. `queue sync` forces a refresh and reports errors plainly. The panel's 10 s call therefore costs one
  GitHub read a minute at most.
- **Auth:** needs `gh` signed in with the `project` scope. `queue setup` checks it (`gh auth status`) and
  explains the fix (`gh auth refresh -s project`). With no working `gh`, the queue shows the last cache if
  any, otherwise an empty queue with one line saying why, plus the git-fallback rows.
- **Auto-link by name:** an item with no `agent` link is linked to an open agent whose name equals the item
  id (e.g. agents named `def-127`, `feat-255`). An explicit `queue link` wins. This applies with or without
  a source.
- **Setup:** `queue setup` also asks whether the repo's order lives somewhere else, and for a GitHub Project
  takes the owner, number and optional filter (`--source "gh-project acme/7 List=Focus"` non-interactively),
  then records `QUEUE_SOURCE`.
- **Panel:** unchanged, except that source-backed rows carry no "inferred" mark and the header shows the
  source and its age when stale.

### Builder check on the revision (Claude's calls; check these)

1. **Refreshes never run inside the panel's call.** `queue` and `queue --json` always answer from the caches
   at once. When the source cache is over 60 s old, the call starts a detached refresh (one at a time, a lock
   file in `$STATE`) and returns. The same goes for `MERGE_CHECK=gh` PR checks: a merged result is cached for
   good, and an unmerged branch is rechecked at most every 5 minutes, in the same detached refresh. The 4 s
   bound applies to each `gh` call inside the refresh, not to the panel's call. A refresh that times out,
   fails or returns a partial page set writes nothing, and never counts as cards leaving the source.
   `queue sync` runs the refresh in the foreground and reports errors. (`rex.exec` has no timeout,
   util.lua:109: bound each `gh` call with `rex.exec.start` plus a timed wait and kill, and confirm in a test
   that a detached refresh outlives the `rex do` call that started it; if it can't, run it inline from
   `queue sync` and from a `--refresh` flag the panel passes at most once a minute with a longer timeout.)
2. **A card's departure doesn't end its row once work has landed.** The overlay stores each item's title and
   recorded tip SHA. An item whose card has left the source still shows while it is merged but not deployed
   (up to its 7-day overlay lifetime), and in the "last 3 merged" rows for 24 h. A repo that archives a card when
   its item is finished keeps "deployed" visible this way. A card that leaves with no merge
   simply drops out.
3. **A local queue meeting a new source:** `queue setup --source …` turns local items whose id matches a
   card's derived id into overlay entries (their links, `after` and hand marks carry over), lists the
   unmatched ones, and drops them. No repo has a local queue yet, so this is a safety net, not a migration
   project.
4. **Nudge text in source mode** names the source instead of `queue add`: "move a card into List=Focus in
   acme/7", using the configured filter.

### Metadata from other sources (Nate, 2026-12-06)

Optional switches let a repo decorate queue items with metadata from third-party sources it already uses.
All are off by default, read-only, and best effort: a provider that isn't configured, signed in or
reachable simply adds nothing.

- **Config:** `QUEUE_META=<provider> [<provider> ...]`, one word per provider, each with optional settings after
  a colon. Unknown providers are a config error (like other keys); a provider that fails at runtime is not.
- **Providers built now (both GitHub, through `gh`):**
  - `project:<Field>,<Field>...`: the named fields of each item's GitHub Project card (single-select, text,
    number, date, iteration, assignees), e.g. `project:Kind,Status`. With `QUEUE_SOURCE` set, the cards come
    from the same read (no extra calls). Without it, set `QUEUE_META_PROJECT=<owner>/<number>`, and items are
    matched to cards by derived id (`def-127` ↔ "DEF-127: ..."); unmatched items get nothing.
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
- **Panel:** each queue row shows compact tags after the title: the first configured project field (e.g.
  `Defect`), and for a PR its number with one mark for checks (passing, failing, pending) and one for review
  (approved, changes requested). They are dropped first when the row is too narrow. The panel draws only
  what `--json` gives it; it never calls a provider.
- **Setup:** `queue setup` offers the providers it can detect (a GitHub remote and a working `gh`; the
  `project` scope for project fields) and records `QUEUE_META`. Non-interactive: `--meta "project:Kind pr"`.
- **Later providers** (Linear, Jira, a CI system) slot in as new provider words with their own settings; none
  is built now.
- **A repo using both would set:** `QUEUE_SOURCE=gh-project acme/7 List=Focus` and `QUEUE_META=project:Kind pr`.

## Builder's discretion

Exact JSON field names beyond those listed, id derivation, panel visuals, row truncation rules, how `queue
setup` asks (interactive prompt when stdin is a TTY; a non-interactive `--deploy-ref/--deploy-tag/--manual` form
for the controller).

