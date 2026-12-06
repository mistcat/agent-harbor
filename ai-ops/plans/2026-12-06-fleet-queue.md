# Fleet Queue Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give each repo a work queue kept by `agent-session queue ...`, with live state derived from git,
Rex and (optionally) GitHub, and show it with nudges in the controller's `agent-panel`.

**Architecture:**
- **Lua, under `rex do`:** a pure model (`queue_model.lua`: ids, order, suggestions, derived state) with
  file and git I/O at the edge (`queue.lua`), GitHub reads in a separate refresh that never runs inside a
  read (`queue_source.lua`), and setup (`queue_setup.lua`). New config keys in `config.lua`.
- **State:** user intent in `$STATE/queue.json`, written only by explicit commands. Everything a read
  learns (branch tips, source cards, PR data) lives in separate cache files, so the panel's 10 s read
  can never lose a user's write.
- **Python panel:** a bounded reader of `agent-session queue --json` (`queuestatus.py`), a pure renderer
  and nudge rule (`queueview.py`), a Queue block in `app.py`, a coal pile in `harbor.py`.

**Tech Stack:** Lua 5.1 under `rex do`; bash launcher; Python 3.11 (Textual, Rich); pytest outcome tests
on a private Rex server (`tests/rexserver.py`); luaunit suites (`tests/lua/`); `gh` (always a fake on
PATH in tests).

**Spec:** `ai-ops/specs/2026-12-04-fleet-queue-design.md` (approved 2026-12-06). Read it with this plan.
"Decision n" means its "Decisions from the builder check"; "Revision decision n" means "Builder check on
the revision".

## Global Constraints

- Rex embeds Lua 5.1: no `goto`, no `//`, no `utf8` library, no `\u` string escapes. The luaunit suites
  run under host Lua 5.4 and under `rex do` (`tests/test_lua_units.py:1-4`, `:34-49`).
- Tests that touch Rex use the private server only (`rex_server` fixture, `tests/rexserver.py:118-155`).
  Never the user's real server. Never a real `claude`. Never the real GitHub: every `gh` call in a test
  reaches the fake `gh` in `fakes.dir` (Task 2).
- Every existing user-visible output line is frozen unless the spec changes it. The only existing
  surfaces this plan changes are listed under "Frozen surfaces this plan changes".
- The panel stays read-only. It learns the queue only through `agent-session queue --json`. It never reads
  the state files and never calls `gh`.
- The queue never writes to GitHub and never runs `git fetch`.
- `.agent-session/config` stays text that is never executed. Only `queue setup` writes it.
- Exact values from the spec: `QUEUE_NUDGE` default `1`; `QUEUE_LOW` default `1`; `MERGE_CHECK` default
  `git`; panel call every 10 s with a 5 s timeout; last good result kept 60 s; source cache fresh for
  60 s; each `gh` call bounded at 4 s; an unmerged branch's PR rechecked at most every 5 minutes; overlay
  entries kept 7 days after their card leaves; the last 3 merged items shown for 24 h; at most 3
  suggestions and at most 8 queue rows in the panel.
- Never run `install.sh` from a worktree. Never touch `~/.local/bin`.
- Pushing, merging, tagging and installing are Nate's call each time.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Prose in docs and messages: short plain sentences, no em dashes. In code, write the card-title dash as
  `":"` (Python) or `":"` (Lua).
- The worktree has no `.venv` (checked 2026-12-06). Make one before Task 1:
  `python3 -m venv .venv && .venv/bin/pip install -e . pytest`. ASSUMPTION: that is all the suite needs
  (`pyproject.toml:6` lists only textual and rich). Whole suite: `.venv/bin/pytest -q` (`README.md:235-237`).
  One test: `.venv/bin/pytest -q tests/<file>.py::<test>`.
- Never name a Python file `queue.py`: `tests/test_agent_session.py:319` imports the standard `queue`.

## Review Focus

1. **A linked agent that has not committed yet.** Its branch tip is still on the base branch, so a plain
   ancestry check calls it merged. It must show as active. Owned by Task 6:
   `test_fresh_branch_is_not_merged`.
2. **`queue add` while the panel reads every 10 s.** A read must never rewrite `queue.json`, and two
   writers must not lose each other's item. Owned by Task 6 (`test_json_read_never_rewrites_queue_json`)
   and Task 5 (`test_concurrent_adds_keep_both`).
3. **`gh` hangs, fails halfway through the pages, or its refresh is killed.** The read still answers at
   once from the old cache, the cache is not replaced by a partial one, and a lock left behind does not
   block refreshes forever. Owned by Task 9: `test_hung_gh_never_delays_queue_json`,
   `test_partial_pages_write_nothing`, `test_stale_lock_is_retaken`.
4. **A card retitled, or two cards with the same title.** The agent link follows the card, and ids stay
   unique. Owned by Task 9 (`test_retitled_card_keeps_its_link`) and Task 4
   (`test_derive_id_makes_duplicates_unique`).
5. **A branch name used twice.** An old merged PR for `agent/def-127` must not mark a new `def-127` item
   merged, while a squash-merged branch that `done` kept must show merged. Owned by Task 10:
   `test_old_merged_pr_for_reused_branch_is_ignored`, `test_squash_merged_branch_shows_merged`.

## Verified current state (file:line, opened 2026-12-06 at 482f2eb)

- **Dispatch:** `agent-session.lua:36-71` is the `COMMANDS` table; `:73-80` requires a repo then calls
  the command with `(args, root)`. `USAGE` is `:21-29`.
- **Config:** `config.lua:41-113` parses known keys; an invalid value dies (`:83-86` is the
  `MERGE_TARGET` shape), an unknown key only warns (`:109`). A value keeps everything after the first
  `=` (`:51`), so `QUEUE_SOURCE=gh-project acme/7 List=Focus` arrives whole. Defaults are set in
  `load` (`:133-149`); `merge_target` defaults to `local` (`:144`). `cfg.state` is
  `<state home>/agent-session/<prefix without its dash>` (`:164-166`). `cfg.base` is origin's default
  branch or `master` (`:124-130`, `:175`).
- **The state dir may not exist.** Only `controller` creates it (`controller.lua:212`).
- **Helpers:** `util.run` wraps `rex.exec`, never raises, and returns `ok, code, signal, stdout, stderr`
  only (`util.lua:109-119`). `util.write_atomic` is tmp plus rename (`:257-273`). `util.json` encodes any
  table that is not a `util.json_object` as an array (`:338-355`), so every JSON object must be built
  with `util.json_object` (`:323-325`). There is no JSON decoder in `util.lua`; `rexids.lua:213` uses
  `rex.json.decode`. `util.which` finds a program on the caller's PATH (`:180-193`).
- **`done`'s merge rule:** `worktree.lua:586-595`. The target is `origin/<base>` with
  `MERGE_TARGET=origin`, else the local base (`:587`); merged means `merge-base --is-ancestor` passes and
  `branch -D` works (`:588-589`).
- **Agents:** `inspect.agent_names` lists the worktrees `new` made (`inspect.lua:29-35`).
  `rexids.agent_sid(cfg, name, list)` finds an agent's open session without attaching
  (`rexids.lua:156-164`); `rexids.sessions()` lists once (`:15-19`). Agent names match
  `^[a-z0-9][a-z0-9-]*$`, at most 41 characters (`worktree.lua:12-14`).
- **`__ships`:** `ships.lua:46-59`. Reading a status attaches to the session (`rexids.lua:198-204`,
  `ships.lua:22-32`).
- **Launcher:** forwards only a fixed list of environment variables to Lua
  (`bin/agent-session:151-152`); checks the server first (`:163-171`); `AGENT_SESSION_NO_AUTOSTART=1`
  adds `--autostart=false` (`:117-118`). `inbox` is finished in bash after a Lua lookup (`:173-178`).
  `rex.exec` children inherit the caller's environment (`ai-ops/local-config/rex-lua-notes.md:216-217`).
