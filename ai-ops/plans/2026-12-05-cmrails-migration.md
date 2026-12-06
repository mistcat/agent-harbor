# campaignmonitor-rails onto the shared agent-session: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the shared `agent-session` the settings, per-repo hooks and generic features that
campaignmonitor-rails' own copy has, then switch that repo over in two gated PRs.

**Architecture:**
- **Part A, agent-harbor**, branch `agent/cmrails-migration`, worktree
  `~/Code/claude_tools/agent-harbor-worktrees/cmrails-migration`:
  - new config keys parsed in `config.lua`;
  - repo hook scripts (`.agent-session/setup|teardown|server`), run through `rex.exec.start` behind a
    local git-config opt-in;
  - generic features in the Lua modules: `--brief`, `--server`, model flags, controller resume,
    hardened `done`, merge-against-origin, folder copies.
- **Part B, campaignmonitor-rails:** two PRs. The first adds `.agent-session/`. The second flips the
  repo over and deletes the old tool. Each is gated by Nate.

**Tech Stack:** Lua 5.1 under `rex do`; bash (launcher, inbox, Stop hook); pytest outcome tests on a
private Rex server (`tests/rexserver.py`) plus luaunit suites (`tests/lua/`, run by
`tests/test_lua_units.py`); in cmrails, bash hook scripts and RSpec.

**Spec:** `ai-ops/specs/2026-12-05-cmrails-migration-design.md` (approved 2026-12-05). Read it with this
plan; section references like "spec §3" point there. Inventory with every `A:n`/`wt:n` citation:
`~/Code/claude_tools/agent-harbor-worktrees/cmrails-inventory.md`.

## Global Constraints

- Every output line, message, default and preamble text stays byte-for-byte for a repo whose
  `.agent-session/config` uses no new key. The exceptions are only the spec's "Changes every repo
  sees":
  - `controller` rejects unknown `-…` options;
  - `done`'s added steps;
  - `ls`/`__ships`/`done` skip worktrees without a saved Rex ID;
  - `controller` resumes a Claude that has exited.

  Every one of them is recorded in `ai-ops/local-config/agent-session-lua.md` (Task 12).
- Tests use private Rex servers only (`rex -S <sock> --autostart=false`, via the `rex_server`
  fixture). Never the user's real server. Never a real `claude`.
- Rex panes don't inherit env or PATH. Pass vars as `/usr/bin/env K=V prog`, programs by absolute
  path (`ai-ops/local-config/rex-lua-notes.md:160-167`).
- Rex embeds Lua 5.1: no `goto`, no integer division `//`, no `utf8` lib. Suites run under both host
  Lua 5.4 and `rex do` (`tests/test_lua_units.py:1-4`).
- `.agent-session/config` is read as text and never executed. Known keys only. Unknown keys warn
  (`config.lua:58-60`).
- Never run `install.sh` from a worktree. Never touch `~/.local/bin`.
- Pushing, merging, tagging, releasing and installing are Nate's call each time.
- The run command for the whole suite is `.venv/bin/pytest -q` from the worktree root. A single test
  is `.venv/bin/pytest -q tests/<file>.py::<test>`.

## Review Focus

1. **A hook script that hangs or prints a lot.** A setup that runs for minutes (bundle, `npm ci`) must
   stream its output as it goes and must not be killed. Ctrl-C during it must still roll back and run
   teardown. Owned by Task 4: the test `test_setup_output_streams_before_it_ends`, plus
   `test_signal_during_setup_runs_teardown`.
2. **`done` on a worktree another tool made.** A hand-made `release-1.18.0` worktree under
   `<repo>-worktrees/`, or a symlink there, must never be torn down. Owned by Task 9:
   `test_done_refuses_worktree_without_saved_id`, `test_done_refuses_symlinked_worktree`.
3. **A bare label colliding with another repo's session.** With `PREFIX=`, `new def-1` must refuse
   when a session named `def-1` exists. `done def-1` on a worktree with no saved ID must not destroy
   another repo's `def-1`. Owned by Task 9, `test_done_refuses_worktree_without_saved_id`: the
   marker rule refuses before any lookup.
4. **A controller whose Claude exited but whose session was renamed or reused.** It is found by its
   recorded ID and gets Claude resumed in it. A session with no Claude block that is neither the
   recorded ID nor `CONTROLLER_LABEL` is never adopted. Owned by Task 8:
   `test_controller_ignores_foreign_session_without_claude`.
5. **A merged GitHub PR with local main behind.** `MERGE_TARGET=origin` lets `done` pass and delete the
   branch even though local `<base>` lags `origin/<base>`. Owned by Task 10:
   `test_done_origin_accepts_branch_merged_only_on_origin`.

## Verified current state (file:line, checked 2026-12-05)

- `config.lua:41-45`: `PREFIX` must be non-empty. `:98` sets the controller label to
  `prefix.."controller"`. `:105` sets the state dir from the prefix minus its dash. `:106-108` sets
  the inbox from the env or the state dir, made absolute against the cwd.
- `worktree.lua:46-48`: the Claude argv, with no wrapper and no model flags. `:70-75`: the Tests tab
  runs `{ shell }`. `:135-150`: the copy, direnv, then `open_session`, all inside a pcall that rolls
  back. `:155-160`: the `Ready.` block. `:164-209`: `done`. `:197-198`: `util.must` remove then prune,
  so a failed remove aborts. `:178-183`: the merge check against the **local** base.
- `prompts.lua:16-17`: `agent-rules.md` inserted verbatim, then the fixed
  `"- Commit with a trailing pathspec. Don't push.\n"`.
- `controller.lua:15-19, 54`: every argument after `controller` becomes prompt words. `:55-62`: a
  session that exists counts as "already open". `:23-28`: `claude_argv`.
- `rexids.lua:138-143`: `agent_sid` uses the saved ID, else the label. `:152-169`: `claude_block_in`.
  `:202-208`: `controller_sid`.
- `inspect.lua:14-25`: `worktree_names` lists every non-dot dir. `:27-35`: `ls` with format
  `"%-28s %-36s rex %s\n"`.
- `ships.lua:51-52`: iterates `inspect.worktree_names`.
- `panel.lua:16-23`: `block`/`beside` take `panel_bin` only, with no args.
- `bin/agent-session:126-135`: the launcher passes only the listed env vars to Lua. `:162-211`:
  `replay_journal` handles `root wt label branch sid rollback` and `finished`.
- `bin/agent-stop-hook:20, 46-48`: the agent identity comes from env, else the path. There is no
  controller role.
- `util.lua:78-85`: `journal(key, value)` appends `key value\n`. `:109-119`: `run` wraps `rex.exec`.
- `rex.exec` has **no default timeout**. `rex.exec.start` takes `stdout`/`stderr` callback functions
  "called with each piece of output as it arrives", and `h:wait([seconds])`
  (`ai-ops/local-library/rex-docs/lua.md:479-530`).
- cmrails (`~/Code/campaignmonitor-rails`): `bin/agent-session:103-136` (name rule, suffix, port
  allocator, `drop_test_db`), `:194-237` (preamble and brief preamble), `:357-507` (`done`, process
  stop, leftover removal); `bin/agent-stop-hook:11-44` (controller role).

