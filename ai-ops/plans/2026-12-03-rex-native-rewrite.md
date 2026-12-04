# Rex-native rewrite Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. When run from an agent-session controller, each task (or each parallel group) is one worktree agent; the controller merges in task order and enforces the gates.

**Goal:** Rebuild `agent-session` and `rexclaude` as Lua scripts run by `rex do`, behind outcome tests written first against today's shell, then add Rex-native status (blocked agents, restore-safe identity, palette action).

**Architecture:** Phase 1 adds a pytest fixture that runs a private Rex server and outcome tests against the current shell scripts. Phase 2 replaces the bash bodies with Lua modules shipped as package data, launched by thin bash launchers that keep the same commands. Phase 3 reads Claude's OSC 7501 program status from Rex in agent-panel and `inbox --follow`, and makes agent identity survive a Rex restore.

**Tech Stack:** Rex 0.1.0-preview.25 (`rex do` Lua 5.4 API), bash, Python 3.11 + Textual, pytest, luaunit (vendored) for pure Lua modules.

**Spec:** `ai-ops/specs/2026-12-03-rex-native-rewrite-design.md` (read it first; its "Verified facts" and "Decisions from the builder check" sections are binding).

## Global Constraints

- Command surfaces are frozen: subcommands, flags, usage text, `new`'s output block (`bin/agent-session:290-297`), `inbox` semantics (`bin/agent-session:352-480`: claim-by-move, `--follow`, `--peek`, `--count`, `--wait` exits 2 after `--timeout`), `ls`/`peek` output, config parsing rules and messages (`bin/agent-session:96-126`), `useProjectScript` opt-in (`bin/rexclaude:37-48`).
- Tests never touch the user's real Rex server: every Rex call in tests goes through the private-server shim.
- Private-server socket dirs come from `tempfile.mkdtemp(prefix="rx.", dir="/tmp")` (macOS 104-char socket limit; `--listen`/`-S` take a bare absolute path, no `unix:`).
- agent-panel stays read-only: it may call read-only Rex API methods (`program_status`, `rex ls`, `rex window ls`) and nothing that changes Rex state.
- Never type into a Claude pane (`rex send`); `peek` reads only.
- Lua ships as package data under `agent_panel/lua/`; add `"lua/*.lua", "lua/**/*.lua"` to `[tool.setuptools.package-data]` (`pyproject.toml:20-21`).
- Commit with a trailing pathspec; tests: `.venv/bin/pytest -q`.
- **Worktree setup:** a worktree has no `.venv`. Create one with `python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt -e . pytest`. **Never run `install.sh` in a worktree**: it re-points `~/.local/bin/{agent-panel,agent-session,agent-stop-hook,rexclaude}` at that checkout (`install.sh`, `ln -sf` lines), and those links are the live tools the controller and every agent run on (`LOCAL.md`).
- **The fleet runs on the live install while it rewrites it.** Merges into the main checkout change the controller's own `agent-session`, `inbox --follow` and the Stop hook immediately. Before phase 2 merges begin, the controller asks Nate whether to pin `~/.local/bin` to a frozen copy for the duration; merge phase-2/3 tasks only after their gate passes.
- **Rex panes do not inherit the caller's environment, or the server's** (verified 2026-12-03 on a private server: a client-side variable and a client-side PATH entry were both absent in the pane; the pane PATH is a fresh login PATH). Lua `new_window{… options={env={…}}}` also did not set the variable, and its `label=` was ignored. So: pass every variable on the command line (`env K=V … prog`, as `bin/agent-session-lib.sh:30` and `bin/agent-session:276` do today), and launch `claude` and `agent-panel` by absolute path resolved on the caller's side (Task 0).

## Review Focus

