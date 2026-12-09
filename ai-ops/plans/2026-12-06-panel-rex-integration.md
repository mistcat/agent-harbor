# Panel and Rex integration: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The panel shows every ship Rex knows, what each is doing, how long it has waited and whether
its Claude is alive, and it learns of changes from one Rex event stream instead of polling.

**Architecture:**
- `agent-session __ships --json` stays the one boundary for Rex identity. It grows (whole status
  record, lifecycle, tabs, setup values). The panel keeps every ship it returns, with or without a
  transcript.
- `Agent` (agent_panel/model.py) carries the Rex facts as new fields. `status` keeps its four values.
  `tree.py` draws a dim second line under each ship root from those fields.
- Phase 4 adds `agent_panel/lua/watch.lua`, run as one child per panel
  (`rex --autostart=false do --all watch.lua`). It prints one JSON line per event. `RexLive` applies
  the lines to the last `__ships` snapshot and re-snapshots when the roster may have changed. When
  the stream can't run, the panel polls as it does today.

**Tech Stack:** Python 3.11 (textual, rich), Lua 5.1 under `rex do`, bash (Stop hook), pytest on
private Rex servers (`tests/rexserver.py`), luaunit suites (`tests/lua/`, run by
`tests/test_lua_units.py`).

**Spec:** `ai-ops/specs/2026-12-06-panel-rex-integration-design.md` (approved 2026-12-06). Read it with
this plan. Evidence for every gap, with citations: `../rex-integration-review.md` (beside the
worktree), sections c, d and e. "c1" to "c8" and "d1" to "d12" below are that review's item numbers.

## Global Constraints

- **Read-only panel.** The panel never writes to Rex, a ship or the Claude config dir. The stream is
  read-only. No daemon: each panel owns its own stream child.
- **Fallback.** With Rex down, no `rex` on PATH or a dead stream, the panel shows what it shows
  today. Every Rex-less test that passes now keeps passing unchanged unless a task's inventory says
  otherwise.
- **Three Rex versions are in play.** The server in use and the `rex` on PATH are 0.1.0-preview.21,
  API revision 18. The saved docs are preview.25, API 24. Private test servers use the binary
  `find_rex` picks (`tests/rexserver.py:24-34`: `AGENT_HARBOR_REX`, else `/Applications/Rex*.app`),
  today 1.0.2-preview.1, API 37. A green test proves API 37 only. Tasks marked "both binaries" also
  run with `AGENT_HARBOR_REX` set to the real path of the `rex` on PATH.
- **`__ships` also feeds the inbox follower** (`bin/agent-session-inbox:142`, `:168-169`). Every Rex
  call a task adds to it is optional: when the call fails or the method is missing, the ship object
  still prints with that part `null`, and `state`, `kind`, `msg`, `updated_at` are untouched.
- **Ignore what you don't know.** Unknown status states, record keys and stream line types are
  skipped, never errors (spec Risks, last row).
- Rex embeds Lua 5.1: no `goto`, no `//`, no `utf8` lib. Suites run under host Lua 5.4 and under
  `rex do` (`tests/test_lua_units.py:1-4`).