**Correction to the spec, carried here:** spec §4.1 says a brief writes "only under
`<root>/<BRIEF_DIR>/<name>/`". cmrails' brief preamble actually says "the output file(s) your task names
under $ROOT/docs/defects/" (cmrails `bin/agent-session:225-226`). The task names the file. The plan
uses cmrails' wording with `<root>/<BRIEF_DIR>/`.

## OPEN QUESTIONS (resolved by Task 1 before anything depends on them)

- **OPEN QUESTION:** Under `rex do` (not a config action), do `rex.exec.start` stdout callbacks fire
  while the script is blocked in `h:wait()`, or only after it returns? Task 4's streaming depends on
  it.
- **OPEN QUESTION:** Does a signal to `rex do` stop a `rex.exec.start` child? The notes say Rex ends
  `rex.exec` children with the script (`bin/agent-session:168-169`), but that hasn't been checked for
  `start`. Teardown in the journal replay depends on setup being dead by then.

---

## Part A: agent-harbor

### Task 1: Spike: streaming and signals for `rex.exec.start` under `rex do`

The gate for Task 4. A throwaway script only; nothing in `agent_panel/` changes.

**Files:**
- Create (scratch, not committed): `$SCRATCH/spike_stream.lua`, `$SCRATCH/spike_stream.py`
- Modify: `ai-ops/local-config/rex-lua-notes.md` (append a section)

- [ ] **Step 1:** Write `spike_stream.lua`. It does
  `rex.exec.start({"/bin/sh","-c","echo one; sleep 2; echo two"}, {stdout = function(s) io.stdout:write(s); io.stdout:flush() end})`,
  then `h:wait()`.
- [ ] **Step 2:** Write `spike_stream.py`, using the `rex_server` fixture's server the way
  `tests/rexserver.py:118` starts it, or a copy of that startup.
  - It runs `rex -S <sock> --autostart=false do spike_stream.lua` under `Popen` and records the time
    the line `one` arrives.
  - Pass: `one` arrives at least 1.5 s before the process exits.
  - Then rerun with `sleep 30`. Send SIGINT at 1 s, and check with `ps` that no `sleep 30` survives
    after 3 s.
- [ ] **Step 3:** Run it. Record both results under a new heading in `rex-lua-notes.md`:
  "rex.exec.start under rex do (Task 1 spike, 2026-12-05)". Give the commands and what was observed.
- [ ] **Step 4: Gate.**
  - If streaming works and the child dies with the script, continue with Task 4 as written.
  - If streaming fails: Task 4 uses plain `util.run` and prints the hook's captured output after it
    ends, preceded by `== Running .agent-session/setup (output follows when it finishes)`. Note this
    in the notes.
  - If the child survives a signal: Task 4 journals `setup_pid <pid>`, and `replay_journal` sends it
    TERM before teardown.

  Report which branch was taken.
- [ ] **Step 5: Commit**

```bash
git add ai-ops/local-config/rex-lua-notes.md
git commit -m "Notes: rex.exec.start streaming and signals under rex do"
```

### Task 2: New config keys

**Files:**
- Modify: `agent_panel/lua/agent_session/config.lua:29-113`
- Test: `tests/lua/test_config.lua`

**Interfaces:**
- Produces these fields on `cfg`, which every later task reads:
  - `cfg.prefix` (may be `""`);
  - `cfg.state` (state name falls back to `util.basename(root)` when the prefix is empty);
  - `cfg.controller` (= `CONTROLLER_LABEL` or `prefix.."controller"`);
  - `cfg.inbox` (`INBOX` relative to `root`; `AGENT_SESSION_INBOX` still wins and stays relative to
    the cwd);
  - `cfg.launch_wrapper` (list of words, `{}` by default);
  - `cfg.merge_target` (`"local"`|`"origin"`);
  - `cfg.brief_dir` (default `"docs/briefs"`);
  - `cfg.push` (`"never"`|`"task"`);
  - `cfg.panel_args` (list, a leading `~/` expanded with `HOME`);
  - `cfg.ls_values` (list of `{label=, key=}`);
  - `cfg.run_hooks` (boolean: `git -C root config --local --get agent-session.runHooks` == `true`);
  - `cfg.hooks` (table: `setup`/`teardown`/`server` → the absolute path when that file is an
    executable regular file in `cfg.config_dir`, else nil).
- Produces `config.require_opt_in(cfg)`. It dies with the spec §2 message when
  `(next(cfg.hooks) or #cfg.launch_wrapper > 0) and not cfg.run_hooks`. Message, verbatim:
  `this repo has .agent-session hooks; allow them with: git config --local agent-session.runHooks true`
  (`util.die` adds the `agent-session: ` prefix).

- [ ] **Step 1: Write failing tests in `tests/lua/test_config.lua`**, following that file's existing
  stub style. Each test asserts:
  - **`test_empty_prefix_allowed`:** `PREFIX=` gives `cfg.prefix == ""` and
    `cfg.state == "<state_home>/agent-session/<basename root>"`.
  - **`test_prefix_default_unchanged`:** no config gives `cfg.prefix == "<basename>-"`, and state and
    controller as before.
  - **`test_controller_label`:** `CONTROLLER_LABEL=captains-chair` gives `cfg.controller == "captains-chair"`.
    An invalid one (`Bad Label`) dies with
    `config: CONTROLLER_LABEL must match ^[a-z0-9][a-z0-9-]{0,40}$: 'Bad Label'`.
  - **`test_inbox_relative_to_root`:** `INBOX=tmp/agent-inbox` gives `<root>/tmp/agent-inbox`.
    `AGENT_SESSION_INBOX` set gives the env value, unchanged in meaning. `INBOX=../x` dies with the
    `safe_relpath` message.
  - **`test_merge_target`:** `origin`/`local` are accepted. `MERGE_TARGET=github` dies with
    `config: MERGE_TARGET must be local or origin: 'github'`.
  - **`test_push`:** `task`/`never`. Anything else dies with `config: PUSH must be never or task: '<v>'`.
  - **`test_brief_dir`:** the default is `docs/briefs`. `BRIEF_DIR=docs/defects` is accepted. An
    absolute path or `..` dies (`safe_relpath`).
  - **`test_launch_wrapper_words`:** `LAUNCH_WRAPPER=mise exec --` gives `{"mise","exec","--"}`.
  - **`test_panel_args_tilde`:** `PANEL_ARGS=--also-repo ~/x` gives `{"--also-repo","<HOME>/x"}`.
  - **`test_ls_values`:** `LS_VALUES=port:AGENT_SESSION_PORT` gives
    `{{label="port", key="AGENT_SESSION_PORT"}}`. An entry without `:` or with a key not matching
    `^[A-Z][A-Z0-9_]*$` dies with `config: LS_VALUES entries are label:KEY: '<entry>'`.
  - **`test_require_opt_in`:**
    - a hook present and `run_hooks=false` dies with the message above;
    - `run_hooks=true` passes;
    - no hooks and no wrapper passes.
