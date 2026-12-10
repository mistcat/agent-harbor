# Fleet Queue Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give each repo a work queue whose order comes from a GitHub Project, a roadmap file's table or
`agent-session queue ...`, with live state derived from git, Rex and (optionally) GitHub, and show it as
**Up next** on the controller's `agent-panel`, with nudges, an off-list line and stale-worktree reminders.

**Architecture:**
- **Lua, under `rex do`:** a pure model (`queue_model.lua`: ids, whole-token linking, order, suggestions,
  derived state), a pure roadmap parser (`roadmap.lua`), file and git I/O at the edge (`queue.lua`), GitHub
  reads in a separate refresh that never runs inside a read (`queue_source.lua`), and setup
  (`queue_setup.lua`). New config keys in `config.lua`.
- **State:** user intent in `$STATE/queue.json`, written only by explicit commands. Everything a read learns
  (branch tips, source cards, PR data) lives in separate cache files, so the panel's read can never lose a
  user's write. A roadmap file is read fresh on every call and never cached or written.
- **Python panel:** the queue read rides the Rex refresh in `rexstatus.py` with the heartbeat read's rules;
  a pure `upnext.py` (parse, lines, render, nudge, off-list, stale) fills the `#upnext` row the band build
  left above the band; the header gets Nate's drop order; stale off-list worktrees join Your turn.

**Tech Stack:** Lua 5.1 under `rex do`; bash launcher; Python 3.11 (Textual, Rich); pytest outcome tests on
a private Rex server (`tests/rexserver.py`); luaunit suites (`tests/lua/`); `gh` (always a fake on PATH in
tests).

**Spec:** `ai-ops/specs/2026-12-04-fleet-queue-design.md` (approved 2026-12-06; the 2026-12-07 revision
approved by Nate on 2026-12-07). Read it with this plan. "Decision n" means its "Decisions from the builder
check"; "Revision decision n" means "Builder check on the revision"; "seam n" means "Revision 2026-12-07".
Also read `ai-ops/specs/2026-12-07-panel-band-your-turn-design.md` ("The Your turn widget", "The band",
"Builder check: settled") before Phase B.

**Refreshed 2026-12-07** on master `2a4ea34`, after the design's 2026-12-07 revision and Nate's answers.
What changed from the 2026-12-06 plan is listed in "Changes in this refresh" at the end.

## Two phases

- **Phase A, no panel code (Tasks 1 to 13):** the store, the `queue` commands, config keys, both sources
  (`gh-project` and `roadmap-file`), the roadmap parser with its malformed-input rules, whole-token linking,
  and the `TICKET` generalization in `agent_panel/labels.py`. Every cite is to master at `2a4ea34`. Phase A
  ends with a review checkpoint. **Merged to master 2026-12-08 (`60dfc89`)**, review checkpoint passed; the
  as-built rules for "work of its own" and cached PRs are in "Decisions this plan makes", Task 6, Task 7 and
  Task 11.
- **Phase B, the panel (Tasks 14 to 19):** the queue read, the Up next widget and its row budget, the header's
  cues and drop order, the nudges, the off-list line, stale worktrees in Your turn and in `agent-session todo`,
  the coal pile, and the docs. The band, Your turn and `todo` are being built on `agent/your-turn`, not merged.
  Phase B is written against that branch at **`dcea7e3`**, and every cite to it is marked **provisional**.
  Phase B starts only after `agent/your-turn` merges and its cites are re-checked (see the checkpoint).

## Global Constraints

- Rex embeds Lua 5.1: no `goto`, no `//`, no `utf8` library, no `\u` string escapes. The luaunit suites run
  under host Lua 5.4 and under `rex do` (`tests/test_lua_units.py:1-4`, `:34-49`).
- Tests that touch Rex use the private server only (`rex_server` fixture, `tests/rexserver.py:127-164`).
  Never the user's real server. Never a real `claude`. Never the real GitHub: every `gh` call in a test
  reaches the fake `gh` in `fakes.dir` (Task 2).
- Every existing user-visible output line is frozen unless the design changes it. The only existing surfaces
  this plan changes are listed under "Frozen surfaces this plan changes".
- The panel stays read-only. It learns the queue only through `agent-session queue --json`. It never reads
  the queue's state files, never reads a roadmap file and never calls `gh`.
- The queue never writes to GitHub, never writes a roadmap file (`queue setup` prints a table instead) and
  never runs `git fetch`.
- `.agent-session/config` stays text that is never executed. Only `queue setup` writes it.
- Exact values from the design: `QUEUE_NUDGE` default `1`; `QUEUE_LOW` default `1`; `MERGE_CHECK` default
  `git`; the panel's queue read every 10 s with a 5 s timeout; last good result kept 60 s; source cache fresh
  for 60 s; each `gh` call bounded at 4 s; an unmerged branch's PR rechecked at most every 5 minutes; overlay
  entries kept 7 days after their card leaves; the last 3 merged items shown in the plain list for 24 h; at
  most 3 Up next lines, titles cut to 30 characters, two items per line at 100 columns and up; an off-list
  worktree is stale after more than 5 days idle; the default roadmap heading is `Roadmap`; only `done` (first
  word of `Status`, ignoring case) finishes a row.
- Never run `install.sh` from a worktree. Never touch `~/.local/bin`.
- Pushing, merging, tagging and installing are Nate's call each time.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Prose in docs and messages: short plain sentences, no em dashes. In code, write the card-title separator as
  `":"`.
- agent-harbor is public: test data, fixtures and examples use generic names (`acme/7`, `feat-23`,
  `deps-gems`), never a client's.
- The worktree has no `.venv` (checked 2026-12-07). Make one before Task 1:
  `python3 -m venv .venv && .venv/bin/pip install -e . pytest`. ASSUMPTION: that is all the suite needs
  (`pyproject.toml:6` lists only textual and rich). One test: `.venv/bin/pytest -q tests/<file>.py::<test>`.
- Never name a Python file `queue.py`: `tests/test_agent_session.py:319` imports the standard `queue`.

## Review Focus

1. **A linked agent that has not committed yet.** Its branch tip is still on the base branch, so a plain
   ancestry check calls it merged. It must show as active. Owned by Task 6: `test_fresh_branch_is_not_merged`.
2. **`queue add` while the panel reads every 10 s.** A read must never rewrite `queue.json`, and two writers
   must not lose each other's item. Owned by Task 6 (`test_json_read_never_rewrites_queue_json`) and Task 5
   (`test_concurrent_adds_keep_both`).
3. **`gh` hangs, fails halfway through the pages, or its refresh is killed.** The read still answers at once
   from the old cache, the cache is not replaced by a partial one, and a lock left behind does not block
   refreshes forever. Owned by Task 9: `test_hung_gh_never_delays_queue_json`,
   `test_partial_pages_write_nothing`, `test_stale_lock_is_retaken`.
4. **A hand-edited roadmap file:** a row with no id, a repeated id, a `|` inside a title, an example table in
   a code fence, a second table, an edit on an agent's branch. The read still answers with the good rows and
   names the skipped ones. Owned by Task 10: `test_malformed_rows_are_skipped_and_named`,
   `test_section_bounds_and_fences`, `test_an_edit_on_an_agent_branch_does_not_count`.
5. **A branch name used twice.** An old merged PR for `agent/def-127` must not mark a new `def-127` item
   merged, while a squash-merged branch that `done` kept must show merged. Owned by Task 11:
   `test_old_merged_pr_for_reused_branch_is_ignored`, `test_squash_merged_branch_shows_merged`.

## Verified current state (file:line, opened 2026-12-07 on master `2a4ea34`)

- **Dispatch:** `agent-session.lua:36-84` is the `COMMANDS` table; `:90-97` requires a repo then calls the
  command with `(args, root)`. `USAGE` is `:21-29`.
- **Config:** `config.lua:41-117` parses known keys; an invalid value dies (`:88-92` is the `MERGE_TARGET`
  shape), an unknown key only warns (`:115`). A value keeps everything after the first `=` (`:51`), and quotes
  are stripped only from a value that starts and ends with one (`:52`). Defaults are set in `load`
  (`:139-158`); `merge_target` defaults to `local` (`:152`). `cfg.state` is `<state home>/agent-session/<prefix
  without its dash>` (`:172-174`). `cfg.base` is origin's default branch or `master` (`:129-136`, `:182`).
  `safe_relpath` is `:16-20`.
- **The state dir may not exist.** Only `controller` creates it (`controller.lua:212`).
- **Helpers:** `util.run` wraps `rex.exec`, never raises, and returns `ok, code, signal, stdout, stderr` only
  (`util.lua:113-125`). `util.write_atomic` is tmp plus rename (`:261-275`). `util.json` encodes any table
  that is not a `util.json_object` as an array (`:323-355`). There is no JSON decoder in `util.lua`;
  `rexids.lua:220` uses `rex.json.decode`. `util.which` finds a program on the caller's PATH (`:184-198`).
  `util.git_dir` is `:214-221`. `util.main` ends with `os.exit` (`:93-108`).
- **`done`'s merge rule:** `worktree.lua:593-602`. The target is `origin/<base>` with `MERGE_TARGET=origin`,
  else the local base (`:594`); merged means `merge-base --is-ancestor` passes and `branch -D` works
  (`:595-596`).
- **Agents:** `inspect.agent_names` lists the worktrees `new` made (`inspect.lua:29-35`).
  `rexids.agent_sid(cfg, name, list)` finds an agent's open session without attaching (`rexids.lua:156-164`);
  `rexids.sessions()` lists once (`:15-19`). Agent names match `^[a-z0-9][a-z0-9-]*$`, at most 41 characters
  (`worktree.lua:13-15`). `new --branch <b>` checks out an existing branch; otherwise the branch is
  `agent/<name>` (`worktree.lua:236-252`).
- **`__ships`:** `ships.lua:75-90`. Each ship's root record comes from the local `program_status(sid, block,
  attached)` (`:49-61`); there is no `root_status` any more.
- **Launcher:** builds the args JSON with `argv`, `cwd`, `bin_dir`, `journal` and a fixed list of
  environment variables (`bin/agent-session:152-167`); checks the server first (`:171-182`);
  `AGENT_SESSION_NO_AUTOSTART=1` adds `--autostart=false` (`:128`). `inbox` is finished in bash after a Lua
  lookup (`:184-197`). `rex.exec` children inherit the caller's environment
  (`ai-ops/local-config/rex-lua-notes.md:216-217`).
- **`rex.exec.start` children:** run with stdin `/dev/null` in the caller's process group; on a signalled
  `rex do`, Rex TERMs the process it started but not that process's children (`rex-lua-notes.md:416-421`).
  `hooks.lua:118` shows the `set -m` trick that gives a job its own process group.
- **Labels:** `agent_panel/labels.py:20` holds `TICKET = re.compile(r"(?:def|feat)-\d+(?=-|$)",
  re.IGNORECASE)`; `_ship_word` (`:38-44`) and `_candidates` (`:47-66`) use it as a prefix match. The label
  tests that pin it: `tests/test_harbor.py:706-723`, `:813-821`; `tests/test_labels.py:24-27`, `:62-69`.
- **Panel reader:** `rexstatus.py:104-122` (`run_bounded`), `:174-253` (`RexStatus`). One refresh per root
  runs in a daemon thread (`:246-250`); `_refresh` frees the root in a `finally` whatever happened
  (`:221-235`); the heartbeat read (`_beat`, `:207-219`) runs only when `read(..., heartbeat=True)` asks,
  returns None on any exception, and a refresh that wasn't asked keeps the stored beat (`:228-229`). The beat
  file read is bounded (`BEAT_MAX_BYTES`, `:52`). `STALE_S = 60.0` (`:34`). Fleet asks for the beat only on a
  controller, for the main checkout (`fleet.py:269`).
- **Panel wiring:** `fleet.py:261-326` (`poll`); a ship root's `worktree` is its folder name (`fleet.py:90`);
  the flagship gets `controller` only when there are other ships (`:294-297`). `Snapshot` is
  `session.py:113-124`. `app.py:114-118` composes header, tree, harbor; `:174-198` paints; the header is
  `fit_header(left, snap, width)` (`:55-79`), which keeps the Rex and inbox marks and cuts the left part from
  the right, so `agent-panel · <sid> · <repo> · N ships` loses the repo name before the session id.
  `MIN_HARBOR_ROWS = 8`, `TREE_MAX_FRAC = 0.6` (`app.py:18-19`).
- **Phase 1 contract (merged):** `Agent.rex_open`, `rex_state`, `rex_msg`, `rex_since`, `has_transcript`,
  `state_from` (`model.py:31-36`); a fresh record decides running and idle, and Rex's `done` and `error` map
  to idle (`fleet.py:126-137`); `tree.detail_parts(a, now)` (`tree.py:46`); the row marks (`tree.py:87-96`:
  spinner, `⚑`, `·`, `✗`); `tree.fmt_age` (`:27-36`).
- **Transcripts:** `FileStats.last_entry_at` (`transcript.py:62`); a cwd's transcript dir is
  `<config>/projects/<cwd with every non-alphanumeric byte as "-">` (`session.py:25`).
- **Tests:** the `world` fixture (`tests/conftest.py`, `tests/test_outcomes.py:67-113`) puts the private
  `rex` shim, then `fakes.dir`, then the directories holding git and jq on PATH (`test_outcomes.py:36-45`,
  `:90`). `gh` lives in `/opt/homebrew/bin` beside `git`, so the real `gh` is on every test's PATH today. The
  fakes are written by the `fakes` fixture (`tests/rexserver.py:210-222`). `tool_links` builds a PATH with
  only git and jq (`test_outcomes.py:54-63`). The Lua test stub has no `rex.json` (`tests/lua/helper.lua`).
- **Usage is pinned in five places:** `agent-session.lua:21-29`, the `bin/agent-session` header (`:4-11`),
  the `bin/agent-session-inbox` heredoc (`:55-63`), `tests/test_outcomes.py:455-462`, and
  `tests/test_agent_session.py:728-735` (the inbox copy must equal the Lua one).
- **Docs:** the config-key table is `docs/project-config.md:17-35`; the read-only promise is
  `docs/agent-panel.md:115-121` ("never ... touches the network", `:117`); the controller's practice doc has
  `## Checking on agents` (`agent_panel/assets/controller-practice.md:51`) and `## Merging` (`:115`).

## Provisional state: `agent/your-turn` at `dcea7e3` (not merged; re-check before Phase B)

- `agent_panel/band.py`: `MIN_HARBOR_ROWS` moves here (`:15`); `Item(mark, text, age, local)` (`:25-30`);
  `your_turn_items(snap, now)` (`:33-48`), sources blocked ships then todo asks; `your_turn_rows`,
  `your_turn_min_rows` (`:51-58`); `band_rows(height, tree_h, want, minimum)` (`:61-67`); `title(name, width,
  note)` draws a box's title as a text row `─ Your turn · note ───` (`:70-78`); `render_your_turn` (`:94-115`).
- `agent_panel/app.py`: CSS `#upnext { height: auto; display: none; }` (`:91`); `compose` yields an empty
  `Static("", id="upnext")` directly above the band (`:126`); `paint` (`:190-237`) computes the band's rows and
  drops the table's second lines when the band needs them; `paint_harbor(agents, tree_lines, band)`
  (`:249-261`) takes the band's rows from the harbor's. `fit_header` is unchanged except the red
  `not watching` (`:58`).
- `agent_panel/rexstatus.py`: `read_bounded(path, limit)`; `RexStatus.read(root, every, heartbeat, todo)`;
  `_refresh` reads the todo list after the beat, and a refresh not asked keeps the stored list; `todo(root)`.
  Fleet asks with `todo=self.controller` (`fleet.py:269`) and sets `Snapshot.todo` (`fleet.py:326`,
  `session.py:125`).
- `agent_panel/tree.py`: `idle_for(a, now)` (`:64-77`): an idle agent ship root's idle seconds, from the newer
  of `last_entry_at` and, when Rex decides the row, `rex_since`; None without either. `cut(text, room)`
  (`:79-85`); `_mark` (`:105`). `Agent.last_entry_at` (`model.py:37`).
- `agent_panel/lua/agent_session/todo.lua`: `agent-session todo [--json]` lists blocked agents
  (`ships.blocked(cfg)`) then the controller's asks; its own `mkdir` lock and `mtime` helper. Usage gains an
  `agent-session todo ...` line in all five places.
- `agent_panel/assets/controller-practice.md`: gains `## What waits on the user` before `## Wiring the Stop
  hook`.

## Corrections to the spec (verified; carried into the tasks)

1. **"Derived state, computed on read, never stored" is not fully true of the design itself.** Decision 1
   stores tip SHAs, the revision caches merged PR results, and "last 3 merged for 24 h" needs a
   first-seen-merged time. This plan stores those in `queue-seen.json` and `queue-meta.json`, never in
   `queue.json`. Reads write only `queue-seen.json`.
2. **The read-only promise says the panel never touches the network** (`docs/agent-panel.md:117`). A panel
   read can now start a detached `gh` refresh. The panel itself still makes no network call. Task 19 rewords
   the promise.