- Tests that touch Rex use private servers only (the `rex_server` and `world` fixtures), never a
  real `claude`, never the user's real server. A test that starts the stream passes an explicit
  `rex` (the fixture's shim, `tests/rexserver.py:134-136`). The leak tripwire (`:152-155`) only
  catches created sessions, so a read-only stream on the real server would go unnoticed.
- Existing user-visible output lines are frozen. The only changes: the panel header's Rex mark, the
  tree's second line, tool suffix and `✗` mark, new keys in the hidden `__ships` JSON, and the
  README text for them. `ls` stays byte-for-byte. One lookup order changes: the panel runs the
  `agent-session` beside itself before one on PATH (Task 11).
- Never run `install.sh` from a worktree. Never touch `~/.local/bin`. Pushing, merging and
  installing are Nate's call.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- agent-harbor is a public repo. No client repo names, roadmap or defect details in code, tests,
  docs or commit messages. Use generic examples (`proj`, `a1`, port 3001).
- Docs prose: short plain sentences, no em dashes. Run `prose-preflight` on each changed `.md`.
- Run command: `.venv/bin/pytest -q` from the worktree root (Task 1 makes the venv). One test:
  `.venv/bin/pytest -q tests/<file>.py::<test>`.
- **LIVE** tasks (1, 3, 16) are run by the controller with Nate, against the real Rex. Subagents
  skip them and never run a command against the real server.

## Review Focus

1. **A server older than the tests' server.** On API 18 a method `__ships` now calls may be
   missing, or may answer differently. The ship must still print, and a blocked agent must still
   be reported. Owned by Task 6 (`test_attach_all_failure_falls_back_to_attach`,
   `test_a_read_refused_after_attach_all_attaches_and_retries`) and Task 11
   (`test_wide_calls_fail_soft`), plus both tasks' "both binaries" run.
2. **A panel that dies, or a stream that goes quiet.** The child must exit within seconds of the
   panel, and a silent stream must show as stale and hand over to polling, never look live. Owned
   by Task 15: `test_stream_child_exits_when_its_reader_goes`,
   `test_silent_stream_goes_stale_and_polling_takes_over`.
3. **A ship first seen already blocked**, such as a new agent at Claude's trust prompt before any
   transcript exists. It must get a row, the flag and the question text, and it must ring the deep
   cannon once when it joined after the panel started. A ship that joins with its turn already
   ended rings the check-in once, the same way. A ship already blocked, or already ended, when the
   panel starts stays silent. Owned by Task 4:
   `test_a_ship_that_joins_with_its_turn_ended_checks_in_once`,
   `test_ship_without_transcript_first_seen_blocked_has_row_and_flag`,
   `test_a_ship_that_joins_already_blocked_rings_once`,
   `test_a_ship_blocked_when_the_panel_starts_stays_silent`.
4. **A stale transcript pin.** After `/clear`, or when a second Claude runs in the worktree's Tests
   tab, the panel must not follow the wrong conversation for long. Owned by Task 10:
   `test_pin_yields_to_a_newer_transcript_after_the_quiet_time`,
   `test_hook_from_another_block_does_not_move_the_pin`.
5. **A Rex record that no longer speaks for Claude.** A read older than 15 s, or a record another
   program left in the block, must not hold a ship at "running". Owned by Task 7:
   `test_stale_read_falls_back_to_transcript_state`, `test_record_not_from_claude_is_ignored`.

## Verified current state (file:line, opened 2026-12-06 at 121de48)

Phase 0 and 1 cites re-opened 2026-12-07 at 4132e51. Two had moved: `util.lua`'s `util.json`, and the
README's panel text, which now lives in `docs/agent-panel.md`. One claim no longer holds: the server in
use and the `rex` on PATH are now 1.0.2-preview.1, API 37, the same binary `find_rex` picks, so the
"both binaries" runs are one run.

- `agent_panel/rexstatus.py:64-71`: `_parse` keeps `{path: status}` only. `:21-27`: `TIMEOUT_S` 2,
  `REFRESH_S` 2, `AGENT_REFRESH_S` 10, `BACKOFF_S` 10, `STALE_S` 60. `:113-128`: `statuses()` returns
  the last good read until it is older than `STALE_S`. `:134-137`: `age()`, called by nothing.
- `agent_panel/fleet.py:186-190`: `poll()` returns `None` when the flagship has no transcript, before
  any rescan or Rex read. `:200-207`: a ship gets agents only when its `Watcher` returns a snapshot.
  `:209-213`: Rex is asked about `self._main` only, and `_mark_blocked` (`:89-95`) uses the record
  only when `state == "blocked"`. `:59-67`: the base branch rule lives inside `git_landed`.
- `agent_panel/model.py:5-28`: `Agent`. `status` is `Literal["running","done","idle","blocked"]`
  (`:14`). `harbor.py:273` and `sound.py:64,146-151` branch on it.
- `agent_panel/tree.py:39-46`: `_mark` draws the kind only. `:59-72`: the truncation order.
  `:102-122`: `render_tree(agents, width, frame, advisor_model)`.
- `agent_panel/app.py:16`: `POLL_S` 0.5. `:134`: the header string. `:135-138`: the tree is rendered
  at the widget width and its line count sizes the harbor. `:18,142`: `TREE_MAX_FRAC` 0.6.
- `agent_panel/session.py:42-66`: `resolve_project` picks the profile with the newest transcript.
  `:69-78`: `pick_session` switches after 60 s of quiet. `:104-109`: `busy`. `:186-190`: main's
  status and `watching`.
- `agent_panel/transcript.py:99-103`: usage is summed per message id. `:108-109`: only tool ids are
  kept. `:89-91`: an ended turn clears `open_tools`.
- `agent_panel/lua/agent_session/ships.lua:19`: `STATUS_KEYS`. `:22-32`: the root record only.
  `:34-45`: the ship object. `:47`: `__ships` accepts exactly `--json`.
- `agent_panel/lua/agent_session/rexids.lua:38-42`: `attach`. `:175-192`: `claude_block_in(view,
  strict)`. `:198-204`: `agent_block` attaches, reads the view, applies the rule. `:120-126`:
  `save_in_git_dir`. `:132-138`: `save_inbox`, the pattern for a git-dir file.
- `agent_panel/lua/agent_session/worktree.lua:80-81`: Claude's block has no `exit` option.
  `:86-94`: `session.create`, attach, `rexids.save`. `:104-108`: the Tests tab, a shell, with
  `exit = { on_completion = false }`. `:112-115`: the Server tab, the same.
- `agent_panel/lua/agent_session/controller.lua:47-62`: `open_session`. `:67-99`: `resume_in` makes a
  new Claude block. `:140`: the strict liveness check. `:222`: the git-dir ID copy. `:276-298`:
  `solo`, which has no worktree.
- `agent_panel/lua/agent_session/inspect.lua:42-51`: the `LS_VALUES` columns of `ls`.
- `agent_panel/lua/agent_session/util.lua:342-359`: `util.json` prints an empty plain table as `[]`.
- `examples/rex/harbor-actions.lua:24-40`: a second copy of the Claude-block rule. `:74-99`: it scans
  every session, with no worktree path. `examples/rex/README.md:13-15`: users load it with `dofile`.
- `bin/agent-stop-hook:38-48`: the controller branch saves `session_id` only, to the file named by
  `AGENT_SESSION_CONTROLLER_ID_FILE`, and reads stdin there. `:76-78`: agent identity from the
  worktree. `:101`: stand-down exit. `:104`: stdin read for agents. `:111`: `transcript_path` used
  only as a message fallback. `:119`: no message, no report.
- `bin/agent-session:114-118`: the launcher uses the `rex` on PATH, with `--autostart=false` under
  `AGENT_SESSION_NO_AUTOSTART=1`. `:163`: the `rex ls` preflight.
- `bin/agent-session-inbox:9`: unread reports are the files in the inbox; a read one moves to
  `read/`. `:111-112`, `:168-169`: the follower reads `.status.state`, `.kind`, `.msg`,
  `.updated_at`, `.role`, `.open`, `.name`.
- `tests/test_outcomes.py:1525-1575`: `STATUS_CLAUDE` and `Status`, a fake Claude whose Rex status a
  test sets with `Status(world).set(who, state, kind, msg)`. It sends `app=claude-code` (`:1556`).
- `ai-ops/local-library/rex-api/api-list.json` (preview.25): `program_status` records carry `id`,
  `state`, `kind`, `progress`, `app`, `effective_app`, `title`, `msg`, `updated_at` and `owner`
  (`{pid, name}`, the foreground process when the report arrived, left out when unknown).
  `process` returns `last_exit` (`{exit_code, error}` or null), `child`, `foreground`.
  `session.attach_all` takes `event_scope` (`session` or `all`); its notes say the connection "can
  call methods on every session, but it isn't listed in `session.list_clients`".
- `ai-ops/local-library/rex-docs/events.md:79,87-88,113-114,61`: the events the stream needs.
  `ai-ops/local-library/rex-lua-events/lua-events.md:92-93`: `--all` hears every session.
- `ai-ops/local-config/rex-lua-notes.md:92-103`: `rex do` exits at once on a signal. `:112-119`: a
  write to a closed stdout kills it with SIGPIPE; a handle from `io.open("/dev/stdout", "w")`
  returns `nil, err` instead.
- Checked by running, 2026-12-06: `rex version` on PATH prints `0.1.0-preview.21`, `api: revision
  18`. `/Applications/Rex.app/Contents/Helpers/Rex Server.rex/Contents/MacOS/rex version` prints
  `1.0.2-preview.1`, `api: revision 37`. Both list `--all` under `rex do --help`. The PATH binary's
  `rex server run --help` lists `--listen`, `--state-dir`, `--restore`, `--config`, the flags
  `tests/rexserver.py:129-131` passes.

**Corrections to the spec, carried here:**

1. Intent says the panel polls Rex "several times a second". The `__ships` chain runs every 2 s on a
   controller's panel and every 10 s on an agent's (`rexstatus.py:22-23`). Only the transcript tail
   runs at 0.5 s (`app.py:16`).
2. Decision 2 names two versions for behaviour. Automated tests run on a third: API 37 (above). The
   review's preview.25 findings are not what the tests exercise.
3. Decision 5 says the hook writes `session_id` and `transcript_path` "as it does for the
   controller". For the controller it writes `session_id` only, to an env-named file outside the
   git dir (`bin/agent-stop-hook:38-48`). Task 10 adds a new file for both roles.
4. Decision 6 says the palette action shares the saved-ID lookup. The action scans every session
   and knows no worktree path (`harbor-actions.lua:74-99`), so it has no saved ID to pass. Task 9
   shares the function and gives the palette the label rule (decided by Nate, below).
5. Decision 7 says a record counts when its `owner` is Claude's. `owner` is a process `{pid, name}`
   and may be left out (api-list.json). **ASSUMPTION:** the fakes' owner name is the Python
   interpreter, so a name test can't be written against them. Task 7 uses `effective_app`, pending
   Task 3.
6. Goal 5 and d6 want Claude's exit code. Claude's block has no `exit` option
   (`worktree.lua:80-81`) and the controller treats a missing Claude block as "exited"
   (`controller.lua:131-140`), so after the exit there is no block to ask. The code is known only
   to a stream that saw `terminal.child_exited`. Poll mode shows "Claude exited" without a code.
7. d8 wants the Tests tab's "last exit". `process.last_exit` is the exit of the terminal's own
   program, here the shell (`worktree.lua:98`; `events.md:93-95`). Rex doesn't report the last test
   command's status. Task 11 shows "tests running" and "tests shell exited (N)" instead.
8. d12 "comes with Goal 3", but its data exists now (`rexstatus.py:134-137`). Task 5 builds the
   header mark on polling, and Task 15 feeds it from the stream.
9. Three of the review's README citations are off. The panel text has since moved from `README.md`
   to `docs/agent-panel.md`: the read-only promise is at `docs/agent-panel.md:113-121`, "Ships from
   `--also-repo` show transcript status only" at `:10`, and the 30-minute bound at `:95`.

## OPEN QUESTIONS

Resolved by a gate task before anything depends on them:

- **OPEN QUESTION (Task 1):** Does the API 18 server list `session.attach_all`, `process`, `ports`,
  and `owner` on `program_status`? The review confirmed only `program_status`, `ports`,
  `data.connect` and `client.reply` live.
- **OPEN QUESTION (Task 1):** Do today's Rex-touching suites pass on a private preview.21 server?
- **OPEN QUESTION (Task 2, then Task 3 on the real server):** Does a `rex do --all` script receive
  terminal block events from sessions it never attached to?
- **OPEN QUESTION (Task 2):** After `session.attach_all`, do `session.view` and `program_status`
  work with no `session.attach`? Does `rex.every` fire while handlers are registered?
- **OPEN QUESTION (Task 3):** Does Claude report `working` for a whole turn, through a foreground
  subagent and a long tool? What does it report during a Monitor wait?
- **OPEN QUESTION (Task 3):** What are a real Claude record's `owner.name`, `app` and
  `effective_app`? Does a Stop hook see `REX_BLOCK`, `session_id` and `transcript_path`? Is there a
  transcript file at the trust prompt?

**Decided by Nate, 2026-12-06** (these were open questions; the tasks below carry the answers):

- **Palette action:** it finds Claude by the label rule, through the shared function. It gets no
  saved block ID (Task 9).
- **Deep cannon:** a ship that becomes blocked after the panel started rings the deep cannon, also
  when the panel first sees it already blocked. Only episodes in progress when the panel itself
  starts stay silent. Check-ins ring the same way: a ship that joins after the panel started with
  its turn already ended rings the cannon once (Task 4; spec decision 9).
- **d7 is "last check-in", not an unread count.** The controller's `inbox --follow` moves each
  report to `read/` as it prints it (`bin/agent-session-inbox:9`), so a count would sit at 0. The
  second line shows the age of the agent's newest report, `read/` included (Task 12).
- **The queue's "idle and available" rule** is exactly the one in the Phase 1 Interfaces block, with
  no debounce. It follows the queue spec's rule
  (`agent/queue:ai-ops/specs/2026-12-04-fleet-queue-design.md:118-121`).

---

**Order (spec decision 1, by risk of waste):** the gates first, since they are cheap and can end c2
or delay c3. Then c1 with its lines, c2, and c7. Then c8, c4 and the lifecycle half of c5 and c6,
which have no Rex version dependency and which the d6, d8 and d9 lines need. Then the lines that
need no Rex. The stream is last: it is the largest change and the one a server version can block.

## Phase 0: Gates

Nothing under `agent_panel/` changes in this phase. Tasks 1 and 2 can start at once, except Task 2
Step 6: it starts a private server from the old binary, which Task 1 Step 5 tries first. Task 3
needs Nate and can run while Phase 1's Tasks 4 to 6 are built. Task 7 waits for it.

### Task 1 (LIVE, read-only): Record the Rex version and refresh the API listing

**Files:**
- Modify: `ai-ops/local-library/rex-api/api-list.json`, `api-list.txt`, `README.md`
- Modify: `ai-ops/local-config/rex-lua-notes.md` (new section "Versions in play, 2026-12-06")

- [ ] **Step 1:** Make the worktree's own venv with the three commands `install.sh:11-16` runs, and
  nothing else from that script (it links into `~/.local/bin`):
  `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/pip install -e .`
  Check that `.venv/bin/python -c "import agent_panel; print(agent_panel.__file__)"` prints a path
  inside this worktree, then run `.venv/bin/pytest -q`. Expected: PASS, the baseline.
- [ ] **Step 2 (controller, real server, read-only):** Run `rex version` and
  `rex --autostart=false api call server.version`. If the server isn't running, stop and ask Nate.
- [ ] **Step 3 (controller):** Write both listings to the scratchpad first:
  `rex --autostart=false api list --json > $SCRATCH/api-list.json` and the same without `--json`.
  Check each is non-empty, then copy them over the saved files. Update the README's first line
  with the version and date.
- [ ] **Step 4:** `git diff --stat` the listing. Answer the first open question from the new file
  with `jq`: for each of `session.attach_all`, `com.superlogical.terminal.process`, `.ports`, and
  the `owner` key of `program_status`, write present or absent in the notes section.
- [ ] **Step 5 (private server, old binary):** Run
  `AGENT_HARBOR_REX="$(realpath "$(command -v rex)")" .venv/bin/pytest -q tests/test_rexserver.py tests/test_ships.py tests/test_harbor_actions.py`.
  Record pass or fail per file in the notes.
- [ ] **Step 6: Gate.**
  - Suites pass on the old binary: "both binaries" steps in later tasks are required.
  - They fail for reasons unrelated to this work: record the failures. "Both binaries" steps then
    run only the new tests, and Task 16 covers the rest by hand.
  - Nate has switched the server to 1.0.2 by now: note it. The old-binary runs become optional.
- [ ] **Step 7: Commit** the listing, README and notes: `"Rex API listing refreshed from the server in use; versions recorded"`.

### Task 2: Spike: the `--all` stream and reads without attaching

The gate for Phase 4 and for Task 6's `attach_all` path. Throwaway scripts; only the notes are kept.

**Files:**
- Create (scratch, not committed): `$SCRATCH/spike_watch.lua`, `$SCRATCH/spike_watch.py`
- Modify: `ai-ops/local-config/rex-lua-notes.md` (new section "Event stream spike, 2026-12-06")

- [ ] **Step 1:** Write `spike_watch.lua`. It opens `local out = io.open("/dev/stdout", "w")`, and
  registers `rex.on` for `terminal.program_status_changed`, `terminal.program_status_removed`,
  `terminal.child_exited`, `session_created`, `session_destroyed`, `session_label_changed`. Each
  handler writes one line with the event name, `ctx.session_id`, `ctx.block_id` and the event's
  fields, then flushes. (**ASSUMPTION:** `rex.json.encode` exists; only `decode` is used today,
  `rexids.lua:213`. If it doesn't, print the fields one by one.) `rex.every(1, …)` writes `tick`. A failed write calls
  `rex.stop(0)`.
- [ ] **Step 2:** Write `spike_watch.py`, starting a private server the way
  `tests/rexserver.py:118-150` does. It runs `rex -S <sock> --autostart=false do --all spike_watch.lua`
  under `Popen` with a pipe, then, from separate `rex` calls: creates a session whose block runs a
  script that prints `\033]7501;state=working:app=claude-code:msg=<base64>\033\\`, then
  `state=blocked:kind=question`, then exits 3; renames the session; kills it.
- [ ] **Step 3:** Record, per event, whether a line arrived and its fields (does `record` carry
  `owner`? does `child_exited` carry `exit_code` 3?). The stream script never calls
  `session.attach`.
- [ ] **Step 4:** In the same harness, from `rex do -e`: call
  `rex.call("session.attach_all", { event_scope = "session" })`, then `session.view` and
  `program_status` on a session, then `session.list_clients`. Record whether the reads work and
  whether the connection is listed.
- [ ] **Step 5:** Close the reader's pipe and record how long the child lives (expected: under 2 s,
  ended by the failed `tick` write). Send SIGTERM to another run and record the exit.
- [ ] **Step 6:** Run Steps 2 to 5 again with `AGENT_HARBOR_REX` set to the PATH binary. Record both
  columns in the notes.
- [ ] **Step 7: Gate.** Report which branch applies, per binary.
  - Events arrive without attach on both: Phase 4 as written.
  - Events arrive only after attach: `watch.lua` calls `session.attach_all` with
    `event_scope = "all"` at start. If that also fails, on that version Phase 4 is not built and the
    panel keeps polling. Tasks 14 and 15 are then gated on Nate's server update (spec decision 2).
  - Reads after `attach_all` work and leave no client listed: Task 6 uses it.
  - They don't, on either binary: Task 6 drops Step 5 and keeps `session.attach`.
  - No `rex.every`: Task 14 drops the heartbeat, and Task 15's silence rule is replaced by "child
    exited" only.
- [ ] **Step 8: Commit** the notes: `"Notes: event stream and attach_all spike"`.

### Task 3 (LIVE): One sitting with a real Claude

The gate for Task 7 (c2). It also settles Task 10's guard and confirms Task 2 on the server in use.
Controller and Nate only. Use a scratch repo, never a client repo.

**Files:**
- Modify: `ai-ops/local-config/rex-lua-notes.md` (new section "Live check, 2026-12-06")

- [ ] **Step 1:** In a scratch repo, add a project Stop hook (`.claude/settings.local.json`) that
  appends `env | grep '^REX_'` and `jq -c 'keys'` of its stdin to a scratch file. Run
  `agent-session new live1 --prompt "<a task with one foreground subagent and one 3-minute sleep>"`.
- [ ] **Step 2:** At the trust prompt, before answering: run `agent-session __ships --json` and list
  `~/.claude*/projects/<slug>/`. Record the status record and whether a `.jsonl` exists.
- [ ] **Step 3:** While the turn runs, read the Claude block's records every 5 s:
  `rex block call -b <claude_block> program_status`. Record `state` and `msg` through the subagent
  and the sleep, and the root record's `owner`, `app`, `effective_app`.
- [ ] **Step 4:** Ask that Claude to start a Monitor and wait. Record the state it reports while
  it waits, and at the turn's end.
- [ ] **Step 5:** Run `rex --autostart=false do --all $SCRATCH/spike_watch.lua --for 2m` beside it.
  Read-only. The stream carries every session's labels and status messages, and the notes are
  committed to a public repo: record only which event names and field names arrived for the
  `live1` session. Paste no output from any other session.
- [ ] **Step 6:** Read the hook's scratch file. Record whether `REX_BLOCK`, `session_id` and
  `transcript_path` were there. `agent-session done live1 --force`. Remove the scratch hook.
- [ ] **Step 7: Gate.**
  - `working` held through the subagent and the long tool: Task 7 as written.
  - It dropped to `idle` mid-turn: Task 7 is not built (spec decision 3). Rows without a transcript
    still use Rex, since it is their only source (Task 4). Say so in the README.
  - `effective_app` is not `claude-code`: Task 7's `CLAUDE_APPS` takes the observed value.
  - No `REX_BLOCK` in the hook: Task 10 drops the block guard and keeps the ancestors guard.
  - Stream events missing on the server in use: Phase 4 waits for the server update.
- [ ] **Step 8: Commit** the notes: `"Notes: live check of Claude's Rex status and the Stop hook input"`.

---

## Phase 1: Roster and state (c1, d1, d2, d12, c6 record, c2, c7)

### Task 4: Every ship `__ships` reports gets a row (c1)

**Files:**
- Modify: `agent_panel/rexstatus.py:64-71,113-128`, `agent_panel/model.py:5-28`,
  `agent_panel/fleet.py:89-95,156-215`, `agent_panel/app.py:134`, `agent_panel/sound.py:111-162`,
  `docs/agent-panel.md:17`
- Test: `tests/test_rexstatus.py`, `tests/test_fleet.py`, `tests/test_harbor.py`,
  `tests/test_fleet_sounds.py`

**Interfaces:**
- Produces `RexStatus.read(root: Path, every: float = REFRESH_S) -> dict | None`: the whole parsed
  `__ships` object (a dict with a list under `"ships"`), under the same last-good and `STALE_S`
  rules. `statuses()` keeps its return shape and is derived from it.
- Produces on `Agent`: `rex_open: bool | None = None`, `rex_state: str | None = None`,
  `rex_msg: str | None = None`, `rex_since: str | None = None`, `has_transcript: bool = True`,
  `state_from: Literal["rex", "transcript", "none"] = "transcript"`.
- Produces `fleet.ship_at(read: dict | None, path: Path) -> dict | None` (match by `_same`).
- A ship with no transcript is one root row: `id=f"{key}/main"`, `parent_id=None`, `depth=0`,
  `label=key`, `agent_type="main"`, `model="?"`, `effort=None`, `burn=0`, `has_transcript=False`,
  `ship=key`, `worktree=path.name`. Its `status` comes from Rex, its only source: `blocked` gives
  `"blocked"`, `working` gives `"running"`, anything else `"idle"`. `state_from` is `"rex"` with a
  record, else `"none"`.
- `FleetCalls` baseline rule (spec decision 9). Today any ship seen for the first time is a
  baseline (`sound.py:116-118,145-150`). New rule: only the first snapshot after the panel starts
  (or after `FleetCalls` resets, `sound.py:137-139`) is a baseline. A ship whose key first appears
  in a later snapshot and is blocked joins `_unrung`, so `"blocked"` is asked for until
  `blocked_rang()`. Check-ins follow the same rule: a ship whose key first appears in a later
  snapshot with `turn_ended` true (and a non-empty key, so never the flagship) adds `"checkin"`
  once.

**Test inventory:**
- `test_a_ship_first_seen_blocked_or_ended_stays_quiet` and
  `test_a_status_seen_first_is_still_the_baseline` (`tests/test_fleet_sounds.py:91-99`): keep. Both
  feed the ship in the first snapshot, which is the "blocked when the panel starts" case.
- `docs/agent-panel.md:17`, "A ship seen for the first time never sounds.": change to say that a ship
  already blocked, or with its turn already ended, when the panel starts is silent, and one that
  joins later in either state sounds once (deep cannon for blocked, cannon for a check-in).
- `sound.py:116-118` (the class docstring's baseline sentence): change to match, for both calls.
- `test_worktree_without_a_session_adds_no_ship`, `test_no_flagship_session_is_waiting_even_with_ships`
  (`tests/test_fleet.py:111-122`): keep. No Rex, no placeholder.
- `test_runs_ships_json_without_autostart_bounded_and_quiet`, `test_only_blocked_comes_from_rex`
  (`tests/test_rexstatus.py:47,125`): keep unchanged in this task.

- [ ] **Step 1: Write failing tests** (use `ships_json` and `FakeRunner`, `tests/test_rexstatus.py:18-38`):
  - `test_read_keeps_the_whole_ship`: `rex.read(root)["ships"][1]` has `open`, `claude_block`,
    `session_id`, `name`, and `rex.read(root)["inbox"] == "/s/inbox"`.
  - `test_every_rex_field_reaches_the_root`: alpha `working` with msg `"Writing …/probe.txt"` gives
    `(rex_state, rex_msg, rex_since, rex_open) == ("working", "Writing …/probe.txt", <at>, True)`
    and `status` still the transcript's.
  - `test_ship_without_transcript_gets_a_row`: beta has no transcript and Rex says `idle`. Root ids
    are `["main", "alpha/main", "beta/main"]`; beta is `has_transcript=False`, `model="?"`,
    `status="idle"`.
  - `test_ship_without_transcript_first_seen_blocked_has_row_and_flag`: beta blocked with a
    question. `(status, blocked_kind, blocked_msg)` are set, `render_tree` shows `BLOCKED_FLAG` on
    beta's row, and `FleetCalls().update(snap)` is `set()`: here it is the first snapshot.
  - In `tests/test_fleet_sounds.py` (`fleet_snap` and `calls`, `:19-38`):
    - `test_a_ship_that_joins_already_blocked_rings_once`: through `calls` (it rings as asked),
      `fleet_snap()`, then `fleet_snap(a=("blocked", False, "t1"))` twice:
      `[set(), {"blocked"}, set()]`.
    - `test_a_ship_blocked_when_the_panel_starts_stays_silent`: `fleet_snap(a=("blocked", False,
      "t1"))` twice: `[set(), set()]`.
    - `test_a_ship_that_joins_with_its_turn_ended_checks_in_once`: `fleet_snap()`, then
      `fleet_snap(a=("idle", True))` twice: `[set(), {"checkin"}, set()]`.
  - `test_closed_ship_without_transcript_gets_a_row`: `open: false`, no transcript:
    `rex_open is False`.
  - `test_hand_made_worktree_keeps_its_row`: a worktree `__ships` doesn't list, with a transcript:
    its row stays and `rex_open is None`.
  - `test_ids_do_not_shift_when_the_transcript_appears`: poll, add beta's transcript, poll again
    past `RESCAN_S`: beta's root id is `"beta/main"` both times.
  - `test_flagship_without_transcript_shows_when_rex_lists_it`: the flagship has no transcript and
    Rex lists its path open. `poll()` returns a `Snapshot` with `session_id == ""` and one flagship
    root with `has_transcript=False`. With Rex unavailable, `poll()` is `None`. With `pinned` set
    and that session missing, `poll()` is `None` too: `--session` keeps today's "no session …"
    message (`app.py:125`).
  - In `tests/test_harbor.py`, `test_a_ship_without_transcript_draws_a_boat`: `layout` and
    `render_harbor` accept the placeholder root without raising.
- [ ] **Step 2:** Run `.venv/bin/pytest -q tests/test_rexstatus.py tests/test_fleet.py tests/test_harbor.py tests/test_fleet_sounds.py`.
  Expected: FAIL (`RexStatus` has no `read`).
- [ ] **Step 3: Implement.**
  - `rexstatus.py`: store the whole object; `read()`; `statuses()` derived.
  - `model.py`: the fields above.
  - `fleet.py`: `poll()` rescans and reads Rex before it decides the flagship is missing. The
    roster is the git worktrees plus any `__ships` agent path that is a directory and matches none
    of them. `_mark_blocked` becomes `_apply_rex(a, ship)`, which sets the Rex fields on every root
    and `"blocked"` as today. Placeholders are built as the Interfaces block says.
  - `app.py:134`: when `snap.session_id` is empty, the header leaves that segment out
    (`agent-panel · <dir>…`).
  - `sound.py`: the baseline rule above. `docs/agent-panel.md:17`: the new sentence; run `prose-preflight`.
- [ ] **Step 4:** Run `.venv/bin/pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `"Panel: every ship Rex lists has a row, with or without a transcript"`.

### Task 5: The second line and the header's Rex mark (d1, d2, d6 "closed", d12)

**Files:**
- Modify: `agent_panel/tree.py:102-122`, `agent_panel/app.py:130-138`,
  `agent_panel/session.py:112-120`, `agent_panel/fleet.py`, `agent_panel/cli.py:42-43`, `docs/agent-panel.md:109`
- Test: `tests/test_tree.py`, `tests/test_app.py`, `tests/test_fleet.py`

**Interfaces:**
- Consumes: Task 4's `Agent` fields.
- Produces `tree.fmt_age(seconds: float) -> str`: `"45s"`, `"3m"`, `"2h"`, `"4d"` (floored; under 60
  s, under 3600 s, under 86400 s, else days).
- Produces `tree.detail_parts(a: Agent, now: float) -> list[str]`, the segments in priority order.
  Later tasks append to it. This task's segments:
  1. `"session closed"` when `a.rex_open is False`;
  2. blocked: `f"{a.blocked_msg} · waited {fmt_age(now - since)}"` (no message: `"waited 3m"`; no
     parsable `rex_since`: the message alone);
  3. `a.rex_state == "working"` and a message: the message.
- Produces `render_tree(agents, width, frame, advisor_model, now: float | None = None,
  max_lines: int | None = None)`. Under each ship root (`parent_id is None`, the flagship's too)
  that has at least one part, one line
  `"   ↳ " + " · ".join(parts)`, dim, cut with `…` to `width`. No detail lines at all when
  `width < DETAIL_MIN_WIDTH` (40), when `now is None`, or when the tree with them would exceed
  `max_lines` (they are dropped first, all together).
- Produces on `Snapshot`: `rex_age: float | None = None`, `rex_expected: bool = False`, set by
  `Fleet` from `rex.age(self._main)`. `rex_expected` is false when the fleet has no `rex`. Else it is
  true once the fleet has had one good read, or when `Fleet(…, in_rex=True)`. `Fleet` never reads
  the environment (tests run inside Rex panes too). `cli.main` passes
  `in_rex="REX_BLOCK" in os.environ`: Rex sets that in every pane
  (`ai-ops/local-library/rex-docs/cli.md:52`).
- Header suffix, after the ships and done counts: `" · rex stale 40s"` when
  `REX_LATE_S (15) < rex_age <= STALE_S`, `" · no rex"` when `rex_expected` and the age is `None`
  or past `STALE_S`. Nothing otherwise.

**Test inventory:** `test_app_header_counts_ships` (`tests/test_fleet.py:201-213`): keep; no Rex, so
no mark. `test_rex_unavailable_keeps_transcript_status` (`tests/test_rexstatus.py:119-122`): keep; it
compares whole snapshots, so `in_rex` must default to `False`. `test_fleet_renders_at_50_columns` (`:182-198`): keep; it passes no `now`, so 8 lines.

- [ ] **Step 1: Write failing tests** in `tests/test_tree.py` (extend `ag()` use, `:8-12`):
  - `test_fmt_age`: `fmt_age(45) == "45s"`, `fmt_age(185) == "3m"`, `fmt_age(7300) == "2h"`.
  - `test_working_ship_shows_its_activity`: `rex_state="working", rex_msg="Writing …/probe.txt"`,
    width 60, `now` given: the line after the root's is `"   ↳ Writing …/probe.txt"`.
  - `test_blocked_ship_shows_the_question_and_the_wait`: `rex_since` 185 s before `now`: the line
    is `"   ↳ Which branch? · waited 3m"`.
  - `test_closed_ship_says_so`: `rex_open=False`: `"   ↳ session closed"`.
  - `test_subagents_and_roots_with_nothing_to_say_get_no_second_line`.
  - `test_detail_lines_drop_when_narrow_or_short`: width 39 gives none; `max_lines` one less than
    the full count gives none, and the rows are all still there.
  - `test_detail_line_is_cut_to_the_width`: a 200-character message, width 50: every line is at
    most 50 cells and the detail ends with `…`.
- [ ] **Step 2:** In `tests/test_app.py`: `test_header_marks_stale_and_missing_rex` drives a fake
  watcher whose snapshots carry `rex_age` 40 then `None` with `rex_expected=True`, and asserts the
  two suffixes; with `rex_expected=False` the header is today's string.
- [ ] **Step 3:** Run them. Expected: FAIL.
- [ ] **Step 4: Implement** as the Interfaces block says. `app.paint` passes `now=time.time()` and
  `max_lines=int(self.size.height * TREE_MAX_FRAC)`. Add the second line and the header mark to
  the row-marks paragraph (`docs/agent-panel.md:109`).
- [ ] **Step 5:** Run `.venv/bin/pytest -q`. Expected: PASS. Run `prose-preflight docs/agent-panel.md`.
- [ ] **Step 6: Commit** `"Panel: a second line per ship (activity, question, time waited) and a Rex health mark"`.

### Task 6: `__ships` returns the whole status record (c6, first half)

**Files:**
- Modify: `agent_panel/lua/agent_session/ships.lua:19-45`, `agent_panel/lua/agent_session/rexids.lua:198-204`
- Modify: `ai-ops/local-config/rex-lua-notes.md:250-255` (the JSON shape)
- Test: `tests/lua/test_ships.lua`, `tests/test_ships.py`

**Interfaces:**
- Produces in each ship object, after `status`: `"records"`, a list (`[]` when none) of every record
  the block holds, root first as Rex sorts them.
- `status` and each record have these keys in this order: `state`, `kind`, `msg`, `updated_at`,
  `app`, `effective_app`, `title`, `progress`, `owner`; records also have `id` first. Absent values
  are `null`. `owner` is `{"pid": n, "name": s}` or `null`.
- Produces `rexids.agent_block(id, strict, opts)`, `opts = { attached = bool }`: with
  `attached`, it reads the view without `M.attach` first. If that read fails, it attaches and
  reads once more, the way `harbor-actions.lua:69-86` treats a `conflict`. `ships.lua`'s
  `program_status` read does the same. Callers that pass no `opts` behave as today.

**Test inventory:**
- `tests/test_ships.py:90` (`set(status) == {…}`): change to the nine keys.
- `tests/test_ships.py:112-113` (the exact ship dict): add `"records": []`.
- `tests/lua/test_ships.lua:87-91` (substring matches up to `"open":false`): keep.
- The follower's tests in `tests/test_outcomes.py` that use `Status`: keep, they must pass unchanged.

- [ ] **Step 1: Write failing luaunit tests** in `tests/lua/test_ships.lua` (extend `stub_rex`,
  `:11-30`, to return records):
  - `test_status_carries_the_whole_root_record`: a root record with `owner = {pid=7, name="claude"}`,
    `app="claude-code"`, `progress=40` prints
    `"status":{"state":"working","kind":null,"msg":"m","updated_at":"t","app":"claude-code","effective_app":"claude-code","title":null,"progress":40,"owner":{"pid":7,"name":"claude"}}`.
  - `test_child_records_are_passed_through`: a root and `sub/x` give two entries under `"records"`,
    and `status` is the root.
  - `test_attach_all_failure_falls_back_to_attach`: `session.attach_all` returns `nil, "not_found"`;
    the output equals the output with it working, and `session.attach` was called once per open
    ship.
  - `test_attach_all_success_attaches_nothing`: `session.attach` call count is 0.
  - `test_a_read_refused_after_attach_all_attaches_and_retries`: `session.attach_all` succeeds but
    `session.view` returns `nil, "… code=conflict"` until `session.attach`: the ship prints the
    same `claude_block` and `status` as in the fallback test.
- [ ] **Step 2:** Update the two `tests/test_ships.py` assertions, and add
  `test_ships_leaves_no_client_attached`: after `ships(world)`, `session.list_clients` on a1's
  session (through `world.server.rex("do", …)`) lists no client. Skip it when Task 2's gate dropped
  Step 5.
- [ ] **Step 3:** Run `.venv/bin/pytest -q tests/test_lua_units.py tests/test_ships.py`. Expected: FAIL.
- [ ] **Step 4: Implement** the record keys and `records` in `ships.lua`.
- [ ] **Step 5 (only if Task 2's gate allows): Implement** the snapshot's one
  `rex.call("session.attach_all", { event_scope = "session" })` in `M.ships`. On `nil` it uses
  today's per-ship attach.
- [ ] **Step 6:** Run `.venv/bin/pytest -q`, then both binaries:
  `AGENT_HARBOR_REX="$(realpath "$(command -v rex)")" .venv/bin/pytest -q tests/test_ships.py tests/test_lua_units.py tests/test_outcomes.py -k "ships or blocked or lua"`.
  Expected: PASS on both (or as Task 1's gate recorded).
- [ ] **Step 7: Commit** `"__ships: the whole status record, child records, and no attach where the server allows it"`.

### Task 7 (gated by Task 3): Rex's state drives running and idle (c2, decision 7)

Build only on Task 3's first gate branch.

**Files:**
- Modify: `agent_panel/rexstatus.py`, `agent_panel/fleet.py` (`_apply_rex`), `agent_panel/tree.py:39-46`,
  `docs/agent-panel.md:10,95,109`
- Test: `tests/test_rexstatus.py`, `tests/test_tree.py`

**Interfaces:**
- Produces `rexstatus.STATE_FRESH_S = 15.0` and `rexstatus.CLAUDE_APPS = ("claude-code",)`.
- Produces `rexstatus.claude_record(ship: dict) -> dict | None`: the ship's `status` when it is a
  dict, its `state` is one of `idle working done blocked error`, and its `effective_app` (else
  `app`) is in `CLAUDE_APPS`. A record with neither key set counts (a server that doesn't send
  them). Otherwise `None`.
- State rule for a root with a transcript, applied in `_apply_rex` when `claude_record` gives a
  record and `rex.age(root) <= STATE_FRESH_S`:

  | Rex state | `status` | `watching` | `state_from` |
  | --- | --- | --- | --- |
  | `blocked` | `blocked` (also when the read is older, up to `STALE_S`, as today) | False | rex |
  | `working` | `running` | False | rex |
  | `idle`, `done`, `error` | `running` with `watching=True` when the transcript says it only keeps watch (`a.watching`); else `idle` | as the transcript's | rex |

  No record, a record that isn't Claude's, or an older read: the transcript's status, and
  `state_from="transcript"`.
- `_mark` draws `"✗"` for a root whose `rex_state == "error"`, and Task 5's `detail_parts` adds
  `f"error: {a.rex_msg}"` in slot 2.

**Test inventory:** `test_only_blocked_comes_from_rex` (`tests/test_rexstatus.py:125-130`): replace
with the tests below; its two assertions flip. `test_rex_unavailable_keeps_transcript_status`
(`:119-122`): keep.

- [ ] **Step 1: Write failing tests** (`ships_json` gains `effective_app="claude-code"` by default):
  - `test_rex_working_runs_a_ship_the_transcript_calls_idle`: beta, polled an hour later, is
    `("running", "rex")`.
  - `test_rex_idle_stops_a_ship_the_transcript_calls_running`: alpha with an open tool call and Rex
    `idle` is `("idle", "rex")`.
  - `test_a_ship_on_watch_stays_watching_under_rex_idle`: a transcript with a live Monitor
    (`monitor()`, `tests/test_session.py:361`) and Rex `idle`: `status == "running"` and `watching`.
  - `test_stale_read_falls_back_to_transcript_state`: a clock 16 s past the read: `state_from ==
    "transcript"`; a blocked ship is still `"blocked"`.
  - `test_record_not_from_claude_is_ignored`: `effective_app="cargo"`, state `done`: transcript
    status, `rex_state is None`.
  - `test_unknown_state_is_ignored`: state `"paused"`: transcript status.
  - `test_error_gets_its_own_mark`: the row ends with `"✗"` and the second line is `"   ↳ error: boom"`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.** Update `fleet.py`'s module docstring (`:4-5`), and in `docs/agent-panel.md` the
  "Only Rex's `blocked` changes a status" sentence (`:10`), the "Running and idle" paragraph
  (`:95`) and the row marks (`:109`). Run `prose-preflight docs/agent-panel.md`.
- [ ] **Step 4:** Run `.venv/bin/pytest -q`. Expected: PASS. `tests/test_fleet_sounds.py` and
  `tests/test_sound.py` must pass unchanged: sounds still key on `status`, `turn_ended` and
  `blocked_at`.
- [ ] **Step 5: Commit** `"Panel: a fresh Rex record from Claude decides running and idle; transcripts are the fallback"`.

### Task 8: `--also-repo` ships get Rex status (c7)

**Files:**
- Modify: `agent_panel/fleet.py:167-171,209-213`, `docs/agent-panel.md:10` (drop "Ships from `--also-repo`
  show transcript status only")
- Test: `tests/test_rexstatus.py`

**Interfaces:**
- Consumes: `RexStatus.read`, `ship_at`, `_apply_rex`.
- `Fleet` keeps `self._also_mains: list[Path]` from the rescan and calls `rex.read(main, every)` once
  per repo main. A ship is matched in its own repo's read. Also-repo placeholders are agents only,
  never that repo's controller (as `fleet.py:108-109` leaves its main checkout out).

- [ ] **Step 1: Write failing tests** using `two_repos` (`tests/test_fleet.py:295`) and a runner that
  answers by `cwd`: `test_also_repo_ship_shows_blocked_from_its_own_repo`,
  `test_one_read_per_repo_main_per_interval` (two roots, two calls), and
  `test_a_failed_also_repo_read_leaves_the_flagship_repo_alone`.
- [ ] **Step 2:** Run `.venv/bin/pytest -q tests/test_rexstatus.py`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `.venv/bin/pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `"Panel: ships from --also-repo get their Rex status"`.

### Layer checkpoint: the roster and state contract

Stop here for a whole-phase review before Phase 2. The fleet queue builds on this layer, so its
names are frozen from here on.

**Interfaces (what Phase 1 produces):**
- One root `Agent` per ship that `__ships` lists or that has a transcript in a listed worktree.
  Root ids are `"main"` for the flagship and `f"{key}/main"` for every other ship, stable across a
  transcript appearing.
- `Agent.status` keeps `running | done | idle | blocked`. On a ship root:
  - `rex_open`: `True` or `False` from `__ships`, `None` when no fresh read lists the ship;
  - `rex_state`, `rex_msg`, `rex_since`: Claude's root record, or `None`;
  - `state_from`: `"rex"`, `"transcript"` or `"none"` (no transcript and no record);
  - `has_transcript`; `controller`; `blocked_kind`, `blocked_msg`, `blocked_at` as before.
- "Idle and available" for a consumer is: `not a.controller and a.rex_open is True and
  a.status == "idle" and a.state_from != "none"`. `state_from == "none"` is the queue spec's
  "unknown".
- `Snapshot.rex_age`, `Snapshot.rex_expected`; `RexStatus.read(root, every)`;
  `rexstatus.claude_record(ship)`.
- If Task 7 was not built, `state_from` is `"rex"` only for blocked ships and placeholders.

---

## Phase 2: Identity and lifecycle (c8, c4, c5, c6 second half)

### Task 9: One Claude-block lookup, saved ID first (c8)

**Files:**
- Create: `agent_panel/lua/agent_session/claudeblock.lua`
- Modify: `agent_panel/lua/agent_session/rexids.lua:166-204`, `worktree.lua:92-94`,
  `controller.lua:67-99,140,222,264`, `inspect.lua:60`, `ships.lua:34-40`,
  `examples/rex/harbor-actions.lua:13-40`, `examples/rex/README.md`
- Test: `tests/lua/test_claudeblock.lua` (new), `tests/test_claude_block.py`, `tests/test_harbor_actions.py`

**Interfaces:**
- Produces `claudeblock.find(view, saved_id, strict) -> block_id | nil`. Pure, no `require`. If
  `saved_id` names a block in the window labelled `Agent`, it is the answer. Else today's rule
  (`rexids.lua:175-192`), unchanged.
- Produces `rexids.save_block(checkout, block_id, gd)` and `rexids.saved_block(checkout, gd)`: the
  file `<git dir>/agent-session-claude-block`, one line, written with `util.write_atomic`. Never
  `.env`.
- `rexids.claude_block_in(view, strict, saved)` and `rexids.agent_block(id, strict, opts)` with
  `opts.saved`: both delegate to `claudeblock.find`.
- `new`, `controller` (open and `resume_in`) save the block right after attaching, read through
  `agent_block` (the label was just set, so the rule is exact). A failed save only warns.
- `harbor-actions.lua` loads the module with `dofile`, from its own directory:
  `<dir>/../../agent_panel/lua/agent_session/claudeblock.lua` (found as `tests/lua/helper.lua:7`
  does), and passes `saved_id = nil` (decided: the palette uses the label rule). It keeps no copy
  of the rule. When the file isn't there, it
  fails at load with `harbor-actions.lua: can't find claudeblock.lua (keep this file inside the agent-harbor checkout)`.

**Contract kept:** the legacy fallback and `strict` (`rexids.lua:166-171`); `peek` and `panel` never
use focus (`tests/test_claude_block.py:59`); `solo` saves nothing (it has no worktree).

- [ ] **Step 1: Write failing tests.**
  - `tests/lua/test_claudeblock.lua`: `test_saved_id_wins_over_a_renamed_label` (the block labelled
    `Claude` was renamed to `x`: the saved ID still finds it); `test_saved_id_not_in_the_view_falls_back_to_the_label`;
    `test_saved_id_outside_the_agent_window_is_not_used`; `test_no_saved_id_is_todays_rule`
    (label, then first non-panel block, `strict` gives nil).
  - `tests/test_claude_block.py`: `test_new_saves_the_claude_block_id` (the git-dir file equals the
    fake's `REX_BLOCK`, as `tests/test_ships.py:83-86` reads it);
    `test_ships_finds_claude_after_its_block_is_renamed` (rename with
    `session.set_block_label`, `api-list.txt:67`, then `__ships` still returns the same `claude_block`);
    `test_controller_resume_saves_the_new_block`.
  - `tests/test_harbor_actions.py`: `test_action_uses_the_shared_rule` (the file holds no
    `function M.claude_block_in` body of its own, and the existing lookup tests still pass).
- [ ] **Step 2:** Run `.venv/bin/pytest -q tests/test_lua_units.py tests/test_claude_block.py tests/test_harbor_actions.py`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `.venv/bin/pytest -q`. Expected: PASS.
- [ ] **Step 5:** Update `examples/rex/README.md` (the file must stay in the checkout) and the
  block-rule section of `rex-lua-notes.md:230-242`. Run `prose-preflight` on both.
- [ ] **Step 6: Commit** `"One Claude-block rule: the saved block ID first, the label second"`.

### Task 10: Pin each ship's transcript from the Stop hook (c4)

**Files:**
- Modify: `bin/agent-stop-hook:20-48,76-104`, `agent_panel/session.py:123-158`,
  `agent_panel/fleet.py:182-183`, `README.md` (Stop hook section)
- Test: `tests/test_agent_session.py`, `tests/test_session.py`, `tests/test_fleet.py`

**Interfaces:**
- Consumes: Task 9's `<git dir>/agent-session-claude-block`.
- The hook writes `<git dir of CLAUDE_PROJECT_DIR>/agent-session-claude`, two lines:
  `session_id=<id>` and `transcript_path=<absolute path>`, tmp then `mv`. It writes when this
  Claude has an identity (agent, by env or by worktree, or the controller role), `session_id`
  matches `^[a-zA-Z0-9][a-zA-Z0-9-]*$`, `transcript_path` is absolute and ends in `.jsonl`, and
  `claude_ancestors` is under 2 (`:28-37`). It skips the write when `REX_BLOCK` is set, the saved
  block file is non-empty and the two differ.
- Produces `session.read_pin(git_dir: Path) -> Path | None` (the transcript path, when both lines
  parse) and `fleet.git_dir_of(checkout: Path) -> Path | None` (reads `.git`: a directory, or a
  `gitdir: <path>` file; no subprocess).
- `Watcher(proj, pinned=None, pin: Callable[[], Pin | None] | None = None)`, `Pin(transcript, written_at)`.
  While the pinned transcript exists, it is the session, and `self.proj` is its parent: no other
  transcript in the folder takes over, however new or busy, so a second Claude in the worktree (the
  Tests tab, a `claude -p`) never takes the ship's row. After a `/clear` or a new session the pin moves
  at that Claude's next turn end; until then the panel shows the old transcript. `pick_session` decides
  only when there is no pin or its transcript is gone. `--session` beats the pin. (Amended 2026-12-08:
  the first version let a newer transcript win after 60 s of quiet.)

**Contract kept (the hook):** it never blocks and always exits 0; no message means no report
(`:119`); a project that wires its own copy still gets one report (`:101`). The pin is written
before both exits. Stdin is read once, into `input`, before the controller branch; that branch
reads `session_id` from `$input`.

**Test inventory:** every hook test in `tests/test_agent_session.py` and
`tests/test_controller_resume.py`: keep. `test_pick_session_*` (`tests/test_session.py:132-149`): keep.

- [ ] **Step 1 (data check first):** Read the `jq -c 'keys'` sample Task 3 saved. Confirm the key
  names `session_id` and `transcript_path`. If they differ, stop and report.
- [ ] **Step 2: Write failing hook tests** (run the real hook as `tests/test_outcomes.py:1016-1019` does):
  - `test_hook_pins_the_agents_transcript`: the file holds both lines.
  - `test_hook_pins_even_without_a_message_or_when_standing_down`.
  - `test_hook_pins_the_controllers_transcript_in_the_main_git_dir`.
  - `test_hook_from_another_block_does_not_move_the_pin`: `REX_BLOCK=block:other`, saved block
    `block:claude`: the pin keeps its old content.
  - `test_hook_rejects_a_relative_or_odd_transcript_path`: no file.
- [ ] **Step 3: Write failing panel tests:**
  - `test_pinned_transcript_beats_a_newer_one_in_another_profile` (two profiles, `tests/test_session.py:176-188` style).
  - `test_pin_yields_to_a_newer_transcript_after_the_quiet_time`: a transcript written after the
    pin file, pinned one quiet 61 s: the newer one is followed. Quiet 30 s: the pinned one.
  - `test_missing_pinned_file_falls_back_to_the_guess`.
  - `test_fleet_gives_each_ship_its_pin` (`git_dir_of` on a linked worktree and on the main checkout).
- [ ] **Step 4:** Run `.venv/bin/pytest -q tests/test_agent_session.py tests/test_session.py tests/test_fleet.py`. Expected: FAIL.
- [ ] **Step 5:** Implement.
- [ ] **Step 6:** Run `.venv/bin/pytest -q`. Expected: PASS.
- [ ] **Step 7: Commit** `"Stop hook saves the Claude session and transcript path; the panel follows that transcript"`.

### Task 11: `__ships --wide`: Claude gone, the Tests and Server tabs, setup values (c5, c6, d6, d8, d9)

**Files:**
- Modify: `agent_panel/lua/agent_session/ships.lua`, `inspect.lua:42-51`, `agent_panel/rexstatus.py:98`,
  `agent_panel/model.py`, `agent_panel/fleet.py`, `agent_panel/tree.py`
- Test: `tests/lua/test_ships.lua`, `tests/test_ships.py`, `tests/test_rexstatus.py`, `tests/test_tree.py`

**Interfaces:**
- `__ships --json --wide` (the only new argv form; `--json` alone is unchanged, and the follower
  keeps calling that). With `--wide` each ship also has:
  - `"tabs"`: `{"tests": {"running": bool, "exit": int | null} | null, "server": {"exit": int | null, "ports": [int, …]} | null}`.
    A tab is the first block of the window labelled `Tests` or `Server`. `running` is
    `process.foreground.pid ~= process.child.pid`. `exit` is `process.last_exit.exit_code`.
    A failed call gives that tab `null`.
- Always present (no extra Rex call): `"values"`, a list of `{"label", "value"}` from `LS_VALUES`,
  built by a new `inspect.ls_values(cfg, wt) -> { {label, value}, … }` that `ls` also uses.
- The panel calls `[exe, "__ships", "--json", "--wide"]`. An older `agent-session` rejects the
  extra word (`ships.lua:47`). So when that call exits non-zero, `fetch` runs
  `[exe, "__ships", "--json"]` once in the same refresh, and after a success that way it stops
  asking for `--wide` for the life of that `RexStatus`.
- `find_agent_session` (`rexstatus.py:51-61`) looks beside the running panel first, then on PATH.
  A panel and a launcher from two installs otherwise disagree about `__ships`. This is the one
  change to which program runs; add it to the README sentence at `:112`.
- On `Agent`: `claude_gone: bool = False`, `exit_code: int | None = None`,
  `tabs: dict | None = None`, `values: tuple[tuple[str, str], ...] = ()`.
  `claude_gone` is set when two reads in a row show the ship open with a null `claude_block`. One
  such read can be a session caught mid-close (`ships.lua:10-11`). `exit_code` comes from the ship
  object's `exit_code` key, which only Task 15's `RexLive` adds.
- `detail_parts` gains: slot 1 `"Claude exited"` or `f"Claude exited ({exit_code})"`; after the
  activity slot `"tests running"` or `f"tests shell exited ({n})"`, `f"server :{port}"` (first
  port) or `f"server exited ({n})"`; then `f"{label} {value}"` per value.

**Test inventory:** `test_runs_ships_json_without_autostart_bounded_and_quiet`
(`tests/test_rexstatus.py:47-57`): change the argv assertion.
`test_agent_session_is_found_beside_the_panel_when_not_on_path` (`:169`): keep. `test_ls_values_column`
(`tests/test_hooks.py:434`): keep, byte-for-byte. `tests/test_ships.py:112-113`: add `"values": []`.

- [ ] **Step 1 (data check first):** On the private server, call `process` and `ports` on a Tests
  block with `sleep 60` running, and on a block whose command exited 3. Confirm `foreground.pid`,
  `child.pid`, `last_exit.exit_code` and `ports[].port` have the shapes above. Also kill a fake
  Claude and read the view. **ASSUMPTION** to confirm: its block is gone and the session stays
  open (`controller.lua:131-135` relies on this). Note the results in `rex-lua-notes.md`.
- [ ] **Step 2: Write failing tests:**
  - luaunit: `test_wide_adds_tabs`, `test_wide_calls_fail_soft` (`process` returns `nil, "not_found"`:
    `"tests":null`, and `status` is the same string as without `--wide`),
    `test_plain_json_makes_no_process_or_ports_call`, `test_values_follow_ls_values`.
  - `tests/test_ships.py`: `test_wide_reports_a_running_tests_tab_and_a_server_port` (start
    `sleep 60` in the Tests tab; a fake server hook that listens on a free port);
    `test_ship_whose_claude_exited_has_no_claude_block` (kill the fake Claude's process: `open` true,
    `claude_block` null).
  - panel: `test_claude_gone_needs_two_reads_then_shows_on_the_second_line`,
    `test_tabs_and_values_show_on_the_second_line`,
    `test_an_older_launcher_that_rejects_wide_is_asked_again_without_it` (a runner that exits 1 for
    `--wide`: the blocked flag still shows, and the next refresh makes one call, without `--wide`),
    `test_the_launcher_beside_the_panel_beats_the_one_on_path`.
- [ ] **Step 3:** Run `.venv/bin/pytest -q tests/test_lua_units.py tests/test_ships.py tests/test_rexstatus.py tests/test_tree.py`. Expected: FAIL.
- [ ] **Step 4:** Implement.
- [ ] **Step 5 (budget check):** With six fake ships on the private server, time
  `agent-session __ships --json --wide` five times. It must stay under 1 s (the limit is
  `TIMEOUT_S`, 2 s). If it doesn't, the panel asks for `--wide` only on every fifth read. Record
  the timing in the notes.
- [ ] **Step 6:** `.venv/bin/pytest -q`, then `tests/test_ships.py tests/test_lua_units.py` on both
  binaries. Expected: PASS.
- [ ] **Step 7: Commit** `"__ships --wide: tab state, ports and setup values; the panel shows a Claude that exited"`.

---

## Phase 3: Local metadata (d3, d7, d5, d4)

### Task 12: Git progress and last check-in per ship (d3, d7)

**Files:**
- Create: `agent_panel/progress.py`
- Modify: `agent_panel/fleet.py:55-74`, `agent_panel/model.py`, `agent_panel/tree.py`, `agent_panel/cli.py:42-43`,
  `README.md:121-129`
- Test: `tests/test_progress.py` (new), `tests/test_tree.py`

**Interfaces:**
- Produces `fleet.git_base(root: Path) -> str | None`, lifted from `git_landed` (`:59-67`), which now
  calls it. Same answers.
- Produces `progress.GitInfo(ahead: int | None, dirty: int | None, commit_at: float | None)` and
  `progress.Progress(runner=subprocess.run, background=True, clock=time.monotonic)` with
  `get(ships: dict[Path, str | None]) -> dict[Path, GitInfo]`, each worktree path with its own
  repo's base ref (an `--also-repo` ship has another base): the last result at once, a refresh on a
  background thread at most every `PROGRESS_S = 5.0`, one pass over all paths.
  Commands, each with `timeout=2`:
  `git -C <wt> --no-optional-locks status --porcelain`,
  `git -C <wt> rev-list --count <base>..HEAD`, `git -C <wt> log -1 --format=%ct`.
  A failed command leaves that field `None`.
- Produces `progress.last_checkin(inbox: Path, name: str) -> float | None`: the largest `<epoch>`
  among the files in `inbox` and in `inbox/read` whose name matches `^<name>-(\d+)(\.\d+)*$`,
  or `None`. Those are the hook's names (`bin/agent-stop-hook:121,130`), the follower's blocked
  reports (`bin/agent-session-inbox:105`) and the archive's `.<n>` suffix (`:69-70`). The time
  comes from the name, not the file's mtime. `inbox` comes from the `__ships` read. Not for the
  controller. It is listed in the same background pass as the git reads.
- On `Agent`: `git: GitInfo | None = None`, `checkin_at: float | None = None`.
- `detail_parts` gains, after the tabs: `f"checked in {fmt_age(now - checkin_at)} ago"` when set;
  then
  `f"+{ahead} · {dirty} dirty · {fmt_age(now - commit_at)}"`, leaving out any `None` part and the
  dirty part when 0.

- [ ] **Step 1: Write failing tests:**
  - `test_git_info_counts_ahead_dirty_and_age` (a real temp repo, as `repo_with_worktrees` makes).
  - `test_status_never_takes_the_index_lock`: the recorded argv holds `--no-optional-locks`.
  - `test_one_pass_per_five_seconds_off_the_callers_thread` (the pattern of
    `test_background_refresh_never_blocks_the_caller`, `tests/test_rexstatus.py:79`).
  - `test_a_timeout_leaves_the_field_empty`.
  - `test_last_checkin_is_that_agents_newest_report_read_or_not`: files `a-1700000000`,
    `read/a-1700000500`, `read/a-1700000100.42.1`, `a-1-1700000900`, `.a-1.hook.9.tmp`:
    `last_checkin(inbox, "a") == 1700000500`, `last_checkin(inbox, "a-1") == 1700000900`,
    `last_checkin(inbox, "b") is None`.
  - `test_last_checkin_with_no_inbox_dir_is_none`.
  - `test_git_and_checkin_show_on_the_second_line`:
    `"   ↳ checked in 12m ago · +3 · 2 dirty · 12m"`.
  - `test_git_landed_still_agrees` (existing landing tests in `tests/test_fleet_sounds.py:204-229`
    pass unchanged).
- [ ] **Step 2:** Run `.venv/bin/pytest -q tests/test_progress.py tests/test_tree.py`. Expected: FAIL.
- [ ] **Step 3:** Implement. Add the three git commands and the
  inbox listing (the inbox and its `read/` folder, names only) to the README's read-only list.
- [ ] **Step 4:** Run `.venv/bin/pytest -q`. Expected: PASS. `prose-preflight README.md`.
- [ ] **Step 5: Commit** `"Panel: commits ahead, dirty files, last-commit age and last check-in per ship"`.

### Task 13: Current tool and context fill from the transcript (d5, d4)

**Files:**
- Modify: `agent_panel/transcript.py:51-66,88-120,148-149`, `agent_panel/session.py:231-238`,
  `agent_panel/model.py`, `agent_panel/tree.py:49-72`
- Test: `tests/test_transcript.py`, `tests/test_tree.py`

**Interfaces:**
- On `FileStats`: `tools: dict[str, str]` (open tool id to its short text, insertion ordered) and
  `context: int = 0`.
- Produces `transcript.tool_text(name: str, inp: dict) -> str`: the name, then the first of
  `file_path` (basename), `command`, `pattern`, `description`, `url` that is a string, the whole
  cut to 32 characters with `…`. `tool_text("Edit", {"file_path": "/x/fleet.py"}) == "Edit fleet.py"`.
- `tools` gains an entry per `tool_use` block and loses it where `open_tools` does (`:91`, `:149`,
  `:165`). `context` is, from the last assistant message with usage, `input_tokens +
  cache_read_input_tokens + cache_creation_input_tokens`.
- On `Agent`: `tool: str | None = None` (the newest open tool), `context: int = 0`.
- `detail_parts` gains, after the activity slot: the tool, unless the activity slot is already
  shown; and last: `f"ctx {fmt_burn(context)}"` when above 0. It is an absolute count: the
  transcript fields this reader uses hold no window size (`transcript.py:99-103`).
- A subagent row gets ` [<tool>]`, dim, after its label, only when the whole suffix fits without
  cutting the label.

- [ ] **Step 1 (data check first):** Run a scratch script over three of your own real transcripts:
  list each `tool_use` name and input keys, and the `usage` keys. Confirm the names above. Don't
  commit the sample.
- [ ] **Step 2: Write failing tests:** `test_tool_text` (the five input kinds and the cut),
  `test_open_tool_is_the_current_tool_until_its_result`, `test_an_ended_turn_has_no_current_tool`,
  `test_context_is_the_last_messages_prompt_size` (two messages: the second's numbers, not a sum),
  `test_tool_and_context_show_on_the_second_line`, `test_subagent_row_shows_its_tool_only_when_it_fits`
  (widths 80 and 50).
- [ ] **Step 3:** Run `.venv/bin/pytest -q tests/test_transcript.py tests/test_tree.py`. Expected: FAIL.
- [ ] **Step 4:** Implement.
- [ ] **Step 5:** Run `.venv/bin/pytest -q`. Expected: PASS.
- [ ] **Step 6: Commit** `"Panel: each agent's current tool, and the context size of a ship's last turn"`.

---

## Phase 4: The event stream (c3)

Build only on the branch Task 2's gate chose, and for the server in use only once Task 3 Step 5
saw the events (spec decision 2: otherwise c3 waits for the server update).

### Task 14: `watch.lua`, one JSON line per event

**Files:**
- Create: `agent_panel/lua/watch.lua`
- Test: `tests/lua/test_watch.lua` (new), `tests/test_lua_units.py:80-82` (package-data assertion)

**Interfaces:**
- Run as `rex --autostart=false do --all <real path>/watch.lua`. It never calls `session.attach`
  (unless Task 2's second branch applies) and never writes to Rex.
- Lines, each one JSON object and a newline, written through `io.open("/dev/stdout", "w")` and
  flushed. A failed write calls `rex.stop(0)`.

  | Line | When |
  | --- | --- |
  | `{"t":"hello","v":1}` | once, after the handlers are registered |
  | `{"t":"hb"}` | every `HEARTBEAT_S = 5` (`rex.every`) |
  | `{"t":"status","sid":…,"block":…,"id":<id or null>,"record":{…}}` | `terminal.program_status_changed`; `record` has Task 6's nine keys |
  | `{"t":"status_removed","sid":…,"block":…,"ids":[…]}` | `terminal.program_status_removed` |
  | `{"t":"exit","sid":…,"block":…,"code":n}` | `terminal.child_exited` |
  | `{"t":"session","sid":…,"what":"created" \| "destroyed" \| "label"}` | the three session events |
  | `{"t":"changed","sid":…,"block":…}` | `terminal.process_changed` (`events.md:83`), and `terminal.ports_changed` (**ASSUMPTION:** that event name, from `api-list.txt:89`; a name Rex never sends just never fires, `lua-events.md:79-80`) |

- Produces `watch.line(kind, ctx, ev) -> string`, pure, so luaunit can test it without Rex.

- [ ] **Step 1: Write failing luaunit tests** (stub `rex.on`, `rex.every`, `rex.stop`):
  `test_status_line_has_the_nine_record_keys_in_order`, `test_root_record_has_a_null_id`,
  `test_exit_line_carries_the_code`, `test_unknown_event_fields_are_dropped`,
  `test_a_failed_write_stops_the_script`, `test_hello_comes_after_the_handlers`.
- [ ] **Step 2:** Run `.venv/bin/pytest -q tests/test_lua_units.py`. Expected: FAIL.
- [ ] **Step 3: Implement.** `require("agent_session.util")` for `json` and `json_object`, as
  `rexclaude.lua:13` does. Add `agent_panel/lua/watch.lua` to the package-data test.
- [ ] **Step 4:** Run. Expected: PASS under host Lua and under `rex do`.
- [ ] **Step 5: Commit** `"watch.lua: Rex status, session and exit events as JSON lines"`.

### Task 15: `RexLive`: the stream child, snapshots, backoff and fallback

**Files:**
- Create: `agent_panel/rexstream.py`
- Modify: `agent_panel/fleet.py`, `agent_panel/cli.py:42-43`, `agent_panel/app.py` (stop the stream on
  unmount), `README.md:121-129`, `ai-ops/local-config/rex-lua-notes.md`
- Test: `tests/test_rexstream.py` (new)

**Interfaces:**
- Consumes: `RexStatus.read`, Task 14's lines.
- Produces `rexstream.watch_argv(rex: str) -> list[str]`:
  `[rex, "--autostart=false", "do", "--all", <realpath of agent_panel/lua/watch.lua>]`.
- Produces `rexstream.Stream(argv, popen=subprocess.Popen)`: `start()`, `lines() -> list[dict]`
  (drains without blocking; unparsable lines are skipped), `alive() -> bool`, `stop()` (SIGTERM,
  then SIGKILL after 1 s). The child's stdin and stderr are `/dev/null`. It is started without
  `start_new_session`, so closing the pane ends it with the panel.
- Produces `rexstream.RexLive(status: RexStatus, rex: str | None = "", stream=Stream,
  clock=time.monotonic)` with the surface `Fleet` already uses: `read(root, every)`, `age(root)`,
  plus `mode: Literal["stream", "poll"]` and `stop()`. `rex=""` means `shutil.which("rex")`;
  `None` means poll only.
- Rules:
  - While the stream is live, `RexLive` calls `RexStatus.read(root, every, heartbeat, todo, queue,
    ships=False)`. It skips only the `__ships` call, so the inbox heartbeat, `todo.json` and
    `queue --json` keep their own cadence. A snapshot is asked for with `RexStatus.request(root)`: at
    the first read after hello, on a fleet change (at most every `max(RESNAP_MIN_S, every)`), and every
    `RESYNC_S`. Each state line since a root's last snapshot is replayed onto the next one, and a status
    line never replaces a record with a newer `updated_at`. On fallback, the stream's view is served,
    aged from its last line, until a newer `__ships` read lands. (Amended 2026-12-08: the first version
    took the snapshot on hello and re-read only through `status.read`.)
  - `status` for a ship's `claude_block` with a null `id` replaces that ship's `status`; another
    id updates `records`. `status_removed` holding the root clears it. `exit` on the Claude block
    sets the ship's `exit_code` key and clears `claude_block` and `status`. Lines for unknown sessions or blocks
    are dropped.
  - `session`, `changed` for a known session, or an `exit`: mark the root dirty. A dirty root is
    re-read at most every `RESNAP_MIN_S = 2.0`. Every root is re-read every `RESYNC_S = 60.0`.
  - `age(root)` in stream mode is the time since the last line.
  - No line for `SILENT_S = 15.0`, or the child gone: stop it, switch to `mode = "poll"`
    (`status.read(root, every)` exactly as today), and try again after `BACKOFF_S = (1, 2, 4, 8,
    15, 30)` seconds, the last value repeating. A new `hello` re-snapshots and returns to
    `"stream"`.
- `cli.main` builds `RexLive(RexStatus())`. `Fleet`'s `rex` parameter takes either.

**Test inventory:** all of `tests/test_rexstatus.py`: keep (they build `Fleet` with a bare
`RexStatus`).

- [ ] **Step 1: Write failing unit tests** with a fake stream that yields scripted lines and a fake
  clock:
  - `test_hello_takes_one_snapshot_and_serves_it` (runner calls: 1, across many `read`s).
  - `test_status_line_updates_the_ship_without_a_read`.
  - `test_status_for_a_non_claude_block_is_ignored`, `test_unknown_line_types_are_ignored`.
  - `test_exit_line_sets_the_exit_code_and_marks_claude_gone` (the second line reads
    `"   ↳ Claude exited (3)"`).
  - `test_session_line_triggers_one_resnapshot_at_most_every_two_seconds`.
  - `test_silent_stream_goes_stale_and_polling_takes_over`: 16 s with no line: `mode == "poll"`,
    the runner is called on the poll cadence, `age` grows, and the header shows the stale mark.
  - `test_stream_restarts_with_backoff_and_resnapshots`: the starts happen at 1, 2, 4 s; a `hello`
    brings one new snapshot.
  - `test_no_rex_binary_is_poll_mode_from_the_start`.
- [ ] **Step 2: Write failing private-server tests** (`world`, `Status`; the stream gets
  `str(world.server.bin / "rex")`):
  - `test_a_status_change_reaches_the_model_without_a_poll`: `controller`, `new a1`; wait for
    `hello`; count runner calls (1); `Status.set("a1", "blocked", "question", "Which branch?")`;
    within 10 s `Fleet(...).poll()` shows a1 blocked with that message; the count is still 1.
  - `test_a_new_session_shows_up_through_a_resnapshot`: `new a2` after `hello`: a2 gets a row
    within 10 s.
  - `test_stream_child_exits_when_its_reader_goes`: close the pipe: the child's pid is gone
    within 10 s (heartbeat 5 s). `stop()`: gone within 2 s.
  - `test_stream_leaves_rex_as_it_found_it`: `snapshot(world)` (`tests/test_ships.py:34-42`) is equal
    before and after 3 s of streaming.
- [ ] **Step 3:** Run `.venv/bin/pytest -q tests/test_rexstream.py`. Expected: FAIL.
- [ ] **Step 4: Implement.** Rewrite the README's read-only list entry for `__ships`: one `rex do
  --all` child per panel that only listens, a `__ships` call at start, after a reconnect and when
  the fleet changes, and today's polling as the fallback.
- [ ] **Step 5:** `.venv/bin/pytest -q`, then `tests/test_rexstream.py` on both binaries (skip the old
  one if Task 2's gate ruled the stream out there). Expected: PASS.
- [ ] **Step 6:** `prose-preflight README.md`.
- [ ] **Step 7: Commit** `"Panel: one Rex event stream per panel replaces status polling; polling is the fallback"`.

### Task 16 (LIVE): Final smoke in the real app, and the records

Controller and Nate. A scratch repo. The worktree's `bin/` and `.venv`, never an install.

**Files:**
- Modify: `ai-ops/local-config/agent-session-lua.md`, `ai-ops/local-config/rex-lua-notes.md`, `ROADMAP.md`

- [ ] **Step 0: Make the real app run the worktree's code.** Three seams, each checked before
  Step 1:
  - Start everything from a shell with `PATH="<worktree>/.venv/bin:<worktree>/bin:$PATH"`. The
    launcher hands PATH to the Lua (`bin/agent-session:151-153`), and `new` and `controller` pick
    the panel with `util.which("agent-panel")` (`worktree.lua:61`).
  - The panel runs the launcher beside itself first (Task 11). Check with `ps` that the panel's
    `__ships` call is `<worktree>/.venv/bin/agent-session`.
  - The Stop hook that fires is the installed one. In the scratch repo's
    `.claude/settings.local.json`, wire `<worktree>/bin/agent-stop-hook` as a Stop hook. The
    installed hook then stands down (`bin/agent-stop-hook:79-101`). Remove it afterwards.

- [ ] **Step 1:** Open a controller and two agents with the worktree's tools. Check, and tick each
  in a scratch list: an agent at the trust prompt has a row, the flag and the question; a working
  agent shows its activity line; the blocked wait counts up; `done` on one agent removes its row;
  closing a session by hand shows "session closed"; quitting a Claude shows "Claude exited" with
  its code.
- [ ] **Step 2:** Check the stream: `ps` shows one `rex do --all` child per panel. Quit a panel
  (ctrl+q) and close another's pane: both children are gone within 10 s. Stop the Rex server
  briefly only if Nate agrees: the header shows the stale mark, then recovers.
- [ ] **Step 3:** Check the pin: run `/clear` in an agent, give it one prompt, and see the panel
  follow the new conversation.
- [ ] **Step 4:** In `rex-lua-notes.md`, record what was seen, and the standing rule "ignore unknown
  states and fields" (the spec's last Risks row names that file).
- [ ] **Step 5:** In `agent-session-lua.md`, record the changes every repo sees: the new git-dir
  files (`agent-session-claude`, `agent-session-claude-block`), the `__ships` keys and `--wide`.
- [ ] **Step 6:** In `ROADMAP.md`, move this item to Done and keep the spec's roadmap rows
  (transcript canary, follower on the stream, episode re-check, shared snapshot).
- [ ] **Step 7:** Run `prose-preflight` on the three files.
- [ ] **Step 8: Commit** `"Notes and roadmap: panel and Rex integration checked in the real app"`.

---

## Not in this plan

- Sub-agent records in Rex (c10), palette actions (c9), moving the follower onto the stream: the
  spec's non-goals and roadmap rows.
- Keying the "Ahoy" landing sound on `session_destroyed` (a c5 suggestion the spec didn't take).
- The fleet queue's rows and nudges. They read the Phase 1 contract.
