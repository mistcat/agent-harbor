# agent-session in Lua: differences from the old bash

`agent-session` and `rexclaude` now run as Lua through `rex do` (`agent_panel/lua/`); the bash bodies are gone.
This file records where the Lua knowingly differs from the old bash, and what the tests assume about it.

## Intended deviations (accepted at the Task 6 review)

Places where the rewrite knowingly differs from the bash, so no test should pin the old behaviour:

- A failed Rex session listing (`rexids`) dies (`agent-session: can't list Rex sessions: …`) instead of reading as
  "no session open", so a broken listing can't start a second controller or duplicate an agent session.
- `util.is_file` treats an unreadable file as absent (bash `[[ -f ]]` would count it); this affects the config file,
  the project practice doc and saved-ID files.
- SIGTERM sent to the launcher's pid alone waits for `rex do` to finish before the launcher exits (its traps clean up
  the temp file). Ctrl-C (the whole process group) and `inbox`, which `exec`s bash, are unaffected.
- With no reachable Rex server every subcommand, usage included, fails with one `agent-session:` line and Rex's exit
  status (4 for "no server, autostart disabled"); Rex is required (spec decision 7).

Accepted at the Task 7 review (`new`, `done`, `ls`, `peek` in Lua):

- A failed Rex call made from Lua (session create, attach, Tests window, view, format) exits 1 with an
  `agent-session:` message in our words. Lua Rex calls have no CLI exit status to pass on.
- An option given without its value (`--branch`, `--prompt`, `--prompt-file` as the last argument) prints usage and
  exits 1. Bash died with "unbound variable".