- [ ] **Step 2:** Run `.venv/bin/pytest -q tests/test_lua_units.py`. Expected: FAIL in test_config.
- [ ] **Step 3: Implement in `config.lua`.**
  - Add the key branches to `M.parse`.
  - Compute `run_hooks` and `hooks` in `M.load`, using `util.run` and `util.test("-x", …)`, plus a
    regular-file check that it isn't a symlink.
  - Add `M.require_opt_in`.
  - The state name is `prefix:gsub("%-$","")` when the prefix isn't `""`, else `util.basename(root)`.
- [ ] **Step 4:** Run `.venv/bin/pytest -q tests/test_lua_units.py tests/test_outcomes.py`.
  Expected: PASS. The outcome suite proves the defaults are unchanged.
- [ ] **Step 5: Commit** `config.lua` and `test_config.lua`:
  `"config: PREFIX may be empty; CONTROLLER_LABEL, INBOX, LAUNCH_WRAPPER, MERGE_TARGET, BRIEF_DIR, PUSH, PANEL_ARGS, LS_VALUES; runHooks opt-in"`.

### Task 3: Apply names, wrapper, panel args and push line

**Files:**
- Modify: `agent_panel/lua/agent_session/util.lua` (add `util.wrap`), `worktree.lua:38-78`,
  `controller.lua:23-50, 87-92`, `panel.lua:16-23`, `prompts.lua:17`
- Test: new `tests/test_settings.py`, using the shared `world` fixture (`tests/conftest.py:10-17`), and
  `tests/lua/test_prompts.lua`

**Interfaces:**
- Consumes: Task 2's `cfg` fields and `config.require_opt_in`.
- Produces `util.wrap(cfg, argv) -> argv`. It returns `argv` unchanged when `cfg.launch_wrapper` is
  empty. Otherwise it returns `{<abs first word>, <rest of wrapper>..., argv...}`, with the first
  word resolved by `util.which`. If it isn't found it dies:
  `LAUNCH_WRAPPER program not found: <word>`. Every pane command (Claude in `new` and `controller`,
  Tests, Shell, and later Server) goes through it.
- Produces `panel.block(panel_bin, dir, args)`, `panel.beside(node, panel_bin, dir, args)` and
  `panel.split(sid, block_id, panel_bin, dir, args)`. `args` is appended to `command`. The callers
  pass `cfg.panel_args`, including `controller.panel` (the `panel` subcommand). `M.solo` passes `{}`.

- [ ] **Step 1: Write failing outcome tests in `tests/test_settings.py`.** Write the config into
  `world.repo/.agent-session/config`; it is git-ignored in the world (`test_outcomes.py:79`). Set the
  opt-in with `git config --local`. Use `world.fakes.recorded("claude")` and the shell fake for argv.
  - **`test_bare_labels_and_controller_label`:** with `PREFIX=` and `CONTROLLER_LABEL=captains-chair`,
    `new a1` makes a session labelled `a1`; `controller` makes one labelled `captains-chair`; and the
    `Ready.` block's `rex:` line ends with ` (a1)`.
  - **`test_new_refuses_label_taken_by_other_session`:** with `PREFIX=`, a session labelled `a1`
    already exists (made with `world.server.rex("new", ...)`). `new a1` exits 1 with
    `a Rex session named 'a1' already exists` and leaves no worktree.
  - **`test_inbox_setting_reaches_agent_env`:** with `INBOX=tmp/agent-inbox`, the claude fake's
    recorded env has `AGENT_SESSION_INBOX=<repo>/tmp/agent-inbox`.
  - **`test_launch_wrapper_wraps_every_pane`:**
    - Setup: a fake `mywrap` on PATH that records argv and then execs the rest. Config
      `LAUNCH_WRAPPER=mywrap --`, plus the opt-in.
    - `new a1`: the recorded argv shows the Claude pane and the Tests pane started through
      `<abs mywrap> --`.
    - `controller`: the same for its Claude and Shell panes.
  - **`test_wrapper_without_opt_in_refuses`:** `LAUNCH_WRAPPER` set and no opt-in. `new a1` exits 1
    with the opt-in message and leaves no worktree. `controller` refuses the same way.
  - **`test_panel_args_passed`:** with `PANEL_ARGS=--also-repo ~/x`, the agent-panel fake's recorded
    argv ends with `--also-repo <HOME>/x`, both for `new` and for `agent-session panel a1`.
  - **`test_defaults_unchanged`:** the existing golden preamble and output tests still pass. Run
    `tests/test_outcomes.py` and `tests/test_prompt_file.py` with no edits.
- [ ] **Step 2: Add to `tests/lua/test_prompts.lua`:** `test_push_task_line`. With
  `cfg.push == "task"`, the preamble contains
  `"- Commit with a trailing pathspec. Don't push or open a PR unless the task says to.\n"`. With
  `"never"`, it keeps today's line.
