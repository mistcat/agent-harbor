# Rex-native rewrite of agent-harbor

Date: 2026-12-03. Status: approved in conversation (shape and order); written up for review.

**As built (2026-12-04):** some decisions below changed during the build. `inbox` stays bash (`bin/agent-session-inbox`, Task 5 spike); the inbox path is saved in `<git-dir>/agent-session-inbox`, not `.env`; phase-3 consumers read ship identity and Rex status from `agent-session __ships --json`; the Claude block is labelled `Claude`; a blocked episode dedupes on (kind, msg). The record of what shipped and every deviation from the old bash is `ai-ops/local-config/agent-session-lua.md`, with verified Rex behaviour in `ai-ops/local-config/rex-lua-notes.md`.

## Intent

agent-harbor drives Rex from the outside: bash scripts chain `rex` CLI calls and `jq`, the panel guesses
each agent's state from transcript timing, and agent identity lives in environment variables. Rex now
offers an in-process Lua API (`rex do`), an event stream, and the Program Status Protocol (OSC 7501),
which Claude Code emits natively. Nate wants agent-harbor rebuilt "the Rex way" now, since that is where
Rex is heading, and wants it done safely: tests first against the working code, then the rewrite, then
new features built on Rex's status.

Reference docs are stored locally: `ai-ops/local-library/rex-docs/` (notably `lua.md`, `lua-scripts.md`,
`lua-events.md`, `events.md`, `program-status.md`, `session-restore.md`, `server-api.md`, `custom-ui.md`,
`actions.md`).

## Verified facts (checked live on 2026-12-03, Rex 0.1.0-preview.25, Claude Code 2.1.326)

- Claude Code emits OSC 7501. Rex stores it per terminal block; `rex api call -s <sid>
  com.superlogical.terminal.program_status '{"block_id":"<bid>"}'` returned, in sequence for one prompt:
  `idle` → `working` → `working` with `msg` "Writing …/probe.txt" → `done`; and for an AskUserQuestion:
  `blocked`, `kind=question`, `msg` "answer: Do you prefer red or blue? (Red · Blue)". One root record
  per Claude (`id` null); no per-subagent records were seen. A real permission prompt was not observed
  (the test write was auto-allowed); `kind=permission` is per the protocol doc, unverified live.
- Lua scripts see the same changes as `terminal.program_status_changed` events (`events.md`).
- A private Rex server works for tests: `rex server run --listen <sock> --state-dir <dir>
  --restore=false --config <empty init.lua>`; clients use `rex -S <sock> --autostart=false …`;
  `rex new`, `rex ls` and `rex do` worked against it and the user's real server was untouched.
  The socket path must be short (macOS 104-char limit): a `/tmp/rx.XXXXXX` dir worked, pytest's
  `tmp_path` and the session scratchpad were too long. A bare absolute path is the `--listen`/`-S`
  form; `unix:` prefixes are rejected.
- `rex do script.lua --args '<json>'` delivers the JSON as `rex.args`; `io.stdout`/`io.stderr` print
  normally; `rex.exec` runs in the caller's cwd; `rex.stop(n)` sets the exit status; `rex.session_id`
  is nil when run outside a Rex terminal.
- Rex's resume hook (`rex __internal session-start --agent claude`) is installed in both Claude
  profiles here, and `session-restore.md` says a resumed Claude "starts with the environment of a new
  terminal". So an agent restored by Rex very likely loses `AGENT_SESSION_NAME`/`AGENT_SESSION_INBOX`
  (and the `CLAUDE_CONFIG_DIR` set via `env`), and its Stop hook goes silent. Inferred, not reproduced.
- No CI exists; tests run locally (`.venv/bin/pytest -q`). `lua` 5.4 is at `/opt/homebrew/bin/lua`.

## Goals

1. **Outcome tests** for `agent-session`, `rexclaude` and `agent-stop-hook` that pass against today's
   shell scripts and would pass unchanged against a correct rewrite.
2. **Lua rewrite** of `agent-session` and `rexclaude` with identical command-line behaviour.
3. **Rex-native features:** the panel shows blocked agents; the inbox reports "blocked", not only
   "stopped"; any ship (not only the flagship) can sound the attention call; agents restored by Rex
   keep reporting; command-palette actions (at least "jump to the blocked agent").

## Non-goals

- Rewriting agent-panel in Lua. It is a Textual TUI; Rex Lua has no full-screen drawing. It stays Python.
- Rewriting `agent-stop-hook` in Lua. Claude runs it as a hook; it stays a small shell script (it gains
  worktree-derived identity in phase 3).
- Changing the controller practice, prompts' meaning, or the worktree/branch layout.
- Migrating campaignmonitor-rails (stays in ROADMAP "Later").

## Anti-goals (failure even if it "works")