- With `SHELL` unset, `new` dies cleanly (`agent-session: SHELL is not set`) and rolls back.
- `jq` is no longer required by `new`, `done`, `ls` or `peek`.
- The Claude block in the Agent tab is labelled `Claude` (Task 10b; it used to have no label of its own, so the
  server named it `shell`). `peek` and `panel` find it by that label, not by the window's focus, so `peek` reads
  Claude even after the user clicks into the panel (bash's `rex capture -w Agent` read the focused block). The
  window must be labelled exactly `Agent`; `peek` used to accept any case. The rule is in rex-lua-notes.md.
- `done`: a failing `git status --porcelain` in the worktree is now fatal (git's error, git's status). Bash ignored it.
- An interrupted `new` (SIGINT/SIGTERM) rolls back from the launcher's journal, as bash's EXIT trap did. Rex's own
  `Error: interrupted` line from `rex do` comes before the `== Setup failed; rolling back` notice on stderr.
  A signal during the Lua's own rollback (after a non-signal failure) still has the launcher replay the steps,
  but the notice is printed once: the Lua journals `rollback` before printing it (Task 10b,
  tests/test_rollback_notice.py).

Recorded at the phase-2 checkpoint (Task 10b):

- Ctrl-C (or a group SIGTERM) of any subcommand, not only `new`, prints Rex's `Error: interrupted` on stderr:
  `done`, `peek`, `ls`, `controller`, `panel`, `rexclaude --solo`, and Monitor's SIGTERM during the ~0.1 s
  config phase of `inbox` (before the launcher execs bash). `rex do` prints it on any signal and Lua can't stop
  it (rex-lua-notes section 3); filtering one line out of streamed stderr isn't worth the risk.

## Known limits

- Two concurrent `new` runs with the same name, plus a signal: the journal names the worktree before `worktree
  add` runs, so if the loser is interrupted after the winner made the worktree, the loser's replay can `worktree
  remove --force` the winner's worktree (the checkpoint review also flagged its session via the label fallback;
  that needs the loser to have journalled a label, which only happens after its own `worktree add`). It needs a same-name
  race and a signal in the same moment; a plain same-name race is safe (the loser fails on git's ref lock and
  journals `finished`).

Task 9 (`controller`, `panel`, `rexclaude --solo` in Lua):

- `controller` and `rexclaude --solo` look up `claude` only when they are about to open a session, so switching to
  an open controller or solo session works with no `claude` on PATH (tests/test_switch_without_claude.py). Bash
  checked for `claude` first.
- `controller` with `SHELL` unset dies cleanly (`agent-session: SHELL is not set`) before opening anything. Bash
  opened the session, then died with "SHELL: unbound variable".
- `jq` is no longer required by `controller`, `panel` or `rexclaude`.
- The app switch (`show_in_app`) is the same CLI form (`rex client ls --json`, then `rex -C <app> do
  session.select`), silent and best effort: it never prints or fails the command. It can't be exercised on the
  private server (no app client); the Lua unit suite covers the choice of app with a canned listing.
- `rexclaude --solo` (or outside a repo) with no reachable Rex server fails with one `rexclaude:` line and Rex's
  exit status, as `agent-session` does. In a repo, rexclaude still hands off to `agent-session controller`.

Accepted at the Task 9 review (`rexclaude --solo`):

- Model checks now run before the `claude` lookup, so a bad model name is reported even when `claude` is missing.
- The server preflight runs before the model checks, so with no reachable Rex server that error comes first.

## Phase 3: restore-safe identity (Task 11)

Reproduction and commands: rex-lua-notes.md, "Restore reproduction".

- **Decision-4 storage (controller's ruling, supersedes the spec's ".env when git-ignored" wording):** `new`
  always saves the resolved inbox path (`cfg.inbox`, so an `AGENT_SESSION_INBOX` override at `new` time is
  what's saved) in the worktree's own git dir, `<git-dir>/agent-session-inbox`, one line, written like
  `agent-session-rex-id` (`util.write_atomic`). Never in `.env`: the outcome tests pin the worktree `.env`'s
  exact content, an inbox path can hold spaces, and direnv would export it. A failed write only warns (the
  launch env carries the inbox; only a restored agent needs the file).
- **The hook (bash, Rex-free) uses path identity** only when `AGENT_SESSION_NAME`/`AGENT_SESSION_INBOX` aren't
  both set, and only if `CLAUDE_PROJECT_DIR` is a linked worktree (`.git` is a file) named
  `<repo>-worktrees/<name>` (valid agent name, at most 41 chars) whose `git-common-dir` is `<repo>/.git`, holding
  a saved Rex ID (`.env` or git dir, same rules as `rexids.saved`) AND an absolute `agent-session-inbox`
  (`config.lua` makes `cfg.inbox` absolute, resolving a relative `AGENT_SESSION_INBOX` against the cwd). The saved ID alone isn't enough: the main checkout's git dir holds
  the controller's ID. The hook never reads `.agent-session/config`. Env vars, when both set, win.
- **Decision 7:** session, window and block IDs and labels survive a server restart, so `agent_sid` keeps today's
  rule (a closed saved ID is closed; no label fallback).
- **Known limit (decision 3): the Claude profile isn't restored.** A resumed program runs under the account's
  login shell, so a restored Claude gets the `CLAUDE_CONFIG_DIR` the login shell sets (e.g. `~/.zshrc`), not
  the launch value. Rex's `claude` rule rebuilds `claude --resume <uuid>` plus kept flags, none of which sets a
  config dir, and a wrapper under another name would need a trust rule in the user's `init.lua`; so no wrapper.
  Practical consequence: a restored agent's Stop hook fires only if the login shell's profile wires
  `agent-stop-hook`. Wire it in every Claude profile agents run under (README says so). An agent started under a
  non-default profile may also fail to find its conversation on `--resume` in the other profile.
- **Manual case:** whether Rex trusts the resume report of a real Claude launched as `/usr/bin/env K=V … claude
  "<prompt>"` (the built-in `claude` rule) is unverified; one-time check in rex-lua-notes.md.

## Blocked episodes (final review I1)

- **Dedupe key changed from `updated_at` to (kind, msg).** The final review showed that Rex moves a record's
  `updated_at` whenever Claude re-sends an identical `blocked` status, so dedupe on `updated_at` reported one wait
  many times and re-armed the deep cannon. Now an episode is its kind and msg; it ends when the follower (or the
  controller's panel) sees that ship not blocked. The follower also ends it when the agent is closed or gone, so
  `done` then `new` of the same name with the same question is reported.
- **Storage:** the follower keeps `<state>/blocked/<name>` as before (the reported record's `updated_at`, one
  line; the outcome tests pin it) and adds `<state>/blocked/<name>.key` (one line: `[kind, msg]` as JSON), which
  is the key it compares. A pass that sees the agent not blocked removes both. A pass whose `__ships` call or
  parse fails changes nothing. FleetCalls keeps the same key in memory; a re-read with the same `updated_at` is
  still the same episode.
- **A failed panel read no longer counts as "not blocked" (PR #16 review).** `RexStatus` used to return None on a
  failed or timed-out `__ships` call, so the ship fell back to its transcript status for that poll: its blocked
  flag flickered off, and FleetCalls took the gap as the episode's end, so the next good read (Rex re-dates the
  record) rang the deep cannon again. Now a failed call keeps the last good result; `statuses()` returns None only
  before the first good read or once the last good one is older than `STALE_S` (60 s, six 10 s backoffs).
  `age(root)` says how old it is. The backoff after a failure is unchanged. Cost: for up to a minute after Rex
  really goes away, a ship that was blocked still shows blocked.
- **Cost:** a real unblock and re-block with the identical question inside one poll interval (2 s) isn't
  reported again.

## Trigger assumptions for the rewrite

Some outcome tests induce their condition through today's mechanics; the rewrite must keep these:

- test_failure_after_session_creation_rolls_back makes the repo `.env` mode 0444 and relies on the copied `.env`
  keeping that mode and on the Rex ID being appended to it in place (not written via a new file and rename). The
  rewrite must preserve the copied file's mode and append in place, as the bash does today.
- test_new_layout_and_tests_tab and test_controller_layout_and_shell_tab set `$SHELL` to a recording fake: the
  Tests/Shell tabs must exec the caller's `$SHELL` explicitly (bin/agent-session:287, :546), not Rex's default shell.

Line references in "Trigger assumptions" point at the removed bash `bin/agent-session` (see git history before 7676243).

## Manual cases

- A failed `rex split` can't be induced against a real Rex server, so "a panel problem never fails or rolls
  back `new`" is covered only by the missing-agent-panel tests.
- `panel`'s own failures (attach or view of the session failing, the split failing) can't be induced on the private
  server either; tests/lua/test_panel_cmd.lua checks with a stubbed Rex that each says its real error
  (`can't read Rex session '<label>': …`, `rex split failed: …`) and that "no Agent tab" is kept for a session
  that really has none.
- The app switch (`show_in_app`) needs a connected Rex app; it is unit-tested with a stubbed exec only.