- [ ] **Step 3:** Run both. Expected: FAIL.
- [ ] **Step 4: Implement.**
  - `util.wrap`.
  - Call `config.require_opt_in(cfg)` at the top of `worktree.new` (after arg parsing, before any
    filesystem change) and in `controller.controller` (before opening a session; switching to an open
    one doesn't need it).
  - Wrap the commands. Pass `cfg.panel_args`. Add the push line switch in `prompts.preamble`.
- [ ] **Step 5:** Run the full suite. Expected: PASS.
- [ ] **Step 6: Commit:**
  `"Apply PREFIX/CONTROLLER_LABEL/INBOX, LAUNCH_WRAPPER on every pane, PANEL_ARGS, PUSH"`.

### Task 4: Setup and teardown hooks, values, and rollback

**Files:**
- Create: `agent_panel/lua/agent_session/hooks.lua`
- Modify: `worktree.lua:16-34` (rollback), `:135-160` (new), `:164-209` (done); `prompts.lua:10-23`;
  `inspect.lua:27-35`; `bin/agent-session:162-200` (replay)
- Test: new `tests/test_hooks.py`; `tests/lua/test_prompts.lua`

**Interfaces:**
- Produces in `hooks.lua`:
  - `M.env(cfg, ctx) -> list` of `"K=V"` strings. `ctx = {name, wt, branch, mode, server, values_file}`.
    The list holds `AGENT_SESSION_NAME`, `_ROOT`, `_WORKTREE`, `_BRANCH`, `_MODE`, `_SERVER` (`"0"`/`"1"`)
    and `_VALUES`.
  - `M.run(cfg, which, ctx) -> ok:boolean, code`. It runs `util.wrap(cfg, {"/usr/bin/env", env..., cfg.hooks[which]})`
    with cwd = `ctx.wt`, streaming per Task 1's result.
  - `M.values_path(wt) -> string`, i.e. `<git-dir of wt>/agent-session-values`. This is the
    **final** file. `new` creates it empty before setup, and `AGENT_SESSION_VALUES` points straight
    at it, so the values a partial setup wrote survive into a rollback (spec §3, "Values before
    resources").
  - `M.read_values(wt) -> {vars = {{key,val}...}, ready = {{label,text}...}}`.
  - Teardown's env is `M.env(...)` plus each saved value as `KEY=VALUE`, and its cwd is the worktree.
    That holds everywhere it runs: `done`, the Lua rollback, and the bash replay, which runs it as
    `(cd "$wt" && "${teardown[@]}")`.
- Test plumbing: add `"PORT_X"`, `"AGENT_SESSION_SERVER"`, `"AGENT_SESSION_ROLE"` and
  `"AGENT_SESSION_CONTROLLER_ID_FILE"` to `_RECORD_ENV` (`tests/rexserver.py:20`). The fakes only
  record the keys listed there.
- File format of `agent-session-values`, written by the hook:
  - `KEY=VALUE` lines (KEY `^[A-Z][A-Z0-9_]*$`);
  - `ready <label>=<text>` lines;
  - anything else is ignored with one warning.
- Produces in `prompts.lua`: `M.fill(text, vars) -> text`. It replaces `{{KEY}}` for known keys and
  warns once per unknown placeholder: `warning: agent-rules.md uses {{<KEY>}}, which setup didn't set`.
- Journal keys added: `setup` (written just before setup starts) and `setup_pid <pid>` (only if Task 1
  needed it). `replay_journal` runs teardown when `setup` is present, before `worktree remove`. To make
  that possible, the Lua journals one line per argv word of the full teardown command, as
  `teardown_arg <word>`, with no word containing a newline. It does so before setup runs, only when a
  teardown hook exists.

- [ ] **Step 1: Write failing tests in `tests/test_hooks.py`.** Give the world hook scripts written as
  small `/bin/sh` files in `world.repo/.agent-session/`, set the opt-in, and assert:
  - **`test_setup_runs_with_env_in_worktree`:** setup records `pwd` and its `AGENT_SESSION_*` env to
    a file. The recorded cwd is the worktree, NAME/ROOT/WORKTREE/BRANCH/MODE=`agent`/SERVER=`0` are
    correct, and the setup runs after `.env` was copied (it sees `<wt>/.env`) and before the Claude
    fake starts (compare recorded mtimes, or have setup check that no claude recording exists yet).
  - **`test_setup_values_reach_claude_ready_and_rules`:**
    - Setup writes `PORT_X=3101` and `ready port=3101` to `$AGENT_SESSION_VALUES`.
    - `agent-rules.md` contains `use port {{PORT_X}}`.
    - The claude fake's env has `PORT_X=3101`, its prompt contains `use port 3101`, and stdout's
      `Ready.` block has the line `  port:      3101` between `branch:` and `rex:`.
  - **`test_setup_output_streams_before_it_ends`:** setup prints `hello-setup`, sleeps 3 s, exits 0.
    Run `new` under `Popen` and read stdout lines. `== Running .agent-session/setup` and
    `hello-setup` arrive at least 2 s before the process exits. Skip this test if Task 1 took the
    no-streaming branch, and replace it with an assertion that the output appears after the notice.
  - **`test_setup_failure_rolls_back_and_runs_teardown`:** setup exits 3, and teardown records that it
    ran and the values it saw. `new` exits 3, prints `== Setup failed; rolling back`, teardown ran,
    and no worktree, session or `agent/<name>` branch is left.
  - **`test_signal_during_setup_runs_teardown`:**
    - Setup writes `PORT_X=3101` to `$AGENT_SESSION_VALUES`, then sleeps 30.
    - SIGINT the launcher at 1 s.
    - Then teardown has run, with cwd = the worktree path and `PORT_X=3101` in its env. There's no
      worktree and no branch, and the exit is 130.
  - **`test_partial_setup_values_reach_teardown`:** setup writes `PORT_X=3101`, then exits 3. The
    rollback's teardown records `PORT_X=3101`.
  - **`test_done_runs_teardown_with_saved_values`:** setup writes `PORT_X=3101`. After `done a1`,
    teardown recorded `PORT_X=3101` and ran before the worktree was removed (it records whether
    `$AGENT_SESSION_WORKTREE` exists).
  - **`test_teardown_failure_is_not_fatal`:** teardown exits 1. `done` warns
    `warning: .agent-session/teardown failed (exit 1)` and still removes everything (exit 0).
  - **`test_done_without_opt_in_refuses_and_force_skips_teardown`:**
    - Unset the opt-in after `new`.
    - `done a1` exits 1 with the opt-in message.
    - `done a1 --force` warns `warning: skipping .agent-session/teardown (not allowed: agent-session.runHooks isn't true)`
      and removes the worktree.
  - **`test_ls_values_column`:** with `LS_VALUES=port:PORT_X`, an `ls` line is
    `string.format("%-28s %-36s port %-5s rex %s", name, branch, "3101", "open")`. Without
    `LS_VALUES`, the format is unchanged (already covered by `test_outcomes.py:270`).
  - **`test_hooks_from_main_checkout_not_worktree`:**
    - With `--branch old`, where branch `old` has a different `.agent-session/setup` committed, the
      main checkout's copy runs.
    - The world's `.gitignore` ignores `.agent-session/`, so for this test, commit a setup on `old`
      under `git add -f`.
- [ ] **Step 2:** Add `test_fill_replaces_known_and_warns_unknown` to `tests/lua/test_prompts.lua`.
- [ ] **Step 3:** Run them. Expected: FAIL.
- [ ] **Step 4: Implement `hooks.lua`.** Then wire `worktree.new`:
  1. Create the empty values file.
  2. Journal `setup` and the `teardown_arg` lines (the full wrapped command, which ends in the
     teardown path). Journal `wt` first, as today.
  3. Print `== Running .agent-session/setup`, then `hooks.run(setup)`. A non-zero exit raises inside
     the pcall, giving rollback.
  4. Use `read_values` to fill the Claude env and the preamble, then print the `ready` lines.

  The replay reads the values file itself, as `KEY=VALUE` lines only, and passes the values through
  `/usr/bin/env` in front of the journalled command.
- [ ] **Step 5:** Rollback (`worktree.lua:19-34`) runs teardown when setup was journalled, before
  `worktree remove`.
- [ ] **Step 6:** `done` runs teardown after the session closes and before removal. A failure warns.
  It also handles the opt-in refusal and the `--force` skip.
- [ ] **Step 7:** `inspect.ls` gets the `LS_VALUES` columns.
- [ ] **Step 8:** `replay_journal` collects `teardown_arg` lines into an array. If `setup` is present,
  it runs the array (stdout and stderr to the user's stderr) before the `worktree remove` loop. It
  sends TERM to `setup_pid` first, if journalled.
- [ ] **Step 9:** Run the full suite. Expected: PASS.
- [ ] **Step 10: Commit:**
  `"Per-repo setup/teardown hooks with values, streamed output, teardown on rollback and signal"`.

### Task 5: `new --server`

**Files:**
- Modify: `worktree.lua` (arg parsing `:80-100`, `open_session`)
- Test: `tests/test_hooks.py`

**Interfaces:**
- Consumes: `hooks.env`, `hooks.read_values`, `util.wrap`.
- Produces a `Server` window: label `Server`, `focus = false`, `exit = { on_completion = false }`,
  command `util.wrap(cfg, {"/usr/bin/env", <hook env>, <values K=V>, cfg.hooks.server})`, cwd = wt.

- [ ] **Step 1: Write the failing tests.**
  - **`test_server_tab_runs_server_hook`:** the server fake records env and cwd. `new a1 --server`
    gives windows `Agent`, `Tests`, `Server`; the recorded env has `AGENT_SESSION_SERVER=1` and the
    setup values; the cwd is the worktree.
  - **`test_server_without_hook_is_usage_error`:** no `server` hook. `new a1 --server` prints usage
    and exits 1, with nothing created.
  - **`test_setup_sees_server_flag`:** setup records `AGENT_SESSION_SERVER=1` under `--server`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.** `--server` is a flag with no value. The parser at `worktree.lua:86-100`
  currently requires a value for every option, so handle flags before the value check. Tests and
  Server tabs also get the values env (spec "Calls").
- [ ] **Step 4:** Full suite. Expected: PASS.
- [ ] **Step 5: Commit:** `"new --server: a Server tab running .agent-session/server"`.

### Task 6: `new --brief`

**Files:**
- Modify: `worktree.lua` (new, done); `prompts.lua` (add `M.brief_preamble(cfg, wt)`)
- Test: `tests/test_brief.py`; `tests/lua/test_prompts.lua`

**Interfaces:**
- Produces `prompts.brief_preamble(cfg, wt) -> string`. The text is ported from cmrails
  `bin/agent-session:218-237` with two substitutions:
  - `origin/main` becomes `origin/<cfg.base>`;
  - `$ROOT/docs/defects/` becomes `<cfg.root>/<cfg.brief_dir>/`.

  Remove these cmrails-specific bullets (they move to cmrails' `brief-rules.md`):
  - the test-database bullet;
  - the dev-server bullet;
  - the keep-your-label bullet.

  Then insert `config.text(cfg, "brief-rules.md")` where `agent-rules.md` sits in the agent preamble,
  then the stop/report bullet and `Task:`. `fill` applies to `brief-rules.md` too.

- [ ] **Step 1: Write the failing tests.**
  - **`test_brief_detached_at_origin_base`:** `new b1 --brief --prompt x` gives a worktree whose
    `git branch --show-current` is empty and whose HEAD equals `origin/trunk`; no `agent/b1` branch;
    stdout has `  branch:    none (detached at origin/trunk, read-only brief)`; and the claude fake's
    prompt starts with
    `You are doing read-only analysis in a detached checkout of origin/trunk at <wt>.`
    and contains `<repo>/docs/briefs/`.
  - **`test_brief_needs_prompt_and_excludes_branch_server`:**
    - `--brief` alone exits 1 with `--brief needs --prompt or --prompt-file`.
    - `--brief --branch x` and `--brief --server` print usage and exit 1.
    - Nothing is created in any of these.
  - **`test_brief_mode_reaches_setup`:** setup records `AGENT_SESSION_MODE=brief` and an empty
    `AGENT_SESSION_BRANCH`.
  - **`test_done_brief_skips_merge_and_branch_steps`:** a clean brief worktree passes `done b1` with
    no merge-check refusal and no `Deleted/Kept branch` line.
  - **`test_brief_dir_setting`:** with `BRIEF_DIR=docs/defects`, the prompt contains
    `<repo>/docs/defects/`.
- [ ] **Step 2:** Lua test `test_brief_preamble_text` pins the full text for a sample `cfg`.
- [ ] **Step 3:** Run them. Expected: FAIL.
- [ ] **Step 4: Implement.** `--brief` is a flag. Fetch `origin/<base>`, then
  `worktree add --quiet --detach <wt> origin/<base>`. `made.branch` stays nil. In `done`, an empty
  branch already skips the branch step (`worktree.lua:199`). Also skip the merge check when the
  branch is empty.
- [ ] **Step 5:** Full suite. Expected: PASS.
- [ ] **Step 6: Commit:** `"new --brief: a read-only detached checkout writing under BRIEF_DIR"`.

### Task 7: `--model` / `--advisor` on `new` and `controller`

**Files:**
- Modify: `worktree.lua` (arg parsing, Claude argv), `controller.lua:52-62`, `agent-session.lua:21-30`
  (USAGE)
- Test: `tests/test_settings.py`

**Interfaces:**
- Consumes: `config.check_model(what, value)` (`config.lua:9-13`).
- Produces the Claude argv on `new`: `claude --model <m>` only when `--model` is given, and
  `--settings {"advisorModel":"<a>"}` only when `--advisor` is given, both before the prompt. On
  `controller`, the flags override the env/config values in `claude_argv`.

- [ ] **Step 1: Write the failing tests.**
  - **`test_new_model_flags`:** `new a1 --model opus --advisor fable` gives a recorded argv with
    `--model opus` and `--settings {"advisorModel":"fable"}`. Without the flags, neither appears
    (unchanged).
  - **`test_new_bad_model`:** `--model 'x"y'` exits 1 with
    `--model may only use a-z 0-9 . [ ] -: 'x"y'`, with nothing created.
  - **`test_controller_model_flags`:** `controller --model opus` gives a recorded `--model opus`.
  - **`test_controller_rejects_unknown_option`:** `controller --nope` prints usage and exits 1, with no
    session.
  - **`test_controller_flags_on_open_controller_warn`:** with a controller already open,
    `controller --model opus` prints today's "already open" line and, on stderr,
    `warning: controller is already open; ignored: --model opus`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.** The USAGE text gains these lines:
  - `new <name> [--branch <b> | --brief] [--server] [--prompt <text> | --prompt-file <path>] [--model <m>] [--advisor <m>]`
  - `controller [--fresh] [--model <m>] [--advisor <m>] [prompt...]`

  Update any golden usage test in the same commit, since this is an intended change. List it in
  Task 12's deviations.
- [ ] **Step 4:** Full suite. Expected: PASS.
  - **Existing-test inventory:**
    - the golden usage text (grep `tests/golden/` and `test_outcomes.py` for `USAGE`/`usage`): change
      it to the new text;
    - `test_outcomes.py:781` `test_rexclaude_prompt_words_extend_controller_prompt`: keep (plain
      words);
    - every other controller test: keep, unedited.
- [ ] **Step 5: Commit:** `"--model/--advisor on new and controller; controller rejects unknown options"`.

### Task 8: Controller resume, and the Stop hook's controller role

**Files:**
- Modify: `controller.lua:52-97`; `bin/agent-stop-hook:20-48`
- Test: new `tests/test_controller_resume.py`; existing hook tests in `tests/test_agent_session.py`
  (grep `agent-stop-hook`)

**Interfaces:**
- Consumes: `rexids.controller_sid`, `rexids.agent_block`, and `cfg.state`. The conversation file is
  `<cfg.state>/controller-claude-id`.
- Produces the controller launch env: `AGENT_SESSION_ROLE=controller` and
  `AGENT_SESSION_CONTROLLER_ID_FILE=<state>/controller-claude-id`. A fresh start passes
  `--session-id <uuid>` (`uuidgen`, lowercased) and writes that id to the file right away. A resume
  is `claude --resume <id> [extra words]` with the same model, settings and env. This is ported from
  cmrails `bin/agent-session:659-677`.
- Hook: the controller-role block is ported from cmrails `bin/agent-stop-hook:15-44` into the shared
  hook, before the identity code at `:46`. It's the same ancestor guard and the same validation.

- [ ] **Step 1: Write the failing tests.**
  - **`test_controller_fresh_writes_conversation_id`:** `controller` gives a claude fake argv with
    `--session-id <uuid>`, `<state>/controller-claude-id` holding that uuid, and env with
    `AGENT_SESSION_ROLE=controller`.
  - **`test_controller_resumes_when_claude_gone`:**
    - Open the controller, then kill its Claude block only. Use `world.server.rex` to close the block
      labelled `Claude`, or have the fake claude exit.
    - Run `controller` again. The same session id is still used, a new claude fake argv has
      `--resume <uuid>`, and stdout is `Controller wasn't running; resumed conversation <uuid>.`
  - **`test_controller_fresh_flag_starts_new_conversation`:** `controller --fresh` in the same
    situation gives `--session-id <new uuid>`, not `--resume`.
  - **`test_controller_ignores_foreign_session_without_claude`:** a session labelled `other` with no
    Claude block, not recorded. `controller` opens a new session labelled `cfg.controller` and never
    touches `other`.
  - **`test_hook_controller_role_writes_session_id`:**
    - Run `bin/agent-stop-hook` with env `AGENT_SESSION_ROLE=controller`,
      `AGENT_SESSION_CONTROLLER_ID_FILE=<f>`, and stdin `{"session_id":"abc-123"}`. The file then
      holds `abc-123`.
    - A bad id (`"../x"`) leaves the file absent.
    - With `AGENT_SESSION_NAME` and `AGENT_SESSION_INBOX` also set, an agent report is written and
      the file is not touched.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.** Where Claude resumes:
  - if the Agent window exists, split beside the panel block when present (`panel.LABEL`), else into
    the window;
  - otherwise open a new `Agent` window.

  The new block is labelled `rexids.CLAUDE_LABEL`. A failed session read dies (already true,
  `rexids.lua:14-18`).
- [ ] **Step 4:** Full suite. Expected: PASS.
  - **Existing-test inventory: keep all controller tests unedited.**
    - `test_outcomes.py:639` (reopen), `:648` (rename), `:959` (stale id), and
      `test_switch_without_claude.py:20` stay valid. The fake claude execs `sleep 600`
      (`tests/rexserver.py:163`), so its Claude block stays alive and "open" still means open.
    - `test_controller_session_and_prompt` (`test_outcomes.py:576`) asserts on argv. If it pins the
      full argv, change it to allow the added `--session-id <uuid>`, and say so in the commit.
- [ ] **Step 5: Commit:** `"controller: resume the recorded conversation when Claude has exited; Stop hook records it"`.

### Task 9: Hardened `done`, and the saved-ID marker for `ls`/`__ships`

**Files:**
- Modify: `worktree.lua:164-209`; `inspect.lua:14-25` (add `M.agent_names(cfg)`); `ships.lua:51`
- Test: new `tests/test_done_hardening.py`

**Interfaces:**
- Produces `rexids.made_by_us(wt) -> boolean`. It is true when `rexids.saved(wt) ~= nil`, or when the
  worktree's git dir holds a non-empty `agent-session-inbox` (written by every `new`,
  `worktree.lua:63`).
- Produces `inspect.agent_names(cfg) -> list`: the `worktree_names` filtered by `made_by_us`. `ls` and
  `ships` use it, and `worktree_names` stays as is.
- **Existing-test inventory:**
  - `tests/lua/test_ships.lua:54-57`: `a3` has no saved ID and is found by its label. **Change:** extend
    that suite's `exec_handler` to answer `git rev-parse --absolute-git-dir` for `a3`, write an
    `agent-session-inbox` there, and keep the test's assertions.
  - `test_outcomes.py:331` `test_agent_without_saved_id_falls_back_to_the_label`: **keep** unedited. It
    only rewrites `.env`, and the git-dir inbox file still marks it.
  - `test_outcomes.py:1040, 1054` (impostor tests): keep.
  - Every existing `done` test: keep.
- Produces `worktree.assert_inside(cfg, name) -> realpath`. It is a port of cmrails
  `assert_inside_worktrees` (`bin/agent-session:141-154`), with the same messages (prefix
  `agent-session: `), plus a check that `git worktree list --porcelain` lists it.

- [ ] **Step 1: Write the failing tests.**
  - **`test_done_refuses_worktree_without_saved_id`:**
    - `git worktree add <worktrees>/release-1 -b rel` by hand gives `done release-1` exit 1 with
      `release-1 wasn't made by agent-session; not touching it`. The worktree stays, and `ls` doesn't
      list it.
    - With `PREFIX=`, a session labelled `release-1` exists and stays open.
  - **`test_done_refuses_symlinked_worktree`:** `<worktrees>/s1` is a symlink to another worktree.
    `done s1` exits 1 with `… is a symlink; not touching it`.
  - **`test_done_stops_processes_in_worktree`:** a `sleep 300` started with cwd = the worktree (via
    `Popen(cwd=wt)`). After `done`, that pid is gone, stdout has `== Stopped process <pid> (sleep)`,
    and the test's own pid is alive.
  - **`test_done_retries_and_cleans_leftover`:**
    - Make the removal fail the first time: a `chmod 0500` subdir holding a file, restored after
      1.5 s by a background thread. Or another induced failure, the builder's call; it must be real
      on macOS.
    - Assert the worktree ends up gone, `git worktree list` doesn't list it, and the branch step
      still ran.
  - **`test_done_warns_when_folder_survives`:** a folder that can't be removed (a `chflags uchg`
    file, cleared in teardown). Exit 1, and stderr has
    `agent-session: WARNING: <wt> is still on disk; delete it by hand (rm -r -f -- '<wt>')`. The prune
    and the branch step still ran.
  - **`test_ships_skips_unmarked_worktrees`:** `__ships --json` doesn't list the hand-made one.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement**, in the spec §4.4 order:
  1. guard and marker;
  2. refusals;
  3. close the session;
  4. teardown (Task 4);
  5. TERM the processes whose cwd is inside (`lsof -a -d cwd -F pn`, as cmrails
     `bin/agent-session:436-439`), never the ancestors of this `rex do` (walk `ps -o ppid=` from
     `rex.exec`'s own parent, using cmrails' `ancestor_pids` logic `:421-427`), waiting up to about
     2 s;
  6. remove with 3 tries;
  7. prune, leftover removal, prune;
  8. the branch step;
  9. the WARNING.

  Replace `util.must` with non-aborting calls at `:197-198`. Messages are verbatim from cmrails
  `:393-413, 469-482, 501-506`. Drop the port half (`:446-458`, spec §4.4).
- [ ] **Step 4:** Full suite. Expected: PASS. Existing `done` outcome tests must pass unedited.
- [ ] **Step 5: Commit:**
  `"done: path guard, made-by-agent-session marker, TERM worktree processes, retries, leftover cleanup, WARNING"`.

### Task 10: `MERGE_TARGET=origin`

**Files:**
- Modify: `worktree.lua` (done's merge check and branch step)
- Test: `tests/test_done_hardening.py`

- [ ] **Step 1: Write the failing tests.** Use the world's bare `origin.git` (`test_outcomes.py:72-86`).
  - **`test_done_origin_accepts_branch_merged_only_on_origin`:**
    - Config `MERGE_TARGET=origin`.
    - The agent commits on `agent/a1`. A second clone merges `agent/a1` into trunk and pushes. Local
      trunk is left behind.
    - `done a1` exits 0 and prints `== Deleted merged branch agent/a1`.
  - **`test_done_origin_refuses_unpushed`:** an unpushed commit with no upstream gives exit 1 with
    `agent/a1 has commits that aren't pushed or merged (use --force to abandon):` followed by the
    one-line log.
  - **`test_done_origin_uses_upstream_when_set`:** a branch pushed with `-u`, and nothing past its
    upstream. That passes, and the branch is kept as
    `== Kept branch agent/a1 (not merged into origin/trunk)`.
  - **`test_done_origin_fetch_fails_uses_last_known`:** with origin unreachable (the remote URL
    pointed at a missing path), the output has
    `   (couldn't fetch origin/trunk; using the last-known one)`.
  - **`test_done_local_unchanged`:** the existing tests at `test_outcomes.py:240` pass unedited.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.** Port cmrails `bin/agent-session:370-377, 404-410`, with `main` replaced
  by `cfg.base`. Only when `cfg.merge_target == "origin"`.
- [ ] **Step 4:** Full suite. Expected: PASS.
- [ ] **Step 5: Commit:** `"done: MERGE_TARGET=origin judges merges against origin/<base>"`.

### Task 11: `COPY_FILES` folders

**Files:**
- Modify: `worktree.lua:137-145`
- Test: `tests/test_settings.py`

- [ ] **Step 1: Write the failing tests.**
  - **`test_copy_files_folder`:** `.secrets/key.json` (mode 0600) and `.secrets/.gitkeep` in the
    repo, with `COPY_FILES=.env .secrets/`. Both files are copied into the worktree, and the mode is
    kept.
  - **`test_copy_files_missing_folder_warns`:** with `COPY_FILES=.nope/`, the warning is
    `warning: .nope/ not found in <repo>, not copied`, unchanged wording.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.** For an entry where `util.test("-d", src)`: `mkdir -p <dst>`, then
  `cp -R <src>/. <dst>/`. Keep the file branch as is.
- [ ] **Step 4:** Full suite. Expected: PASS.
- [ ] **Step 5: Commit:** `"COPY_FILES copies folders"`.

### Task 12: Docs, deviations and release notes draft

**Files:**
- Modify: `README.md` (the config keys table, hooks and the opt-in, `--brief`/`--server`/model flags,
  controller resume); `bin/agent-session:1-62` (header comment); `ai-ops/local-config/agent-session-lua.md`
  (a new section, "Changes every repo sees (cmrails migration, 2026-12-05)", listing the four from
  Global Constraints, the usage text, and the Task 1 outcome); `ROADMAP.md:7-11` (replace the "Later"
  item with a pointer to this plan; Part B is still open); `examples/` (add
  `examples/hooks/.agent-session/{setup,teardown}` as minimal documented samples)
- Create: `../release-notes-v0.6.0.md` in `agent-harbor-worktrees/`, outside the repo, as a draft for
  Nate. The version bump itself waits for Nate.

- [ ] **Step 1:** Write the docs. Run `~/.local/bin/prose-preflight` on README.md and the notes, and
  fix every HARD hit.
- [ ] **Step 2:** Run `.venv/bin/pytest -q`. Expected: all pass, with the same count of skips as
  master plus the Task 1 conditional.
- [ ] **Step 3: Commit:** `"Docs: config keys, hooks, opt-in, brief/server/model flags, controller resume"`.
- [ ] **Step 3b: Required, Nate 2026-12-05.** A dedicated review by a **Fable** subagent
  (`model: "fable"`) of the made-by-agent-session marker (Task 9: `rexids.made_by_us`, its use in
  `ls`/`__ships`/`done`, and the widening to accept the saved inbox path). It asks two questions:
  can the widened rule let `done` tear down a worktree that agent-session didn't make, and can it
  hide one that it did make? Report the verdict to Nate with the PR.
- [ ] **Step 4:** The whole-branch review (subagent-driven-development's final review). Then hand Nate
  the PR body (`../pr-body-cmrails-migration.md`) to open the PR. **Gate:** Nate merges and runs
  `install.sh` from the main checkout.

---

## Part B: campaignmonitor-rails (after Part A is merged and installed)

Work in a cmrails worktree made by hand under `~/Code/campaignmonitor-rails-worktrees/` (old `ls`
skips it: it has no `.env`), on a branch named per `ai-ops/local-config/agent-sessions.md`. Read that
doc first for branch naming, ledger lines and release-branch rules. Every PR is opened, merged and
deployed by Nate.

### Task 13: PR 1, `.agent-session/` and the hook-logic spec

**Files (cmrails):**
- Create: `.agent-session/config` (spec §1 table, cmrails column), `.agent-session/setup`,
  `.agent-session/teardown`, `.agent-session/server`, `.agent-session/lib.sh` (shared functions),
  `.agent-session/agent-rules.md`, `.agent-session/brief-rules.md`, `.agent-session/controller-rules.md`
- Test: `spec/agent_session_hooks_spec.rb`

**Interfaces:**
- `lib.sh` holds these functions:
  - `suffix_for <name>`, which echoes `_` plus the name with `-` replaced by `_`;
  - `free_port <worktrees_dir>`, which echoes the first port in 3100-3199 not saved in any
    `<worktrees_dir>/*/.env` and not listening, or exits 1 with `no free port in 3100-3199`;
  - `drop_test_db <wt> <suffix>`.

  These are ported verbatim from cmrails `bin/agent-session:105-136` (`WORKTREES` becomes a
  parameter).
- `setup` does the spec §6 steps in order, using `AGENT_SESSION_*`:
  1. the copy check;
  2. the port;
  3. write `TEST_DB_SUFFIX` and `AGENT_SESSION_PORT` to `$AGENT_SESSION_VALUES`, and append them to
     `.env` under `# --- bin/agent-session ---`. This comes **before** any DB exists ("values before
     resources", spec §3);
  4. bundle, tailwind, npm;
  5. the suffix check through Rails, then `db:test:prepare`;
  6. the `ready` lines: `ready test db=campaignmonitor_rails_test<suffix>` and `ready port=<port>`
     (with ` (Server tab running)` when `AGENT_SESSION_SERVER=1`).

  `teardown` derives the suffix from `AGENT_SESSION_NAME` with `suffix_for`, not from the values, so
  it works after a setup that died at any step. Add to the Step 1 spec: `teardown` with only
  `AGENT_SESSION_NAME=def-1` set calls the `bin/rails` stub to drop `campaignmonitor_rails_test_def_1`.

  A brief (`AGENT_SESSION_MODE=brief`) still gets a port, as today: cmrails `bin/agent-session:268`
  runs `free_port` for every `new`.
- `agent-rules.md` holds cmrails `bin/agent-session:202-210`'s bullets, with `$3` replaced by
  `{{AGENT_SESSION_PORT}}`. It drops the commit line (the shared preamble has it, with `PUSH=task`).
- `brief-rules.md` holds cmrails `:228-231`'s DB, dev-server and label bullets.
- `controller-rules.md` holds cmrails `:577-599`'s extras: the advisor before merging a PR and
  before a deploy, and `bin/test`.

- [ ] **Step 1:** Write `spec/agent_session_hooks_spec.rb`. It shells out to `lib.sh` functions in a
  tmpdir and checks:
  - `suffix_for def-029` gives `_def_029`;
  - `free_port` skips ports saved in sibling `.env` files and returns 3100 when none are;
  - `drop_test_db` with suffix `bad;rm` prints `invalid TEST_DB_SUFFIX` and drops nothing (stub
    `bin/rails` on PATH, recording its calls).
- [ ] **Step 2:** `bundle exec rspec spec/agent_session_hooks_spec.rb`. Expected: FAIL.
- [ ] **Step 3:** Write the scripts and rules files. `chmod +x` setup, teardown and server.
- [ ] **Step 4:** Run the spec. Expected: PASS. Then run `bin/rubocop` and `bin/test fast`.
- [ ] **Step 5:** Commit and push the branch. **Gate:** Nate opens and merges PR 1.

### Task 14: Switch check 1 (Nate attends; real Rex, real Claude)

- [ ] **Step 0: Ship gate.** No agents in flight, and no old-tool worktrees left, open or closed
  (`git -C ~/Code/campaignmonitor-rails worktree list` shows only main). Nate confirms the current release has deployed. The old tool saved its Rex ID only in
  `.env`, which the shared tool's marker no longer reads, so an old-tool worktree would be hidden from
  `ls` and refused by `done`. Re-check this just before PR 2 merges (Task 15 Step 4). If one survives
  the flip, adopt it, then use the shared `done`:
  `printf '%s\n' "$HOME/Code/campaignmonitor-rails/tmp/agent-inbox" > "$(git -C <wt> rev-parse --absolute-git-dir)/agent-session-inbox"`.
- [ ] **Step 1: Housekeeping, in the main checkout:**
  - `rm tmp/agent-session-controller-rex-id tmp/agent-session-controller-claude-id`;
  - `git config --local agent-session.runHooks true`;
  - `git config --local --unset agent-session.useProjectScript`;
  - `git pull` on main.
- [ ] **Step 2:** `~/.local/bin/agent-session new zz-switch --server --prompt "Run ruby -v, bin/test fast, curl -s -o /dev/null -w '%{http_code}' localhost:\$AGENT_SESSION_PORT; then create zz.txt and commit it. Report the three results."`
  The commit makes the branch unmerged, so `done` keeps it.
- [ ] **Step 3:** Check every item in spec §8 step 3, and record them in a scratch checklist:
  - the report lands in `tmp/agent-inbox`;
  - Ruby 3.4.13;
  - `bin/test fast` is green;
  - the Server tab answers on the port;
  - `ls` shows the port column.
- [ ] **Step 4:** `agent-session done zz-switch --force` (the branch is unmerged). Check:
  - the DB is dropped: `psql -l | grep zz_switch` is empty;
  - `bin/dev` is stopped: no listener on the port;
  - the worktree is gone and the branch is kept.
- [ ] **Step 4b: Drop with a test run still going** (final review M3). Open `new zz-busy`, start
  `bin/test fast` in its Tests tab, and run `done zz-busy --force` while it runs. Teardown runs before
  `done` stops the worktree's processes, so Postgres may refuse the drop. Record whether
  `psql -l | grep zz_busy` is empty afterwards. If the DB is left, drop it by hand and note it in
  agent-harbor's `ai-ops/local-config/agent-session-lua.md` under "Known limits" (the fix is to stop
  processes before teardown).
- [ ] **Step 5:** A signalled `new zz-sig`: Ctrl-C during setup. Check that rollback ran, including the
  DB drop.
- [ ] **Step 6: Under the wrapper.** This is the spec's second "verify before relying on it" item.
  While zz-switch is open:
  - Check that agent-panel shows its Rex status, and that a question asked by that Claude shows as
    blocked. The `Claude` block is found under `mise exec`.
  - Restored wrapped Claude (final review M9): whether Rex's `claude` rule restores, and reports
    program status for, a Claude started as `mise exec -- /usr/bin/env ... claude` depends on whether
    `mise exec` execs or forks. Record what Rex shows for that block (running, blocked flags) next to
    the restart finding below.
  - Optional, Nate's call, because it restarts his real Rex server: restart Rex and record whether
    the agent comes back, which Ruby its Bash tool gets, and whether its Stop hook still reports.
  - Record the findings in agent-harbor's `ai-ops/local-config/agent-session-lua.md`, under "Known
    limits".

### Task 15: PR 2, the flip, checked before merge

**Files (cmrails):**
- Modify: `bin/agent-session`, which becomes the thin wrapper, copied from crm's
  (`~/Code/crm/bin/agent-session`; read it). `.claude/settings.json:78-86` loses the Stop hook entry;
  keep the notification hook. Also `CLAUDE.md:59-63`, `ai-ops/local-config/agent-sessions.md` (every
  row in inventory §3), `config/database.yml:59-63` (the comment only), `docs/defects/README.md:20`,
  and `ai-ops/roadmap-and-defects/project-roadmap.md:244` (FEAT-074, retargeted to
  `.agent-session/teardown`).
- Delete: `bin/agent-stop-hook`, `spec/bin/agent_session_spec.rb`, `spec/bin/agent_stop_hook_spec.rb`.
  Test inventory: their port, suffix and drop coverage lives in Task 13's spec. Their teardown, inbox
  and controller coverage lives in agent-harbor (Tasks 4, 8 and 9). Remove the rest, which is
  covered by the shared tool's suite.

- [ ] **Step 1:** Make the edits. `bin/test fast` and `bin/rubocop` must be green.
- [ ] **Step 2:** Commit and push the branch. Nate opens PR 2. CI's full RSpec job must go green.
- [ ] **Step 2b:** Remove the hand-made build worktree
  (`git -C ~/Code/campaignmonitor-rails worktree remove <path>`; the branch stays). Git refuses a
  `--branch` that is checked out in another worktree (`worktree.lua:123`). Do the same after PR 1, so
  `-worktrees/` holds only agent worktrees.
- [ ] **Step 3: Pre-merge check.**
  - Run `agent-session new zz-flip --branch <pr2 branch> --prompt "Say hello and stop."`. The report
    must land in `tmp/agent-inbox`; that proves the user-level hook (no project hook in that tree).
  - Then `done zz-flip --force`. The PR branch is kept, because `--branch` never deletes it.
- [ ] **Step 4: Gate.** Re-check Task 14 Step 0 first: no old-tool worktrees, open or closed (adopt
  any survivor as Step 0 says). Nate merges PR 2, and the main checkout pulls. `rexclaude` in cmrails opens
  `captains-chair` through the shared tool, with the controller prompt naming
  `ai-ops/local-config/agent-sessions.md`.
- [ ] **Step 5:** Update agent-harbor `ROADMAP.md`: move the item to Done. Commit on a branch for Nate.