3. **The known-good client query covers less than the revision needs.** It reads `user(login:)` only, one field
   by name, and draft-issue titles only (a client repo's documented query, not in this repo). Org owners, other
   field types and non-draft cards are unproven (Task 2). Issue and PR cards now matter more: they take
   `#<number>` ids (seam 1).
4. **The real `gh` is reachable from tests today** (see Tests above). Task 2 puts a refusing fake `gh` in the
   shared fakes first.
5. **Up next's "titled top border"** (seam 2) carries an ASSUMPTION about Textual's `border_title`. The band
   build draws its titles as a text row instead (`band.title`, provisional). Up next does the same, so the
   assumption is no longer needed. (Fixed in the design on 2026-12-07.)
6. **The header** (seam 3) is described as "one `Static` line with no narrowing logic". Master now has
   `fit_header`, which cuts the left part from the right. Nate's accepted drop order differs; Task 16 changes
   it. (The design's line was fixed on 2026-12-07.)
7. **Idle for staleness** is "the newer of the transcript's last entry and Rex's record time" (seam 2). The
   band build's `tree.idle_for` counts Rex's time only when Rex decides the row (provisional). Up next uses
   `idle_for` as built, so both boxes agree.

## Frozen surfaces this plan changes (flagged for Nate)

- **Usage:** one line is added in all five places above:
  `agent-session queue [add|order|link|after|done|rm|suggest|suggestions|apply|reject|setup|sync|help] ...`
- **Panel header:** the left part drops whole parts in Nate's order (session id, `K done`, `N ships`, the word
  `agent-panel`, the inbox mark shortened, the repo name last) instead of being cut from the right; warnings
  never drop. A controller's header gains ` · coal: low` / ` · coal: empty` and ` · acme/7 stale 12m` only
  while Up next is hidden (Task 16). Approved by Nate as seam 3 (2026-12-07).
- **Ship labels:** any `<letters>-<digits>` name start is a ticket id, so `phase-2-tests` reads `phase-2`
  (Task 13). Approved by Nate as seam 1.
- **`agent-session todo`** (provisional) lists stale off-list worktrees after the controller's asks (Task 17).
  Approved by Nate (final answers, 2026-12-07).
- **Read-only promise** in `docs/agent-panel.md`: reworded (Task 19).
- Nothing else. `done`, `ls`, `__ships`, `new` and `controller` print exactly what they print today.

## Decisions this plan makes (builder's discretion; check these)

- **State files in `$STATE`:**
  - `queue.json`: `{version=1, items=[{key, id, title, order, agent, branch, after, done, deployed, done_at,
    merged_sha, created_at}]}`. `done_at` is when `queue done` marked it. Local mode: `key == id`. With a
    source, entries are the overlay: `key` is the card's node id (`gh-project`) or the row id
    (`roadmap-file`), and `order` and `title` are ignored.
  - `queue-suggestions.json`: `{version=1, suggestions=[{sid, op, id, title, order, agent, other, deployed,
    created_at}]}`. `sid` is `s<n>`, one more than the highest in the file.
  - `queue-seen.json`: `{version=1, items={<key>={id, title, branch, sha, moved, merged_at, card_seen_at}}}`.
    Written by reads, only when something changed.
  - `queue-source.json` (`gh-project` only): `{version=1, source, fetched_at, cards=[{key, title, fields,
    assignees, kind, number}]}`, the non-archived cards that pass the filter, in board order.
  - `queue-meta.json`: `{version=1, project={fetched_at, cards}, pr={<branch>={fetched_at, number, state,
    draft, review, checks, head_sha, merge_sha}}}`.
  - `queue-refresh.json`: `{attempted_at, finished_at, errors={source, project, pr}}`.
  - Lock directories `queue.lock` (writers, stale after 10 s) and `queue-refresh.lock` (stale after 120 s).
    `mkdir` is the atomic step; Lua 5.1 has no exclusive create.
  - `queue-notice-shown`: marker for the first-use notice.
- **Item ids** follow the agent-name rule (lowercase letters, digits, dashes), plus `#<number>` for issue and
  PR cards and roadmap rows that use one.
- **Linking cases are shared** (Nate's decision 13). `tests/fixtures/ticket-tokens.txt` is read by the Lua link tests (Task 4) and
  the Python label tests (Task 13), so the two rules can't drift (seam 1, "one set of test cases shared").
- **Merged by ancestry needs a branch with work of its own.** A branch has work of its own only when its
  reflog has an entry made by committing on it (a subject starting `commit` or `cherry-pick`) and its tip is
  not an ancestor of where it was created (the oldest reflog entry). A live branch counts as merged only when
  it has work and its tip is an ancestor of the target; a recorded tip only when the last read saw work.
  `done` marks items merged by the same rule (`util.branch_work`). `merged_sha` set by `done` or `queue done`
  always counts. Known limit: a branch that commits, resets that work away, then fast-forwards from the base
  reads as merged. (Revised 2026-12-08 after the slice 3 review: the first rule, "its reflog has more than
  one entry", counted a fast-forward from the base as work.)
- **A merged PR counts only if its head SHA equals the recorded tip.** That stops an old PR for a reused
  branch name. A cached merged PR is final only while its head is the branch's tip (live, else recorded); a
  merged PR with another head is checked again hourly while the tip is the one it was looked up at; otherwise
  (a closed or open PR, or a moved tip) the branch is looked up again on the 300 s rule (Task 11). (Revised
  2026-12-08 after the Phase A review: the first rule cached a merged or closed PR for good; the final review
  then dropped closed, which can be reopened. Revised 2026-12-10 for def-1: a closed PR whose head is the tip is
  also checked hourly while the tip is the one it was looked up at, since closed PRs only pile up; a closed PR
  with another head, or a moved tip, stays on the 300 s rule.)
- **`queue --json` never attaches to a session.** It reports `open` per item and no agent list. The panel
  takes working, idle, blocked and open from its own roots. The plain list reads each linked open agent's Rex
  state, through `ships.program_status`.
- **Stale source** means the `gh-project` cache is more than 120 s old: a refresh was due and did not land. A
  roadmap file is never stale.
- **Refresh throttle:** a `gh` refresh is started at most once per 60 s, whether or not the last one worked.
- **The panel's queue read rides the Rex refresh** (Task 14): asked only for a controller's main checkout,
  run at most every 10 s with its own 5 s bound, after the refresh has stored the Rex, beat and todo
  results. A slow call can still delay the next Rex refresh by up to 5 s. Decided by Nate, 2026-12-07 (decision 7).
- **Off-list** is computed in the panel from its own roots: a root that passes seam 5's structural filters
  and whose worktree is no item's `agent` and in no item's `matches` (finished and hidden items included).
- **Stale** is `tree.idle_for(a, now) > 5 * 86400` (provisional). A ship with no activity time is never stale.
- **A stale Your turn item** reads `▸ review & delete: deps-gems (idle 6d)` with no age column, so it sorts
  after the dated items (Task 17). Decided by Nate, 2026-12-07 (decision 8).
- **The header's shrinking, beyond the design's drop order** (Task 16; Nate's decision 10): the repo name is cut with `…` before it
  goes; once the left parts are gone, the healthy inbox mark becomes the dot alone; and when the warnings alone
  don't fit, `inbox ○ not watching` shortens to `inbox ○`, then `○` (as master's does today, `app.py:66-79`)
  before the rest is cut at the right. The design says only that warnings never drop and the line is cut at
  the right.
- **A header with no marks** (Nate's decision 10) narrows the same way (an agent's panel too); today it is never narrowed.
- **The plain list's notes** (`feat-23 merged; mark it done in ROADMAP.md`, `feat-9 matches 2 agents; queue
  link one`) are their own lines after the rows, worded as the design words them (Task 4, `notes`).
- **A roadmap row that leaves the table** (Nate's decision 12; deleted, or moved to the Done table) leaves the list at once. The
  departed-card rule (revision decision 2: a merged card stays while not deployed) is `gh-project`'s only.
- **Stale refs reminder:** printed when `.git/FETCH_HEAD` exists and is over a day old and the repo uses
  `MERGE_TARGET=origin`, `DEPLOY_REF` or `DEPLOY_TAG_PATTERN`.
- **`gh` setup failures:** `--merge-check gh` with no working `gh` dies and records nothing. `--source
  gh-project ...` with no working `gh` records the source and warns, unless local items need migrating, in
  which case it dies and changes nothing.

## OPEN QUESTIONS (spike only) and Nate's decisions

Questions 1 to 6 stay open: Tasks 1 and 2 answer them before anything depends on them. Decisions 7 to 13 were
open questions in the refresh; **Nate decided all seven on 2026-12-07, each as the plan's pick.** A builder
follows them and does not stop to ask.

- **OPEN QUESTION 1 (Task 1):** Whether a child started from a `rex do` script outlives it when the script ends
  through `os.exit` (`util.lua:108`) and the caller is `run_bounded` (pipe, new session). Two candidates:
  `rex.exec.start(..., {detach = true})` (`ai-ops/local-library/rex-docs/lua.md:520`) and a `set -m`
  background job.
- **OPEN QUESTION 2 (Task 1):** Whether `rex.exec`'s `timeout` (`lua.md:487`) works on the Rex the tests find.
- **OPEN QUESTION 3 (Task 1):** Whether a `rex do` script can read a line from the terminal with `io.read`.
- **OPEN QUESTION 4 (Task 2):** The GraphQL shapes beyond the known-good client query: `fieldValues` fragments
  for text, number, date, iteration and user fields; `organization(login:)`; `Issue` and `PullRequest`
  content with `number`; passing an integer variable with `gh api graphql -F`.
- **OPEN QUESTION 5 (Task 2):** The value shapes of `gh pr list --json` fields.
- **OPEN QUESTION 6 (Task 2):** What `gh auth status` exits with when signed out, and how a missing `project`
  scope shows.
- **Decision 7 (decided by Nate, 2026-12-07): the queue read rides the Rex refresh.** The brief asks for the queue read to follow the heartbeat read's rules "on the
  background refresh". Riding the same refresh means a slow `queue --json` (up to 5 s) delays the next Rex
  read, which plays the blocked sound. **Decision:** ride the refresh as asked, but run the queue call last, after
  the Rex, beat and todo results are stored, and at most every 10 s. Not a second reader with its own thread.
- **Decision 8 (decided by Nate, 2026-12-07): the stale Your turn row.** The design's Your turn item is `▸ review & delete: deps-gems (idle 6d)`, and Your
  turn rows also right-align an age. **Decision:** keep the design's text and show no age column for these rows,
  so "6d" isn't printed twice; they sort after the dated items.
- **Decision 9 (decided by Nate, 2026-12-07): how `todo` measures idle.** `agent-session todo` must list stale off-list worktrees (band design), but Lua
  doesn't read transcripts. **Decision:** Lua takes the newest `*.jsonl` file's modification time in the
  worktree's transcript dir (the panel's mapping, `session.py:25`) as the transcript's last entry, and Rex's
  root record `updated_at` when its state is `idle` or `done`. The panel already relies on the same fact: "the
  file's mtime matches it to within 0.1s on real transcripts" (`session.py:222`).
- **Decision 10 (decided by Nate, 2026-12-07): the header's shrinking beyond the design's drop order**, as in
  "Decisions this plan makes": the repo name is cut with `…` before it goes; the healthy inbox mark then becomes
  the dot alone; when the warnings alone don't fit, `inbox ○ not watching` shortens to `inbox ○`, then `○`,
  before the right-hand cut; a header with no marks narrows the same way (an agent's panel too).
- **Decision 11 (decided by Nate, 2026-12-07): a failed queue read** shows `queue not read` in Up next's title
  and every ship on the off-list line, with no nudge and no `review & delete` (Task 15, `UNREAD`).
- **Decision 12 (decided by Nate, 2026-12-07): a roadmap row moved to the Done table** (or deleted) leaves the
  list at once; the departed-card rule stays `gh-project`'s only (Task 10).
- **Decision 13 (decided by Nate, 2026-12-07): shared link and label cases** in one file,
  `tests/fixtures/ticket-tokens.txt` (Tasks 4 and 13).
- **ASSUMPTION (checked by the controller with Nate, Task 19 step 5):** the detached refresh usually starts from the panel, which runs
  in a Rex pane with Rex's own environment (`rex-lua-notes.md:216-217`). It assumes `gh` is on that PATH and
  signed in there. If not, Up next's title shows `gh not found` and `queue sync` from a shell still works.
- **Live steps (who runs them):** two steps touch real systems, and **the controller runs each with Nate,
  never a build agent**: Task 2 step 1 (reads one of Nate's private GitHub Projects and a PR list once,
  read-only; approved by Nate 2026-12-06) and Task 19 step 5 (the check in the real Rex app). A build agent
  that reaches one of them stops and reports. Raw samples stay outside the repo and are never committed.

---

## Phase A: the queue, its sources and linking (no panel code)

### Task 1: Spike: a detached child, a bounded `gh`, and stdin under `rex do`

The gate for Tasks 9, 11 and 12 (the gh-project source, PR lookups and setup). Task 10 (roadmap-file) needs none of it. Scratch scripts only; nothing under `agent_panel/` changes.

**Files:**
- Create (scratch dir, not committed): `spike_detach.lua`, `spike_timeout.lua`, `spike_stdin.lua`,
  `spike.py`
- Modify: `ai-ops/local-config/rex-lua-notes.md` (append "Detached children, exec timeout and stdin
  (fleet queue Task 1, 2026-12-06)")

**Interfaces:**
- Produces: three recorded answers, named `DETACH = "option" | "job" | "none"`,
  `EXEC_TIMEOUT = true | false`, `LUA_STDIN = true | false`. Tasks 9, 12 and 14 read them from the notes.

- [ ] **Step 1: Write `spike.py`.** It starts a private server the way `tests/rexserver.py:127-158` does
  and calls the shim through `agent_panel.rexstatus.run_bounded` (so: stdout pipe, new session). Record
  `rex version` in the notes.
- [ ] **Step 2: Detach probes.** `spike_detach.lua` starts a child that runs
  `sleep 3; echo done > <out>`, then calls `os.exit(0)`. Run it in each mode and assert:

  ```python
  t = time.monotonic(); r = run_bounded([shim, "do", lua, f"mode={mode}", f"out={out}"], timeout=5)
  assert time.monotonic() - t < 1.0 and r.returncode == 0   # the read is not held open
  assert not out.exists()                                    # the child is still working
  wait_for(out.exists, 6)                                    # and it finishes
  ```

  - `mode=option`: `rex.exec.start(argv, { detach = true, stdout = false, stderr = false })`.
  - `mode=job`: `rex.exec({ "/bin/bash", "-c", 'set -m; "$@" </dev/null >/dev/null 2>&1 & set +m', "queue-refresh", ... })`.
  - For the mode that passes, two more runs: the child also writes to stdout (the call must still return
    in under 1 s), and the script sleeps 8 s after starting the child so `run_bounded` times out and
    kills the group (the child must still finish).
- [ ] **Step 3: Timeout probe.** `rex.exec({ "/bin/sleep", "30" }, { timeout = 1 })` must return within
  4 s with `timed_out == true` and `ok == false`. If not, probe `h = rex.exec.start(...)`,
  `h:wait(1)` returning `nil, "timeout"`, then `h:kill()`.
- [ ] **Step 4: Stdin probe.** Run `rex do spike_stdin.lua` under a pty (`pty.openpty`) and write
  `yes\n`. The script prints `io.read("*l")`. Pass: it prints `yes`. Run it again with stdin
  `/dev/null`: it must return `nil` at once, not hang.
- [ ] **Step 5: Record and gate.** Append the commands and what was seen to the notes. Then:
  - `DETACH`: prefer `job` if both pass (own process group, no reliance on a newer Rex). If neither
    passes, `DETACH = "none"`: Task 9 runs the refresh inline from `queue sync` and from
    `queue --json --refresh`, and Task 14 passes `--refresh` at most once a minute with a 20 s timeout
    (the spec's stated fallback).
  - `EXEC_TIMEOUT = false`: Task 9's `bounded` uses the `start`, `wait(4)`, `kill` form.
  - `LUA_STDIN = false`: Task 12 asks its questions in the bash launcher, the way `inbox` is finished in
    bash (`bin/agent-session:184-197`), and calls Lua with flags.
  - Report which branches were taken.
- [ ] **Step 6: Commit** `git add ai-ops/local-config/rex-lua-notes.md` with message
  `Fleet queue: spike notes for detached children, exec timeout and stdin`.

### Task 2: A fake `gh` for every test, and real samples behind it

**Files:**
- Create: `tests/fakegh.py`, `tests/test_fakegh.py`, `tests/fixtures/gh/project-page-1.json`,
  `tests/fixtures/gh/project-page-2.json`, `tests/fixtures/gh/pr-list.json`,
  `tests/fixtures/gh/README.md`
- Modify: `tests/rexserver.py:210-222` (the `fakes` fixture)

**Interfaces:**
- Produces:
  - `tests.fakegh.install(world, *, pages=None, prs=None, auth=0, delay=0.0, fail_page=None) -> Path`:
    writes `fakes.dir/gh`. `pages` is a list of dicts (GraphQL responses, one per page); `prs` maps a
    branch to a list of PR dicts; `auth` is the exit code of `gh auth status`; `delay` sleeps before any
    answer; `fail_page=n` makes page `n` exit 1.
  - `tests.fakegh.calls(world) -> list[list[str]]`: each call's argv, from `fakes.dir/gh.log`.
  - `tests.fakegh.page(cards, *, has_next=False, cursor=None) -> dict` and
    `tests.fakegh.card(node_id, title, fields=None, archived=False, kind="DraftIssue", number=None) -> dict`,
    in the exact shape of the captured sample (`kind` is the content's `__typename`; `number` is set for
    `Issue` and `PullRequest`).
  - `tests.fakegh.pr(number, state, head_sha, **over) -> dict`, in the shape of `pr-list.json`.
  - `GRAPHQL_QUERY` and `PR_FIELDS` as the notes record them, for Tasks 9 and 11 to copy.

- [ ] **Step 1 (live: the controller runs it with Nate, never a build agent): capture real samples.** A build
  agent skips this step, writes Steps 2 to 7 against fixtures the controller hands it, and reports. Read-only,
  three commands. The raw output goes to a scratch directory **outside the repo** (for example
  `$TMPDIR/fleet-queue-samples/`) and is **never committed**:
  - `gh auth status; echo "exit $?"`
  - The project query below with `-f login=<owner> -F number=<number>` (the project Nate names), first with `first:5`, then once more
    with the returned cursor.
  - In this repo: `gh pr list --state all --limit 3 --json number,state,isDraft,reviewDecision,statusCheckRollup,mergeCommit,mergedAt,headRefOid,headRefName`

  ASSUMPTION (the hypothesis this step tests; only the parts in the known-good client query are proven):

  ```graphql
  query($login:String!,$number:Int!,$c:String){ user(login:$login){ projectV2(number:$number){
    items(first:100, after:$c, orderBy:{field:POSITION, direction:ASC}){ pageInfo{ hasNextPage endCursor }
      nodes{ id isArchived
        content{ __typename ... on DraftIssue{ title } ... on Issue{ title number } ... on PullRequest{ title number } }
        fieldValues(first:30){ nodes{ __typename
          ... on ProjectV2ItemFieldSingleSelectValue{ name field{ ... on ProjectV2FieldCommon{ name } } }
          ... on ProjectV2ItemFieldTextValue{ text field{ ... on ProjectV2FieldCommon{ name } } }
          ... on ProjectV2ItemFieldNumberValue{ number field{ ... on ProjectV2FieldCommon{ name } } }
          ... on ProjectV2ItemFieldDateValue{ date field{ ... on ProjectV2FieldCommon{ name } } }
          ... on ProjectV2ItemFieldIterationValue{ title field{ ... on ProjectV2FieldCommon{ name } } }
          ... on ProjectV2ItemFieldUserValue{ users(first:5){ nodes{ login } } field{ ... on ProjectV2FieldCommon{ name } } }
        } } } } } } }
  ```

  If a fragment is rejected, drop it and note the field type as unsupported. Try the same body under
  `organization(login:$login)` against any org project Nate names; with none to hand, record org owners
  as unverified and have Task 9 report `user` owners only.
- [ ] **Step 2: Write the fixtures from the samples.** The committed fixtures keep only the structure: every
  value is made up. Titles (`"FEAT-23 : Sample feature"`, `"DEF-41 : Sample defect"`, one with no key, two with
  the same title, one archived, one with List=Backlog), node ids (`PVTI_test_<n>`), owners and logins
  (`acme`, `octo`), project numbers (`acme/7`), URLs (`https://github.com/acme/app/pull/23`), PR and issue
  numbers, SHAs (`0000…`/`1111…`) and dates. Before committing, grep the fixtures for the real owner, project
  and any real title from the samples; none may appear.
  `tests/fixtures/gh/README.md` says when and how they were captured and answers Open Questions 4 to 6.
- [ ] **Step 3: Write the failing tests** in `tests/test_fakegh.py`:

  ```python
  def test_no_test_can_reach_the_real_gh(world):
      assert shutil.which("gh", path=world.env["PATH"]) == str(world.fakes.dir / "gh")

  def test_default_fake_gh_refuses_and_records(world):
      r = run(["gh", "pr", "list"], world.repo, world.env)
      assert r.returncode == 97 and "fake gh: unexpected call" in r.stderr
      assert fakegh.calls(world) == [["pr", "list"]]

  def test_fake_gh_pages_follow_the_cursor(world):
      fakegh.install(world, pages=[fakegh.page([fakegh.card("PVTI_test_1", "A")], has_next=True, cursor="c1"),
                                   fakegh.page([fakegh.card("PVTI_test_2", "B")])])
      one = json.loads(run(["gh", "api", "graphql", "-f", "query=q"], world.repo, world.env).stdout)
      two = json.loads(run(["gh", "api", "graphql", "-f", "query=q", "-f", "c=c1"], world.repo, world.env).stdout)
      real = json.loads((FIXTURES / "project-page-1.json").read_text())
      assert set(one["data"]["user"]["projectV2"]["items"]) == set(real["data"]["user"]["projectV2"]["items"])
      assert set(one["data"]["user"]["projectV2"]["items"]["nodes"][0]) == set(real["data"]["user"]["projectV2"]["items"]["nodes"][0])
      assert two["data"]["user"]["projectV2"]["items"]["pageInfo"]["hasNextPage"] is False

  def test_fixture_pages_parse_as_fake_pages():
      for name in ("project-page-1.json", "project-page-2.json"):
          nodes = json.loads((FIXTURES / name).read_text())["data"]["user"]["projectV2"]["items"]["nodes"]
          assert all({"id", "isArchived", "content", "fieldValues"} <= set(n) for n in nodes)
  ```

- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_fakegh.py`. Expected: FAIL (`tests.fakegh` missing;
  the first test fails with the real `/opt/homebrew/bin/gh`).
- [ ] **Step 5: Implement.** In the `fakes` fixture, write a default `gh` beside `claude` that appends
  its argv to `gh.log` as a JSON line, prints `fake gh: unexpected call` to stderr and exits 97.
  `fakegh.install` overwrites it with a Python script that logs the same way and answers
  `auth status`, `api graphql` (page chosen by the `c=<cursor>` argument) and `pr list` (branch from
  `--head`); anything else exits 97.
- [ ] **Step 6: Run** `.venv/bin/pytest -q tests/test_fakegh.py tests/test_outcomes.py -x`. Expected: PASS.
- [ ] **Step 7: Commit** `git add tests/fakegh.py tests/test_fakegh.py tests/fixtures/gh tests/rexserver.py`
  with message `Tests: a fake gh on every test PATH, with fixtures from real samples`.

### Task 3: Config keys and a config writer

**Files:**
- Modify: `agent_panel/lua/agent_session/config.lua:41-117` (parse), `:139-158` (defaults)
- Modify: `docs/project-config.md` (rows in the config-key table, `:17-35`; the README no longer holds it)
- Test: `tests/lua/test_config.lua`

**Interfaces:**
- Produces, on `cfg`: `deploy_ref` (string or nil), `deploy_tag_pattern` (string or nil), `deploy_mode`
  (`"branch"|"tag"|"manual"` or nil), `merge_check` (`"git"|"gh"|"manual"`, default `"git"`),
  `queue_nudge` (`"1"` default, or `"0"`), `queue_low` (number, default `1`), `queue_source`
  (nil, `{ spec, type = "gh-project", owner, number, field, value }`, or
  `{ spec, type = "roadmap-file", path, heading }` with `heading` default `"Roadmap"`), `queue_meta`
  (list of `{ name = "project", fields = {...} }` or `{ name = "pr" }`, default `{}`),
  `queue_meta_project` (nil or `{ owner, number }`).
- Produces: `config.validate(key, val) -> value` (dies with the messages below; used by parse and setup).
- Produces: `config.set_keys(path, pairs_list) -> true | nil, err`. `pairs_list` is
  `{ { "KEY", "value" }, { "KEY2", false } }`; `false` removes the key. Every other line of the file is
  kept byte for byte; an existing `KEY=` line is replaced where it stands; new keys are appended; the
  write is atomic (`util.write_atomic`).

- [ ] **Step 1: Write the failing tests** (`TestQueueKeys`, `TestSetKeys` in `tests/lua/test_config.lua`,
  using the file's `parse`/`parsed` helpers, `test_config.lua:15-29`):

  ```lua
  function TestQueueKeys:test_defaults()
    local cfg = parsed("")
    lu.assertNil(cfg.queue_source); lu.assertNil(cfg.deploy_mode)
  end
  function TestQueueKeys:test_source_with_filter()
    local s = parsed("QUEUE_SOURCE=gh-project acme/7 List=Focus\n").queue_source
    lu.assertEquals({ s.type, s.owner, s.number, s.field, s.value, s.spec },
                    { "gh-project", "acme", 7, "List", "Focus", "gh-project acme/7 List=Focus" })
  end
  function TestQueueKeys:test_roadmap_file_source()
    local s = parsed("QUEUE_SOURCE=roadmap-file ROADMAP.md\n").queue_source
    lu.assertEquals({ s.type, s.path, s.heading }, { "roadmap-file", "ROADMAP.md", "Roadmap" })
    s = parsed('QUEUE_SOURCE=roadmap-file docs/plan.md "Next up"\n').queue_source
    lu.assertEquals({ s.path, s.heading }, { "docs/plan.md", "Next up" })
  end
  function TestQueueKeys:test_meta_providers()
    local m = parsed("QUEUE_META=project:Kind,Status pr\n").queue_meta
    lu.assertEquals(m, { { name = "project", fields = { "Kind", "Status" } }, { name = "pr" } })
  end
  function TestQueueKeys:test_bad_values_die()
    for text, msg in pairs({
      ["DEPLOY_REF=--upload-pack=x\n"] = "config: DEPLOY_REF must be a git ref name: '--upload-pack=x'",
      ["DEPLOY_TAG_PATTERN=v* x\n"] = "config: DEPLOY_TAG_PATTERN must be a tag glob without spaces: 'v* x'",
      ["DEPLOY_MODE=prod\n"] = "config: DEPLOY_MODE must be branch, tag or manual: 'prod'",
      ["MERGE_CHECK=hub\n"] = "config: MERGE_CHECK must be git, gh or manual: 'hub'",
      ["QUEUE_NUDGE=2\n"] = "config: QUEUE_NUDGE must be 0 or 1: '2'",
      ["QUEUE_LOW=-1\n"] = "config: QUEUE_LOW must be a whole number: '-1'",
      ["QUEUE_SOURCE=trello x\n"] = "config: QUEUE_SOURCE must be 'gh-project <owner>/<number> [<field>=<value>]' or 'roadmap-file <path> [\"<heading>\"]': 'trello x'",
      ["QUEUE_SOURCE=roadmap-file ../x.md\n"] = "config: QUEUE_SOURCE: roadmap-file path must be relative, without '..': '../x.md'",
      ["QUEUE_META=jira\n"] = "config: QUEUE_META: unknown provider 'jira'",
      ["QUEUE_META_PROJECT=acme\n"] = "config: QUEUE_META_PROJECT must be <owner>/<number>: 'acme'",
    }) do
      local _, _, died = parse(text); lu.assertEquals(died, msg)
    end
  end
  function TestSetKeys:test_replaces_in_place_appends_and_removes()
    local path = os.tmpname(); H.write(path, "# mine\nPREFIX=zz-\nDEPLOY_REF=old\n\nPANEL=0\n")
    lu.assertTrue(config.set_keys(path, { { "DEPLOY_REF", "origin/production" }, { "MERGE_CHECK", "gh" }, { "PANEL", false } }))
    lu.assertEquals(util.read(path), "# mine\nPREFIX=zz-\nDEPLOY_REF=origin/production\n\nMERGE_CHECK=gh\n")
  end
  ```

  The defaults (`merge_check = "git"`, `queue_nudge = "1"`, `queue_low = 1`, `queue_meta = {}`) go in
  `load`'s table (`config.lua:139-158`), so the suite's `defaults()` (`test_config.lua:9-12`) is unchanged.
  Note: the parser strips quotes only from a value that both starts and ends with one (`config.lua:52`),
  so `roadmap-file x.md "Next up"` reaches the source parser whole: the path is the second word and the
  heading is the rest, with one pair of surrounding quotes removed.
- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_lua_units.py`. Expected: FAIL (`unknown config key`
  warnings, `set_keys` is nil).
- [ ] **Step 3: Implement.** Value rules: `DEPLOY_REF` matches `^[A-Za-z0-9._/][A-Za-z0-9._/-]*$`;
  `DEPLOY_TAG_PATTERN` matches `^[A-Za-z0-9._/*?%[%]][A-Za-z0-9._/*?%[%]-]*$`; the source owner matches
  `^[A-Za-z0-9][A-Za-z0-9-]*$`; a source field or value holds no control character, quote or backslash;
  project field names in `QUEUE_META` hold no space or comma; a `roadmap-file` path passes the same rule
  as `safe_relpath` (`config.lua:16-20`) and a heading holds no control character. Add the nine keys to
  the table in `docs/project-config.md` with their defaults.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_lua_units.py`. Expected: PASS (both runs).
- [ ] **Step 5: Commit** `git add agent_panel/lua/agent_session/config.lua tests/lua/test_config.lua docs/project-config.md`
  with message `Config: queue, deploy and merge-check keys, and a config writer`.

### Task 4: The queue model (pure Lua)

**Files:**
- Create: `agent_panel/lua/agent_session/queue_model.lua`
- Create: `tests/fixtures/ticket-tokens.txt` (shared with Task 13)
- Modify: `tests/lua/helper.lua` (add `H.root = here .. "/../.."`; it has `here` at `:7` and no repo-root path)
- Test: `tests/lua/test_queue_model.lua` (new suite; `tests/test_lua_units.py:19` picks it up)

**Interfaces:**
- Consumes: `util.die`, `util.json`, `util.json_object`.
- Produces (all pure; tables in, tables or strings out; `q = { version = 1, items = {...} }` with items
  kept in order, orders always `1..n`):
  - `M.derive_id(title, taken) -> id`. `taken` is a set of ids.
  - `M.find(q, id) -> item, index`. Dies `no queue item '<id>'`.
  - `M.add(q, fields, now) -> item`. `fields = { title, id, agent, after, at }`.
  - `M.order(q, id, n)`, `M.link(q, id, agent)`, `M.after(q, id, other)`, `M.done(q, id, deployed, now)`
    (sets `done_at = now`), `M.rm(q, id)`.
  - `M.suggest(s, op, f, now) -> sid`, `M.reject(s, sid)`,
    `M.apply(q, s, sid, source_spec) -> message` (drops the suggestion whether it applies or dies).
  - `M.suggestion_text(sug) -> string`: `add "T"`, `order x 2`, `link x a1`, `after x y`, `done x`.
  - `M.from_source(cards, overlay_items, seen, now) -> items` (Tasks 9 and 10 use it). A card is
    `{ key, id, title, status, epic, after, description, done_in, fields }`; a source fills what it has.
  - `M.tickets(name) -> list`: every `<letters>-<digits>` token pair in an agent name, in order, lowercased
    (`"feat-23-def-41-fix"` gives `{ "feat-23", "def-41" }`).
  - `M.links(id, name) -> bool`: the whole-token rule (design, "Revision 2026-12-07", seam 1).
  - `M.auto_link(items, agents)`: `agents` is a list of `{ name }`, every agent worktree of this repo, open
    or not. Sets `item.agent` only when exactly one agent matches and the item has no explicit link; sets
    `item.matches` to the matching names when more than one does.
  - `M.finished(status) -> bool`: the `Status` cell's first word is `done`, ignoring case and trailing
    punctuation.
  - `M.epics(items) -> map`: each epic name to `true` when every item tagged with it is finished or merged.
  - `M.derive(items, facts, now) -> items`. `facts = { merged = {key -> sha or true}, deployed =
    {key -> true}, open = {agent -> true}, worktree = {agent -> true}, rex = {agent -> state} }`. Sets on
    each item: `state`, `open`, `merged`, `deployed`, `waiting`, `next`, `hidden`. A finished item (source
    `status` says done) has state `finished`, never `next`, and never makes another item wait.
  - `M.infer(agents, contains) -> rows`. `agents` is a list of `{ name, branch, sha }` not linked to an
    item; `contains[a][b]` is true when `b`'s tip contains `a`'s tip and the tips differ.
  - `M.row(item) -> string`, `M.notes(items, source_name) -> list of strings`, `M.encode(q) -> string`,
    `M.encode_suggestions(s) -> string`.

- [ ] **Step 1: Write the failing tests.** One `Test*` table per function. Suite helpers:
  `queue(ids, over)` builds a `q` whose items have those ids in order, title `"Title <id>"` and the
  fields in `over[id]`; `orders(q)` and `states(items)` map each id to its order or state. The
  assertions that carry the spec's values:

  ```lua
  function TestIds:test_key_titles_become_lowercase_keys()
    lu.assertEquals(M.derive_id("DEF-127 : Login loop", {}), "def-127")
    lu.assertEquals(M.derive_id("Fix the  Login!! page", {}), "fix-the-login-page")
    lu.assertEquals(M.derive_id(":", {}), "item")
  end
  function TestIds:test_derive_id_makes_duplicates_unique()
    lu.assertEquals(M.derive_id("Same title", { ["same-title"] = true, ["same-title-2"] = true }), "same-title-3")
  end
  function TestAdd:test_at_inserts_and_renumbers()
    local q = queue({ "a", "b", "c" }); M.add(q, { title = "New", id = "n", at = 2 }, 100)
    lu.assertEquals(orders(q), { a = 1, n = 2, b = 3, c = 4 })
  end
  function TestAdd:test_refusals()
    local q = queue({ "a" })
    lu.assertEquals(H.dies(function() M.add(q, { title = "x", id = "a" }, 1) end), "queue item 'a' already exists")
    lu.assertEquals(H.dies(function() M.add(q, { title = "x", id = "Bad Id" }, 1) end),
                    "id must be lowercase letters, digits and dashes: 'Bad Id'")
    lu.assertEquals(H.dies(function() M.add(q, { title = "x", after = { "zz" } }, 1) end), "no queue item 'zz'")
  end
  function TestAfter:test_cycles_are_refused()
    local q = queue({ "a", "b" }); M.after(q, "a", "b")
    lu.assertEquals(H.dies(function() M.after(q, "b", "a") end), "a and b would wait on each other")
    lu.assertEquals(H.dies(function() M.after(q, "a", "a") end), "an item can't wait on itself")
  end
  function TestRm:test_rm_renumbers_and_clears_after()
    local q = queue({ "a", "b", "c" }); M.after(q, "c", "a"); M.rm(q, "a")
    lu.assertEquals(orders(q), { b = 1, c = 2 }); lu.assertEquals(M.find(q, "c").after, {})
  end
  function TestSuggest:test_apply_revalidates_and_always_drops()
    local q, s = queue({ "a" }), { version = 1, suggestions = {} }
    local sid = M.suggest(s, "link", { id = "def-128", agent = "a1" }, 1)
    lu.assertEquals(sid, "s1")
    lu.assertEquals(H.dies(function() M.apply(q, s, sid, nil) end), "item def-128 no longer exists")
    lu.assertEquals(#s.suggestions, 0)
  end
  function TestSuggest:test_order_op_with_a_source_only_says_where()
    local q, s = queue({ "a" }), { version = 1, suggestions = {} }
    local sid = M.suggest(s, "order", { id = "a", order = 1 }, 1)
    lu.assertEquals(M.apply(q, s, sid, "gh-project acme/7"), "move Title a in gh-project acme/7")
  end
  function TestDerive:test_states_and_next()
    local items = M.derive(queue({ "a", "b", "c", "d" }, { b = { after = { "a" } }, c = { agent = "c1" } }).items,
                           { merged = {}, deployed = {}, open = { c1 = true }, worktree = { c1 = true }, rex = {} }, 0)
    lu.assertEquals(states(items), { a = "next", b = "waiting", c = "open", d = "queued" })
  end
  function TestDerive:test_merged_then_deployed_and_done_by_hand()
    -- merged wins over open; deployed wins over merged; a hand-marked done with no merge is "done"
  end
  function TestDerive:test_only_three_merged_items_from_the_last_day_stay_visible()
    -- five merged items with merged_at 1h..5h ago and one 25h ago: hidden == false for the newest three only
  end
  function TestInfer:test_a_branch_on_another_sorts_after_it()
    local rows = M.infer({ { name = "ui", branch = "agent/ui", sha = "2" }, { name = "api", branch = "agent/api", sha = "1" } },
                         { api = { ui = true } })
    lu.assertEquals({ rows[1].id, rows[2].id, rows[2].stacks_on }, { "api", "ui", "api" })
    lu.assertTrue(rows[1].inferred)
  end
  function TestLinks:test_the_design_table()
    for _, row in ipairs({
      { "feat-23", "feat-23-csv-export", true }, { "feat-23", "feat-23", true }, { "def-109", "x-def-109", true },
      { "#23", "feat-23-csv-export", true }, { "#2", "feat-23", false }, { "feat-23", "feat-230-bulk", false },
      { "feat-23", "myfeat-23", false }, { "feat-5", "feat-005-fix", false },
      { "csv-export", "csv-export", true }, { "csv-export", "csv-export-2", false },
    }) do
      lu.assertEquals(M.links(row[1], row[2]), row[3], row[1] .. " " .. row[2])
    end
  end
  -- tests/fixtures/ticket-tokens.txt, written in this step (Task 13's Python test reads it too):
  --
  --   feat-23-csv-export feat-23
  --   feat-23-def-41-fix feat-23 def-41
  --   x-def-109 def-109
  --   phase-2-tests phase-2
  --   abc-123 abc-123
  --   myfeat-23 myfeat-23
  --   feat-005-fix feat-005
  --   default-ui -
  --   deps-gems -
  --   v2-api -
  --   (v2-api has no token pair: v2 mixes letters and digits)
  function TestLinks:test_tickets_from_the_shared_cases()
    -- one line per case in tests/fixtures/ticket-tokens.txt: "<name> <token> <token> ..." or "<name> -";
    -- Task 13's Python test reads the same file for labels.TICKET
    for line in io.lines(H.root .. "/tests/fixtures/ticket-tokens.txt") do
      local name, rest = line:match("^(%S+)%s+(.+)$")
      local want = {}
      if rest ~= "-" then for t in rest:gmatch("%S+") do want[#want + 1] = t end end
      lu.assertEquals(M.tickets(name), want, name)
    end
  end
  function TestAutoLink:test_one_match_links_two_match_none_explicit_wins()
    local items = queue({ "feat-23", "def-41", "#7" }, { ["#7"] = { agent = "mine" } }).items
    M.auto_link(items, { { name = "feat-23-csv" }, { name = "def-41-a" }, { name = "def-41-b" }, { name = "x-7" } })
    lu.assertEquals({ items[1].agent, items[2].agent, items[3].agent }, { "feat-23-csv", nil, "mine" })
    lu.assertEquals(items[2].matches, { "def-41-a", "def-41-b" })
  end
  function TestDerive:test_finished_rows_and_epics()
    local q = queue({ "a", "b", "c" }, { a = { status = "Done.", epic = "csv" }, b = { epic = "csv", after = { "a" } },
                                       c = { status = "in review" } })
    local items = M.derive(q.items, { merged = {}, deployed = {}, open = {}, worktree = {}, rex = {} }, 0)
    lu.assertEquals(states(items), { a = "finished", b = "next", c = "queued" })   -- b's wait on a is met
    lu.assertEquals(M.epics(items), { csv = false })
    lu.assertTrue(M.finished("done 2026-12-07")); lu.assertFalse(M.finished("undone")); lu.assertFalse(M.finished(""))
  end
  ```

  Fill the three commented tests with assertions in the same style; each comment names the expected
  result.
- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_lua_units.py`. Expected: FAIL (module not found).
- [ ] **Step 3: Implement.** Rules the signatures do not determine:
  - `derive_id`: a leading `^%s*(%a+)%-(%d+)` gives `<letters>-<digits>` lowercased. Otherwise lowercase
    the title, turn each run of bytes outside `[a-z0-9]` into one `-`, trim dashes, cut to 30 bytes, use
    `item` when empty. Then append `-2`, `-3`, ... until not in `taken`.
  - `tickets`: split the name on `-`; a token of letters followed at once by a token of digits is a pair.
  - `links`: an id `<letters>-<digits>` links when it is in `tickets(name)`; an id `#<n>` links when some
    pair's digits equal `n` as written; any other id links only to a name equal to it. Ids compare
    lowercased; digits compare as written (`feat-5` is not `feat-005`).
  - `--at` and `order` clamp `n` to `1..count`.
  - State, first match wins: `deployed` (fact, or hand-marked); `merged` (fact or `merged_sha`); `done`
    (hand-marked); the agent's Rex state when `facts.rex` has one (`working`, `blocked`, `idle`), else
    `open` when its session is open; `closed` (its worktree exists, no open session); `waiting` (an
    `after` item is not merged, done or deployed); `next` (the lowest-order item still unmatched);
    `queued`.
  - `hidden`: a merged, done or deployed item is hidden unless it is one of the 3 most recent by
    `merged_at or done_at` and that time is under 24 h old. An item that is merged but not deployed, while a deploy rule is
    configured (`facts.deploy_tracked`), is never hidden by age.
  - `row`: `<order or "-">  <id>  <title><tags>  <agent or "-">  <state><hint>`, fields joined by two
    spaces; `<tags>` is `" " .. tags` when the item has any (Task 11); `<hint>` is `"  -> waits for y"`,
    `"  -> stacks on x"` or `"  (inferred)"`.
  - `notes(items, source_name)`: the plain list's note lines, printed after the rows and before the
    suggestions: `<id> matches 2 agents; queue link one` for an item with two or more `matches`, and, with
    a `roadmap-file` source, `<id> merged; mark it done in ROADMAP.md` for an open row whose branch is merged
    (the file name from the source). The design words them this way (seam 1, seam 4).
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_lua_units.py`. Expected: PASS (both runs).
- [ ] **Step 5: Commit** `git add agent_panel/lua/agent_session/queue_model.lua tests/lua/test_queue_model.lua tests/lua/helper.lua tests/fixtures/ticket-tokens.txt`
  with message `Fleet queue: the pure model (ids, linking, order, suggestions, derived state)`.

### Task 5: `agent-session queue`: storage, the write commands, the list

**Files:**
- Create: `agent_panel/lua/agent_session/queue.lua`
- Modify: `agent_panel/lua/agent-session.lua:21-29` (usage line), `:36-84` (`COMMANDS.queue`)
- Modify: `bin/agent-session:4-11` (header), `bin/agent-session-inbox:55-63` (usage heredoc)
- Modify: `tests/test_outcomes.py:455-462` (the `USAGE` constant gains the new line)
- Merge note: `agent/your-turn` (not merged at `dcea7e3`) adds an `agent-session todo ...` line after
  `agent-session panel [name]` in the same five places. Whichever lands second puts `queue` after `todo`.
- Test: `tests/test_queue.py` (new), `tests/queuehelp.py` (new, shared helpers)

**Interfaces:**
- Consumes: Task 4's `queue_model`; `rex.json.decode` (as `rexids.lua:220` uses it).
- Produces:
  - `queue.queue(args, cfg, usage) -> exit code`: the dispatcher for `args.argv[2]`.
  - `queue.load(cfg) -> q, exists` and `queue.save(cfg, q)`; `queue.with_lock(cfg, fn)`.
  - `queue.path(cfg, name) -> string` for `$STATE/<name>`.
  - `queue --json` version 1, an object with keys in this order: `version`, `now`, `exists`,
    `setup_done`, `config` (`nudge`, `low`, `deploy_mode`, `merge_check`, `merge_target`), `source`,
    `items`, `epics`, `suggestions`, `providers`, `stale_refs`. In this task `source` is null,
    `providers` is `[]`, `epics` is `{}` (an object: epic name to done), and each item has `id, key,
    title, order, agent, matches, branch, after, status, finished, epic, description, done_in, state,
    open, merged, deployed, waiting, next, inferred, stacks_on, merged_at, hidden, meta`. `matches` is
    `[]` unless two or more agents match; `status`, `epic`, `description` and `done_in` are null unless
    a source gives them (Task 10).
- Test inventory: `test_usage_text_and_exit_code`, `test_usage_outside_a_repo`
  (`tests/test_outcomes.py:467-478`) and `tests/test_settings.py:231`: keep, they read the changed
  `USAGE` constant. `test_inbox_usage_text_matches_the_lua_usage` (`tests/test_agent_session.py:728-735`):
  keep, it passes once the heredoc has the line too.

- [ ] **Step 1: Write the failing tests** in `tests/test_queue.py`. Shared helpers, in a new
  `tests/queuehelp.py` that every queue test module imports:
  - `q(world, *args, env=None)` runs `[SESSION, "queue", *args]` in `world.repo` with `env or world.env`.
  - `qjson(world, env=None)` runs `queue --json`, asserts exit 0 and empty stderr, returns the parsed JSON.
  - `conf(world, text="")` writes `.agent-session/config` as `"DEPLOY_MODE=manual\n" + text`.
  - `state_file(world, name)` is `world.state / "agent-session" / "proj" / name`.
  - `wait_for(fn, seconds)` polls `fn` every 0.1 s and fails the test if it is still false at the limit.
  - An autouse fixture `setup_done` calls `conf(world)`, so Task 12's first-use notice never reaches
    these tests' stderr. (`.agent-session/` is git-ignored in the world, `tests/test_outcomes.py:79`.)

  ```python
  def test_empty_queue_lists_the_command_and_writes_nothing(world):
      assert qjson(world)["exists"] is False
      assert not (world.state / "agent-session" / "proj").exists()      # a read makes no directory
      r = q(world)
      assert (r.returncode, r.stdout) == (0, 'queue is empty; add work with: agent-session queue add "<title>"\n')

  def test_add_order_link_after_done_rm(world):
      assert q(world, "add", "Fix login", "--id", "def-128").stdout == "Added def-128 at 1.\n"
      assert q(world, "add", "FEAT-255 : Queue panel").stdout == "Added feat-255 at 2.\n"
      assert q(world, "add", "Urgent", "--at", "1").stdout == "Added urgent at 1.\n"
      assert q(world, "order", "feat-255", "1").stdout == "Moved feat-255 to 1.\n"
      assert q(world, "link", "def-128", "a1").stdout == "Linked def-128 to agent a1.\n"
      assert q(world, "after", "def-128", "urgent").stdout == "def-128 now waits for urgent.\n"
      assert [(i["order"], i["id"], i["agent"], i["after"]) for i in qjson(world)["items"]] == [
          (1, "feat-255", None, []), (2, "urgent", None, []), (3, "def-128", "a1", ["urgent"])]
      assert q(world, "done", "urgent", "--deployed").stdout == "Marked urgent done and deployed.\n"
      assert q(world, "rm", "feat-255").stdout == "Removed feat-255.\n"
      assert q(world).stdout.splitlines() == [
          "1  urgent  Urgent  -  deployed",
          "2  def-128  Fix login  a1  next"]              # no agent a1 exists yet, so it is unstarted

  def test_refusals_are_one_line(world):
      for args, msg in ((("order", "nope", "1"), "no queue item 'nope'"),
                        (("add",), None), (("bogus",), None), (("order", "x", "two"), None)):
          r = q(world, *args)
          assert r.returncode == 1
          assert (r.stderr == f"agent-session: {msg}\n") if msg else r.stdout.startswith("agent-session queue [--json]\n")

  def test_queue_file_is_valid_json_written_atomically(world):
      q(world, "add", 'Quote " and \\ slash')
      data = json.loads((world.state / "agent-session" / "proj" / "queue.json").read_text())
      assert data["items"][0]["title"] == 'Quote " and \\ slash'
      assert list((world.state / "agent-session" / "proj").glob("queue.json.tmp.*")) == []

  def test_broken_queue_file_is_one_line_not_a_trace(world):
      d = world.state / "agent-session" / "proj"; d.mkdir(parents=True); (d / "queue.json").write_text("{nope")
      r = q(world, "--json")
      assert r.returncode == 1 and r.stdout == ""
      assert r.stderr == f"agent-session: {d / 'queue.json'} is not valid JSON; fix or remove it\n"

  def test_concurrent_adds_keep_both(world):
      ps = [subprocess.Popen([str(SESSION), "queue", "add", f"T{i}", "--id", f"t{i}"], cwd=world.repo, env=world.env)
            for i in range(4)]
      assert [p.wait(30) for p in ps] == [0, 0, 0, 0]
      assert sorted(i["id"] for i in qjson(world)["items"]) == ["t0", "t1", "t2", "t3"]
      assert sorted(i["order"] for i in qjson(world)["items"]) == [1, 2, 3, 4]

  def test_json_shape(world):
      q(world, "add", "One")
      data = qjson(world)
      assert list(data) == ["version", "now", "exists", "setup_done", "config", "source", "items", "epics",
                            "suggestions", "providers", "stale_refs"]
      assert data["items"][0]["matches"] == [] and data["items"][0]["finished"] is False
      assert data["config"] == {"nudge": True, "low": 1, "deploy_mode": "manual", "merge_check": "git",
                                "merge_target": "local"}
  ```

- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_queue.py`. Expected: FAIL (usage printed for
  `queue`).
- [ ] **Step 3: Implement.**
  - `QUEUE_USAGE` (printed to stdout, exit 1, for `queue help`, an unknown subcommand or bad arguments):

    ```
    agent-session queue [--json]
    agent-session queue add "<title>" [--id <id>] [--agent <name>] [--after <id>] [--at <N>]
    agent-session queue order <id> <N>
    agent-session queue link <id> <agent>
    agent-session queue after <id> <other>
    agent-session queue done <id> [--deployed]
    agent-session queue rm <id>
    agent-session queue suggest <add|order|link|after|done> <args as for that command>
    agent-session queue suggestions
    agent-session queue apply <sid>
    agent-session queue reject <sid>
    agent-session queue setup [--deploy-ref <ref> | --deploy-tag <glob> | --manual] [--merge-check git|gh|manual] [--source "<source>" | --source local] [--meta "<providers>"]
    agent-session queue sync
    ```

  - Every write command runs inside `with_lock`: `mkdir -p cfg.state`, then `mkdir <state>/queue.lock`
    and write `os.time()` into `<lock>/at`; then load, change, `save`, remove the lock. If the `mkdir`
    fails, retry every 0.1 s for 3 s. A lock whose `at` is over 10 s old, or still has no `at` when the
    retries run out, is removed and retaken. A read takes no lock. (Lua has no `stat`; the time is in
    the file so the check is exact on any platform. `todo.lua` on `agent/your-turn` uses a lock of the
    same shape aged by the directory's mtime; sharing one helper is left until both are on master.)
  - `save` writes `queue_model.encode(q)` with `util.write_atomic`.
  - `load` returns an empty queue and `exists = false` when the file is missing. It dies with the
    message in the test when `rex.json.decode` fails or the result has no `items` list.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_queue.py tests/test_outcomes.py tests/test_agent_session.py tests/test_settings.py`.
  Expected: PASS.
- [ ] **Step 5: Commit** `git add agent_panel/lua bin/agent-session bin/agent-session-inbox tests/test_queue.py tests/test_outcomes.py`
  with message `Fleet queue: agent-session queue with storage, write commands and the list`.

### Task 6: Live state from git and Rex, and the git fallback

**Files:**
- Modify: `agent_panel/lua/agent_session/queue.lua`
- Modify: `agent_panel/lua/agent_session/ships.lua:49-61` (export the status reader)
- Test: `tests/test_queue_state.py` (new)

**Interfaces:**
- Consumes: `inspect.agent_names` (`inspect.lua:29-35`), `rexids.sessions`, `rexids.agent_sid`
  (`rexids.lua:15-19`, `:156-164`), `cfg.merge_target`, `cfg.base`, `cfg.deploy_ref`,
  `cfg.deploy_tag_pattern`.
- Produces:
  - `ships.program_status(sid, block, attached)`: the existing local function (`ships.lua:49-61`),
    exported unchanged (`M.program_status = program_status`). The queue uses only its first return
    value, the root record, so it works the same after `agent/your-turn` adds a third (`dcea7e3`,
    provisional). `__ships` output must stay byte for byte (`tests/test_ships.py` is the check).
  - `queue.facts(cfg, items, opts) -> facts, agents`: `opts.rex_state` true reads each linked open
    agent's Rex state (plain list only). `agents` is a list of `{ name, open, branch, sha }`, one per
    agent worktree `inspect.agent_names` lists, open or not, with the branch it has checked out. It is
    used inside Lua only (auto-link, inferred rows, Task 17's stale list) and is not printed.
  - `queue.view(cfg, opts) -> model`: load, auto-link, facts, derive, inferred rows. Both the list and
    `--json` print from it. Task 9 adds the source to it.
  - `queue.seen(cfg)` and `queue.save_seen(cfg, seen)` (writes only when the table changed).
  - `--json`: inferred rows appear in `items`
    after the queued ones with `inferred = true`, `order = null`, `title` the branch name.

- [ ] **Step 1: Write the failing tests** (they use `new(world, name)` and `git` from
  `tests/test_outcomes.py:30-33`, `:116-119`; `commit(world, name)` adds one commit in that worktree;
  `merge(world, name)` fast-forwards `trunk` to `agent/<name>` in the main checkout;
  `stack(world, name, on)` runs `git reset -q --hard agent/<on>` in `<name>`'s worktree and adds one
  commit, since `new` always branches from `origin/<base>`):

  ```python
  def test_fresh_branch_is_not_merged(world):
      new(world, "a1"); q(world, "add", "One", "--agent", "a1")
      item = qjson(world)["items"][0]
      assert (item["state"], item["merged"], item["open"]) == ("open", False, True)

  def test_merged_follows_the_local_base(world):
      new(world, "a1"); q(world, "add", "One", "--agent", "a1"); commit(world, "a1")
      assert qjson(world)["items"][0]["merged"] is False
      merge(world, "a1")
      item = qjson(world)["items"][0]
      assert (item["state"], item["merged"]) == ("merged", True) and item["merged_at"]

  def test_merged_follows_origin_with_merge_target_origin(world):
      conf(world, "MERGE_TARGET=origin\n")
      new(world, "a1"); q(world, "add", "One", "--agent", "a1"); commit(world, "a1"); merge(world, "a1")
      assert qjson(world)["items"][0]["merged"] is False      # only the local base has it
      git(world.repo, "push", "-q", "origin", "trunk")
      assert qjson(world)["items"][0]["merged"] is True

  def test_merged_survives_the_branch_being_deleted(world):
      new(world, "a1"); q(world, "add", "One", "--agent", "a1"); commit(world, "a1"); qjson(world)
      merge(world, "a1"); git(world.repo, "worktree", "remove", "--force", str(world.wt("a1")))
      git(world.repo, "branch", "-D", "agent/a1")
      assert qjson(world)["items"][0]["state"] == "merged"     # from the recorded tip

  def test_deployed_by_ref_or_tag(world):
      # DEPLOY_REF=production: merged item is "merged" until `git branch -f production trunk`, then "deployed".
      # DEPLOY_TAG_PATTERN=v*: "deployed" once `git tag v1 trunk` exists. Both set: either one counts.

  def test_auto_link_by_name_and_explicit_link_wins(world):
      new(world, "def-127-loop"); new(world, "other"); new(world, "feat-9-a"); new(world, "feat-9-b")
      q(world, "add", "DEF-127 : Loop"); q(world, "add", "Two", "--id", "two", "--agent", "other")
      q(world, "add", "FEAT-9 : Twice")
      items = [i for i in qjson(world)["items"] if not i["inferred"]]
      assert [(i["id"], i["agent"], i["matches"]) for i in items] == [
          ("def-127", "def-127-loop", []), ("two", "other", []), ("feat-9", None, ["feat-9-a", "feat-9-b"])]
      assert "feat-9 matches 2 agents; queue link one" in q(world).stdout

  def test_a_closed_agent_still_links_and_its_checked_out_branch_counts(world, rex_server):
      git(world.repo, "push", "-q", "origin", "trunk:topic")    # `new --branch` checks out an existing branch
      new(world, "feat-3-x", "--branch", "topic"); q(world, "add", "FEAT-3 : Topic")
      rex_server.kill_all()                                      # its session is gone; the worktree stays
      item = qjson(world)["items"][0]
      assert (item["agent"], item["branch"], item["open"]) == ("feat-3-x", "topic", False)

  def test_unlinked_agents_are_inferred_rows_in_ancestry_order(world):
      new(world, "api"); commit(world, "api"); new(world, "ui"); stack(world, "ui", "api")
      rows = [i for i in qjson(world)["items"] if i["inferred"]]
      assert [(r["id"], r["stacks_on"]) for r in rows] == [("api", None), ("ui", "api")]
      assert "  -> stacks on api" in q(world).stdout and "(inferred)" in q(world).stdout

  def test_controller_and_main_checkout_are_never_rows(world):
      controller(world); new(world, "a1")
      assert [i["id"] for i in qjson(world)["items"]] == ["a1"]
      assert "agents" not in qjson(world)                # the panel has its own roster (panel-rex Phase 1)

  def test_json_read_never_rewrites_queue_json(world):
      new(world, "a1"); q(world, "add", "One", "--agent", "a1")
      f = world.state / "agent-session" / "proj" / "queue.json"
      before = (f.stat().st_ino, f.read_bytes())
      commit(world, "a1"); qjson(world); qjson(world)
      assert (f.stat().st_ino, f.read_bytes()) == before
      assert json.loads((f.parent / "queue-seen.json").read_text())["items"]["one"]["sha"] == git(world.wt("a1"), "rev-parse", "HEAD")

  def test_json_read_changes_nothing_in_rex(world):
      controller(world); new(world, "a1"); time.sleep(1)
      before = snapshot(world); qjson(world); assert snapshot(world) == before   # tests/test_ships.py:69

  def test_stale_refs_reminder(world):
      conf(world, "MERGE_TARGET=origin\n"); git(world.repo, "fetch", "-q"); q(world, "add", "One")
      assert "git fetch" not in q(world).stdout
      old = time.time() - 2 * 86400; os.utime(world.repo / ".git" / "FETCH_HEAD", (old, old))
      assert q(world).stdout.splitlines()[-1] == "refs may be stale (last fetch over a day ago); run: git fetch"
      assert qjson(world)["stale_refs"] is True
  ```

  Write `test_deployed_by_ref_or_tag` out in the same style.
- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_queue_state.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** One `git worktree list --porcelain` gives every agent's branch and tip.
  - Item branch: `item.branch`, else the linked worktree's checked-out branch from
    `git worktree list --porcelain` (`agent/<agent>` unless `new --branch` was used, `worktree.lua:240-249`),
    else `agent/<agent>` when the worktree is gone.
  - Target: `origin/<base>` when `cfg.merge_target == "origin"`, else `cfg.base` (`worktree.lua:594`).
  - Live branch merged: the branch exists, has work of its own (`util.branch_work(root, branch) -> sha,
    worked`: a reflog subject starting `commit` or `cherry-pick`, and a tip that is not an ancestor of the
    oldest reflog entry's SHA), and `merge-base --is-ancestor <branch> <target>`.
  - Recorded tip: on each read, set `seen[key].sha` to the branch tip and recompute `seen[key].moved` from
    the work rule while the branch exists (not latched). With the branch gone: merged when `moved` and the
    recorded SHA is an ancestor of the target.
  - `merged_at` is set in `seen` the first time a read derives merged.
  - Deployed: the landed SHA (`merged_sha`, else the recorded tip) is an ancestor of `DEPLOY_REF`, or
    `git tag --list <pattern> --contains <sha>` prints a tag, or the item is hand-marked.
  - Stacking: for each unlinked agent tip, `git for-each-ref --contains <sha> --format=%(refname:short) refs/heads/`
    gives the branches on top of it.
  - Stale refs: `find <util.git_dir(cfg.root)>/FETCH_HEAD -mmin +1440` prints the path
    (`util.git_dir`, `util.lua:214-221`), and the repo uses `MERGE_TARGET=origin`, `DEPLOY_REF` or
    `DEPLOY_TAG_PATTERN`. ASSUMPTION: `git fetch` writes `FETCH_HEAD` even when nothing is new; the
    test's first assertion checks it.
  - No `session.attach` anywhere on the `--json` path.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_queue_state.py tests/test_queue.py tests/test_ships.py`.
  Expected: PASS.
- [ ] **Step 5: Commit** `git add agent_panel/lua/agent_session tests/test_queue_state.py` with message
  `Fleet queue: merged, deployed and stacking from git; open agents from Rex`.

### Task 7: `agent-session done` marks linked items merged

**Files:**
- Modify: `agent_panel/lua/agent_session/worktree.lua:593-602`
- Modify: `agent_panel/lua/agent_session/queue.lua`
- Test: `tests/test_queue_state.py`

**Interfaces:**
- Produces: `queue.mark_merged(cfg, agent, sha)`: under the queue lock, sets `merged_sha = sha` on every
  item linked to `agent`: explicitly, or by `queue_model.auto_link` (Task 4) when it has no explicit link.
  With a source (Tasks 9 and 10), the items are the source's current read (the cache, or the roadmap file)
  and a missing overlay entry is created. Does nothing when there is no queue, no source and no such item.
  Prints nothing.
- Contract of the code it touches, preserved: `done` prints exactly the lines it prints today, in the
  same order, and returns the same exit code (`worktree.lua:593-606`). A failure in `mark_merged` is
  swallowed (`pcall`), with no warning.
- Test inventory: every existing `done` test (`tests/test_done_hardening.py`, the `done` tests in
  `tests/test_outcomes.py`): keep, unchanged.

- [ ] **Step 1: Write the failing tests:**

  ```python
  def test_done_marks_the_linked_item_merged(world):
      new(world, "a1"); q(world, "add", "One", "--agent", "a1"); commit(world, "a1")
      sha = git(world.wt("a1"), "rev-parse", "HEAD"); merge(world, "a1")
      r = world.session("done", "a1")
      assert r.stdout.splitlines()[-1] == "== Deleted merged branch agent/a1" and r.stderr == ""
      f = world.state / "agent-session" / "proj" / "queue.json"
      assert json.loads(f.read_text())["items"][0]["merged_sha"] == sha
      assert qjson(world)["items"][0]["state"] == "merged"

  def test_done_with_no_queue_or_a_broken_one_is_unchanged(world):
      new(world, "a1"); r = world.session("done", "a1")
      assert r.returncode == 0 and not (world.state / "agent-session" / "proj" / "queue.json").exists()
      new(world, "a2"); f = state_file(world, "queue.json"); f.parent.mkdir(parents=True, exist_ok=True); f.write_text("{nope")
      r = world.session("done", "a2")
      assert (r.returncode, r.stderr) == (0, "")
  ```

- [ ] **Step 2: Run** them. Expected: FAIL (`merged_sha` is null).
- [ ] **Step 3: Implement.** Read the tip with `util.branch_work` before `branch -D`; after the
  `merged` branch of `worktree.lua:597-598`, call `pcall(queue.mark_merged, cfg, name, tip)` only when the
  branch has work of its own (Decisions, "Merged by ancestry"). Require
  `queue` inside that call, not at the top of `worktree.lua`.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_queue_state.py tests/test_done_hardening.py tests/test_outcomes.py -k "done or queue"`.
  Expected: PASS.
- [ ] **Step 5: Commit** with message `done: mark the agent's queue items merged, silently`.

### Task 8: Suggestions

**Files:**
- Modify: `agent_panel/lua/agent_session/queue.lua`
- Test: `tests/test_queue.py`

**Interfaces:**
- Consumes: `queue_model.suggest`, `apply`, `reject`, `suggestion_text` (Task 4).
- Produces: `queue suggest`, `queue suggestions`, `queue apply`, `queue reject`; `--json` `suggestions`
  as `[{sid, op, id, title, order, agent, other, text}]`; suggestion lines at the end of the plain list.

- [ ] **Step 1: Write the failing tests:**

  ```python
  def test_suggestions_change_nothing_until_applied(world):
      q(world, "add", "One", "--id", "one")
      assert q(world, "suggest", "add", "Two", "--id", "two", "--at", "1").stdout == 'Suggested s1: add "Two"\n'
      assert q(world, "suggest", "link", "one", "a1").stdout == "Suggested s2: link one a1\n"
      assert [i["id"] for i in qjson(world)["items"]] == ["one"]
      assert q(world).stdout.splitlines()[-2:] == ['?  s1  add "Two"', "?  s2  link one a1"]
      assert q(world, "suggestions").stdout == 's1  add "Two"\ns2  link one a1\n'
      assert q(world, "apply", "s1").stdout == 'Applied s1: add "Two"\n'
      assert q(world, "reject", "s2").stdout == "Rejected s2.\n"
      data = qjson(world)
      assert [(i["order"], i["id"]) for i in data["items"]] == [(1, "two"), (2, "one")] and data["suggestions"] == []

  def test_apply_fails_loudly_and_drops_the_suggestion(world):
      q(world, "add", "One", "--id", "def-128"); q(world, "suggest", "done", "def-128"); q(world, "rm", "def-128")
      r = q(world, "apply", "s1")
      assert (r.returncode, r.stderr) == (1, "agent-session: item def-128 no longer exists\n")
      assert qjson(world)["suggestions"] == []
      assert q(world, "apply", "s9").stderr == "agent-session: no suggestion 's9'\n"
  ```

- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement** (`suggest` parses its arguments with the
  same parser as the command it names, so a malformed suggestion is refused when made).
  **Step 4: Run** `.venv/bin/pytest -q tests/test_queue.py`. Expected: PASS.
- [ ] **Step 5: Commit** with message `Fleet queue: suggestions (suggest, list, apply, reject)`.

### Task 9: The `gh-project` source and the detached refresh

**Files:**
- Create: `agent_panel/lua/agent_session/queue_source.lua`
- Modify: `agent_panel/lua/agent_session/queue.lua` (view uses the source; `sync`; refusals)
- Modify: `agent_panel/lua/agent_session/util.lua:113-125` (pass `timed_out` through, if
  `EXEC_TIMEOUT`)
- Test: `tests/test_queue_source.py` (new), `tests/lua/test_queue_model.lua` (`TestFromSource`)

**Interfaces:**
- Consumes: Task 1's `DETACH` and `EXEC_TIMEOUT`; Task 2's `GRAPHQL_QUERY`, fixtures and `fakegh`;
  `cfg.queue_source` (Task 3); `queue_model.from_source` (Task 4).
- Produces:
  - `queue_source.bounded(argv, seconds) -> result`: `util.run` shape plus `timed_out`.
  - `queue_source.fetch_project(cfg, owner, number) -> cards | nil, err`: every page, each `gh` call
    bounded at 4 s, at most 20 pages; any failed, timed-out or unparsable page returns `nil, err`.
  - `queue_source.refresh(cfg, opts) -> report`: takes `queue-refresh.lock`, writes
    `queue-refresh.json.attempted_at`, fetches, writes `queue-source.json` only on full success, records
    errors, releases the lock. `report = { source = { cards = n } | { error = msg }, ... }`.
  - `queue_source.kick(cfg, now)`: starts `<bin_dir>/agent-session queue __refresh` detached (Task 1's
    mechanism) when a refresh is due: the cache is missing or 60 s old, the last attempt is 60 s old, and
    no live lock exists.
  - `queue_source.cache(cfg) -> { cards, fetched_at, age, stale, error } | nil`.
  - Hidden subcommand `queue __refresh` (not in usage), and `queue sync`.
  - `--json` `source`, one shape for both types: `{type, spec, name, project, filter, file, heading,
    fetched_at, age, stale, error, warnings}`. Here `type` is `"gh-project"`, `name` is
    `"GitHub Project acme/7"`, `file` and `heading` are null and `warnings` is `[]`; Task 10 fills the
    others for `roadmap-file`. Up next's title is built from `name`, `age`, `stale` and `error` (Task 15).
  - Card ids: a card whose content is an `Issue` or a `PullRequest` gets `#<number>`, unless its title
    starts with a ticket key, which wins; a draft card keeps `derive_id` (design seam 1, "Issue cards get
    `#<number>` ids").

- [ ] **Step 1: Write the failing tests.** `source(world, extra="")` calls
  `conf(world, "QUEUE_SOURCE=gh-project acme/7 List=Focus\n" + extra)`; `CARDS` is three Focus
  cards (`DEF-127 : Loop`, `FEAT-255 : Panel`, `Loose card`), one Backlog card and one archived
  Focus card, in that board order; `two_pages(cards)` splits a card list into two `fakegh.page`s joined by cursor
  `"c1"`; `backdate(world, name, key, seconds)` rewrites one timestamp in a state file, and
  `backdate_both(world, seconds)` does it for the source cache and the last attempt.

  ```python
  def test_sync_reads_all_pages_in_board_order(world):
      source(world); fakegh.install(world, pages=two_pages(CARDS))
      r = q(world, "sync")
      assert (r.returncode, r.stdout) == (0, "source: 3 cards from gh-project acme/7\n")
      assert [(i["order"], i["id"], i["title"]) for i in qjson(world)["items"]] == [
          (1, "def-127", "DEF-127 : Loop"), (2, "feat-255", "FEAT-255 : Panel"), (3, "loose-card", "Loose card")]
      graphql = [c for c in fakegh.calls(world) if c[:2] == ["api", "graphql"]]
      assert len(graphql) == 2 and "c=c1" in graphql[1]
      assert not any("mutation" in a for c in fakegh.calls(world) for a in c)

  def test_local_order_commands_refuse_with_a_source(world):
      source(world); fakegh.install(world, pages=two_pages(CARDS)); q(world, "sync")
      for args in (("add", "X"), ("order", "def-127", "2"), ("rm", "def-127")):
          r = q(world, *args)
          assert (r.returncode, r.stderr) == (1, "agent-session: this repo's order comes from gh-project acme/7; change it there\n")
      assert q(world, "link", "def-127", "a1").returncode == 0
      assert q(world, "done", "feat-255").returncode == 0

  def test_read_answers_from_cache_and_refreshes_in_the_background(world):
      source(world); fakegh.install(world, pages=two_pages(CARDS)); q(world, "sync")
      fakegh.install(world, pages=two_pages(CARDS[:1])); backdate(world, "queue-source.json", "fetched_at", 61)
      backdate(world, "queue-refresh.json", "attempted_at", 61)
      assert len(qjson(world)["items"]) == 3                   # the old cache, at once
      wait_for(lambda: len(qjson(world)["items"]) == 1, 10)    # the refresh landed on its own

  def test_fresh_cache_starts_no_refresh(world):
      source(world); fakegh.install(world, pages=two_pages(CARDS)); q(world, "sync"); n = len(fakegh.calls(world))
      for _ in range(3): qjson(world)
      time.sleep(1); assert len(fakegh.calls(world)) == n

  def test_hung_gh_never_delays_queue_json(world):
      source(world); fakegh.install(world, pages=two_pages(CARDS)); q(world, "sync")
      fakegh.install(world, pages=two_pages(CARDS), delay=30); backdate_both(world, 300)
      t = time.monotonic(); data = qjson(world)
      assert time.monotonic() - t < 3 and len(data["items"]) == 3
      assert data["source"]["stale"] is True
      assert q(world).stdout.splitlines()[0] == "source: stale, 5 min old"
      wait_for(lambda: "timed out" in json.loads(state_file(world, "queue-refresh.json").read_text())["errors"]["source"], 15)

  def test_partial_pages_write_nothing(world):
      source(world); fakegh.install(world, pages=two_pages(CARDS)); q(world, "sync")
      before = state_file(world, "queue-source.json").read_bytes()
      fakegh.install(world, pages=two_pages(CARDS), fail_page=1)
      r = q(world, "sync")
      assert r.returncode == 1 and r.stderr.startswith("agent-session: source: ")
      assert state_file(world, "queue-source.json").read_bytes() == before
      assert len(qjson(world)["items"]) == 3                   # a failed read is not cards leaving

  def test_stale_lock_is_retaken(world):
      source(world); fakegh.install(world, pages=two_pages(CARDS))
      lock = state_file(world, "queue-refresh.lock"); lock.mkdir(parents=True)
      (lock / "at").write_text(str(int(time.time())))
      assert q(world, "sync").stderr == "agent-session: a refresh is already running\n"
      (lock / "at").write_text(str(int(time.time()) - 121))
      assert q(world, "sync").returncode == 0 and not lock.exists()

  def test_no_gh_and_no_cache_says_why(world):
      source(world); env = no_gh_env(world)   # PATH: the rex shim dir, then tool_links(...) (tests/test_outcomes.py:54-63)
      assert shutil.which("gh", path=env["PATH"]) is None
      data = qjson(world, env=env)
      assert data["items"] == [] and data["source"]["error"] == "gh not found"
      assert q(world, env=env).stdout.splitlines()[0] == "source: gh-project acme/7 unavailable (gh not found)"

  def test_retitled_card_keeps_its_link(world):
      source(world); fakegh.install(world, pages=two_pages(CARDS)); q(world, "sync"); q(world, "link", "def-127", "a1")
      renamed = [fakegh.card(CARDS[0]["id"], "DEF-127 : Renamed loop", fields={"List": "Focus"}), *CARDS[1:]]
      fakegh.install(world, pages=two_pages(renamed)); q(world, "sync")
      first = qjson(world)["items"][0]
      assert (first["id"], first["title"], first["agent"]) == ("def-127", "DEF-127 : Renamed loop", "a1")

  def test_card_leaving_focus_keeps_its_overlay_for_seven_days(world):
      # link def-127; sync without that card: the item is gone from the list. Sync with it back: agent is still a1.
      # Backdate seen.card_seen_at by 8 days and sync with it back: agent is None.

  def test_departed_card_stays_while_merged_and_not_deployed(world):
      # DEPLOY_REF=production; a linked, merged item whose card leaves still shows "merged";
      # after `git branch -f production trunk` it shows "deployed" and drops out after 24 h (backdate merged_at).
      # A card that leaves with no merge is not in the list.

  def test_apply_of_an_order_suggestion_only_says_where(world):
      source(world); fakegh.install(world, pages=two_pages(CARDS)); q(world, "sync"); q(world, "suggest", "order", "feat-255", "1")
      assert q(world, "apply", "s1").stdout == "move FEAT-255 : Panel in gh-project acme/7\n"
      assert [i["id"] for i in qjson(world)["items"]][0] == "def-127"

  def test_issue_and_pr_cards_get_number_ids_unless_titled_with_a_key(world):
      source(world)
      cards = [fakegh.card("PVTI_test_7", "CSV export", fields={"List": "Focus"}, kind="Issue", number=23),
               fakegh.card("PVTI_test_8", "DEF-41 : Loop", fields={"List": "Focus"}, kind="PullRequest", number=99),
               fakegh.card("PVTI_test_9", "Draft idea", fields={"List": "Focus"})]
      fakegh.install(world, pages=two_pages(cards)); q(world, "sync"); new(world, "feat-23-csv-export")
      items = qjson(world)["items"]
      assert [i["id"] for i in items if not i["inferred"]] == ["#23", "def-41", "draft-idea"]
      assert items[0]["agent"] == "feat-23-csv-export"                     # `#23` follows a word token
  ```

  Write the two commented tests out. Add `TestFromSource` to the Lua suite for duplicate titles
  (`loose-card`, `loose-card-2` in board order) and for the 7-day rule.
- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_queue_source.py`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - First, **inspect one fixture page** (`tests/fixtures/gh/project-page-1.json`) and confirm each field
    the parser reads is where the query says. Add `test_fixture_pages_parse_into_cards` to the Python
    suite: it feeds both fixture pages through `fakegh.install` and asserts ids, titles and `List` values
    come out.
  - Run `gh` by absolute path (`util.which("gh")`); missing gives the error `gh not found`. Variables go
    through `-f`/`-F` arguments, never into the query text.
  - A card's title is its content's `title`. Its fields are a map from field name to the value's `name`,
    `text`, `number`, `date` or `title`. Archived cards are dropped. The filter keeps cards whose
    `fields[field] == value`.
  - `from_source`: items in card order with `order = position`; `key` the card id; `id` from
    `derive_id` over the cards in board order; `agent`, `branch`, `after`, `done`, `deployed`,
    `merged_sha` from the overlay entry with the same key. Reads update `seen[key].title`, `.id` and
    `.card_seen_at` when a card is present. An overlay entry whose card has been absent for more than
    7 days is ignored by reads and removed by the next write command.
  - `link`, `after`, `done` in source mode create or update the overlay entry for that card.
  - `kick` and `__refresh` use Task 1's mechanism, with the refresh's stdin, stdout and stderr on
    `/dev/null`. The launcher path is `args.bin_dir .. "/agent-session"` (`bin/agent-session:148`).
    `kick` looks for `gh` itself first: with none, it starts nothing and the view reports
    `gh not found` at once. Both locks use the `at` file rule of Task 5 (120 s here). If `DETACH = "none"`, there is no `kick`; `queue --json --refresh` runs the refresh
    inline first.
  - Plain list first line in source mode: `source: gh-project acme/7 List=Focus` when fresh;
    `source: stale, <n> min old` (or `<n> h old`) when stale; `source: gh-project acme/7 unavailable
    (<error>)` with no cache.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_queue_source.py tests/test_queue.py tests/test_queue_state.py tests/test_lua_units.py`.
  Expected: PASS.
- [ ] **Step 5: Commit** with message
  `Fleet queue: read the order from a GitHub Project, refreshed outside the read`.

### Task 10: The `roadmap-file` source

Design: "Revision 2026-12-07", seam 4. Needs none of Task 1's answers: the file is local, so there is no
cache, no detached refresh and no stale state.

**Files:**
- Create: `agent_panel/lua/agent_session/roadmap.lua` (a pure parser, plus `read` at the edge)
- Modify: `agent_panel/lua/agent_session/queue.lua` (the view reads the file; refusals; the list's first line)
- Test: `tests/lua/test_roadmap.lua` (new suite), `tests/test_queue_roadmap.py` (new)

**Interfaces:**
- Consumes: `cfg.queue_source` with `type == "roadmap-file"` (Task 3); `queue_model.from_source`, `finished`,
  `epics` (Task 4); the `source` JSON shape (Task 9).
- Produces:
  - `roadmap.parse(text, heading) -> { cards, warnings, error }`. `cards` in table order, each
    `{ key = id, id, title, status, done_in, epic, after = {ids}, description, line }`. `warnings` is a list of
    `{ line, reason }`. `error` is nil or one of `no "<heading>" heading`, `no table under <heading>`,
    `table needs ID and Title`.
  - `roadmap.read(cfg, src) -> { cards, warnings, error, mtime }`: reads `<cfg.root>/<src.path>` (the main
    checkout, never an agent's worktree); `error = "file not found"` when it is missing.
  - `--json` `source` for this type: `type = "roadmap-file"`, `name` the path as written (`"ROADMAP.md"`),
    `file`, `heading`, `fetched_at` the file's mtime, `age` seconds since then, `stale = false`, `error`,
    `warnings`. Items carry `status`, `finished`, `epic`, `description` and `done_in` from the row; `epics`
    is filled from `queue_model.epics`.
  - Refusals (stderr, exit 1): `queue add`, `order`, `rm` and `after`: `this repo's order comes from
    ROADMAP.md; change it there`. `queue done`: `mark it done in ROADMAP.md`. `queue apply` of an `order`
    suggestion prints `move feat-27 in ROADMAP.md` and changes nothing. `queue link` works: the overlay in
    `queue.json` is keyed by item id.

- [ ] **Step 1: Write the failing Lua tests** in `tests/lua/test_roadmap.lua`. `EXAMPLE` is the design's example
  file, copied exactly (`ai-ops/specs/2026-12-04-fleet-queue-design.md`, seam 4, the block under "One table of
  the open work").

  ```lua
  function TestParse:test_the_design_example()
    local r = R.parse(EXAMPLE, "Roadmap")
    lu.assertNil(r.error); lu.assertEquals(r.warnings, {})
    lu.assertEquals(ids(r.cards), { "feat-23", "def-41", "feat-19", "feat-27" })       -- the Done table is never read
    lu.assertEquals({ r.cards[3].status, r.cards[4].after, r.cards[1].epic }, { "done", { "feat-23" }, "csv" })
  end
  function TestParse:test_columns_by_name_any_order_any_case_unknown_skipped()
    local r = R.parse("# Roadmap\n| title | Owner | id |\n|---|---|---|\n| One | me | FEAT-1 |\n", "roadmap")
    lu.assertEquals({ r.cards[1].id, r.cards[1].title }, { "feat-1", "One" })
  end
  function TestParse:test_malformed_rows_are_skipped_and_named()
    local r = R.parse("# Roadmap\n| ID | Title |\n|---|---|\n|  | No id |\n| a-1 | A \\| B |\n| a-1 | Again |\n| b-2 |\n", "Roadmap")
    lu.assertEquals(ids(r.cards), { "a-1" }); lu.assertEquals(r.cards[1].title, "A | B")
    lu.assertEquals(r.warnings, { { line = 4, reason = "no ID" }, { line = 6, reason = "repeats a-1" },
                                  { line = 7, reason = "no Title" } })
  end
  function TestParse:test_errors()
    lu.assertEquals(R.parse("# Plans\n", "Roadmap").error, 'no "Roadmap" heading')
    lu.assertEquals(R.parse("# Roadmap\nprose only\n", "Roadmap").error, "no table under Roadmap")
    lu.assertEquals(R.parse("# Roadmap\n| ID | Name |\n|---|---|\n| a-1 | x |\n", "Roadmap").error, "table needs ID and Title")
  end
  function TestParse:test_section_bounds_and_fences()
    -- a table under a deeper heading inside the section counts; one after the next same-level heading does not;
    -- a "# Roadmap" line or a table inside a ``` fence is never read
    local text = "```\n# Roadmap\n| ID | Title |\n|---|---|\n| x-1 | Fenced |\n```\n## Roadmap\n### Now\n" ..
                 "| ID | Title |\n|---|---|\n| a-1 | A |\n## Later\n| ID | Title |\n|---|---|\n| b-1 | B |\n"
    lu.assertEquals(ids(R.parse(text, "Roadmap").cards), { "a-1" })
  end
  function TestParse:test_numbered_list_when_there_is_no_table()
    local r = R.parse("# Roadmap\n1. FEAT-005: Dark mode\n2. def-9 - Login loop\n3. no id here\n", "Roadmap")
    lu.assertEquals(ids(r.cards), { "feat-005", "def-9" })
    lu.assertEquals({ r.cards[2].title, r.cards[2].status }, { "Login loop", nil })
    lu.assertEquals(r.warnings, { { line = 4, reason = "no ID" } })
  end
  function TestParse:test_after_takes_commas_or_spaces()
    local r = R.parse("# Roadmap\n| ID | Title | After |\n|---|---|---|\n| c-1 | C | a-1, B-2 x-9 |\n", "Roadmap")
    lu.assertEquals(r.cards[1].after, { "a-1", "b-2", "x-9" })        -- unknown ids are dropped later, by derive
  end
  ```

- [ ] **Step 2: Write the failing outcome tests** in `tests/test_queue_roadmap.py` (`queuehelp` from Task 5;
  `roadmap(world, text)` writes `ROADMAP.md` in the main checkout and sets
  `conf(world, "QUEUE_SOURCE=roadmap-file ROADMAP.md\n")`):

  ```python
  def test_the_table_is_the_queue_in_file_order(world):
      roadmap(world, EXAMPLE)
      data = qjson(world)
      assert [(i["order"], i["id"], i["state"]) for i in data["items"] if not i["inferred"]] == [
          (1, "feat-23", "next"), (2, "def-41", "queued"), (3, "feat-19", "finished"), (4, "feat-27", "waiting")]
      assert data["source"]["type"] == "roadmap-file" and data["source"]["name"] == "ROADMAP.md"
      assert data["source"]["stale"] is False and data["epics"] == {"csv": False, "ui": False}
      assert not state_file(world, "queue-source.json").exists()       # no cache for a local file

  def test_every_read_sees_the_file_as_it_is_now(world):
      roadmap(world, "# Roadmap\n| ID | Title | Status |\n|---|---|---|\n| a-1 | A |  |\n")
      assert qjson(world)["items"][0]["finished"] is False
      roadmap(world, "# Roadmap\n| ID | Title | Status |\n|---|---|---|\n| a-1 | A | Done. |\n")
      assert qjson(world)["items"][0]["finished"] is True

  def test_an_edit_on_an_agent_branch_does_not_count(world):
      roadmap(world, EXAMPLE); new(world, "a1")
      (world.wt("a1") / "ROADMAP.md").write_text("# Roadmap\n| ID | Title |\n|---|---|\n| z-1 | Z |\n")
      assert qjson(world)["items"][0]["id"] == "feat-23"

  def test_order_commands_refuse_and_link_survives_a_move(world):
      roadmap(world, EXAMPLE)
      for args in (("add", "X"), ("order", "def-41", "1"), ("rm", "def-41"), ("after", "def-41", "feat-23")):
          r = q(world, *args)
          assert (r.returncode, r.stderr) == (1, "agent-session: this repo's order comes from ROADMAP.md; change it there\n")
      r = q(world, "done", "def-41")
      assert (r.returncode, r.stderr) == (1, "agent-session: mark it done in ROADMAP.md\n")
      assert q(world, "link", "def-41", "a1").returncode == 0
      roadmap(world, EXAMPLE_WITH_DEF_41_FIRST)                           # the row moved up
      first = qjson(world)["items"][0]
      assert (first["id"], first["order"], first["agent"]) == ("def-41", 1, "a1")

  def test_a_merged_open_row_says_mark_it_done(world):
      roadmap(world, EXAMPLE); new(world, "feat-23-csv"); commit(world, "feat-23-csv"); merge(world, "feat-23-csv")
      item = qjson(world)["items"][0]
      assert (item["state"], item["finished"]) == ("merged", False)
      assert "feat-23 merged; mark it done in ROADMAP.md" in q(world).stdout

  def test_problems_are_one_line_and_never_fail_the_read(world):
      conf(world, "QUEUE_SOURCE=roadmap-file ROADMAP.md\n")
      assert qjson(world)["source"]["error"] == "file not found"
      (world.repo / "ROADMAP.md").write_text("# Notes\n")
      assert qjson(world)["source"]["error"] == 'no "Roadmap" heading'
      assert q(world).stdout.splitlines()[0] == 'source: ROADMAP.md, no "Roadmap" heading (agent-session queue setup)'

  def test_skipped_rows_are_named(world):
      roadmap(world, "# Roadmap\n| ID | Title |\n|---|---|\n|  | No id |\n| a-1 | A |\n")
      assert qjson(world)["source"]["warnings"] == [{"line": 4, "reason": "no ID"}]
      assert "ROADMAP.md:4: skipped (no ID)" in q(world).stdout

  def test_a_row_moved_to_the_done_table_leaves_the_list(world):
      roadmap(world, EXAMPLE); new(world, "feat-23-csv"); commit(world, "feat-23-csv"); merge(world, "feat-23-csv")
      moved = EXAMPLE_WITH_FEAT_23_IN_DONE                                  # its row now sits in the Done table
      roadmap(world, moved)
      assert "feat-23" not in [i["id"] for i in qjson(world)["items"] if not i["inferred"]]
      assert "mark it done" not in q(world).stdout

  def test_row_fields_reach_the_json(world):
      roadmap(world, "# Roadmap\n| ID | Title | Status | Done in | Description |\n|---|---|---|---|---|\n"
                     "| a-1 | A | done 2026-12-01 | #312 | Export it. |\n")
      i = qjson(world)["items"][0]
      assert (i["finished"], i["done_in"], i["description"]) == (True, "#312", "Export it.")
  ```

  `EXAMPLE_WITH_DEF_41_FIRST` is `EXAMPLE` with its first two table rows swapped;
  `EXAMPLE_WITH_FEAT_23_IN_DONE` is `EXAMPLE` with the `feat-23` row moved into the Done table as
  `| feat-23 | CSV export | done 2026-12-07 | #9 |`.
- [ ] **Step 3: Run** `.venv/bin/pytest -q tests/test_lua_units.py tests/test_queue_roadmap.py`. Expected: FAIL.
- [ ] **Step 4: Implement.** Rules the signatures and tests leave open:
  - A heading is a line `#{1,6}` then a space; its text is trimmed, trailing `#`s dropped, compared to
    `heading` ignoring case. The section runs to the next heading of the same or a higher level (fewer or
    equal `#`). Lines inside ``` or `~~~` fences are skipped for headings, tables and list items.
  - A table is a `|` line followed by a separator line (cells of `-` with optional `:`). Rows continue
    until a line that doesn't start with `|` (after leading spaces). Cells split on `|` not preceded by
    `\`; `\|` becomes `|`; each cell is trimmed; a leading and a trailing empty cell from the outer pipes
    are dropped. Only the first table in the section is read.
  - A list item is `^%s*%d+%.%s+` then an id `[%a]+%-%d+` or `#%d+`, then `:` or `-` (with spaces), then
    the title. The list is read only when the section has no table.
  - Ids are lowercased and kept as written otherwise (`feat-005` stays `feat-005`). A row with no title
    after its id is skipped with `no Title`.
  - `read`: `util.read`, then `roadmap.parse`; the mtime comes from `stat -f %m` (BSD), else
    `stat -c %Y` (GNU), through `util.run`. `todo.lua` on `agent/your-turn` has the same helper
    (`mtime`, provisional at `dcea7e3`); move it to `util` when both are on master.
  - `queue.view`: with this source, cards come from `roadmap.read` on every call; `from_source` merges the
    overlay by id. A finished row never makes another wait (Task 4). An `After` id not in the table is
    dropped. Task 9's departed-card rule does not apply: an item whose row has left the table is not listed,
    and its overlay entry is kept 7 days (so a row moved out and back keeps its link), then dropped.
  - Plain list first line: `source: ROADMAP.md, edited 2h ago` (the age floored to one unit, `45s`,
    `3m`, `2h`, `4d`, as the panel's `tree.fmt_age` writes it, `tree.py:27`); with an error, `source: ROADMAP.md, <error> (agent-session queue setup)`.
    Each warning follows as `ROADMAP.md:<line>: skipped (<reason>)`. Finished rows list with the state
    word `finished`.
- [ ] **Step 5: Run** `.venv/bin/pytest -q tests/test_lua_units.py tests/test_queue_roadmap.py tests/test_queue.py tests/test_queue_state.py`.
  Expected: PASS (the Lua suite under both runs).
- [ ] **Step 6: Commit** `git add agent_panel/lua/agent_session tests/lua/test_roadmap.lua tests/test_queue_roadmap.py`
  with message `Fleet queue: read the order from a roadmap file's table`.

### Task 11: PR lookups: `MERGE_CHECK=gh` and the metadata providers

**Files:**
- Modify: `agent_panel/lua/agent_session/queue_source.lua`, `queue.lua`, `queue_model.lua` (tags)
- Test: `tests/test_queue_meta.py` (new), `tests/lua/test_queue_model.lua` (`TestTags`)

**Interfaces:**
- Consumes: `cfg.merge_check`, `cfg.queue_meta`, `cfg.queue_meta_project`; Task 2's `PR_FIELDS` and
  `fakegh.pr`.
- Produces:
  - `queue_source.fetch_pr(cfg, branch) -> pr | nil, err`: one bounded
    `gh pr list --head <branch> --state all --limit 5 --json <PR_FIELDS>`; of several PRs, the one whose
    head is the branch's tip wins, then an open one, then a merged one, then the newest.
  - The refresh also: looks up each item branch that needs it (`MERGE_CHECK=gh` or `pr` in
    `QUEUE_META`), only for a branch that exists locally or has a recorded tip in `queue-seen.json`
    (so an unstarted card costs no `gh` call), at most 20 per run, skipping a branch whose cached PR is merged and
    whose head is the branch's tip (live, else recorded), one whose cached PR is merged with another head and
    was checked under an hour ago at the same tip, and one checked under 300 s ago. A reused branch name is
    looked up again on the 300 s rule; fetches `QUEUE_META_PROJECT` when `project` is configured and the source is not `gh-project` (none, or
    `roadmap-file`: the design shares the read only with `gh-project`).
    Results go in `queue-meta.json`.
  - `facts.merged[key]` is also set when `cfg.merge_check == "gh"`, the cached PR is merged and its
    `head_sha` equals the item's recorded tip. The landed SHA for the deploy check is then `merge_sha`.
  - Each `--json` item's `meta`: `{project = {<Field> = value, ...} | null, pr = {number, state, review,
    checks} | null}`; `providers`: `[{name, fetched_at, error}]`.
  - `queue_model.tags(item, cfg_meta) -> string`: `[Defect] PR #42 checks passing, approved`.
  - `queue sync` prints one line per provider: `pr: 2 branches checked`, `project: 23 cards`.

- [ ] **Step 1: Write the failing tests:**

  ```python
  def test_squash_merged_branch_shows_merged(world):
      conf(world, "MERGE_TARGET=origin\nMERGE_CHECK=gh\nDEPLOY_REF=origin/trunk\n")
      new(world, "a1"); q(world, "add", "One", "--agent", "a1"); commit(world, "a1"); qjson(world)
      tip = git(world.wt("a1"), "rev-parse", "HEAD"); squash = squash_onto_origin(world, "a1")
      fakegh.install(world, prs={"agent/a1": [fakegh.pr(414, "MERGED", tip, mergeCommit={"oid": squash})]})
      assert q(world, "sync").stdout == "pr: 1 branches checked\n"
      item = qjson(world)["items"][0]
      assert (item["state"], item["meta"]["pr"]["number"]) == ("deployed", 414)

  def test_old_merged_pr_for_reused_branch_is_ignored(world):
      conf(world, "MERGE_CHECK=gh\n")
      new(world, "a1"); q(world, "add", "One", "--agent", "a1"); commit(world, "a1"); qjson(world)
      fakegh.install(world, prs={"agent/a1": [fakegh.pr(7, "MERGED", "0" * 40)]}); q(world, "sync")
      assert qjson(world)["items"][0]["merged"] is False

  def test_merged_pr_is_final_while_its_head_is_the_tip_and_open_ones_recheck_every_five_minutes(world):
      # after one sync with a MERGED pr whose head is the tip: more syncs, even after a 301 s backdate, make no
      # further `pr list` call for that branch. A new tip on the branch makes it due again.
      # with an OPEN pr: a second sync at once makes none; after backdating fetched_at by 301 s it makes one.

  def test_gh_signed_out_falls_back_to_ancestry_silently(world):
      conf(world, "MERGE_CHECK=gh\n"); new(world, "a1"); q(world, "add", "One", "--agent", "a1")
      commit(world, "a1"); merge(world, "a1")
      r = q(world)                                              # the default fake gh exits 97
      assert r.returncode == 0 and r.stderr == "" and "merged" in r.stdout

  def test_meta_tags_in_list_and_json(world):
      source(world, extra="QUEUE_META=project:Kind,Status pr\n")
      fakegh.install(world, pages=two_pages(CARDS_WITH_KIND), prs={"agent/def-127": [fakegh.pr(
          42, "OPEN", None, reviewDecision="APPROVED", statusCheckRollup=PASSING)]})
      new(world, "def-127"); q(world, "sync")
      item = qjson(world)["items"][0]
      assert item["meta"] == {"project": {"Kind": "Defect", "Status": None},
                              "pr": {"number": 42, "state": "open", "review": "approved", "checks": "passing"}}
      assert q(world).stdout.splitlines()[1].startswith(
          "1  def-127  DEF-127 : Loop [Defect] PR #42 checks passing, approved  def-127  ")   # the state word is Rex's
      assert item["state"] == "open"
      assert len([c for c in fakegh.calls(world) if c[:2] == ["pr", "list"]]) == 1    # one call serves both

  def test_meta_project_without_a_source_matches_by_id(world):
      # QUEUE_META=project:Kind and QUEUE_META_PROJECT=acme/7, local item def-127: meta.project.Kind == "Defect";
      # a local item with no matching card has meta.project == None.

  def test_a_failing_provider_adds_nothing_and_says_so_only_in_sync(world):
      # pr lookups exit 1: `queue` prints no error and no tag; `queue sync` exits 1 with "agent-session: pr: ...";
      # --json providers has {"name": "pr", "error": <text>}.
  ```

  Write the commented tests out. `PASSING` and the `fakegh.pr` defaults copy `pr-list.json`.
  `CARDS_WITH_KIND` is Task 9's `CARDS` with `Kind` set (`Defect` on the first). `squash_onto_origin(world,
  name)` makes one commit on a temporary branch off `origin/trunk` holding `agent/<name>`'s tree, pushes
  it to `origin trunk` (which moves the local `origin/trunk` ref without a fetch) and returns its SHA.
- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_queue_meta.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** First **inspect `tests/fixtures/gh/pr-list.json`** and confirm the shape of
  `statusCheckRollup`, `reviewDecision`, `mergeCommit` and `state`; map them to `checks`
  (`passing`, `failing`, `pending` or null), `review` (`approved`, `changes requested` or null) and
  `state` (`open`, `draft`, `merged`, `closed`). An item's PR branch is its `branch`, else
  `agent/<agent>`, else `agent/<id>` when the id is a valid agent name (never for a `#<n>` id); it is looked up
  only under the rule in Interfaces.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_queue_meta.py tests/test_queue_source.py tests/test_lua_units.py`.
  Expected: PASS.
- [ ] **Step 5: Commit** with message
  `Fleet queue: merged PRs through gh, and project and PR tags on items`.

### Task 12: `queue setup` and the first-use notice

**Files:**
- Create: `agent_panel/lua/agent_session/queue_setup.lua`, `examples/ROADMAP.md` (the starter file: a
  `# Roadmap` table with `ID`, `Title`, `Status`, `Done in`, `Epic`, `After`, `Description`, two generic rows,
  and a `## Done` section with one finished row)
- Modify: `agent_panel/lua/agent_session/queue.lua` (dispatch, notice),
  `bin/agent-session:152-167` (add `"stdin_tty":true|false` to the args JSON)
- Test: `tests/test_queue_setup.py` (new)

**Interfaces:**
- Consumes: `config.set_keys`, `config.validate` (Task 3); `queue_source.bounded`, `fetch_project`
  (Task 9); `roadmap.read(cfg, spec)` (Task 10); Task 1's `LUA_STDIN`.
- Produces: `queue_setup.setup(args, cfg) -> exit code`. Flags: `--deploy-ref R`, `--deploy-tag P`,
  `--manual`, `--merge-check git|gh|manual`, `--source "<spec>"` (`gh-project ...`, `roadmap-file ...` or `local`), `--meta "<providers>"`.
  With no flag and `args.stdin_tty`, it asks. With no flag and no TTY it prints `QUEUE_USAGE` and
  exits 1.
- Produces: `setup_done` in `--json` is true when `cfg.deploy_mode` is set.

- [ ] **Step 1: Write the failing tests:**

  ```python
  def test_setup_flags_record_the_choices(world):
      r = q(world, "setup", "--deploy-ref", "origin/production", "--merge-check", "git")
      assert (r.returncode, r.stdout) == (0, "Recorded in .agent-session/config: DEPLOY_MODE=branch DEPLOY_REF=origin/production MERGE_CHECK=git\n")
      text = (world.repo / ".agent-session" / "config").read_text()
      assert "DEPLOY_MODE=branch\n" in text and "DEPLOY_REF=origin/production\n" in text
      assert q(world, "setup", "--deploy-tag", "v*").returncode == 0
      text = (world.repo / ".agent-session" / "config").read_text()
      assert "DEPLOY_MODE=tag\n" in text and "DEPLOY_TAG_PATTERN=v*\n" in text and "DEPLOY_REF" not in text
      assert q(world, "setup", "--manual").returncode == 0
      assert qjson(world)["setup_done"] is True

  def test_setup_keeps_the_rest_of_the_config(world):
      (world.repo / ".agent-session").mkdir(); (world.repo / ".agent-session" / "config").write_text("# ours\nPREFIX=zz-\n")
      q(world, "setup", "--manual")
      assert (world.repo / ".agent-session" / "config").read_text() == "# ours\nPREFIX=zz-\nDEPLOY_MODE=manual\n"

  def test_merge_check_gh_needs_a_working_gh(world):
      fakegh.install(world, auth=1)
      r = q(world, "setup", "--manual", "--merge-check", "gh")
      assert r.returncode == 1 and "gh auth login" in r.stderr and "--merge-check manual" in r.stderr
      assert not (world.repo / ".agent-session" / "config").exists()
      fakegh.install(world, auth=0)
      assert q(world, "setup", "--manual", "--merge-check", "gh").returncode == 0

  def test_setup_source_checks_the_project_scope(world):
      fakegh.install(world, auth=0, pages=two_pages(CARDS), fail_page=0)
      r = q(world, "setup", "--manual", "--source", "gh-project acme/7 List=Focus")
      assert r.returncode == 0 and "gh auth refresh -s project" in r.stderr
      assert "QUEUE_SOURCE=gh-project acme/7 List=Focus\n" in (world.repo / ".agent-session" / "config").read_text()

  def test_setup_source_carries_matching_local_items_over(world):
      q(world, "add", "DEF-127 : Loop", "--agent", "a1"); q(world, "add", "Only local", "--id", "local-1")
      fakegh.install(world, pages=two_pages(CARDS))
      r = q(world, "setup", "--manual", "--source", "gh-project acme/7 List=Focus")
      assert "dropped local item 'local-1' (no matching card)\n" in r.stdout
      first = qjson(world)["items"][0]
      assert (first["id"], first["agent"]) == ("def-127", "a1")

  def test_setup_source_with_local_items_and_no_gh_changes_nothing(world):
      # local item present, gh fails: exit 1, config has no QUEUE_SOURCE, queue.json unchanged

  def test_first_use_notice_once_on_stderr_never_with_json(world):
      r = q(world, "add", "One")
      assert r.returncode == 0 and r.stderr.startswith("agent-session: queue: this repo has no deploy or merge setup yet.")
      assert "agent-session queue setup --manual" in r.stderr
      assert q(world, "add", "Two").stderr == ""
      # a fresh world: `queue --json` first prints no notice and leaves it for the next plain command

  def test_setup_asks_on_a_tty(world):
      out = run_on_pty(world, ["queue", "setup"], answers=["1", "origin/production", "1", "3"])
      assert "How does this repo deploy?" in out and "How does this repo merge agent work?" in out
      assert "Where does this repo's order live?" in out
      assert out.index("a roadmap file") < out.index("a GitHub Project")   # no GitHub remote: roadmap first
      text = (world.repo / ".agent-session" / "config").read_text()
      assert "DEPLOY_MODE=branch\n" in text and "MERGE_CHECK=git\n" in text and "QUEUE_SOURCE" not in text

  def test_setup_roadmap_file_prints_the_table_and_never_writes_the_file(world):
      r = q(world, "setup", "--manual", "--source", "roadmap-file ROADMAP.md")
      assert r.returncode == 0 and not (world.repo / "ROADMAP.md").exists()
      assert "| ID | Title | Status | Done in | Epic | After | Description |" in r.stdout
      assert "QUEUE_SOURCE=roadmap-file ROADMAP.md\n" in (world.repo / ".agent-session" / "config").read_text()
      (world.repo / "ROADMAP.md").write_text("# Roadmap\n\n| ID | Title |\n|---|---|\n| feat-1 | One |\n")
      r = q(world, "setup", "--manual", "--source", "roadmap-file ROADMAP.md")
      assert "| ID |" not in r.stdout                                    # a table is there: nothing to paste
      assert q(world, "setup", "--manual", "--source", "local").returncode == 0
      assert "QUEUE_SOURCE" not in (world.repo / ".agent-session" / "config").read_text()
  ```

  Write the commented test out. `run_on_pty` uses `pty.openpty` for stdin and a 30 s limit. This module
  does not use the `setup_done` fixture: every test starts with no `.agent-session/config`.
- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_queue_setup.py`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - The questions, in order: deploy (1 a branch, 2 a tag pattern, 3 manual or none; then the ref or
    glob), merge (1 locally, 2 through GitHub PRs; on 2 with no working `gh`, explain what is needed
    and offer 3 hand-marking), "Where does this repo's order live?" with three answers: a GitHub Project
    (then owner, number and optional filter), a roadmap file (then the path, default `ROADMAP.md`, and the
    heading, default `Roadmap`), or neither (the local queue, `agent-session queue add`). The roadmap file
    is listed first when the repo has no GitHub `origin` or `gh` doesn't work. Then the metadata providers
    it can detect (asked only with a GitHub `origin` and a
    working `gh`; the test world's origin is a local path, so the test answers four questions). Each question prints one line per
    option saying what it means.
  - `gh` is working when `gh auth status` exits 0 within 4 s. The project scope is checked by one
    bounded page read; on failure print `fix it with: gh auth refresh -s project`.
  - Choosing a deploy mode removes the other mode's key. `--source local` removes `QUEUE_SOURCE`.
  - `roadmap-file`: setup reads the file once with Task 10's parser. When the file, the heading or the
    table is missing, it prints the empty table (the header and separator rows with all seven columns) and
    says where to paste it. It never writes the file. Local items carry over by id as for `gh-project`
    (design, builder check 3).
  - `setup` runs `mkdir -p cfg.config_dir` before `set_keys`: the directory may not exist
    (`config.lua:141` only names it).
  - The notice (stderr, once per repo, marker `$STATE/queue-notice-shown`), for every `queue`
    subcommand except `--json`, `setup`, `help` and `__refresh`, while `cfg.deploy_mode` is nil:

    ```
    agent-session: queue: this repo has no deploy or merge setup yet. It carries on with manual marks.
      agent-session queue setup            (asks)
      agent-session queue setup --deploy-ref <ref> [--merge-check git|gh|manual]
      agent-session queue setup --deploy-tag '<glob>'
      agent-session queue setup --manual
    ```

  - If `LUA_STDIN` is false: the launcher asks the same questions with `read` when `$1 $2` is
    `queue setup`, there are no more arguments and stdin is a TTY, then calls Lua with the flags.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_queue_setup.py tests/test_queue.py tests/test_queue_state.py tests/test_queue_source.py tests/test_queue_meta.py`.
  Expected: PASS.
- [ ] **Step 5: Commit** with message `Fleet queue: queue setup (flags and questions) and the first-use notice`.

### Task 13: `TICKET` takes any `<letters>-<digits>` id, from one set of cases

Design: seam 1, "`TICKET` is generalized as part of this work". The label code now lives in
`agent_panel/labels.py` (moved by `b8a720a`): `TICKET = re.compile(r"(?:def|feat)-\d+(?=-|$)", re.IGNORECASE)`
(`labels.py:20`), used as a prefix match by `_ship_word` (`:38-44`) and `_candidates` (`:47-66`). `harbor.py`
still re-exports it (`ROADMAP.md`, "Label edge cases").

**Files:**
- Modify: `agent_panel/labels.py:20`
- Read: `tests/fixtures/ticket-tokens.txt` (made in Task 4)
- Test: `tests/test_labels.py`, `tests/test_harbor.py`

**Interfaces:**
- Produces: `labels.TICKET = re.compile(r"[a-z]+-\d+(?=-|$)", re.IGNORECASE)`. Same use, same callers.
- The shared cases: each line of `tests/fixtures/ticket-tokens.txt` is `<agent name> <token> <token> ...`,
  or `<agent name> -` for none. Lua (`queue_model.tickets`, Task 4) must return every token in order;
  Python checks that `TICKET.match(name)` gives the first token when the name starts with it, else no match.
- Test inventory (the label tests that pin today's pattern; run each, keep those that pass unchanged):
  - `tests/test_harbor.py:706-716` `test_ship_labels_use_the_ticket_id_or_the_first_word`: keep. Its
    non-ticket names (`monitoring-queries`, `harbor-ahoy`, `default-ui`, `def-x`) have no digit token.
  - `tests/test_harbor.py:719-723` `test_ticket_ids_ignore_case`: keep.
  - `tests/test_harbor.py:813-821` `test_every_ship_gets_a_label_of_its_own`: keep. It exempts any
    `TICKET.fullmatch` label from the cap, so the exemption now covers every ticket id.
  - `tests/test_labels.py:24-27` (clashing ticket ids): keep.
  - `tests/test_labels.py:62-69` `test_a_numbered_label_never_reads_like_another_ships_name`: check.
    `deps-1` is now a ticket id, so its label comes from `_ship_word`'s ticket branch. The asserted values
    (`deps-1`, `deps-gems-1`, `deps-gems-2`) should hold; if one changes, stop and report it to Nate
    before changing the test.
  - `tests/test_make_harbor_gifs.py:80` (crowded harbor labels): keep; regenerate nothing.

- [ ] **Step 1: Write the failing tests** in `tests/test_labels.py` (importing `Path` and `TICKET`), reading
  the cases Task 4 wrote:

  ```python
  def test_ticket_ids_match_the_shared_cases():
      for line in (Path(__file__).parent / "fixtures" / "ticket-tokens.txt").read_text().splitlines():
          name, *tokens = line.split()
          m = TICKET.match(name)
          first = tokens[0] if tokens != ["-"] and name.lower().startswith(tokens[0]) else None
          assert (m.group(0).lower() if m else None) == first, name

  def test_any_ticket_id_labels_a_ship():
      assert ship_labels(ships("abc-123-x", "phase-2-tests")) == {
          "": "Captain", "abc-123-x": "abc-123", "phase-2-tests": "phase-2"}   # was "agent"/"phase" (design seam 1)
  ```

- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_labels.py`. Expected: FAIL (`abc-123-x` reads `abc`).
- [ ] **Step 3: Implement** the new pattern at `labels.py:20`. Nothing else changes.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_labels.py tests/test_harbor.py tests/test_make_harbor_gifs.py tests/test_lua_units.py`.
  Expected: PASS, with the inventory above unchanged.
- [ ] **Step 5: Commit** `git add agent_panel/labels.py tests/test_labels.py`
  with message `Ship labels: any <letters>-<digits> ticket id, from the cases the queue links by`.

---

## Review checkpoint: end of Phase A

Phase A is complete when Tasks 1 to 13 are committed and `.venv/bin/pytest -q` passes on the branch. Before
Phase B starts:

- [ ] A fresh reviewer reads the whole Phase A diff against this plan and the design (seams 1, 4 and 5, and
  "Revision 2026-12-06"), with `superpowers:requesting-code-review` and its `-extras`. Focus: every output line
  in the tests matches the design's wording; `queue --json` has every field Phase B consumes (Task 14's
  Interfaces list them); no `gh` call reaches the real GitHub; `__ships`, `done`, `ls` print what they printed.
- [ ] The controller reports to Nate: the spike's answers (Task 1), the captured-sample findings (Task 2), any
  label that changed (Task 13), and the state of `agent/your-turn`. **Phase B waits for `agent/your-turn` to
  merge** (the band, Your turn and `todo` are its base). Then re-check every provisional cite in Phase B against
  master, update this plan, and only then brief Phase B.

---

## Phase B: the panel (provisional: written against `agent/your-turn` at `dcea7e3`)

Every `agent_panel/*.py` cite below, and every `todo.lua` cite, is to `dcea7e3` and **provisional**. Before
Task 14, re-open each named function on master after `agent/your-turn` merges and correct the numbers here.
Names matter more than numbers: if a named function moved or changed shape, stop and report.

**Note (2026-12-08):** `agent/your-turn` and the ship's log are both merged, so every provisional cite below must be
re-checked against master, not `dcea7e3` (`band.py` now has `band_split`, and `app.py` moved again). The band rule
holds and Up next must not change it: Your turn wins over the harbor only when it has items, an empty Your turn hides
and the harbor keeps its 8 rows, and the ship's log never takes the harbor's rows (the design's "The band").

### Task 14: The panel's queue read, on the Rex refresh

**Files:**
- Create: `agent_panel/queuedata.py` (a leaf module: `UpNextView` and `parse_queue`; it imports nothing from
  `agent_panel`), `tests/upnexthelp.py` (helpers shared by Tasks 14 to 17)
- Modify: `agent_panel/rexstatus.py` (`RexStatus.read`, `_refresh`, a new `queue(root)`; provisional:
  `read` and `_refresh` as `dcea7e3` left them), `agent_panel/fleet.py` (`poll`, `:269` and `:326`
  provisional), `agent_panel/session.py` (`Snapshot`, `:113-126` provisional)
- Test: `tests/test_queue_read.py` (new), on the pattern of `tests/test_todo_read.py` (provisional)

**Interfaces:**
- Consumes, from Phase A: `queue --json` version 1 (Tasks 5, 6, 8, 9, 10, 11). The fields Phase B reads:
  `version`, `exists`, `setup_done`, `config.nudge`, `config.low`, `source` (`type`, `name`, `project`,
  `filter`, `age`, `stale`, `error`), `items[]` (`id`, `title`, `order`, `agent`, `matches`, `after`, `state`,
  `finished`, `merged`, `deployed`, `hidden`, `inferred`, `epic`, `meta`), `suggestions` (its length only).
- Produces:
  - `queuedata.UpNextView`: a frozen dataclass `(exists: bool, setup_done: bool, nudge: bool, low: int,
    source: dict | None, items: tuple[dict, ...], suggestions: int, unread: bool = False)`, and
    `queuedata.UNREAD = UpNextView(True, True, False, 0, None, (), 0, unread=True)` (Task 15's fallback).
  - `queuedata.parse_queue(stdout: str) -> UpNextView | None`: None unless the text is a JSON object with
    `version == 1`, a list `items` whose entries are objects with a string `id`, and an object `config`.
  - `rexstatus.QUEUE_TIMEOUT_S = 5.0`, `QUEUE_REFRESH_S = 10.0`, `QUEUE_MAX_BYTES = 1 << 20`.
  - `RexStatus.read(root, every, heartbeat=False, todo=False, queue=False)`; `RexStatus.queue(root) ->
    UpNextView | None`: the last good view while it is at most `STALE_S` (60 s) old, else None.
  - `Snapshot.queue: UpNextView | None = None`, set by Fleet on a controller only.
- The rules, each the heartbeat read's (`rexstatus.py:207-235` on master):
  1. Only a controller's main checkout asks: Fleet passes `queue=self.controller` for `self._main` and never
     for an `--also-repo` read.
  2. It runs on the background refresh, never on the drawing thread, and at most every `QUEUE_REFRESH_S`
     (its own due time per root; a failed read waits `BACKOFF_S`).
  3. It runs last in `_refresh`, after the Rex, beat and todo results are stored under the lock, so those
     results are never held back by it. The root stays busy until it ends, so a slow call delays the next Rex
     refresh by up to its 5 s bound (Nate's decision 7).
  4. Any exception, a non-zero exit, a timeout, output over `QUEUE_MAX_BYTES` or a failed parse means "no
     result", and the root is freed in a `finally` whatever happens.
  5. A refresh that wasn't asked for the queue, or whose queue read failed, keeps the last good view.
  6. The call is `[exe, "queue", "--json"]` in `root`, with `AGENT_SESSION_NO_AUTOSTART=1`, stdin and stderr
     `DEVNULL`, through `self.runner` with `timeout=QUEUE_TIMEOUT_S`.

- [ ] **Step 1: Write the helpers and the failing tests.** `tests/upnexthelp.py` holds, for Tasks 14 to 17:
  - `EXE = "/fake/agent-session"`; `NOW = 1_800_000_000.0`; `SHIPS`, a minimal `__ships` JSON text
    (`{"state": "/s", "inbox": "/s/inbox", "worktrees": "/w", "prefix": "p-", "ships": []}`).
  - `item(id, title=None, **over) -> dict`: a `queue --json` item with every field Task 5 lists, defaults
    `title=f"Title {id}"`, `order=1`, `agent=None`, `matches=[]`, `after=[]`, `state="queued"`, `finished`,
    `merged`, `deployed`, `hidden` and `inferred` False, `meta={}`; `over` applied.
  - `model(**over) -> dict`: a whole version 1 `queue --json` object (Task 5's keys, `config={"nudge": True,
    "low": 1, ...}`, `items=[]`), `over` applied.
  - `view(**over) -> UpNextView`: defaults `exists=True`, `setup_done=True`, `nudge=True`, `low=1`,
    `source=None`, `items=()`, `suggestions=0`.
  - `ship(name, status, **over) -> Agent`: a ship root with `ship=name`, `worktree=name`, `rex_open=True`,
    `state_from="rex"`; `flagship(status="idle") -> Agent`: the controller's root (`ship=""`,
    `controller=True`, `rex_open=True`).
  - `ROADMAP`, the `source` of a roadmap file edited 2 h ago: `{"type": "roadmap-file", "name": "ROADMAP.md",
    "age": 7200, "stale": False, "error": None}`.
  - `ArgvRunner(answers)`: a runner like `tests/test_rexstatus.py:30`'s `FakeRunner` that answers by the
    argv's second word (`answers["__ships"]`, `answers["queue"]`: a stdout string, an exception to raise, or a
    `threading.Event` to wait on first), records each call, and has `calls_for(word) -> list[(argv, kw)]`.

  Then `tests/test_queue_read.py`:

  ```python
  def test_parse_queue_accepts_version_one_only():
      assert parse_queue(json.dumps(model(items=[item("a")]))).items[0]["id"] == "a"
      for out in ("not json", "[]", '{"version": 2, "items": [], "config": {}}', '{"version": 1, "config": {}}',
                  '{"version": 1, "items": [{"id": 3}], "config": {}}'):
          assert parse_queue(out) is None

  def test_the_queue_is_read_only_when_asked_and_bounded(tmp_path):
      run = ArgvRunner({"__ships": SHIPS, "queue": json.dumps(model(items=[]))})
      rs = RexStatus(runner=run, exe=EXE, background=False)
      rs.read(tmp_path, queue=False); assert rs.queue(tmp_path) is None and not run.calls_for("queue")
      rs.read(tmp_path, queue=True)
      (argv, kw), = run.calls_for("queue")
      assert argv == [EXE, "queue", "--json"] and kw["timeout"] == QUEUE_TIMEOUT_S == 5.0
      assert kw["env"]["AGENT_SESSION_NO_AUTOSTART"] == "1" and kw["stdin"] == kw["stderr"] == subprocess.DEVNULL

  def test_every_ten_seconds_and_last_good_for_sixty(tmp_path):
      # clock at 100: reads at 100, 102, 104 make one queue call; at 110 a second. Then the queue call fails:
      # rs.queue() keeps the last good view until it is 60 s old, then None. The __ships reads go on every 2 s.

  def test_a_queue_read_that_raises_or_overflows_never_stops_the_refreshes(tmp_path):
      # the runner raises for `queue` (and, in a second run, prints QUEUE_MAX_BYTES + 1 bytes): rs.queue() is
      # None, the root is not busy (a later read starts a refresh), and the __ships result is stored.

  def test_a_refresh_not_asked_for_the_queue_keeps_the_stored_one(tmp_path):
      # read(queue=True) stores a view; read(queue=False) after 10 s makes no queue call and rs.queue() is unchanged.

  def test_rex_results_are_stored_before_the_queue_call(tmp_path):
      # a runner whose `queue` answer blocks on an Event: while it blocks, rs.read() returns the new __ships object
      # (background=True); releasing it stores the view.

  def test_only_a_controllers_fleet_asks(tmp_path):
      # with tests/test_fleet.py's helpers: a Fleet whose flagship is the main checkout passes queue=True for
      # self._main and sets snap.queue; one whose flagship is a worktree passes queue=False and leaves it None;
      # an --also-repo read never passes queue=True.
  ```

  Write the commented tests out in the style of `tests/test_todo_read.py` (provisional).
- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_queue_read.py`. Expected: FAIL (`agent_panel.upnext`
  missing).
- [ ] **Step 3: Implement** as the Interfaces and rules say. Split `_refresh` so the Rex, beat and todo
  results are stored (the existing `finally` block's body) before the queue call, and the root is freed only
  after it, in an outer `finally`. If Task 1 ended with `DETACH = "none"`, add `--refresh` to the call at most
  once per 60 s, with a 20 s timeout, in its own thread instead (the shared refresh must not wait 20 s).
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_queue_read.py tests/test_rexstatus.py tests/test_todo_read.py tests/test_inbox_mark.py tests/test_fleet.py`.
  Expected: PASS, with the existing tests unchanged.
- [ ] **Step 5: Add the seam test** to `tests/test_queue_state.py`, on the pattern of
  `test_agent_panel_reads_blocked_through_the_real_launcher` (`tests/test_ships.py:191`): `RexStatus(exe=str(SESSION),
  env=world.env, background=False)` reads a real queue through the launcher on the private server, and a
  `Fleet` on the controller's main checkout puts it on `snap.queue` beside a ship root whose `rex_open is
  True`; that ship's linked item has `agent == root.worktree`. A second case sets a `gh-project` source with a
  cache 61 s old and a fake `gh`: the read returns in under 3 s and the cache's `fetched_at` moves within
  10 s. Run it. Expected: PASS.
- [ ] **Step 6: Commit** with message `agent-panel: read the queue on a controller's Rex refresh`.

### Task 15: Up next: the widget, its lines, the nudge and the off-list line

Design: seam 2, "Naming", "Feeding Up next"; band design "The band" (row budget).

**Files:**
- Modify: `agent_panel/upnext.py`, `agent_panel/app.py` (`paint`, `paint_harbor`; the `#upnext` Static at
  `:91`, `:126` provisional), `agent_panel/tree.py` (export `mark = _mark`, `:105` provisional)
- Test: `tests/test_upnext.py` (new), `tests/test_your_turn.py` (provisional; the band's budget tests)

**Interfaces:**
- Module direction (no cycles): `queuedata` imports nothing from the panel; `session` and `rexstatus` import
  `queuedata`; `upnext` imports `queuedata`, `band`, `tree`, `labels` and `model`; `band` never imports
  `upnext` (Task 17 passes it the stale items instead).
- Consumes: Task 14's `UpNextView` and `UNREAD`; `tree.idle_for`, `tree.cut`, `tree.fmt_age` (provisional);
  `band.title`, `band.MIN_HARBOR_ROWS` (provisional); `labels.ship_labels` (`labels.py:69`).
- Produces (all pure):
  - `upnext.MAX_LINES = 3`, `TITLE_MAX = 30`, `TWO_UP_W = 100`, `STALE_AFTER_S = 5 * 86400`.
  - `upnext.roots(agents) -> list[Agent]`: seam 5's structural filter: `a.parent_id is None and a.ship != ""
    and ":" not in a.ship and not a.controller`.
  - `upnext.available(agents) -> int`: seam 5's whole rule, as written in the design (`roots` plus
    `a.rex_open is True and a.status == "idle" and a.state_from != "none" and a.rex_state != "error"`).
  - `upnext.open_items(view) -> list[dict]`: items not inferred, not hidden, not finished, and in none of the
    states `merged`, `deployed`, `done`; in `order`.
  - `upnext.unstarted(view) -> int`: open items in state `queued`, `next` or `waiting`.
  - `upnext.off_list(view, roots) -> list[Agent]`: roots whose `worktree` is no item's `agent` and in no
    item's `matches`, over all items (finished and hidden ones too), in roster order.
  - `upnext.stale(a, now) -> float | None`: `tree.idle_for(a, now)` when it is over `STALE_AFTER_S`, else None.
  - `upnext.feed_hint(view) -> str` and `upnext.nudge(view, idle) -> str | None`.
  - `upnext.title_note(view, now) -> str`.
  - `upnext.up_next_lines(view, roots, width, idle) -> int`: 1 to 3.
  - `upnext.render_up_next(view, roots, width, lines, now, names, idle, frame=0) -> Text`: the title row from
    `band.title("Up next", width, title_note(view, now))`, then exactly `lines` lines. `names` is
    `labels.ship_labels(agents)` for the whole snapshot, so labels match the harbor's.
  - `upnext.budget(height, tree_h, yt_want, yt_min, un_want) -> tuple[int, int]`: the band's rows and Up next's
    rows (its title row included; 0 hides it).
  - The fallback (design decision 3; Nate's decision 11): when a controller's queue read has been tried and `snap.queue` is None
    (no good read in 60 s), the app renders `UNREAD`: the title note is `queue not read`, there are no items
    and no nudge, and the off-list line lists every root, without `review & delete` (staleness needs to know
    which ships have a row).

- [ ] **Step 1: Write the failing tests** in `tests/test_upnext.py`, with `tests/upnexthelp.py` (Task 14).

  ```python
  def test_items_one_per_line_below_100_columns():
      v = view(source=ROADMAP, items=(item("feat-23", "CSV export", agent="feat-23-csv", state="working"),
                                      item("def-41", "Login redirect loop", agent="def-41", state="blocked"),
                                      item("feat-27", "Dark mode", after=["feat-23"], state="waiting")))
      roots = [ship("feat-23-csv", "running"), ship("def-41", "blocked")]
      out = render_up_next(v, roots, 80, 3, NOW, ship_labels(roots), idle=0).plain.split("\n")
      assert out[0].startswith("─ Up next · from ROADMAP.md · edited 2h ago ─")
      assert out[1:] == ["1 feat-23: CSV export ◐ feat-23", "2 def-41: Login redirect loop ⚑ def-41",
                         "3 feat-27: Dark mode · after feat-23"]

  def test_two_per_line_at_100_columns_and_more_past_the_cap():
      # seven open items, no off-list ships, width 100, lines 3: six item slots; the sixth slot reads "+2 more".
      # Each slot is (100 - 3) // 2 = 48 cells; slots are joined by three spaces; a title past 30 characters is cut with "…".

  def test_no_ship_two_ships_and_merged_items():
      v = view(items=(item("a-1", "A"), item("b-2", "B", matches=["b-2-x", "b-2-y"]),
                      item("c-3", "C", agent="c-3", state="merged", merged=True)))
      out = render_up_next(v, [], 80, 2, NOW, {}, idle=0).plain.split("\n")[1:]
      assert out == ["1 a-1: A no ship", "2 b-2: B 2 ships"]                 # a merged item has left Up next

  def test_off_list_line_with_states_and_stale_worktrees():
      old = datetime.fromtimestamp(NOW - 6 * 86400, timezone.utc).isoformat()
      roots = [ship("label-clash", "running"), ship("follower-heartbeat", "idle"),
               ship("deps-gems", "idle", last_entry_at=old, rex_since=old)]
      v = view(items=(item("a-1", "A"),))
      assert off_list(v, roots) == roots
      out = render_up_next(v, roots, 80, 2, NOW, ship_labels(roots), idle=0).plain.split("\n")
      assert out[2] == "off-list: label-clash ◐ · follower-heartbeat · · deps-gems review & delete"
      assert render_up_next(v, roots, 40, 2, NOW, ship_labels(roots), idle=0).plain.split("\n")[2].endswith("…")
      assert render_up_next(v, roots, 80, 1, NOW, ship_labels(roots), idle=0).plain.split("\n")[1:] == ["1 a-1: A no ship"]

  def test_stale_is_more_than_five_days_and_needs_an_activity_time():
      at = lambda d: datetime.fromtimestamp(NOW - d * 86400, timezone.utc).isoformat()
      assert stale(ship("x", "idle", last_entry_at=at(6)), NOW) is not None
      assert stale(ship("x", "idle", last_entry_at=at(4.9)), NOW) is None
      assert stale(ship("x", "idle", last_entry_at=None, rex_since=None), NOW) is None
      assert stale(ship("x", "running", last_entry_at=at(9)), NOW) is None

  def test_a_linked_or_matched_worktree_is_not_off_list():
      v = view(items=(item("a-1", "A", agent="a-1-x", finished=True, state="finished"), item("b-2", "B", matches=["b-2-y", "b-2-z"])))
      roots = [ship("a-1-x", "idle"), ship("b-2-y", "idle"), ship("other", "idle")]
      assert [a.worktree for a in off_list(v, roots)] == ["other"]

  def test_available_is_seam_5s_rule():
      agents = [ship("", "idle", controller=True), ship("a1", "idle"), ship("a2", "idle", rex_open=False),
                ship("a3", "running"), ship("a4", "idle", rex_open=None), ship("a5", "idle", state_from="none"),
                ship("a6", "idle", rex_state="error"), ship("repo:a7", "idle"), ship("", "idle")]
      assert available(agents) == 1

  def test_nudge_and_feed_hint_per_source():
      gh = {"type": "gh-project", "name": "GitHub Project acme/7", "project": "acme/7", "filter": "List=Focus"}
      assert nudge(view(source=ROADMAP), 2) == "Up next is empty while 2 agents are idle · add a row near the top of ROADMAP.md's table"
      assert nudge(view(items=(item("a", "A"),)), 1) == 'Up next has 1 item left while 1 agent is idle · agent-session queue add "<title>"'
      assert nudge(view(source=gh), 1).endswith(" · move a card into List=Focus in acme/7")
      assert nudge(view(items=(item("a", "A"), item("b", "B"))), 1) is None     # 2 left, QUEUE_LOW 1
      assert nudge(view(), 0) is None and nudge(view(nudge=False), 2) is None
      assert feed_hint(view(exists=False, setup_done=False)) == "agent-session queue setup"

  def test_nothing_set_up_says_how_to_feed_it():
      out = render_up_next(view(exists=False, setup_done=False), [], 100, 1, NOW, {}, idle=0).plain.split("\n")
      assert out[1] == "Feed Up next: a GitHub Project, ROADMAP.md, or queue add · agent-session queue setup"

  def test_the_nudge_takes_the_last_item_line_above_the_off_list_line():
      # one item, 2 idle, one off-list ship, lines 3: item line, nudge line, off-list line.
      # The same at lines 2: the nudge line, then the off-list line (the nudge wins the last item line);
      # with lines 3 and no off-list ship, the third line is the why line:
      # "why: idle agents always know what's next, and merge order stays visible".

  def test_title_note():
      assert title_note(view(), NOW) == "from agent-session queue"
      assert title_note(view(source=ROADMAP, suggestions=2), NOW) == "from ROADMAP.md · edited 2h ago · 2 suggestions"
      gh = {"type": "gh-project", "name": "GitHub Project acme/7", "age": 180, "stale": False, "error": None}
      assert title_note(view(source=gh), NOW) == "from GitHub Project acme/7 · synced 3m ago"
      assert title_note(view(source={**gh, "age": 720, "stale": True}), NOW) == "from GitHub Project acme/7 · stale 12m"
      assert title_note(view(source={**ROADMAP, "error": "no table under Roadmap"}), NOW) == "from ROADMAP.md · no table under Roadmap"

  def test_up_next_lines():
      assert up_next_lines(view(items=(item("a", "A"),)), [], 80, 0) == 1
      assert up_next_lines(view(items=tuple(item(f"i{n}", "T") for n in range(5))), [], 100, 0) == 3
      assert up_next_lines(view(items=(item("a", "A"),)), [ship("x", "idle")], 80, 0) == 2

  def test_an_unread_queue_falls_back_to_every_ship_off_list():
      roots = [ship("api", "running"), ship("ui", "idle")]
      out = render_up_next(UNREAD, roots, 80, 2, NOW, ship_labels(roots), idle=1).plain.split("\n")
      assert out[0].startswith("─ Up next · queue not read ─") and out[-1] == "off-list: api ◐ · ui ·"

  def test_budget_puts_up_next_after_your_turns_minimum():
      assert budget(40, 10, 3, 3, 4) == (3, 4)
      assert budget(24, 10, 3, 3, 4) == (3, 2)      # Up next shrinks to its first line (and title) first
      assert budget(22, 10, 3, 3, 4) == (3, 0)      # no room for it: hidden, and the header carries the cue
      assert budget(25, 10, 5, 3, 4) == (4, 2)      # extra rows go to Your turn first
      assert budget(20, 10, 4, 4, 4) == (0, 0)      # Your turn can't have its minimum: both hide
  ```

  `tests/test_app.py` (a stub watcher returning a prepared `Snapshot`, as in `tests/test_your_turn.py`,
  provisional):

  ```python
  def test_up_next_sits_above_the_band_on_a_controller(tmp_path):
      # Snapshot(controller=True, queue=view(items=(item("a-1", "A"),)), todo=()) at size (100, 40):
      # "#upnext" is displayed above "#band", its first row starts "─ Up next", the second is "1 a-1: A no ship";
      # the harbor's rows are height - 1 - table rows - band rows - Up next rows.

  def test_no_up_next_on_an_agent_panel_or_before_a_queue_read(tmp_path):
      # controller=False, or controller=True with queue=None: "#upnext" is not displayed. The band tests pass unchanged.
  ```

- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_upnext.py tests/test_app.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** Rules the signatures and tests leave open:
  - An item: `<rank> <id>: <title cut to 30> <ship part>`, rank 1, 2, 3 over the open items shown. The ship
    part is `<tree.mark(ship, frame)> <names[ship.ship]>` for a linked item whose ship is in `roots`; `· after
    <first unmet after id>` (dim) for a waiting item; `2 ships` (dim) when `matches` has two or more; else
    `no ship` (dim). Tags (the epic, then Task 11's compact tags) follow the title only when the item has a line
    to itself and the whole line still fits.
  - Lines, filled from the bottom when `lines >= 2`: the off-list line takes the last line (when there is an
    off-list ship); the nudge takes the line above it (when it holds and at least one line is left for it);
    item lines fill the rest from the top, two items per line at `TWO_UP_W` columns and up, with `+k more` in
    the last item slot when items don't fit. At `lines == 1`: the first item line, else the nudge, else the
    empty line. A spare line after all of that holds the why line when the nudge holds.
  - `up_next_lines`: item lines (one per item, or one per two at `TWO_UP_W`), plus 1 for the nudge and 1 for
    the why line when it holds, plus 1 for the off-list line when it has a ship; at least 1, at most `MAX_LINES`.
  - The empty line (no open items, no nudge): `Feed Up next: a GitHub Project, ROADMAP.md, or queue add ·
    agent-session queue setup` when `exists` and `setup_done` are both false and there is no source; else
    `Up next is empty · <feed_hint>` (dim).
  - The off-list line: `off-list: ` then each ship as `<worktree> <mark>`, or `<worktree> review & delete`
    (yellow) when `stale`, joined by ` · `, cut with `tree.cut` to the width.
  - `title_note`: `queue not read` for `UNREAD`; `from agent-session queue` with no source; else `from <name>`, then `· edited <age> ago`
    (roadmap-file) or `· synced <age> ago` (gh-project), replaced by `· stale <age>` when `stale`, replaced by
    `· <error>` when `error`; then `· <n> suggestions` (`· 1 suggestion`) when there are any.
  - `budget`: `left = height - 1 - tree_h`; `room = left` when `left < MIN_HARBOR_ROWS`, else
    `left - MIN_HARBOR_ROWS` (as `band.band_rows` does); 0, 0 when `room < yt_min`; else the band takes
    `yt_min`, Up next takes 2 when 2 are left and `un_want >= 2`, then extra rows go to Your turn up to
    `yt_want`, then to Up next up to `un_want`. When the ship's log is built, its minimum goes between Your
    turn's minimum and Up next's first line (band design, "Row budget"); not part of this task.
  - `app.py`, on a controller with `snap.queue` not None: `un_want = up_next_lines(...) + 1`; replace the
    `band_rows` call with `budget(...)`; paint `#upnext` with `styles.height = rows` and
    `render_up_next(..., rows - 1, ...)`; hide it at 0; pass `band + upnext` rows to `paint_harbor`. The
    existing second-lines rule for the band stays as it is. `idle = available(snap.agents)`.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_upnext.py tests/test_app.py tests/test_your_turn.py tests/test_tree.py`.
  Expected: PASS, with the band's tests unchanged.
- [ ] **Step 5: Commit** with message `agent-panel: Up next above the band, with its nudge and off-list line`.

### Task 16: The header: Nate's drop order, and the cues while Up next is hidden

Design: seam 3, accepted by Nate. Master's `fit_header` (`app.py:55-79`) keeps the marks and cuts the left part
from the right, so at a 50-column pane `agent-panel · 4f2c9a1e · acme-… · inbox ● watching` loses the repo name
before the session id. Nate's order drops whole parts instead.

**Files:**
- Modify: `agent_panel/app.py` (`fit_header`, the header line in `paint`)
- Test: `tests/test_inbox_mark.py`, `tests/test_app.py`, `tests/test_upnext.py`

**Interfaces:**
- Produces:
  - `app.HeaderParts`: a frozen dataclass `(name: str = "agent-panel", sid: str = "", repo: str = "",
    ships: str = "", done: str = "")`, each the bare text (`"1a2b3c4d"`, `"agent-harbor"`, `"5 ships"`,
    `"2 done"`, or `""` when absent).
  - `app.fit_header(parts: HeaderParts, snap: Snapshot, width: int, cues: tuple[str, ...] = ()) -> Text`.
    `cues` are extra warnings after the inbox mark, in order: the coal cue, then the stale source.
  - `upnext.coal_cue(view, idle) -> str` (`"coal: empty"`, `"coal: low"` or `""`) and
    `upnext.source_cue(view) -> str` (`"acme/7 stale 12m"` or `""`).
- Test inventory (`tests/test_inbox_mark.py` on master). Every direct `fit_header` call changes its first
  argument from a `Text` to `HeaderParts`. Beyond that:
  - `:224-233` `test_a_narrow_header_keeps_the_mark_in_view`: change. At 58 the line is now
    `agent-panel · agent-harbor · inbox ○ not watching` (49 cells, not 58); `:232` (no mark, width 20) is now
    `agent-harbor`, since a header with no marks drops parts the same way (an agent's panel too); `:230` stays
    `a… · inbox ●`.
  - `:258-264` `test_a_50_column_header_keeps_rex_stale_and_the_inbox_mark`: change to
    `agent-harbor · rex stale 40s · inbox ● watching`.
  - `:267-280` `test_a_narrower_header_keeps_the_rex_warning_and_the_dot`: keep its asserts except the
    `no_rex` one at width 12, which is now `no rex ●` (the repo has no room for a character and its `…`).
  - `:283-301` (the dot always shows; wide characters): call shape only; values hold.
  - `:236-255` (through the app) and `tests/test_app.py:34`, `:133-160`: keep.
  Name every changed assert in the commit message.

- [ ] **Step 1: Write the failing tests:**

  ```python
  P = HeaderParts(sid="1a2b3c4d", repo="agent-harbor", ships="5 ships")

  def test_parts_drop_in_nates_order():
      w = lambda width: fit_header(P, snap(True), width).plain
      assert w(80) == "agent-panel · 1a2b3c4d · agent-harbor · 5 ships · inbox ● watching"
      assert w(58) == "agent-panel · agent-harbor · 5 ships · inbox ● watching"      # the session id first
      assert w(48) == "agent-panel · agent-harbor · inbox ● watching"                # then N ships
      assert w(40) == "agent-harbor · inbox ● watching"                              # then the word agent-panel
      assert w(30) == "agent-harbor · inbox ●"                                       # then the healthy mark shortens
      assert w(20) == "agent-har… · inbox ●"                                         # the repo name is cut, then goes
      assert w(11) == "inbox ●" and w(5) == "●"

  def test_done_goes_after_the_session_id():
      p = HeaderParts(sid="1a2b3c4d", repo="demo", ships="3 ships", done="2 done")
      assert fit_header(p, snap(None), 40).plain == "agent-panel · demo · 3 ships · 2 done"   # 48 cells in full
      assert fit_header(p, snap(None), 30).plain == "agent-panel · demo · 3 ships"

  def test_warnings_never_drop():
      out = fit_header(P, rex_snap(True), 48).plain
      assert out == "agent-harbor · rex stale 40s · inbox ● watching"
      cues = ("coal: low", "acme/7 stale 12m")
      assert fit_header(P, rex_snap(False), 80, cues).plain == (
          "agent-har… · rex stale 40s · inbox ○ not watching · coal: low · acme/7 stale 12m")
      assert fit_header(P, rex_snap(False), 60, cues).plain == "rex stale 40s · inbox ○ · coal: low · acme/7 stale 12m"

  def test_cues_show_only_while_up_next_is_hidden(tmp_path):
      # Snapshot(controller=True, queue=view(items=()), one available ship) at size (100, 40): Up next shows its
      # nudge and the header has no "coal". At the smallest height where budget() still gives the band its minimum
      # and Up next 0 rows (work it out from the table's rows), the header ends " · coal: empty".
  ```

- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_inbox_mark.py tests/test_app.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** Try these forms in order and use the first that fits `width` cells (a width of 0
  means unknown: the full form): all parts; without `sid`; without `done`; without `ships`; without `name`;
  with the healthy inbox mark short (`inbox ●`); with the repo name cut with `…` to the room left (at least one
  character and the `…`); without the repo; with the healthy mark as the dot alone. Parts are joined by ` · `
  and the marks follow with their own ` · `; a line that starts with a mark drops its leading ` · `. The
  warnings (`rex stale …` or `no rex`, `inbox ○ not watching`, each cue) are never dropped: when they alone
  don't fit, the not-watching mark shortens as master's does (`inbox ○`, then `○`) and the rest is cut at the
  right with `…`. `paint` builds `HeaderParts` from the values it formats today (`app.py:187-193`) and, on a
  controller, passes `(coal_cue(view, idle), source_cue(view))` only when Up next got 0 rows from `budget`.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_inbox_mark.py tests/test_app.py tests/test_upnext.py tests/test_your_turn.py`.
  Expected: PASS.
- [ ] **Step 5: Commit** with message `agent-panel: the header drops whole parts, warnings last, and carries the coal cue`.

### Task 17: Stale off-list worktrees in Your turn and in `agent-session todo`

Design: seam 2, "Stale off-list worktrees"; band design, "The Your turn widget", the amended third source
(`ai-ops/specs/2026-12-07-panel-band-your-turn-design.md:133-137`).

**Files:**
- Modify: `agent_panel/band.py` (`your_turn_items`, `:33-48` provisional)
- Modify: `agent_panel/lua/agent_session/todo.lua` (`list`, provisional), `agent_panel/lua/agent_session/queue.lua`
- Test: `tests/test_your_turn.py`, `tests/test_todo.py` (both provisional), `tests/lua/test_queue_model.lua`

**Interfaces:**
- Consumes: `upnext.roots`, `off_list`, `stale` (Task 15); `queue.view(cfg)` and `queue.facts` (Tasks 6, 10).
- Produces:
  - `upnext.stale_off_list(view, agents, now) -> list[tuple[str, float]]`: `(worktree, idle seconds)` for each
    stale off-list root; `[]` when `view` is None or `UNREAD`.
  - `your_turn_items(snap, now, stale: Sequence[tuple[str, float]] = ())` (`band.py`; it never imports
    `upnext`): each entry becomes `Item(ASK_MARK, f"review & delete: {name} (idle {fmt_age(idle)})", None)`
    (Nate's decision 8). `app.py` passes `upnext.stale_off_list(snap.queue, snap.agents, now)`.
  - `queue.stale_off_list(cfg, now) -> list of { name, idle_s }`: agent worktrees that no item links or
    matches, idle for more than 5 days, from the newest `*.jsonl` mtime in the worktree's transcript dir and the
    Rex root record's `updated_at` when its state is `idle` or `done` (Nate's decision 9).
  - `agent-session todo` prints each after the controller's asks: `▸ review & delete: deps-gems (idle 6d)`;
    `--json` gains `"stale": [{"name", "idle_s"}]` after `items`.

- [ ] **Step 1: Write the failing tests.** In `tests/test_your_turn.py`:

  ```python
  def test_a_stale_off_list_worktree_is_a_your_turn_item():
      old = datetime.fromtimestamp(NOW - 6 * 86400, timezone.utc).isoformat()
      agents = [flagship(), ship("deps-gems", "idle", last_entry_at=old)]
      snap = Snapshot("1a2b3c4d5e", agents, 0, None, controller=True, queue=view(items=()), todo=())
      stale = stale_off_list(snap.queue, snap.agents, NOW)
      assert stale == [("deps-gems", 6 * 86400.0)]
      assert [i.text for i in your_turn_items(snap, NOW, stale)][-1] == "review & delete: deps-gems (idle 6d)"
      assert stale_off_list(None, agents, NOW) == [] and stale_off_list(UNREAD, agents, NOW) == []
  ```

  In `tests/test_todo.py` (the outcome style of that file): a world with one agent worktree whose transcript
  dir holds a `.jsonl` file with an mtime 6 days old (`os.utime`), no queue item, and its session closed:
  `agent-session todo` ends with `▸ review & delete: <name> (idle 6d)`; with an item that links it, the line
  is gone; with an mtime 4 days old, it is gone.
- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_your_turn.py tests/test_todo.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** The transcript dir is `<CLAUDE_CONFIG_DIR or $HOME/.claude>/projects/<worktree path
  with every byte outside [A-Za-z0-9] as "-">` (`session.py:25`); the newest file's mtime comes from one
  `ls -t` or `stat` call through `util.run`. `todo` never fails because of this source: any error leaves the
  list out and warns once, like its Rex warning.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_your_turn.py tests/test_todo.py tests/test_upnext.py tests/test_lua_units.py`.
  Expected: PASS.
- [ ] **Step 5: Commit** with message `Your turn and todo: stale off-list worktrees to review and delete`.

### Task 18: The coal pile in the harbor

**Files:**
- Modify: `agent_panel/harbor.py:243` (`render_harbor`), `agent_panel/app.py` (`paint_harbor`, provisional at `dcea7e3`)
- Test: `tests/test_harbor.py`

**Interfaces:**
- Consumes: `upnext.unstarted` (Task 15). Phase 1's placeholder roots (ships with no transcript)
  already draw boats (panel-rex plan Task 4, `test_a_ship_without_transcript_draws_a_boat`); the pile
  must not cover those either.
- Produces: `render_harbor(..., captain: bool = True, coal: int | None = None) -> Text` and
  `harbor.coal_pile(n: int) -> list[str]` (rows of the sprite, bottom row last; `[]` for 0).

- [ ] **Step 1: Write the failing tests:**

  ```python
  def test_no_coal_argument_draws_today_s_harbor(...):
      assert render_harbor(ags, boats, 60, 10, 0, coal=None) == render_harbor(ags, boats, 60, 10, 0)

  def test_the_pile_grows_with_the_queue():
      sizes = [sum(len(r.strip()) for r in coal_pile(n)) for n in (0, 1, 3, 6, 20)]
      assert sizes[0] == 0 and sizes == sorted(sizes) and sizes[1] < sizes[2] < sizes[3] == sizes[4]
      assert all(len(r) <= 7 for n in (1, 3, 6) for r in coal_pile(n)) and len(coal_pile(20)) <= 3

  def test_the_pile_sits_on_the_quay_and_never_covers_a_boat(...):
      # with coal=3 the pile's cells are in the rightmost 7 columns above the waterline, and every cell a boat
      # drew with coal=None is unchanged.
  ```

- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement:** three sizes (1 to 2, 3 to 5, 6 or more
  items), block characters in a dim grey, drawn before the boats so a boat always wins a shared cell;
  skipped when the harbor is narrower than `LABEL_MIN_W` (`harbor.py:19`). `app.py` passes
  `coal=upnext.unstarted(view)` on a controller with a queue, else `None`.
  **Step 4: Run** `.venv/bin/pytest -q tests/test_harbor.py tests/test_app.py tests/test_make_harbor_gifs.py`.
  Expected: PASS.
- [ ] **Step 5: Commit** with message `Harbor: a coal pile the size of the queue`.

### Task 19: Controller practice, README, docs and notes

**Files:**
- Modify: `agent_panel/assets/controller-practice.md`: a new `## Up next` section after `## Merging`
  (`:115` on master). Leave `## What waits on the user` (added by `agent/your-turn`, provisional) as it is.
- Modify: `README.md`: a short "Feeding Up next" section after "Example: a GitHub Project as your outboard
  brain" (`README.md:151`).
- Modify: `docs/agent-session.md` (an `## Up next and the queue` section after the section on what `done` does, `:213`),
  `docs/agent-panel.md` (the read-only promise, `:115-121`; Up next in "Reading the display", `:79`),
  `ai-ops/local-config/agent-session-lua.md` (a "Fleet queue" section: state files, the JSON, the frozen-surface
  changes), the `bin/agent-session` header.
- Test: `tests/test_queue.py`

**Interfaces:**
- Consumes: every command and message above.

- [ ] **Step 1: Write the failing tests:**

  ```python
  def test_practice_doc_teaches_the_queue_rules():
      text = (ROOT / "agent_panel" / "assets" / "controller-practice.md").read_text()
      assert "## Up next" in text and "\u2014" not in text
      for must in ("agent-session queue suggest", "never apply", "agent-session queue setup",
                   "agent-session queue add", "Done in", "done <date>", "queue --json"):
          assert must in text

  def test_docs_list_every_queue_subcommand_key_and_source():
      text = (ROOT / "docs" / "agent-session.md").read_text() + (ROOT / "docs" / "project-config.md").read_text()
      for word in ("queue add", "queue order", "queue link", "queue after", "queue done", "queue rm", "queue suggest",
                   "queue apply", "queue reject", "queue setup", "queue sync", "DEPLOY_REF", "DEPLOY_TAG_PATTERN",
                   "MERGE_CHECK", "QUEUE_SOURCE", "QUEUE_META", "QUEUE_NUDGE", "QUEUE_LOW", "roadmap-file", "gh-project"):
          assert word in text
      assert "## Feeding Up next" in (ROOT / "README.md").read_text()
  ```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Write the docs.**
  - `controller-practice.md`, "Up next": keep the order current when the user states priorities (in the
    roadmap table or the Project when the repo has a source, else with `queue add` and `queue order`); use
    `queue suggest` for your own ideas, and never apply them yourself, only when the user says yes; on the first
    queue use in a repo, run `queue setup` with the user (ask, explain the deploy, merge and order options,
    record); read an item's `description` from `queue --json` as the start of its agent's brief. With a
    `roadmap-file` source, when an item's work is merged, mark its row `done <date>` in the roadmap file, fill
    `Done in` with the PR, the release or the merge commit, and move the row to the Done list.
  - README "Feeding Up next": the three choices from the design ("Feeding Up next"), each with its one config
    line, and a pointer to `examples/ROADMAP.md` (Task 12).
  - `docs/agent-panel.md` read-only promise: the panel still runs only read-only commands and makes no network
    call itself. Add the bullet for `agent-session queue --json` (on a controller's panel, at most every 10 s,
    a 5 s limit, no autostart, errors discarded, on the Rex refresh). Say plainly that this command records
    branch tips in the state dir and, when a repo sets `QUEUE_SOURCE=gh-project ...`, `MERGE_CHECK=gh` or
    `QUEUE_META`, starts at most one background `gh` read a minute. "Reading the display": Up next, its title,
    the off-list line and `review & delete`.
  - `docs/agent-session.md` "Up next and the queue": the commands, the states, the two sources and the roadmap
    table's columns (with the design's example), the nudges, the metadata switches, with generic examples
    (`QUEUE_SOURCE=gh-project acme/7 List=Focus`, `QUEUE_SOURCE=roadmap-file ROADMAP.md`,
    `QUEUE_META=project:Kind pr`).
- [ ] **Step 4: Run** `prose-preflight` on each changed doc file and fix every HARD hit. Then the whole suite:
  `.venv/bin/pytest -q`. Expected: PASS, and the tripwire in `tests/rexserver.py:160-163` silent.
- [ ] **Step 5: Live check: the controller runs it with Nate, in the real Rex app (not a test; never a build
  agent, which skips this step and reports):** in a repo with a `gh-project`
  source, open the controller's panel, wait two minutes, and confirm `queue-source.json`'s `fetched_at` moved
  without anyone running `queue sync`. If it did not, record in `docs/agent-panel.md` that the panel's pane needs
  `gh` on its PATH. In a repo with a `roadmap-file` source, move a row up and confirm Up next follows within
  10 s.
- [ ] **Step 6: Commit** with message `Fleet queue: controller practice, README and docs`.

---

## Self-review notes

- **Spec coverage:** Goals 1 to 6: Tasks 5, 9 and 10 (1), 6 (2), 6 and 15 (3), 15 (4), 8 (5), 12 (6). Data and
  config: Tasks 3 and 5. Commands: Tasks 5, 8, 9, 10, 12. Derived state and linking: Tasks 4 and 6. Decisions 1
  to 9: Tasks 6 and 7 (1), 14 and 15 (2, 3, 4, 9), 6 (5), 12 (6), 8 (7), 6 (8). Merge detection: Tasks 11 and
  12. Revision 2026-12-06: Task 6 (merge target), 9 (source), 4 and 6 (auto-link), 12 (setup), 15 (panel).
  Metadata: Tasks 3, 11, 12, 15. Revision 2026-12-07: naming and "Feeding Up next" (Tasks 12, 15, 19); seam 1
  (Tasks 4, 6, 9, 13); seam 2 (Tasks 15, 17, 18); seam 3 (Task 16); seam 4 (Tasks 3, 10, 12, 19); seam 5
  (Task 15's `available`). Controller practice: Task 19.
- **Not built, by the design:** other source types, other providers, any write to GitHub or to a roadmap file,
  any fetch, the ship's log, rank pennants.
- **Unverified and labelled:** OPEN QUESTIONS 1 to 6 (decisions 7 to 13 are Nate's), the GraphQL query in Task 2, the `.venv` recipe, and every
  Phase B cite to `dcea7e3`.
- **Type consistency checked:** `queue --json` field names (Task 5) against Task 14's consumed list;
  `UpNextView` (Task 14) against Tasks 15 to 17; `queue_model.links`/`tickets` (Task 4) against Tasks 6, 9 and
  13; `HeaderParts`/`fit_header` (Task 16) against `paint`.
- **Proportion:** the plan is about three times the design's length. It holds no function bodies; the length is
  test assertions and the exact messages they pin.

## Changes in this refresh (2026-12-07, against the 2026-12-06 plan)

- **Changed:** Task 3 (a `roadmap-file` source type with an optional heading; the key table is now in
  `docs/project-config.md`); Task 4 (whole-token linking, `#<n>` ids, no link when two agents match, finished
  rows, epics, the shared case file); Task 5 (more item fields, `epics`, `--source local`, cites); Task 6
  (`ships.program_status` replaces the gone `root_status`; every agent worktree links, open or not; the checked-out
  branch); Task 7 (links by the new rule, sources included); Task 9 (issue and PR cards get `#<n>`; one `source`
  shape for both types); Task 11 (was 10; no `agent/#<n>` branches); Task 12 (was 11; asks where the order lives,
  prints the starter table, `examples/ROADMAP.md`); Task 18 (was 13; the coal pile, now fed by `upnext`).
- **Added:** Task 10 (the `roadmap-file` source and its parser), Task 13 (`TICKET` in `labels.py`), the Phase A
  checkpoint, Task 14 (the queue read on the Rex refresh, replacing the old `QueueStatus` thread), Task 15 (Up
  next, replacing the old "Queue block"), Task 16 (the header's drop order), Task 17 (stale off-list worktrees).
- **Dropped:** the old Task 12's Queue block between the table and the harbor, its 8-row cap, its inferred-row
  fallback (the off-list line replaces it), and `fit_header(base, marks, width)` dropping marks from the right.
- **Renumbered:** old 10, 11, 12, 13, 14 are now 11, 12, 14 to 16, 18, 19.