1. **Labels and paths with spaces or quotes** (a repo dir like `my proj`, a prompt with `"` and newlines): sessions open, the prompt arrives intact. Test in Task 2 (`test_prompt_with_quotes_and_newlines_arrives_intact`) and Task 3 (`test_repo_path_with_space`).
2. **Rex server not running when a command starts**: `rex` autostarts locally today; the Lua launcher must not hang or print a Lua stack trace. Task 6 asserts error text is one `agent-session: …` line (`test_errors_are_one_line_no_traceback`).
3. **`done` on an agent whose Rex session was already closed by hand**: still removes worktree and branch, exit 0. Task 2 `test_done_after_session_closed_by_hand`.
4. **Two `inbox` readers at once** (controller's `--follow` plus a manual `inbox`): every report prints exactly once. Existing `test_follow_survives_a_competing_plain_inbox_and_each_report_prints_once` must pass against Lua unchanged (Task 8).
5. **A blocked agent stays blocked across a follower restart**: reported once, not again (Task 12 `test_blocked_reported_once_across_follower_restart`).

---

## File Structure

- `tests/rexserver.py` (new): private Rex server fixture, `rex` shim, fake `claude`/`agent-panel` that record argv+env.
- `tests/test_outcomes.py` (new): outcome tests for `agent-session` and `rexclaude` (phase 1; must stay green in phase 2).
- `tests/test_agent_session.py` (existing): keeps its 62 non-argv tests; its 28 argv-dependent tests are deleted in Task 10 once covered (inventory in Task 4).
- `agent_panel/lua/agent_session/*.lua` (new): one module per concern (below). Entry `agent_panel/lua/agent-session.lua`, `agent_panel/lua/rexclaude.lua`.
- `bin/agent-session`, `bin/rexclaude` (rewritten): launchers only.
- `bin/agent-session-lib.sh` (deleted in Task 10).
- `bin/agent-stop-hook` (modified, phase 3).
- `agent_panel/rexstatus.py` (new, phase 3): reads program status from Rex.
- `agent_panel/model.py`, `session.py`, `fleet.py`, `sound.py`, `tree.py`, `harbor.py` (modified, phase 3).
- `examples/rex/harbor-actions.lua` (new, phase 3): opt-in palette action.

---

## Phase 1: outcome tests against the current shell

### Task 0: Launch `claude` and `agent-panel` by absolute path (safety prerequisite)

Today the pane resolves `claude` through its own login PATH (see Global Constraints), so an outcome test that puts a fake `claude` on the client's PATH would start the **real** Claude. Fix the shell first; this is also correct product behaviour (the agent runs the same `claude` the caller has).

**Files:** Modify `bin/agent-session` (`:276` agent argv, `:539` controller argv), `bin/agent-session-lib.sh:14-27` (`open_panel`), `bin/rexclaude:73`; Test `tests/test_agent_session.py`.

- [ ] **Step 1: Failing tests** (fake-rex harness): `test_agent_claude_is_launched_by_absolute_path` (the argv after `--` contains `<fakebin>/claude`, not bare `claude`), same for controller, rexclaude solo, and the panel split (`<fakebin>/agent-panel`).
- [ ] **Step 2: Implement:** resolve once with `command -v claude` / `command -v agent-panel` (die "claude not found" if missing, as with rex at `:239`).
- [ ] **Step 3:** Suite green; commit.

### Task 1: Private Rex server fixture

**Files:**
- Create: `tests/rexserver.py`, `tests/conftest.py` (or extend if present)
- Test: `tests/test_rexserver.py`

**Interfaces:**
- Produces: pytest fixture `rex_server` (session scope) → object with `.sock: str`, `.bin: Path` (shim dir to put first on PATH), `.rex(*args) -> subprocess.CompletedProcess` (runs the real rex with `-S sock --autostart=false`), `.sessions() -> list[dict]` (`rex ls --json`), `.windows(session_id) -> list[dict]` (`rex window ls -s … --json`), `.view(session_id) -> dict` (`rex do -s … -e 'return rex.session.view{}'`), `.kill_all()` (closes every session; call between tests).
- Produces: fixture `fakes(tmp_path)` → dir with executable `claude` and `agent-panel` that append `{"argv":…, "env":{subset}, "cwd":…}` as one JSON line to `$FAKE_LOG` and then `exec sleep 600`; helper `recorded(name) -> list[dict]`.
- Real binary lookup: `$AGENT_HARBOR_REX`, else first executable `/Applications/Rex*.app/Contents/Helpers/Rex Server.rex/Contents/MacOS/rex`, else `$HOME/Applications/...`; if none, `pytest.skip(..., allow_module_level=True)` in modules that use it.

- [ ] **Step 1: Write failing tests** in `tests/test_rexserver.py`: `test_private_server_is_isolated` (create session label `iso-<uuid>` via shim; it appears in `rex_server.sessions()`; if the real server is already running, `rex --autostart=false ls --json` without `-S` does not list it — never autostart the real server); `test_fake_claude_records_argv_and_env` (start `rex new` running the fake with an env var; poll `recorded("claude")` up to 5 s; argv and env match).
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_rexserver.py -v` → FAIL (fixture missing).
- [ ] **Step 3: Implement** the fixture: `rex server run --listen <dir>/s --state-dir <dir>/state --restore=false --config <dir>/init.lua` (empty init.lua), wait ≤5 s for the socket, shim script `#!/bin/sh\nexec "<real>" -S "<sock>" --autostart=false "$@"`; teardown `rex -S … server stop`, then kill the process if still alive, `shutil.rmtree`. Poll helpers use a deadline loop, never bare sleeps longer than 0.2 s.
- [ ] **Step 4: Run** → PASS; also `.venv/bin/pytest -q` whole suite green.
- [ ] **Step 5: Commit** `git commit -m "test: private Rex server fixture" -- tests/rexserver.py tests/conftest.py tests/test_rexserver.py`

### Task 2: Outcome tests for `new`, `done`, `ls`, `peek`

**Files:** Create `tests/test_outcomes.py` (shared `world` fixture: temp repo as in `tests/test_agent_session.py:52-110`, but PATH = rex shim dir + fakes dir; `HOME`, `XDG_STATE_HOME` in tmp).

**Interfaces:** Consumes Task 1 fixtures. Produces `world` fixture in `tests/test_outcomes.py` with `.session(*args)`, `.rexclaude(*args)`, `.repo`, `.worktrees`, `.inbox`, used by Tasks 3 and 4.

- [ ] **Step 1: Write failing tests** (each asserts outcomes only):
  - `test_new_opens_session_with_agent_tests_and_panel`: session `proj-a1` exists; windows labeled `Agent` and `Tests`; Agent window has two blocks, one labeled `Agents`; fake `claude` recorded with cwd = worktree, env `AGENT_SESSION_NAME=a1`, `AGENT_SESSION_INBOX=<state>/agent-session/proj/inbox`, `CLAUDE_CONFIG_DIR` passed; last argv element starts with the preamble line "You are working in an isolated git worktree." and ends with the task text; fake `agent-panel` recorded with cwd = worktree.
  - `test_new_output_block_unchanged`: stdout ends with `Ready.` / `worktree:` / `branch:` / `rex:       <session_id> (proj-a1)` / `Tear down with: agent-session done a1` (regex on the session id).
  - `test_new_saves_rex_id_matching_live_session` (`.env` line `AGENT_SESSION_REX_ID=<id>` equals the session in `sessions()`).
  - `test_prompt_with_quotes_and_newlines_arrives_intact`.
  - `test_failed_setup_rolls_back` (make `git worktree add` fail by pre-creating the branch name conflict or a non-dir at the path; no session `proj-x`, no worktree, no branch left).
  - `test_done_closes_session_and_removes_worktree`, `test_done_after_session_closed_by_hand`, `test_done_refuses_uncommitted_and_unmerged` (stderr text as today).
  - `test_ls_shows_open_and_closed`, `test_peek_prints_agent_screen_tail` (fake claude prints a marker line before sleeping; `peek a1 5` contains it).
  - `test_renamed_agent_found_by_saved_id` (rename via `rex do -s <id> -e 'rex.session.set_label{label="x"}'` — **OPEN QUESTION:** confirm the rename method name with `rex api list`; then `ls` says open and `done` closes it).
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_outcomes.py -v` against the current shell → all PASS (these are characterization tests; a failure means the test is wrong or the shell has a bug: report it, don't paper over it).
- [ ] **Step 3: Commit** `-- tests/test_outcomes.py`

### Task 3: Outcome tests for `controller`, `panel`, `rexclaude`

**Files:** Modify `tests/test_outcomes.py`.

- [ ] **Step 1: Write tests:**
  - `test_controller_session_and_prompt` (session `proj-controller`; windows `Agent`, `Shell`; panel split; fake claude argv contains `--model sonnet`, `--settings {"advisorModel":"fable"}`, prompt mentions the practice doc path and "Monitor"; `controller-rex-id` file holds the session id).
  - `test_controller_models_from_config_and_env`, `test_controller_rules_appended`, `test_controller_reopen_switches_not_duplicates` (second call: still one session, stdout "Controller already open in Rex session").
  - `test_panel_command_beside_controller_and_named_agent`, `test_panel_off_by_env_and_config`, `test_missing_agent_panel_never_fails`.
  - `rexclaude`: `test_rexclaude_in_repo_runs_controller`, `test_rexclaude_solo_session` (label `<dir>-solo`, prompt as last argv), `test_rexclaude_solo_reopen_switches`, `test_rexclaude_outside_repo_note`, `test_rexclaude_opt_in_runs_project_script` (project script is a fake that records argv), `test_rexclaude_bad_model_env_refused`, `test_repo_path_with_space`.
- [ ] **Step 2: Run** → all PASS against shell.
- [ ] **Step 3: Commit** `-- tests/test_outcomes.py`

### Task 4: Coverage inventory and phase-1 gate

**Files:** Create `tests/ARGV_INVENTORY.md` (deleted in Task 10).

- [ ] **Step 1:** For each of the 28 argv-dependent tests in `tests/test_agent_session.py` (list: `test_invalid_values_are_refused`, `test_unknown_key_warns_but_runs`, `test_default_prefix_is_repo_dir_name_and_label_uses_it`, `test_prefix_from_config_is_used_in_rex_label`, `test_preamble_includes_agent_rules_and_task`, `test_agent_gets_name_and_xdg_inbox`, `test_controller_passes_model_advisor_and_rules`, `test_controller_models_from_config_and_env`, `test_controller_practice_doc_defaults`, `test_new_opens_panel_beside_agent_pane_in_worktree`, `test_controller_opens_panel_in_main_checkout`, `test_panel_command_targets_controller_by_default`, all 12 `test_rexclaude_*` that use `calls()`, `test_a_renamed_controller_is_found_by_its_recorded_id`, `test_controller_is_told_to_watch_the_inbox_with_monitor`, `test_a_renamed_agent_session_is_found_by_its_id`, `test_a_worktree_with_no_saved_id_falls_back_to_the_label`), write one line: `<old test> → <outcome test(s) in test_outcomes.py>`. Any old test with no match: add the outcome test now.
- [ ] **Step 2: Gate:** `.venv/bin/pytest -q` all green against the shell. Phase 2 does not start until this passes and the controller has merged Tasks 1-4.
- [ ] **Step 3: Commit** `-- tests/ARGV_INVENTORY.md tests/test_outcomes.py`

---

## Phase 2: Lua rewrite behind the same commands

### Task 5: Spike — launcher, signals, closed stdout (GATE)

**Files:** Create `ai-ops/local-config/rex-lua-notes.md` (findings), throwaway scripts in the agent's scratch dir only.

This spike is the one thing that can sink phase 2. Run it as early as practical (it needs only Task 1's fixture, not Tasks 2-4). Already found (2026-12-03): panes don't inherit env (see Global Constraints); `rex.exec{"ls","-1",dir}` is the directory-listing route since `io.popen` is unavailable. A first signal probe was invalid: SIGINT sent to a background job of a non-interactive shell is ignored by the job, so send signals to a process started with `setsid`/its own process group, or from Python `subprocess.Popen(..., start_new_session=True)`.

- [ ] **Step 1:** Verify, against the private server, and record each answer with the exact command used:
  - `require` resolution: does `package.path` need setting from the script's own dir (`debug.getinfo(1,"S").source`)?
  - On SIGINT and SIGTERM to `rex do` while a script loops with `rex.sleep`: is any Lua code run (e.g. a `pcall` around the loop, a `rex.on` for a signal event)? Does `io.stdout:write` to a closed pipe return nil/error or kill the process?
  - Exit codes: `error("x", 0)` → 1 and message format on stderr; `rex.stop(2)` → 2.
  - Session rename method name, and whether `rex.client.queue("session.select", …)` or `rex.call` is the way to switch the app to a session (replacing `show_in_app`, `bin/agent-session-lib.sh:32-36`).
- [ ] **Step 2: Decision recorded in the notes:** if a report can be lost on SIGINT/SIGTERM or closed stdout, `inbox` stays in bash (spec decision 2): move `inbox_entries`…`cmd_inbox` (`bin/agent-session:352-480`) unchanged into `bin/agent-session-inbox` and have the launcher dispatch `inbox` there. Otherwise Task 8 implements it in Lua.
- [ ] **Step 3: Commit** `-- ai-ops/local-config/rex-lua-notes.md`

### Task 6: Launchers and Lua core

**Files:**
- Create: `agent_panel/lua/agent-session.lua` (entry: dispatch + usage), `agent_panel/lua/agent_session/util.lua`, `agent_panel/lua/agent_session/config.lua`, `agent_panel/lua/agent_session/rexids.lua`
- Modify: `bin/agent-session` (launcher), `pyproject.toml:20-21`

**Interfaces (Produces, used by Tasks 7-9):**
- Launcher passes `rex do <lua>/agent-session.lua --args @<tmpfile>` with JSON `{"argv": [...], "cwd": "<PWD>", "env": {"AGENT_SESSION_INBOX", "AGENT_SESSION_CONTROLLER_MODEL", "AGENT_SESSION_ADVISOR_MODEL", "AGENT_SESSION_PANEL", "CLAUDE_CONFIG_DIR", "XDG_STATE_HOME", "HOME", "SHELL"}}` (absent vars omitted). Temp file removed by the launcher after `rex do` exits; launcher exits with its status. The Lua dir is found the way `find_practice_doc` finds assets (`bin/agent-session:72-81`).
- `util.die(msg)` → stderr `agent-session: <msg>`, exit 1. `util.run(argv, opts) -> {ok, code, stdout, stderr}` (wraps `rex.exec`, `cwd` default = args.cwd). `util.read(path) -> string|nil`, `util.write_atomic(path, text)`.
- `config.load(root) -> cfg` with fields `prefix, copy_files, practice_doc, controller_model, advisor_model, panel, state, inbox, controller_id_file, worktrees, base, config_dir, controller` — same defaults and precedence as `load_config` (`bin/agent-session:128-152`); `config.text(cfg, name) -> string` (`config_text`, `:155`); `config.check_model(what, value)` (`bin/agent-session-lib.sh:4-6`).
- `rexids.session_open(id) -> bool`, `rexids.by_label(label) -> id|nil`, `rexids.saved(worktree) -> id|nil`, `rexids.save(worktree, id)`, `rexids.agent_sid(cfg, name) -> id|nil`, `rexids.controller_sid(cfg) -> id|nil` — same rules as `bin/agent-session:187-225, 482-492`.

**Checkpoint rulings (2026-12-03, binding for this task):**
- `inbox`: the launcher first runs Lua to load config and print the resolved inbox path (same config errors as today), then `exec`s `bin/agent-session-inbox` with it, so SIGTERM from Monitor reaches bash. One config parser (Lua); no bash copy.
- Lua resolves `claude`/`agent-panel` in the client environment (`rex.exec` runs client-side with the caller's full env, e.g. `rex.exec{"sh","-c","command -v claude"}`) and calls `rex` only by bare name (so the test shim keeps nested calls on the private server). Pass PATH through in the launcher JSON.
- At the launcher swap, delete every fake-rex-dependent test in `tests/test_agent_session.py` listed in `tests/ARGV_INVENTORY.md` (not only the argv ones), and move the inbox/follow tests onto the private-server `world`. The file's own `world` builds PATH from `os.environ`; nothing left may resolve the user's real `rex`.
- `session.attach` after `session.create` before other calls (rex-lua-notes); env via `/usr/bin/env K=V` in `command`; pass `rex do` the script's real path (no symlinks).

- [ ] **Step 1:** Point the outcome tests at the new launcher (no test edits needed: same path `bin/agent-session`). Run `.venv/bin/pytest tests/test_outcomes.py tests/test_agent_session.py -k "config or usage or invalid or unknown" -v` → FAIL after the launcher swap until Lua lands.
- [ ] **Step 2:** Implement launcher + `util`, `config`, `rexids`, and in `agent-session.lua` dispatch with not-yet-ported subcommands still delegating to a copy of the old bash body at `bin/agent-session-legacy` (deleted in Task 10), so the suite stays runnable mid-port.
- [ ] **Step 3:** Add `test_errors_are_one_line_no_traceback` (Review Focus 2) and `test_lua_files_are_package_data` (build a wheel with `.venv/bin/python -m pip wheel . -w <tmp> --no-deps`, assert `agent_panel/lua/agent-session.lua` is inside).
- [ ] **Step 3b: Lua unit tests (Nate, 2026-12-03).** Vendor luaunit as one file at `tests/lua/luaunit.lua` (record its version and upstream URL in a header comment; MIT licence kept). Add `tests/lua/test_config.lua` covering `config.load`'s parsing and every validation message (same cases as `bin/agent-session:96-126`: blank/comment lines, no `=`, quotes, unknown key warning, PREFIX/COPY_FILES/PRACTICE_DOC/model/PANEL validation), run by plain `lua` 5.4 (`/opt/homebrew/bin/lua`, or `lua` on PATH) with a stub `rex` table for anything a module touches. Pure modules only: `util` helpers that don't call `rex`, `config`, and later `prompts` (Task 7 adds `tests/lua/test_prompts.lua`). A pytest test `tests/test_lua_units.py::test_lua_unit_suites` runs each `tests/lua/test_*.lua` and fails on a non-zero exit; it skips if no `lua` 5.4 is found. Keep Rex-calling code out of these modules' pure functions so they stay testable.
- [ ] **Step 4: Run** `.venv/bin/pytest -q` → green.
- [ ] **Step 5: Commit** with pathspec.

### Task 7: `new`, `done`, `ls`, `peek` in Lua

**Files:** Create `agent_panel/lua/agent_session/worktree.lua` (`new`, `done`, rollback), `agent_panel/lua/agent_session/prompts.lua` (`preamble`, `controller_prompt`, text identical to `bin/agent-session:170-185, 494-523`), `agent_panel/lua/agent_session/inspect.lua` (`ls`, `peek`).

**Interfaces:** Consumes Task 6. Produces `prompts.preamble(cfg, wt, branch) -> string`, `prompts.controller(cfg, extra) -> string`, `panel.open(sid, block_id, dir)` in `agent_panel/lua/agent_session/panel.lua` (best effort, never fails the command; same notes as `bin/agent-session-lib.sh:14-27`).

**Preserved contracts** (from the shell): fetch before branching and fail on fetch error (`:244-252`); `--no-track` (`:250`); copy warnings (`:256-265`); `direnv allow` best effort (`:266`); rollback kills the session, removes worktree, deletes the created branch only (`:157-167`); `done` refusals and branch-deletion rule (`:299-331`); `peek` reads the Agent window's terminal (`format` block method, trimmed/unwrapped, last N lines).

- [ ] **Step 1:** Session creation with one `rex.session.new_window`/session-creation call using `rex.layout` (Agent window with the Claude block and the `Agents` panel split at 35% when PANEL≠0) and a `Tests` window running `$SHELL`, keep-open. **OPEN QUESTION:** whether a session can be created from Lua with its label and first window in one call (`rex api list` / `lua.md` `rex.session.*`); if not, `rex.call("session.new", …)` then `new_window`.
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_outcomes.py -k "new or done or ls or peek or rolls_back or renamed_agent" -v` → PASS.
- [ ] **Step 3:** Remove these subcommands from `bin/agent-session-legacy` delegation. Full suite green. Commit.

### Task 8: `inbox` (Lua or bash per Task 5)

**Files:** Either `agent_panel/lua/agent_session/inbox.lua` or `bin/agent-session-inbox` (per Task 5 decision).

**Preserved contracts:** everything in `bin/agent-session:352-480` and the inbox/follow/wait/peek/count tests in `tests/test_agent_session.py`, which must pass unchanged (they assert outcomes already).

- [ ] **Step 1: Run** `.venv/bin/pytest tests/test_agent_session.py -k "inbox or follow or wait or peek or count or archiv or closed_output" -v` → PASS against the new implementation.
- [ ] **Step 2:** Commit.

### Task 9: `controller`, `panel`, `rexclaude` in Lua

**Files:** Create `agent_panel/lua/agent_session/controller.lua`, `agent_panel/lua/rexclaude.lua`; rewrite `bin/rexclaude` as a launcher (same JSON shape as Task 6, plus `useProjectScript` check stays in bash before exec, `bin/rexclaude:37-48`, since it may `exec` another repo's script).

- [ ] **Step 1: Run** `.venv/bin/pytest tests/test_outcomes.py -k "controller or panel or rexclaude" -v` → PASS.
- [ ] **Step 2:** Commit.

### Task 10: Remove the shell bodies (phase-2 gate)

- [ ] **Step 1:** Delete `bin/agent-session-legacy`, `bin/agent-session-lib.sh` (and its entry in `pyproject.toml:13-18`), any fake-rex harness left after Task 6, and `tests/ARGV_INVENTORY.md`. Update `install.sh` if it links the lib.
- [ ] **Step 2: Gate:** `.venv/bin/pytest -q` green; manual smoke in real Rex: `agent-session new smoke --prompt "say hi and stop"`, see the inbox report, `agent-session done smoke --force`.
- [ ] **Step 3:** Update README (Install, rexclaude, agent-session sections) to say the commands run Lua through `rex do`. Commit.

---

## Phase 3: Rex-native features

### Task 11: Restore reproduction and restore-safe identity

**Files:** Modify `bin/agent-stop-hook`, `agent_panel/lua/agent_session/worktree.lua`, `agent_panel/lua/agent_session/rexids.lua`; Test `tests/test_outcomes.py`, `tests/test_agent_session.py`.

- [ ] **Step 1: Reproduce** on the private server: start an agent via `new` (fake claude that also reports itself through Rex's resume path; **OPEN QUESTION:** whether Program Resume can be exercised with a fake program — `program-resume.md` "Token environment variable"; if not, do this one check manually in real Rex with a real Claude and record results in `ai-ops/local-config/rex-lua-notes.md`). Record: env after resume, `CLAUDE_CONFIG_DIR`, session id before/after a server restart (`--restore=true` with a persistent state dir).
- [ ] **Step 2: Tests:** `test_hook_reports_without_env_in_a_new_made_worktree` (no env vars; `CLAUDE_PROJECT_DIR`=worktree with saved Rex id and saved inbox → report written there); `test_hook_ignores_unmanaged_worktree` (path matches `<repo>-worktrees/<name>` but no saved id → no report); `test_new_saves_inbox_path` (`.env` has `AGENT_SESSION_INBOX=`, or git-dir `agent-session-inbox`); if ids change on restore, `test_restored_session_found_by_label`.
- [ ] **Step 3: Implement** per spec decisions 3, 4, 7. If config dir is lost on resume, launch agents through a wrapper whose argv carries name/inbox/config dir only if Step 1 shows Rex's claude rule keeps it; otherwise document the limit in README.
- [ ] **Step 4:** Suite green; commit.

### Task 12: `inbox --follow` reports blocked agents

**Phase-2 checkpoint ruling (binding):** the bash follower gets ships, Claude blocks and root program_status ONLY from `agent-session __ships --json` (Task 10b; JSON shape in `agent_panel/lua/agent_session/ships.lua`), run each interval with stderr discarded (a group SIGTERM makes `rex do` print `Error: interrupted`). Write the report file (tmp + rename) BEFORE updating the dedupe marker, so an interrupt can only duplicate a report, never lose one. Dedupe under `state` from `__ships`.

**Files:** Modify inbox implementation (Task 8's file); Test in `tests/test_outcomes.py` (fake `claude` emits `printf '\e]7501;state=blocked:kind=question:app=claude-code:msg=<b64>\e\\'` then sleeps — this drives real Rex status).

**Interfaces:** Report file `<inbox>/<name>-<epoch>` with body `agent: <name>` / `time: <…>` / blank / `blocked (<kind>): <msg>`; dedupe file `$STATE/blocked/<name>` = `updated_at` of the last reported record.

- [ ] **Step 1: Tests:** `test_follow_reports_blocked_agent_once`; `test_blocked_reported_once_across_follower_restart`; `test_new_blocked_episode_reported_again` (status goes working then blocked with a new `updated_at`); `test_plain_inbox_sees_blocked_report_written_by_follow`.
- [ ] **Step 2: Implement:** each interval, for each worktree with an open session, read its Agent block's `program_status`; root record with `state=="blocked"` and `updated_at` ≠ dedupe value → write report atomically (tmp + rename, as `bin/agent-stop-hook:57-64`), update dedupe.
- [ ] **Step 3:** Suite green; commit.

### Task 13: agent-panel shows blocked; fleet sounds (blocked, check-in, task complete)

**Phase-2 checkpoint ruling (binding):** `rexstatus.RexStatus` gets each ship's session, Claude block and root status by running `agent-session __ships --json` (one call per poll, cached), matching ships to the panel's worktrees by `path`; it never re-derives saved ids or the Claude block. `None`/failure → today's transcript-only behaviour.

**Files:** Create `agent_panel/rexstatus.py`; modify `agent_panel/model.py:14` (status Literal gains `"blocked"`, add `blocked_kind: str|None`, `blocked_msg: str|None`), `agent_panel/fleet.py` (map each ship path → Rex session via saved id in `<wt>/.env` or git-dir file, controller via `$STATE/controller-rex-id`), `agent_panel/sound.py:61-101`, `agent_panel/tree.py:31-76`, `agent_panel/harbor.py:79,107-110`, README "Read-only promise".

**Interfaces:** `rexstatus.RexStatus(runner=subprocess.run)` with `.status(session_id) -> dict|None` (root record of the Agent window's first block: `{"state","kind","msg","updated_at"}`), cached per poll, returns None when `rex` is missing or errors (panel then behaves exactly as today).

- [ ] **Step 1: Tests** (unit, with a fake runner): `test_blocked_overrides_transcript_status`; `test_rex_unavailable_keeps_transcript_status`; `test_only_blocked_comes_from_rex` (Rex `idle` while transcript says running → still running); fleet sounds (spec decision 6): `test_controller_panel_deep_cannon_when_another_ship_blocks`, `test_controller_turn_end_still_deep_cannon_after_settle`, `test_controller_panel_cannon_when_another_ship_checks_in`, `test_controller_panel_ahoy_when_merged_worktree_disappears`, `test_forced_unmerged_teardown_is_silent`, `test_agent_panel_plays_no_fleet_sounds`, `test_each_sound_respects_its_gap`, `test_no_sound_silences_all`, `test_attention_sound_flag_removed` (cli rejects it with a clear message; update `tests/test_cli.py`/`tests/test_sound.py` that cover `--attention-sound`); tree/harbor render a blocked mark (assert on text, e.g. `?` flag and the `kind`).
- [ ] **Step 2: Implement** per spec decisions 5 and 6. Visual design is the builder's call (pirate theme).
- [ ] **Step 3:** Suite green; README read-only promise updated (read-only Rex API calls); commit.

### Task 14: Palette action "jump to blocked agent"

**Files:** Create `examples/rex/harbor-actions.lua`; README section on installing it (opt-in, e.g. `require` from the user's `rex/init.lua`).

- [ ] **Step 1:** `rex.action{name="harbor_jump_blocked", title="Agents: Jump to Blocked Agent…", run=…}` listing sessions whose Agent block's root status is `blocked` via `rex.ui.pick` (subtitle = `kind: msg`), selecting the chosen one. Test: load it in the private server with `--config` pointing at a file that `dofile`s it, run `rex actions` and assert the action is listed (**OPEN QUESTION:** whether `rex.ui.pick` can be driven headless; if not, the pick itself is a manual check).
- [ ] **Step 2:** Commit; update ROADMAP Done.

---

## OPEN QUESTIONS (verify before relying on them)

- Partly answered 2026-12-03 by the live API schema in `ai-ops/local-library/rex-api/` (see its README): `session.create` takes `label` + `initial_windows[{window_label, layout}]` in one call; layouts are all-or-nothing; terminal block `options` are not in the schema.

- Lua: session rename method; creating a labeled session with its first window from Lua; `require` path resolution; signal and closed-stdout behaviour of `rex do` (Task 5).
- Whether Program Resume can be exercised against the private server with a fake program (Task 11).
- Whether `kind=permission` is what Claude sends for a permission prompt (seen live only `kind=question`; Task 12/13 tests use synthetic OSC so they don't depend on it).
- Whether Rex session ids survive a server restart (Task 11 Step 1).