- **`rex.exec.start` children:** run with stdin `/dev/null` in the caller's process group; on a signalled
  `rex do`, Rex TERMs the process it started but not that process's children (`rex-lua-notes.md:408-415`).
  `hooks.lua:118` shows the `set -m` trick that gives a job its own process group.
- **Panel reader:** `rexstatus.py:30-48` (`run_bounded`: new session, stdout pipe, group kill on
  timeout), `:92-102` (`fetch`), `:104-128` (last-good and backoff rule), `:21-27` (constants). Each
  refresh starts its own daemon thread (`:122-123`). `_parse` keeps only each ship's `status`
  (`:64-71`). These are the lines at 482f2eb; panel-rex Phase 1 changes this file before the queue is
  built (see "Built on panel-rex Phase 1").
- **Panel wiring:** `fleet.py:186-215` (`poll`; Rex statuses read at `:209-210`, `controller` set at
  `:215`); `session.py:112-120` (`Snapshot`); `app.py:57-60` (compose: header, tree, harbor), `:117-138`
  (paint; header text at `:134`), `:140-150` (harbor rows are height minus 1 minus tree rows; hidden under
  `MIN_HARBOR_ROWS`, `:17`); `cli.py:42-43` builds the `Fleet`; `harbor.py:322-323` is `render_harbor`.
  A ship root's status is `running` or `idle` from transcripts (`session.py:187-189`) or `blocked` from
  Rex (`fleet.py:89-95`); its `worktree` is the folder name (`fleet.py:84`).
- **Tests:** the `world` fixture (`tests/conftest.py:10-18`, `tests/test_outcomes.py:71-113`) puts the
  private `rex` shim, then `fakes.dir`, then the directories holding git and jq on PATH
  (`test_outcomes.py:36-45`, `:90`). A test shadows a program by putting a script in a directory at the
  front of PATH (`tests/test_new_interrupt.py:19-25`, `tests/test_new_finished_signal.py:42-53`). The
  fakes are written by the `fakes` fixture (`tests/rexserver.py:202-213`). The Lua test stub has no
  `rex.json` (`tests/lua/helper.lua:35-42`), under `rex do` as well.
- **Usage is pinned in five places:** `agent-session.lua:21-29`, the `bin/agent-session` header (`:4-11`),
  the `bin/agent-session-inbox` heredoc, `tests/test_outcomes.py:432-439`, and
  `tests/test_agent_session.py:727-734` (the inbox copy must equal the Lua one).

## Corrections to the spec (verified; carried into the tasks)

1. **`rex.exec` does take a timeout.** The spec says it has none and cites `util.lua:109`. The Rex docs
   list `timeout` (TERM, then KILL two seconds later) and a `timed_out` result field
   (`ai-ops/local-library/rex-docs/lua.md:487`, `:500`). Only the default is unbounded, and `util.run`
   drops `timed_out` (`util.lua:117-118`). Task 1 confirms the option on the installed Rex; the
   `rex.exec.start` plus timed wait form (`lua.md:526-529`) is the fallback.
2. **Rex documents `detach = true`** for `rex.exec.start` (`lua.md:520`, `:535`). The spec does not
   mention it. Task 1 tries it beside the process-group form.
3. **"The same background thread" does not exist.** `RexStatus` starts a new daemon thread per refresh
   (`rexstatus.py:122-123`). The queue reader follows the same pattern with its own instance.
4. **"Derived state, computed on read, never stored" is not fully true of the spec itself.** Decision 1
   stores tip SHAs, the revision caches merged PR results, and "last 3 merged for 24 h" needs a
   first-seen-merged time. This plan stores those in `queue-seen.json` and `queue-meta.json`, never in
   `queue.json`.
5. **"Reads record the tip SHA" meets "all writes are explicit commands".** Resolved the same way: reads
   write only `queue-seen.json`. `queue.json` is written only by explicit commands.
6. **The panel does not know which sessions are open, at 482f2eb.** Decision 2 counts an agent as idle
   "only if its session is open", but `rexstatus._parse` keeps only the status (`rexstatus.py:64-71`).
   panel-rex Phase 1 closes this before the queue is built: every ship root carries `rex_open`. So
   `queue --json` carries no agent list, and the queue plan changes nothing in `rexstatus.py`.
7. **The README says the panel never touches the network** (`README.md:123`). A panel read can now start a
   detached `gh` refresh. The panel itself still makes no network call. Task 14 rewords the promise.
8. **"Unknown providers are a config error (like other keys)":** unknown keys only warn
   (`config.lua:109`); invalid values die. An unknown `QUEUE_META` provider dies, as an invalid value.