- Any change to the command-line surface consumers rely on: subcommand names, flags, the output format
  of `new` (the controller reads session ids from it), `inbox` semantics (claim-by-move, `--follow`,
  `--peek`, `--count`, exit 2 on `--wait` timeout), `ls`/`peek` output, the `useProjectScript` opt-in,
  `.agent-session/config` parsing rules (never executed; known keys only; same validation messages).
- Tests that touch the user's real Rex server or real Claude sessions.
- agent-panel writing anything (its read-only promise widens only to read-only Rex API calls).
- Sending keystrokes into a Claude pane (ROADMAP already rejected `rex send` for that).

## Approaches considered

- **A. Rex status only, keep the shell.** Panel and inbox read OSC 7501 status; bash stays. Least work,
  but keeps the CLI-chaining design Nate wants to move off.
- **B. A plus a long-running Lua watcher** (`harbor.lua --all`) for crashes, closed sessions, labels,
  notifications. More coverage, but adds a daemon with lifecycle and single-instance concerns.
- **C. Lua rewrite of the orchestration, test-first, then Rex-native features (chosen).** Nate picked
  this: Lua is the Rex way going forward, and outcome tests written first make the rewrite verifiable.
  Elements of B (event handlers) can live inside C's Lua where they're needed, without a separate daemon
  in this project.

## Design

### Phase 1: outcome tests (against the current shell)

- New test module(s) beside `tests/test_agent_session.py`, using a **real private Rex server** per test
  session (pytest fixture, `scope="session"` or `module` for speed; each test uses unique labels or
  cleans up sessions). The fixture: makes a short `/tmp/rx.XXXXXX` dir, writes an empty `init.lua`,
  starts `rex server run` with the flags above, waits for the socket, and puts a `rex` shim first on
  PATH that execs the real rex with `-S <sock> --autostart=false`. Teardown: `rex server stop`, kill if
  needed, remove the dir. The whole module skips when no `rex` binary is found.