9. **The known-good client query covers less than the revision needs.** It reads `user(login:)` only, one field by
   name, and draft-issue titles only
   (a client repo's documented query, not in this repo). Org owners, other
   field types and non-draft cards are unproven (Task 2).
10. **The real `gh` is reachable from tests today.** `git` is in `/opt/homebrew/bin`, `gh` is too, and
    that directory goes on the test PATH (`test_outcomes.py:36-45`). Task 2 puts a refusing fake `gh` in
    the shared fakes first.

## Built on panel-rex Phase 1 (the contract for every panel task here)

The panel-rex plan's Phase 1 is built before this plan's Tasks 12 and 13. Its contract is the
"Interfaces (what Phase 1 produces)" block, `../panel-rex/ai-ops/plans/2026-12-06-panel-rex-integration.md` `:596-610`.
Nothing here is verified against code yet, because that code does not exist at 482f2eb. ASSUMPTION:
Phase 1 lands with the names in that block. Task 12 starts by checking them.

- **Idle and available** is the contract's expression, used as written (`:605-607`):
  `not a.controller and a.rex_open is True and a.status == "idle" and a.state_from != "none"`.
  `state_from == "none"` is this spec's "unknown". With no fresh Rex read, `rex_open` is `None`, so
  nothing counts as idle and no nudge shows.
- **The roster** is Phase 1's: one root `Agent` per ship, with or without a transcript (`:597-599`).
  The queue links an item to a ship by `item["agent"] == a.worktree` on a non-controller root.
- **The activity line** is Phase 1's `tree.detail_parts(a, now)` (`:414-419`). A queue row for a linked
  item shows those parts. The queue builds no second renderer.
- **The reader** is `RexStatus.read(root, every)` (`:345-347`, `:608`), the whole parsed object under the
  last-good and `STALE_S` rules.
- **The header** already carries Phase 1's Rex mark, `" · rex stale 40s"` or `" · no rex"`, after the
  ships and done counts (`:432-434`). The queue's cues go after it.
- **Line numbers** given for `agent_panel/*.py` in Tasks 12 and 13 are from 482f2eb. Find the same code
  after Phase 1; do not trust the numbers.
- **What the Lua side still keeps:** each item's own `open` flag, because the item's state word (`open`,
  `closed`) and auto-link by name are decided in Lua, for the plain list as much as for the panel.

## Frozen surfaces this plan changes (flagged for Nate)

- **Usage:** one line is added after `agent-session panel [name]`, in all five places above:
  `agent-session queue [add|order|link|after|done|rm|suggest|suggestions|apply|reject|setup|sync|help] ...`
- **Panel header:** gains ` · coal: low` or ` · coal: empty`, and ` · <owner>/<n> stale <age>`, only on a
  controller's panel and only when the condition holds. They come after panel-rex Phase 1's Rex mark, in
  the order Rex mark, coal, source, and drop from the right when the header is too narrow (Task 12,
  `test_header_marks_keep_one_order_and_drop_from_the_right`). Otherwise the header is byte-for-byte
  as Phase 1 leaves it.
- **README "Read-only promise":** reworded (Task 14).
- Nothing else. `done`, `ls`, `__ships`, `new` and `controller` print exactly what they print today.

## Decisions this plan makes (builder's discretion; check these)

- **State files in `$STATE`:**
  - `queue.json`: `{version=1, items=[{key, id, title, order, agent, branch, after, done, deployed,
    done_at, merged_sha, created_at}]}`. `done_at` is when `queue done` marked it. Local mode: `key == id`. Source mode: entries are the overlay, `key` is
    the card's node id, and `order` and `title` are ignored.
  - `queue-suggestions.json`: `{version=1, suggestions=[{sid, op, id, title, order, agent, other,
    deployed, created_at}]}`. `sid` is `s<n>`, one more than the highest in the file.
  - `queue-seen.json`: `{version=1, items={<key>={id, title, branch, sha, moved, merged_at,
    card_seen_at}}}`. Written by reads, only when something changed.
  - `queue-source.json`: `{version=1, source, fetched_at, cards=[{key, title, fields, assignees}]}`,
    the non-archived cards that pass the filter, in board order.
  - `queue-meta.json`: `{version=1, project={fetched_at, cards}, pr={<branch>={fetched_at, number,
    state, draft, review, checks, head_sha, merge_sha}}}`.
  - `queue-refresh.json`: `{attempted_at, finished_at, errors={source, project, pr}}`.
  - Lock directories `queue.lock` (writers, stale after 10 s) and `queue-refresh.lock` (stale after
    120 s). `mkdir` is the atomic step; Lua 5.1 has no exclusive create.
  - `queue-notice-shown`: marker for the first-use notice.
- **Item ids** follow the agent-name rule, so an agent named like an item links itself.
- **Merged by ancestry needs a branch that has moved.** A live branch counts only if its reflog has more
  than one entry (it has had a commit since it was made) and its tip is an ancestor of the target. A
  recorded tip (`queue-seen.json`) counts only if `moved` was set. `merged_sha` set by `done` or
  `queue done` always counts.
- **A merged PR counts only if its head SHA equals the recorded tip.** That is what stops an old PR for a
  reused branch name.
- **`queue --json` never attaches to a session.** It reports `open` per item, and no agent list. The
  panel takes working, idle, blocked and open from its own rows (Decision 4: "ship statuses keep coming
  from `__ships`"; panel-rex Phase 1 puts them on each ship root).
  The plain list does read each linked open agent's Rex state, through the same code `__ships` uses.
- **Stale source** means the cache is more than 120 s old: a refresh was due and did not land.
- **Refresh throttle:** a refresh is started at most once per 60 s, whether or not the last one worked
  (`queue-refresh.json.attempted_at`), so a signed-out `gh` is not retried every 10 s.
- **The panel's own fallback** (no queue result for 60 s) lists Phase 1's ship roots by name, marked
  inferred, without "stacks on". Ancestry order is computed only in Lua.
- **Stale refs reminder:** printed when `.git/FETCH_HEAD` exists and is over a day old and the repo uses
  `MERGE_TARGET=origin`, `DEPLOY_REF` or `DEPLOY_TAG_PATTERN`.
- **`gh` setup failures:** `--merge-check gh` with no working `gh` dies and records nothing.
  `--source` with no working `gh` records the source and warns, unless local items need migrating, in
  which case it dies and changes nothing.

## OPEN QUESTIONS (each is answered by Task 1 or Task 2 before anything depends on it)

- **OPEN QUESTION 1 (Task 1):** Does a child started from a `rex do` script outlive it when the script
  ends through `os.exit` (`util.lua:104`) and the caller is `run_bounded` (pipe, new session)? Two
  candidates: `rex.exec.start(..., {detach = true})` and a `set -m` background job.
- **OPEN QUESTION 2 (Task 1):** Does `rex.exec`'s `timeout` work on the Rex the tests find
  (`tests/rexserver.py:24-34`)? The Rex integration review found the `rex` on PATH older than the docs.
- **OPEN QUESTION 3 (Task 1):** Can a `rex do` script read a line from the terminal with `io.read`?
- **OPEN QUESTION 4 (Task 2):** The GraphQL shapes beyond the known-good client query: `fieldValues` fragments for
  text, number, date, iteration and user fields; `organization(login:)` for org-owned projects; `Issue`
  and `PullRequest` content; passing an integer variable with `gh api graphql -F`.
- **OPEN QUESTION 5 (Task 2):** The value shapes of `gh pr list --json` fields. The field names exist in
  gh 2.106.0 (`gh pr list --json` lists `number, state, isDraft, reviewDecision, statusCheckRollup,
  mergeCommit, mergedAt, headRefOid`); what each holds is unverified.
- **OPEN QUESTION 6 (Task 2):** What `gh auth status` exits with when signed out, and how a missing
  `project` scope shows.
- **ASSUMPTION (checked by hand in Task 14):** the detached refresh usually starts from the panel, which
  runs in a Rex pane with Rex's own environment, not the user's shell (`rex-lua-notes.md:216-217`). It
  assumes `gh` is on that PATH and signed in there. If not, the source shows `gh not found` and
  `queue sync` from a shell still works.
- **For Nate:** Task 2 step 1 (captured samples are scrubbed to generic titles, ids, owners and numbers before they are committed: agent-harbor is public) reads one of Nate's real private GitHub Projects and a PR list once, by hand,
  read-only, to capture samples. **Approved by Nate 2026-12-06,** together with the three frozen-surface
  changes above: the new `agent-session queue ...` usage line, the controller-panel header cue, and the
  reworded README read-only promise.

---

### Task 1: Spike: a detached child, a bounded `gh`, and stdin under `rex do`

The gate for Tasks 9 to 11. Scratch scripts only; nothing under `agent_panel/` changes.

**Files:**
- Create (scratch dir, not committed): `spike_detach.lua`, `spike_timeout.lua`, `spike_stdin.lua`,
  `spike.py`
- Modify: `ai-ops/local-config/rex-lua-notes.md` (append "Detached children, exec timeout and stdin
  (fleet queue Task 1, 2026-12-06)")

**Interfaces:**
- Produces: three recorded answers, named `DETACH = "option" | "job" | "none"`,
  `EXEC_TIMEOUT = true | false`, `LUA_STDIN = true | false`. Tasks 9 and 11 read them from the notes.

- [ ] **Step 1: Write `spike.py`.** It starts a private server the way `tests/rexserver.py:118-147` does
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
    `queue --json --refresh`, and Task 12 passes `--refresh` at most once a minute with a 20 s timeout
    (the spec's stated fallback).
  - `EXEC_TIMEOUT = false`: Task 9's `bounded` uses the `start`, `wait(4)`, `kill` form.
  - `LUA_STDIN = false`: Task 11 asks its questions in the bash launcher, the way `inbox` is finished in
    bash (`bin/agent-session:173-178`), and calls Lua with flags.
  - Report which branches were taken.
- [ ] **Step 6: Commit** `git add ai-ops/local-config/rex-lua-notes.md` with message
  `Fleet queue: spike notes for detached children, exec timeout and stdin`.

### Task 2: A fake `gh` for every test, and real samples behind it

**Files:**
- Create: `tests/fakegh.py`, `tests/test_fakegh.py`, `tests/fixtures/gh/project-page-1.json`,
  `tests/fixtures/gh/project-page-2.json`, `tests/fixtures/gh/pr-list.json`,
  `tests/fixtures/gh/README.md`
- Modify: `tests/rexserver.py:202-213` (the `fakes` fixture)

**Interfaces:**
- Produces:
  - `tests.fakegh.install(world, *, pages=None, prs=None, auth=0, delay=0.0, fail_page=None) -> Path`:
    writes `fakes.dir/gh`. `pages` is a list of dicts (GraphQL responses, one per page); `prs` maps a
    branch to a list of PR dicts; `auth` is the exit code of `gh auth status`; `delay` sleeps before any
    answer; `fail_page=n` makes page `n` exit 1.
  - `tests.fakegh.calls(world) -> list[list[str]]`: each call's argv, from `fakes.dir/gh.log`.
  - `tests.fakegh.page(cards, *, has_next=False, cursor=None) -> dict` and
    `tests.fakegh.card(node_id, title, fields=None, archived=False) -> dict`, in the exact shape of the
    captured sample.
  - `tests.fakegh.pr(number, state, head_sha, **over) -> dict`, in the shape of `pr-list.json`.
  - `GRAPHQL_QUERY` and `PR_FIELDS` as the notes record them, for Tasks 9 and 10 to copy.

- [ ] **Step 1 (needs Nate's go): capture real samples by hand.** Read-only, three commands, saved raw
  to the scratch dir:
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
- [ ] **Step 2: Write the fixtures from the samples.** Keep the structure exactly. Replace every title
  with a made-up one (`"DEF-127 : Sample defect"`, `"FEAT-255 : Sample feature"`, one with no
  key, two with the same title, one archived, one with List=Backlog) and every id with `PVTI_test_<n>`.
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
- Modify: `agent_panel/lua/agent_session/config.lua:41-113` (parse), `:133-149` (defaults)
- Modify: `README.md` (rows in the config-key table, `README.md:417-431`)
- Test: `tests/lua/test_config.lua`

**Interfaces:**
- Produces, on `cfg`: `deploy_ref` (string or nil), `deploy_tag_pattern` (string or nil), `deploy_mode`
  (`"branch"|"tag"|"manual"` or nil), `merge_check` (`"git"|"gh"|"manual"`, default `"git"`),
  `queue_nudge` (`"1"` default, or `"0"`), `queue_low` (number, default `1`), `queue_source`
  (nil, or `{ spec, type = "gh-project", owner, number, field, value }`), `queue_meta`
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
      ["QUEUE_SOURCE=trello x\n"] = "config: QUEUE_SOURCE must be 'gh-project <owner>/<number> [<field>=<value>]': 'trello x'",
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
  `load`'s table (`config.lua:133-149`), so the suite's `defaults()` (`test_config.lua:9-12`) is unchanged.
- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_lua_units.py`. Expected: FAIL (`unknown config key`
  warnings, `set_keys` is nil).
- [ ] **Step 3: Implement.** Value rules: `DEPLOY_REF` matches `^[A-Za-z0-9._/][A-Za-z0-9._/-]*$`;
  `DEPLOY_TAG_PATTERN` matches `^[A-Za-z0-9._/*?%[%]][A-Za-z0-9._/*?%[%]-]*$`; the source owner matches
  `^[A-Za-z0-9][A-Za-z0-9-]*$`; a source field or value holds no control character, quote or backslash;
  project field names in `QUEUE_META` hold no space or comma. Add the nine keys to the README table with
  their defaults.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_lua_units.py`. Expected: PASS (both runs).
- [ ] **Step 5: Commit** `git add agent_panel/lua/agent_session/config.lua tests/lua/test_config.lua README.md`
  with message `Config: queue, deploy and merge-check keys, and a config writer`.

### Task 4: The queue model (pure Lua)

**Files:**
- Create: `agent_panel/lua/agent_session/queue_model.lua`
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
  - `M.from_source(cards, overlay_items, seen, now) -> items` (Task 9 uses it).
  - `M.auto_link(items, agents)`: `agents` is a list of `{ name, open }`.
  - `M.derive(items, facts, now) -> items`. `facts = { merged = {key -> sha or true}, deployed =
    {key -> true}, open = {agent -> true}, worktree = {agent -> true}, rex = {agent -> state} }`. Sets on
    each item: `state`, `open`, `merged`, `deployed`, `waiting`, `next`, `hidden`.
  - `M.infer(agents, contains) -> rows`. `agents` is a list of `{ name, branch, sha }` not linked to an
    item; `contains[a][b]` is true when `b`'s tip contains `a`'s tip and the tips differ.
  - `M.row(item) -> string`, `M.encode(q) -> string`, `M.encode_suggestions(s) -> string`.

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
  function TestAutoLink:test_open_agent_named_like_the_item()
    -- item "def-127" with no agent and an open agent "def-127": agent == "def-127"; an explicit link is kept
  end
  ```

  Fill the three commented tests with assertions in the same style; each comment names the expected
  result.
- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_lua_units.py`. Expected: FAIL (module not found).
- [ ] **Step 3: Implement.** Rules the signatures do not determine:
  - `derive_id`: a leading `^%s*(%a+)%-(%d+)` gives `<letters>-<digits>` lowercased. Otherwise lowercase
    the title, turn each run of bytes outside `[a-z0-9]` into one `-`, trim dashes, cut to 30 bytes, use
    `item` when empty. Then append `-2`, `-3`, ... until not in `taken`.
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
    spaces; `<tags>` is `" " .. tags` when the item has any (Task 10); `<hint>` is `"  -> waits for y"`,
    `"  -> stacks on x"` or `"  (inferred)"`.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_lua_units.py`. Expected: PASS (both runs).
- [ ] **Step 5: Commit** `git add agent_panel/lua/agent_session/queue_model.lua tests/lua/test_queue_model.lua`
  with message `Fleet queue: the pure model (ids, order, suggestions, derived state)`.

### Task 5: `agent-session queue`: storage, the write commands, the list

**Files:**
- Create: `agent_panel/lua/agent_session/queue.lua`
- Modify: `agent_panel/lua/agent-session.lua:21-29` (usage line), `:36-71` (`COMMANDS.queue`)
- Modify: `bin/agent-session:4-11` (header), `bin/agent-session-inbox` (usage heredoc)
- Modify: `tests/test_outcomes.py:432-439` (the `USAGE` constant gains the new line)
- Test: `tests/test_queue.py` (new), `tests/queuehelp.py` (new, shared helpers)

**Interfaces:**
- Consumes: Task 4's `queue_model`; `rex.json.decode` (as `rexids.lua:213` uses it).
- Produces:
  - `queue.queue(args, cfg, usage) -> exit code`: the dispatcher for `args.argv[2]`.
  - `queue.load(cfg) -> q, exists` and `queue.save(cfg, q)`; `queue.with_lock(cfg, fn)`.
  - `queue.path(cfg, name) -> string` for `$STATE/<name>`.
  - `queue --json` version 1, an object with keys in this order: `version`, `now`, `exists`,
    `setup_done`, `config` (`nudge`, `low`, `deploy_mode`, `merge_check`, `merge_target`), `source`,
    `items`, `suggestions`, `providers`, `stale_refs`. In this task `source` is null,
    `providers` is `[]`, and each item has `id, key, title, order, agent, branch, after,
    state, open, merged, deployed, waiting, next, inferred, stacks_on, merged_at, hidden, meta`.
- Test inventory: `test_usage_text_and_exit_code`, `test_usage_outside_a_repo`
  (`tests/test_outcomes.py:442-457`) and `tests/test_settings.py:231`: keep, they read the changed
  `USAGE` constant. `test_inbox_usage_text_matches_the_lua_usage` (`tests/test_agent_session.py:727-734`):
  keep, it passes once the heredoc has the line too.

- [ ] **Step 1: Write the failing tests** in `tests/test_queue.py`. Shared helpers, in a new
  `tests/queuehelp.py` that every queue test module imports:
  - `q(world, *args, env=None)` runs `[SESSION, "queue", *args]` in `world.repo` with `env or world.env`.
  - `qjson(world, env=None)` runs `queue --json`, asserts exit 0 and empty stderr, returns the parsed JSON.
  - `conf(world, text="")` writes `.agent-session/config` as `"DEPLOY_MODE=manual\n" + text`.
  - `state_file(world, name)` is `world.state / "agent-session" / "proj" / name`.
  - `wait_for(fn, seconds)` polls `fn` every 0.1 s and fails the test if it is still false at the limit.
  - An autouse fixture `setup_done` calls `conf(world)`, so Task 11's first-use notice never reaches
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
      assert list(data) == ["version", "now", "exists", "setup_done", "config", "source", "items",
                            "suggestions", "providers", "stale_refs"]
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
    agent-session queue setup [--deploy-ref <ref> | --deploy-tag <glob> | --manual] [--merge-check git|gh|manual] [--source "<source>" | --no-source] [--meta "<providers>"]
    agent-session queue sync
    ```

  - Every write command runs inside `with_lock`: `mkdir -p cfg.state`, then `mkdir <state>/queue.lock`
    and write `os.time()` into `<lock>/at`; then load, change, `save`, remove the lock. If the `mkdir`
    fails, retry every 0.1 s for 3 s. A lock whose `at` is over 10 s old, or still has no `at` when the
    retries run out, is removed and retaken. A read takes no lock. (Lua has no `stat`; the time is in
    the file so the check is exact on any platform.)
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
- Modify: `agent_panel/lua/agent_session/ships.lua:22-32` (export the status reader)
- Test: `tests/test_queue_state.py` (new)

**Interfaces:**
- Consumes: `inspect.agent_names` (`inspect.lua:29-35`), `rexids.sessions`, `rexids.agent_sid`
  (`rexids.lua:15-19`, `:156-164`), `cfg.merge_target`, `cfg.base`, `cfg.deploy_ref`,
  `cfg.deploy_tag_pattern`.
- Produces:
  - `ships.root_status(sid, block)`: the existing local function (`ships.lua:22-32`), exported
    unchanged. `__ships` output must stay byte for byte (`tests/test_ships.py` is the check).
  - `queue.facts(cfg, items, opts) -> facts, agents`: `opts.rex_state` true reads each linked open
    agent's Rex state (plain list only). `agents` is a list of `{ name, open, branch, sha }`, used
    inside Lua only (auto-link, inferred rows). It is not printed.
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
      new(world, "def-127"); new(world, "other")
      q(world, "add", "DEF-127 : Loop"); q(world, "add", "Two", "--id", "two", "--agent", "other")
      assert [(i["id"], i["agent"]) for i in qjson(world)["items"] if not i["inferred"]] == [
          ("def-127", "def-127"), ("two", "other")]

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
      before = snapshot(world); qjson(world); assert snapshot(world) == before   # tests/test_ships.py:34-42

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
  - Item branch: `item.branch`, else `agent/<agent>` when linked.
  - Target: `origin/<base>` when `cfg.merge_target == "origin"`, else `cfg.base` (`worktree.lua:587`).
  - Live branch merged: the branch exists, `git reflog show --format=%H <branch>` has more than one
    line, and `merge-base --is-ancestor <branch> <target>`.
  - Recorded tip: on each read, set `seen[key].sha` to the branch tip and `seen[key].moved` once the
    reflog rule holds. With the branch gone: merged when `moved` and the recorded SHA is an ancestor of
    the target.
  - `merged_at` is set in `seen` the first time a read derives merged.
  - Deployed: the landed SHA (`merged_sha`, else the recorded tip) is an ancestor of `DEPLOY_REF`, or
    `git tag --list <pattern> --contains <sha>` prints a tag, or the item is hand-marked.
  - Stacking: for each unlinked agent tip, `git for-each-ref --contains <sha> --format=%(refname:short) refs/heads/`
    gives the branches on top of it.
  - Stale refs: `find <util.git_dir(cfg.root)>/FETCH_HEAD -mmin +1440` prints the path
    (`util.git_dir`, `util.lua:210-216`), and the repo uses `MERGE_TARGET=origin`, `DEPLOY_REF` or
    `DEPLOY_TAG_PATTERN`. ASSUMPTION: `git fetch` writes `FETCH_HEAD` even when nothing is new; the
    test's first assertion checks it.
  - No `session.attach` anywhere on the `--json` path.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_queue_state.py tests/test_queue.py tests/test_ships.py`.
  Expected: PASS.
- [ ] **Step 5: Commit** `git add agent_panel/lua/agent_session tests/test_queue_state.py` with message
  `Fleet queue: merged, deployed and stacking from git; open agents from Rex`.

### Task 7: `agent-session done` marks linked items merged

**Files:**
- Modify: `agent_panel/lua/agent_session/worktree.lua:586-595`
- Modify: `agent_panel/lua/agent_session/queue.lua`
- Test: `tests/test_queue_state.py`

**Interfaces:**
- Produces: `queue.mark_merged(cfg, agent, sha)`: under the queue lock, sets `merged_sha = sha` on every
  item linked to `agent` (explicitly, or with no link and `id == agent`). Does nothing when there is no
  `queue.json` or no such item. Prints nothing.
- Contract of the code it touches, preserved: `done` prints exactly the lines it prints today, in the
  same order, and returns the same exit code (`worktree.lua:590-600`). A failure in `mark_merged` is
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
- [ ] **Step 3: Implement.** Read the tip with `git rev-parse <branch>` before `branch -D`; after the
  `merged` branch of `worktree.lua:590-591`, call `pcall(queue.mark_merged, cfg, name, tip)`. Require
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

### Task 9: The external order source and the detached refresh

**Files:**
- Create: `agent_panel/lua/agent_session/queue_source.lua`
- Modify: `agent_panel/lua/agent_session/queue.lua` (view uses the source; `sync`; refusals)
- Modify: `agent_panel/lua/agent_session/util.lua:109-119` (pass `timed_out` through, if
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
  - `--json` `source`: `{spec, project, filter, fetched_at, age, stale, error}`.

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

### Task 10: PR lookups: `MERGE_CHECK=gh` and the metadata providers

**Files:**
- Modify: `agent_panel/lua/agent_session/queue_source.lua`, `queue.lua`, `queue_model.lua` (tags)
- Test: `tests/test_queue_meta.py` (new), `tests/lua/test_queue_model.lua` (`TestTags`)

**Interfaces:**
- Consumes: `cfg.merge_check`, `cfg.queue_meta`, `cfg.queue_meta_project`; Task 2's `PR_FIELDS` and
  `fakegh.pr`.
- Produces:
  - `queue_source.fetch_pr(cfg, branch) -> pr | nil, err`: one bounded
    `gh pr list --head <branch> --state all --limit 5 --json <PR_FIELDS>`; of several PRs, a merged one
    wins, then an open one, then the newest.
  - The refresh also: looks up each item branch that needs it (`MERGE_CHECK=gh` or `pr` in
    `QUEUE_META`), only for a branch that exists locally or has a recorded tip in `queue-seen.json`
    (so an unstarted card costs no `gh` call), at most 20 per run, skipping a branch whose cached PR is merged or closed and one
    checked under 300 s ago; fetches `QUEUE_META_PROJECT` when `project` is configured with no source.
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

  def test_merged_pr_is_cached_for_good_and_open_ones_recheck_every_five_minutes(world):
      # after one sync with a MERGED pr: three more syncs make no further `pr list` call for that branch.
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
  `agent/<agent>`, else `agent/<id>`; it is looked up only under the rule in Interfaces.
- [ ] **Step 4: Run** `.venv/bin/pytest -q tests/test_queue_meta.py tests/test_queue_source.py tests/test_lua_units.py`.
  Expected: PASS.
- [ ] **Step 5: Commit** with message
  `Fleet queue: merged PRs through gh, and project and PR tags on items`.

### Task 11: `queue setup` and the first-use notice

**Files:**
- Create: `agent_panel/lua/agent_session/queue_setup.lua`
- Modify: `agent_panel/lua/agent_session/queue.lua` (dispatch, notice),
  `bin/agent-session:144-156` (add `"stdin_tty":true|false` to the args JSON)
- Test: `tests/test_queue_setup.py` (new)

**Interfaces:**
- Consumes: `config.set_keys`, `config.validate` (Task 3); `queue_source.bounded`, `fetch_project`
  (Task 9); Task 1's `LUA_STDIN`.
- Produces: `queue_setup.setup(args, cfg) -> exit code`. Flags: `--deploy-ref R`, `--deploy-tag P`,
  `--manual`, `--merge-check git|gh|manual`, `--source "<spec>"`, `--no-source`, `--meta "<providers>"`.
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
      out = run_on_pty(world, ["queue", "setup"], answers=["1", "origin/production", "1", "n"])
      assert "How does this repo deploy?" in out and "How does this repo merge agent work?" in out
      text = (world.repo / ".agent-session" / "config").read_text()
      assert "DEPLOY_MODE=branch\n" in text and "MERGE_CHECK=git\n" in text
  ```

  Write the commented test out. `run_on_pty` uses `pty.openpty` for stdin and a 30 s limit. This module
  does not use the `setup_done` fixture: every test starts with no `.agent-session/config`.
- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_queue_setup.py`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - The questions, in order: deploy (1 a branch, 2 a tag pattern, 3 manual or none; then the ref or
    glob), merge (1 locally, 2 through GitHub PRs; on 2 with no working `gh`, explain what is needed
    and offer 3 hand-marking), "Does the order live in a GitHub Project? (y/n)" then owner, number and
    optional filter, then the metadata providers it can detect (asked only with a GitHub `origin` and a
    working `gh`; the test world's origin is a local path, so the test answers four questions). Each question prints one line per
    option saying what it means.
  - `gh` is working when `gh auth status` exits 0 within 4 s. The project scope is checked by one
    bounded page read; on failure print `fix it with: gh auth refresh -s project`.
  - Choosing a deploy mode removes the other mode's key.
  - `setup` runs `mkdir -p cfg.config_dir` before `set_keys`: the directory may not exist
    (`config.lua:135` only names it).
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

### Task 12: The panel's Queue block, nudges and header cues

Built after panel-rex Phase 1. Read "Built on panel-rex Phase 1" above first.

**Files:**
- Create: `agent_panel/queuestatus.py`, `agent_panel/queueview.py`
- Modify: `agent_panel/session.py` (`Snapshot`), `agent_panel/fleet.py` (`__init__`, `poll`),
  `agent_panel/app.py` (CSS, compose, paint, the header line), `agent_panel/cli.py` (the `Fleet` call)
- Test: `tests/test_queuestatus.py`, `tests/test_queueview.py`, `tests/test_app.py`

**Interfaces:**
- Consumes, from this plan: `queue --json` version 1 (Tasks 5, 6, 8, 9, 10).
- Consumes, from panel-rex Phase 1 (`../panel-rex/ai-ops/plans/2026-12-06-panel-rex-integration.md`):
  - `Agent.rex_open`, `rex_state`, `rex_msg`, `rex_since`, `state_from`, `controller`, `worktree`
    (`:348-350`, `:600-604`);
  - the "idle and available" expression (`:605-607`);
  - `tree.detail_parts(a: Agent, now: float) -> list[str]` (`:414-419`);
  - `RexStatus.read(root, every) -> dict | None` (`:345-347`);
  - `Snapshot.rex_age`, `Snapshot.rex_expected` and the header's Rex mark (`:426-434`);
  - `Fleet(…, in_rex=…)` (`:428-431`).
- Produces:
  - `queuestatus.QUEUE_TIMEOUT_S = 5.0`, `QUEUE_REFRESH_S = 10.0`;
    `class QueueStatus(RexStatus)` overriding `fetch(root) -> dict | None` (runs `queue --json`, returns
    the parsed model or `None`) and adding `queue(root) -> dict | None`, which is
    `self.read(root, QUEUE_REFRESH_S)`: Phase 1's last-good, backoff and 60 s rule, unchanged.
  - `Snapshot.queue: dict | None = None`, set by `Fleet` on a controller only.
    `Fleet(..., queue: QueueStatus | None = None)`.
  - `queueview.available(agents: list[Agent]) -> int`: how many roots satisfy Phase 1's expression.
  - `queueview.ship_for(item: dict, agents: list[Agent]) -> Agent | None`: the non-controller root whose
    `worktree == item["agent"]`.
  - `queueview.unstarted(q: dict) -> int`: visible, not inferred items in state `queued`, `next` or
    `waiting`.
  - `queueview.nudge(q: dict, idle: int) -> list[str]` (at most 3 lines; `[]` when quiet)
  - `queueview.coal_cue(q: dict | None, idle: int) -> str` and `queueview.source_cue(q: dict | None) -> str`
    (each `""` when quiet)
  - `app.fit_header(base: str, marks: list[str], width: int) -> str`
  - `queueview.fallback(agents: list[Agent]) -> dict` (a version 1 model with one inferred row per
    non-controller ship root)
  - `queueview.render_queue(q: dict, agents: list[Agent], width: int, now: float, max_rows: int = 8) -> Text`
  - `MAX_SUGGESTIONS = 3`.

- [ ] **Step 0: Check the contract against the built code.** Open `agent_panel/model.py`,
  `agent_panel/tree.py`, `agent_panel/rexstatus.py` and `agent_panel/app.py` as Phase 1 left them. Confirm
  each consumed name above exists with that signature, and confirm `RexStatus.read` returns what `fetch`
  returned (so a subclass that overrides `fetch` gets its own object back). If `read` checks for a
  `"ships"` key, override that check too. Write the real `file:line` of each into this task before
  going on. If Phase 1's Task 7 was not built, `state_from` is `"rex"` only for blocked ships and
  placeholders (`:610`); the expression still works as written.

- [ ] **Step 1: Write the failing tests.**

  `tests/test_queuestatus.py` (the `FakeRunner` of `tests/test_rexstatus.py`):

  ```python
  def test_runs_queue_json_without_autostart_bounded_and_quiet(tmp_path):
      run = FakeRunner(json.dumps(model(items=[])))
      got = QueueStatus(runner=run, exe=EXE, background=False).queue(tmp_path)
      (argv, kw), = run.calls
      assert argv == [EXE, "queue", "--json"] and got["version"] == 1
      assert kw["env"]["AGENT_SESSION_NO_AUTOSTART"] == "1" and kw["timeout"] == QUEUE_TIMEOUT_S == 5.0
      assert kw["stderr"] == subprocess.DEVNULL and kw["stdin"] == subprocess.DEVNULL

  def test_one_call_per_ten_seconds_and_last_good_for_sixty(tmp_path):
      # clock at 100: five queue() calls make one runner call; at 110 a second. Then the runner fails:
      # the result stays until the last good read is 60 s old, then it is None.

  def test_wrong_version_or_shape_is_none(tmp_path):
      for out in ("not json", '{"version": 2, "items": []}', '{"version": 1}', "[]"):
          assert QueueStatus(runner=FakeRunner(out), exe=EXE, background=False).queue(tmp_path) is None

  def test_the_ships_reader_is_untouched(tmp_path):
      # one FakeRunner answering by argv: RexStatus.read still returns the __ships object and
      # QueueStatus.queue the queue model; neither sees the other's result.

  def test_only_a_controller_reads_the_queue(tmp_path):
      # a Fleet whose flagship is the main checkout calls QueueStatus once and sets snap.queue;
      # one whose flagship is a worktree never calls it and leaves snap.queue None (tests/test_fleet.py helpers).
  ```

  `tests/test_queueview.py`. Helpers: `model(**over)` builds a version 1 model with defaults
  `exists=True`, `nudge=True`, `low=1`, no source, and `over` applied; `item(id, **over)` a visible
  `queued` item; `ship(name, status, **over)` an `Agent` ship root with `worktree=name`,
  `rex_open=True`, `state_from="transcript"` and `over` applied; `flagship(status)` the controller's
  root (`controller=True`, `rex_open=True`); `NOW = 1_800_000_000.0`.

  ```python
  def test_available_is_phase_1s_rule():
      agents = [flagship("idle"),                                  # the controller never counts
                ship("a1", "idle"),                                # counts
                ship("a2", "idle", rex_open=False),                # session closed
                ship("a3", "running"),                             # busy
                ship("a4", "idle", rex_open=None),                 # no fresh Rex read lists it
                ship("a5", "idle", state_from="none"),             # no transcript and no record: unknown
                ship("a6", "blocked")]
      assert available(agents) == 1

  def test_no_fresh_rex_read_means_no_nudge_and_no_cue():
      agents = [flagship("idle"), ship("a1", "idle", rex_open=None)]
      assert available(agents) == 0
      assert nudge(model(items=[]), available(agents)) == [] and coal_cue(model(items=[]), available(agents)) == ""

  def test_nudge_rules():
      empty, low, loaded = model(items=[]), model(items=[item("a")]), model(items=[item("a"), item("b")])
      assert nudge(loaded, idle=2) == [] and nudge(low, idle=0) == [] and nudge(empty, idle=0) == []
      assert nudge(low, idle=1) == ["coal is low: 1 queued, 1 idle",
                                    'load it: agent-session queue add "<title>"',
                                    "why: idle agents always know what's next, and merge order stays visible"]
      assert nudge(empty, idle=2)[0] == "coal is out: nothing queued, 2 idle"
      assert nudge(model(items=[], nudge=False), idle=2) == []
      assert nudge(model(items=[item("a"), item("b")], low=2), idle=1) != []

  def test_nudge_names_the_source():
      q = model(items=[], source={"project": "acme/7", "filter": "List=Focus", "stale": False})
      assert nudge(q, idle=1)[1] == "load it: move a card into List=Focus in acme/7"

  def test_first_run_explains_once_there_is_no_queue():
      assert nudge(model(items=[], exists=False), idle=0)[0] == 'no queue yet: agent-session queue add "<title>" starts one'

  def test_cues():
      assert coal_cue(model(items=[]), 1) == " · coal: empty" and coal_cue(model(items=[item("a")]), 1) == " · coal: low"
      assert coal_cue(model(items=[item("a")]), 0) == "" and coal_cue(None, 3) == "" and source_cue(None) == ""
      stale = model(items=[item("a")], source={"project": "acme/7", "filter": None, "stale": True, "age": 720})
      assert source_cue(stale) == " · acme/7 stale 12m" and source_cue(model(items=[])) == ""

  def test_header_marks_keep_one_order_and_drop_from_the_right():
      base = "agent-panel · abcdef12 · demo · 3 ships"                       # 39 cells
      marks = [" · rex stale 40s", " · coal: low", " · acme/7 stale 12m"]     # 16, 12 and 19 cells
      assert fit_header(base, marks, 86) == base + " · rex stale 40s · coal: low · acme/7 stale 12m"
      assert fit_header(base, marks, 85) == base + " · rex stale 40s · coal: low"
      assert fit_header(base, marks, 66) == base + " · rex stale 40s"
      assert fit_header(base, marks, 54) == base
      assert fit_header(base, marks, 30) == base[:29] + "…"
      assert fit_header(base, ["", " · coal: low", ""], 86) == base + " · coal: low"   # an empty mark takes no room

  def test_linked_row_shows_the_ships_activity_line_not_a_state_word():
      it = item("def-127", title="Login loop", agent="def-127", state="open")
      a = ship("def-127", "running", rex_state="working", rex_msg="Writing …/probe.txt", state_from="rex")
      agents = [flagship("idle"), a]
      text = render_queue(model(items=[it]), agents, 80, NOW).plain
      assert text == " 1 def-127 Login loop def-127 → Writing …/probe.txt"
      assert text.endswith(" → " + " · ".join(detail_parts(a, NOW)))            # Phase 1's parts, not a copy

  def test_linked_row_for_blocked_closed_and_quiet_ships():
      it = item("def-127", title="Login loop", agent="def-127", state="open")
      def tail(a): return render_queue(model(items=[it]), [a], 80, NOW).plain.split(" → ")[1]
      since = datetime.fromtimestamp(NOW - 185, timezone.utc).isoformat()
      assert tail(ship("def-127", "blocked", blocked_msg="Which branch?", rex_since=since)) == "Which branch? · waited 3m"
      assert tail(ship("def-127", "idle", rex_open=False)) == "session closed"
      assert tail(ship("def-127", "idle")) == "idle"                            # no parts: the ship's status word

  def test_queue_words_win_once_work_has_landed_and_for_unlinked_items():
      a = ship("def-127", "running", rex_state="working", rex_msg="Writing x")
      merged = item("def-127", title="Login loop", agent="def-127", state="merged")
      assert render_queue(model(items=[merged]), [a], 80, NOW).plain == " 1 def-127 Login loop def-127 merged"
      waiting = item("b", title="B", state="waiting", after=["a"])
      assert render_queue(model(items=[waiting]), [a], 80, NOW).plain == " 1 b B - waiting → waits for a"
      ghost = item("c", title="C", agent="nobody", state="next")              # linked, but no such ship row
      assert render_queue(model(items=[ghost]), [a], 80, NOW).plain == " 1 c C nobody next"

  def test_rows_truncate_tags_first_then_the_tail_then_the_title():
      it = item("def-127", title="Login loop", agent="def-127", state="open",
                meta={"project": {"Kind": "Defect"}, "pr": {"number": 42, "state": "open", "review": "approved", "checks": "passing"}})
      a = ship("def-127", "running", rex_state="working", rex_msg="Writing a very long file name indeed")
      wide = render_queue(model(items=[it]), [a], 100, NOW).plain
      assert " 1 def-127 Login loop Defect #42" in wide and wide.endswith("Writing a very long file name indeed")
      narrow = render_queue(model(items=[it]), [a], 40, NOW).plain
      assert "Defect" not in narrow and "def-127 Login loop" in narrow and narrow.endswith("…")
      assert all(cell_len(line) <= 40 for line in narrow.split("\n"))

  def test_at_most_eight_rows_three_suggestions_and_hidden_items_skipped():
      # 12 items, one hidden, 5 suggestions: 8 item rows then "+3 more", 3 dim "?" rows, no hidden id.

  def test_inferred_and_fallback_rows_are_marked():
      agents = [flagship("idle"), ship("api", "running"), ship("ui", "idle", state_from="none", rex_open=None)]
      text = render_queue(fallback(agents), agents, 60, NOW).plain
      assert text.split("\n") == [" ~ api (inferred)", " ~ ui (inferred)"]
  ```

  `tests/test_app.py` (a stub watcher whose `poll()` returns a prepared `Snapshot`, as Phase 1's
  `test_header_marks_stale_and_missing_rex` does):

  ```python
  def test_queue_block_sits_between_tree_and_harbor_on_a_controller(tmp_path):
      # Snapshot(controller=True, queue=model(items=[item("a")])): "#queue" shows " 1 a ", the widget order is
      # header, tree, queue, harbor, and the header is the string Phase 1 gives it.

  def test_no_queue_block_on_an_agent_panel_or_without_a_queue_reader(tmp_path):
      # controller=False: "#queue" is not displayed. The existing tests in this file pass unchanged.

  def test_harbor_hides_before_the_queue_block_does(tmp_path):
      # size (60, 14) with 8 queue rows: "#harbor".display is False, "#queue" still shows its rows.

  def test_header_carries_the_rex_mark_then_the_coal_cue(tmp_path):
      # Snapshot(controller=True, rex_age=40, rex_expected=True, queue=model(items=[item("a")])) with one
      # available ship root, at size (100, 20): the header ends " · rex stale 40s · coal: low".
      # At size (60, 20) the same snapshot's header has the Rex mark and no coal cue.
  ```

  Write the commented tests out in the style of the ones around them.
- [ ] **Step 2: Run** `.venv/bin/pytest -q tests/test_queuestatus.py tests/test_queueview.py tests/test_app.py`.
  Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `available`: count the roots for which Phase 1's expression is true, copied as written.
  - Nudge condition: `q["config"]["nudge"]`, `idle >= 1`, and `unstarted(q) <= q["config"]["low"]`.
    The first-run line shows whenever `exists` is false, there is no source and nudges are on.
  - Row: ` <order> <id> <title>[ <tags>] <agent or "-"> <tail>`. Tags are the first configured project
    field's value, then `#<n>` with one mark for checks and one for review.
  - The tail, first match wins:
    1. The item is linked, `ship_for` finds its ship, and the item's state is one of `open`, `working`,
       `blocked`, `idle`, `closed`: `"→ " + " · ".join(tree.detail_parts(ship, now))`, or `"→ " +
       ship.status` when there are no parts. Call `detail_parts`; do not rebuild its segments.
    2. Otherwise the queue's own state word, then ` → waits for <id>` or ` → stacks on <id>` when the
       item has one.
  - Truncation, in order: drop the tags, cut the tail with `…`, cut the title with `…`.
  - Suggestion rows are dim: ` ? <sid> <text>`. Inferred rows are dim with `~` for the order.
  - `fit_header`: `base`, then each non-empty mark in list order while the whole still fits `width`
    cells; the first mark that does not fit ends it (later marks are dropped too, so the order never
    changes). A `base` wider than `width` is cut with `…`.
  - `app.py`: a `Static("", id="queue")` between tree and harbor with `height: auto`. It is displayed
    only when `snap.controller` and the fleet has a queue reader. The model is `snap.queue`, or
    `fallback(agents)` when that is None. Harbor rows become `height - 1 - tree rows - queue rows`.
    The header line becomes `fit_header(base, [rex_mark, coal_cue(q, idle), source_cue(q)], width)`,
    where `base` is Phase 1's header up to the ships and done counts, `rex_mark` is Phase 1's suffix
    moved into the list unchanged, and `width` is the header's inner width (the widget has one cell of
    padding each side, `app.py:27` at 482f2eb). Phase 1's `test_header_marks_stale_and_missing_rex`
    must pass unchanged.
  - `fleet.py`: on a controller, `snap.queue = self.queue.queue(self._main)`.
  - `cli.py`: add `queue=QueueStatus()` to the `Fleet` call Phase 1 left (it already passes `rex` and
    `in_rex`).
  - If Task 1 ended with `DETACH = "none"`: `QueueStatus.fetch` adds `--refresh` at most once per 60 s
    and uses a 20 s timeout for that call.
- [ ] **Step 4: Run** `.venv/bin/pytest -q`. Expected: PASS, with every Phase 1 test unchanged.
- [ ] **Step 5: Add the seam test** to `tests/test_queue_state.py`, on the pattern of
  `test_agent_panel_reads_blocked_through_the_real_launcher` in `tests/test_ships.py`:
  `QueueStatus(exe=str(SESSION), env=world.env, background=False)` reads a real queue through the
  launcher on the private server, and `Fleet(world.repo, cfg, rex=RexStatus(...), queue=...)` puts it on
  the snapshot beside a ship root whose `rex_open is True`. With that agent's item linked,
  `ship_for(item, snap.agents)` is that root. A second case sets a source with a cache 61 s old and a
  fake `gh`: the same read returns in under 3 s and the cache's `fetched_at` moves within 10 s, so the
  real launcher, `run_bounded` and the detached refresh meet once. Run it. Expected: PASS.
- [ ] **Step 6: Commit** with message `agent-panel: the Queue block, nudges and the coal cue`.

### Task 13: The coal pile in the harbor

**Files:**
- Modify: `agent_panel/harbor.py:322-323` (`render_harbor`), `agent_panel/app.py:150`
- Test: `tests/test_harbor.py`

**Interfaces:**
- Consumes: `queueview.unstarted` (Task 12). Phase 1's placeholder roots (ships with no transcript)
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
  `coal=unstarted(q)` on a controller with a queue, else `None`.
  **Step 4: Run** `.venv/bin/pytest -q tests/test_harbor.py tests/test_app.py tests/test_make_harbor_gifs.py`.
  Expected: PASS.
- [ ] **Step 5: Commit** with message `Harbor: a coal pile the size of the queue`.

### Task 14: Controller practice, README and notes

**Files:**
- Modify: `agent_panel/assets/controller-practice.md` (new section after "Checking on agents",
  `:51-85`), `README.md` (`:121-129` read-only promise; a "Queue" section under `## agent-session`,
  `:241`; "Reading the display", `:199`), `ai-ops/local-config/agent-session-lua.md` (a "Fleet queue"
  section: state files, the JSON, the frozen-surface changes), `bin/agent-session` header
- Test: `tests/test_queue.py`

**Interfaces:**
- Consumes: every command and message above.

- [ ] **Step 1: Write the failing test:**

  ```python
  def test_practice_doc_teaches_the_queue_rules():
      text = (ROOT / "agent_panel" / "assets" / "controller-practice.md").read_text()
      assert "## The queue" in text
      for must in ("agent-session queue suggest", "never apply", "agent-session queue setup", "agent-session queue add"):
          assert must in text
      assert ":" not in text

  def test_readme_lists_every_queue_subcommand_and_key():
      text = (ROOT / "README.md").read_text()
      for word in ("queue add", "queue order", "queue link", "queue after", "queue done", "queue rm", "queue suggest",
                   "queue apply", "queue reject", "queue setup", "queue sync", "DEPLOY_REF", "DEPLOY_TAG_PATTERN",
                   "MERGE_CHECK", "QUEUE_SOURCE", "QUEUE_META", "QUEUE_NUDGE", "QUEUE_LOW"):
          assert word in text
  ```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Write the docs.**
  - `controller-practice.md`, "The queue": keep it current when the user states priorities; use
    `queue suggest` for your own ideas and never apply them yourself, only when the user says yes; on
    the first queue use in a repo, run `queue setup` with the user (ask, explain the deploy and merge
    options, record); with a `QUEUE_SOURCE`, order changes happen in that source, not here.
  - README read-only promise: the panel still runs only read-only commands and makes no network call
    itself. Add the bullet for `agent-session queue --json` (every 10 s on a controller's panel, 5 s
    limit, no autostart, errors discarded). Say plainly that this command records branch tips in the
    state dir and, when a repo sets `QUEUE_SOURCE`, `MERGE_CHECK=gh` or `QUEUE_META`, starts at most one
    background `gh` read a minute.
  - README "Queue": the commands, the states, the nudges, the source and metadata switches, with the
    client-repo pair (`QUEUE_SOURCE=gh-project acme/7 List=Focus`, `QUEUE_META=project:Kind pr`) as the
    example.
- [ ] **Step 4: Run** `prose-preflight` on the three doc files and fix every HARD hit. Then the whole
  suite: `.venv/bin/pytest -q`. Expected: PASS, and the tripwire in `tests/rexserver.py:152-155` silent.
- [ ] **Step 5: Manual check, with Nate, in the real Rex app (not a test):** in a repo with
  `QUEUE_SOURCE` set, open the controller's panel, wait two minutes, and confirm `queue-source.json`'s
  `fetched_at` moved without anyone running `queue sync`. If it did not, record in the README that the
  panel's pane needs `gh` on its PATH.
- [ ] **Step 6: Commit** with message `Fleet queue: controller practice, README and notes`.

---

## Self-review notes

- **Spec coverage:** Goals 1 to 6 map to Tasks 5, 6, 6, 12, 8 and 11. Data and config: Tasks 3 and 5.
  Commands: Tasks 5, 8, 9, 11. Derived state and git fallback: Tasks 4 and 6. Panel: Tasks 12 and 13.
  Controller practice: Task 14. Decisions 1 to 9: Tasks 6 and 7 (1), 12 (2, 3, 4, 9), 6 (5), 11 (6),
  8 (7), 6 (8). Merge detection: Tasks 10 and 11. Revision: Task 6 (merge target), 9 (source), 6
  (auto-link), 11 (setup), 12 (panel). Revision decisions 1 to 4: Tasks 1 and 9, 9, 11, 12. Metadata:
  Tasks 3, 10, 11, 12.
- **Not built, by the spec:** other source types, other providers, any write to GitHub, any fetch.
- **Unverified and labelled:** everything under OPEN QUESTIONS, the GraphQL query in Task 2, and the
  `.venv` recipe.
- **Proportion:** this plan is about five times the spec's length. It holds no function bodies; the
  length is test assertions and the exact messages they pin. Trim tests, not decisions, if it must shrink.