- The real binary is located the same way the user's `~/.local/bin/rex` wrapper does (`/Applications/
  Rex*.app/.../MacOS/rex`), or via an env override (e.g. `AGENT_HARBOR_REX`), never through PATH lookup
  of the shim itself.
- Fakes stay for `claude` and `agent-panel`: small scripts that record their argv and env to a file
  and then sleep, so a test can assert what ran in a pane both by the recording and by asking the
  test server (`rex ls --json`, `rex window ls`, `rex do -e 'return rex.session.view{}'`).
- Assertions are on outcomes only: sessions and their labels; windows (Agent, Tests/Shell) and the
  panel split (label `Agents`, ~35% width, not focused) and what each pane runs (from the fake's
  recording); git state (worktree, branch, upstream, deletion on `done`); copied files; saved Rex id
  (`.env` or git dir); inbox files; stdout/stderr text and exit codes.
- Existing fake-rex tests that assert on argv stay until phase 2 replaces them; phase 1 should port
  every behaviour they cover into an outcome test so none is lost. Tests that are pure shell logic
  (config parsing, inbox claim races, hook stand-down rules) already assert outcomes and carry over.
- Gate: the full new suite passes against the current shell scripts before any Lua is written.

### Phase 2: Lua rewrite (same commands)

- `bin/agent-session` and `bin/rexclaude` become thin launchers: resolve their real directory (through
  symlinks, as now), then `exec rex do <dir>/../agent_panel/lua/<script>.lua --args <json>` where the
  JSON carries argv, cwd and the env values the scripts read (`AGENT_SESSION_*`, `CLAUDE_CONFIG_DIR`,
  `XDG_STATE_HOME`, `SHELL`, `PANEL`). Lua files ship as package data so `uv tool install` works (same
  place `controller-practice.md` lives today; `find_practice_doc` shows both layouts).
- Lua owns: arg parsing and usage text, config parsing, worktree setup and rollback (via `rex.exec`
  for git), session/window/split creation with `rex.layout` / `rex.session.*`, Rex-id save/lookup,
  `ls`, `peek` (terminal `format` block method), `controller`, `panel`, `show_in_app`
  (`rex.client.queue` or `session.select`), and `inbox` (file claims with `os.rename`; `--follow` via
  `rex.every` or a loop with `rex.sleep`; SIGINT/SIGTERM must still leave no half-printed report).
- `agent-session-lib.sh` goes away once nothing sources it.
- Gate: phase-1 suite green against the Lua version, no test edits except removing argv-only fakes.

### Phase 3: Rex-native features

- **Restore-safe identity.** `agent-stop-hook` derives the agent name from the worktree path
  (`<repo>-worktrees/<name>`) and the inbox from the repo's prefix when the env vars are missing, so
  an agent restored by Rex still reports. Env vars, when present, still win.
- **Panel status from Rex.** agent-panel maps each ship (worktree) to its Rex session (saved Rex id,
  else label) and reads the Agent block's `program_status` (polling `rex api call` at its existing
  poll rate, or one `rex events --all --json` subprocess). A new `blocked` status (with `kind`, `msg`)
  shows in the tree and the harbor. Transcript heuristics remain the fallback when Rex is unavailable.
  The tree, burn and advisor shots stay transcript-driven.
- **Attention for any ship.** A ship going `blocked` (or its turn ending) can sound the attention call,
  with the existing rate limit and quiet-period rules.
- **Inbox reports "blocked".** `inbox --follow` also reports an agent that turns `blocked`, once per
  episode, in the same report format, so the controller hears about questions and permission prompts,
  not only turn ends.
- **Palette action.** A Rex action (e.g. "Agents: Jump to blocked agent…") using `rex.ui.pick` over
  sessions whose Claude is blocked, selecting the chosen session. Installed opt-in (documented snippet
  or a `rex config` include), never written into the user's config silently.

## Decisions from the builder check (Claude's calls; check these)

1. **"Blocked" reports are real inbox files.** `inbox --follow` (the one watcher the controller always
   runs) checks each open agent's Rex status every interval and, on a new blocked episode, writes a
   report file into the inbox in today's format (`agent:`/`time:` header, then `blocked (<kind>):
   <msg>`), named `<name>-<epoch>` like the hook's. Plain `inbox`, `--wait`, `--peek` and `--count`
   then see it like any other report. Dedupe lives on disk: `$STATE/blocked/<name>` holds the
   `updated_at` of the record last reported, so a restarted follower never re-reports an episode.
2. **Signals in `inbox`.** Phase 2 starts with a spike: can a `rex do` script finish the report it is
   printing on SIGINT/SIGTERM, and detect a closed stdout? If not, `inbox` stays in shell behind the
   launcher (a small `bin/agent-session-inbox` or the launcher itself); losing claimed reports is not
   acceptable.
3. **Restore safety comes first in phase 3, starting with a reproduction.** Restore an agent on the
   private test server and record what survives: env vars, `CLAUDE_CONFIG_DIR`, session id. Then fix
   what broke. Expected fix: the agent is launched through a small wrapper command whose argv carries
   the name, inbox and config dir (argv survives a resume rule; env doesn't), if Rex's `claude` resume
   rule keeps it. If Rex can't be made to keep the profile, document it as a known limit.
4. **The hook only uses path identity for worktrees `new` made.** It derives identity from the path
   only when the worktree holds a saved Rex id. `new` also saves the resolved inbox path next to the
   Rex id (`AGENT_SESSION_INBOX=` in `.env`, or `agent-session-inbox` in the git dir), so the hook
   reads it and never re-implements config parsing.
5. **Rex status only adds `blocked`.** The panel keeps its transcript running/idle rules, including
   keeping watch counting as running. Rex `blocked` overrides the status to `blocked`; nothing else
   from Rex changes status.
6. **Who rings, and with what (Nate, 2026-12-03).** Only a panel whose flagship is the controller
   (main checkout) plays fleet sounds. A panel beside an agent keeps today's behaviour for its own
   flagship only. The controller's panel plays:
   - **Blocked → deep cannon (`attention.wav`):** any ship's Rex status turns `blocked`, and the
     controller's own turn ending while it waits on the user (today's attention call, same settle and
     gap rules).
   - **Checking in → regular cannon (`cannon.wav`):** another ship ends a turn (its transcript's
     `turn_ended` goes False → True; the same event the Stop hook reports).
   - **Task complete → "Ahoy, matey" (`ahoy.wav`):** an agent's work landed: its worktree disappears
     from `git worktree list` while its branch is merged into base (what `agent-session done` does
     after a merge). A forced teardown of unmerged work stays silent.
   - Advisor calls keep the regular cannon with the visual shot, as now.
   - `--attention-sound boom|ahoy|say|off` is replaced by this fixed mapping; `--no-sound` still
     silences everything. Each sound keeps a minimum gap so a burst plays once.
7. **Rex is required.** After phase 2, every subcommand needs `rex` (which autostarts a local
   server); agent-harbor already requires Rex. If the restore reproduction (decision 3) shows session
   ids change on restore, saved-id lookup falls back to the label when the saved id is gone.

## Builder's discretion

- Exact Lua module layout, helper names, and how JSON args are shaped.
- Whether the panel polls `program_status` or streams `rex events`.
- Fixture scope and cleanup strategy, as long as tests stay independent and never touch the real server.
- Visual design of the `blocked` state in tree and harbor (in keeping with the pirate theme).

## Calls made by Claude (check these)

- Step 3 (Rex-native features) is part of this project as phase 3, not a separate project.
- Command surfaces stay byte-for-byte where consumers depend on them.
- The panel stays Python; the hook stays shell.
- Tests require a local Rex install and skip without one (there is no CI).
