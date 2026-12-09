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

## Changes every repo sees (cmrails migration, 2026-12-05)

Spec: `ai-ops/specs/2026-12-05-cmrails-migration-design.md`; plan: `ai-ops/plans/2026-12-05-cmrails-migration.md`.
A repo whose `.agent-session/config` uses none of the new keys sees the same output, messages and defaults as
before, except for these (a repo with no hooks, no wrapper and no new keys still gets all of them):

1. **`controller` rejects unknown `-...` options** with usage. Before, such words became prompt text. `--model`,
   `--advisor` (each needs a value) and `--fresh` are the only options.
2. **`done`'s added steps**, for every repo: the path guard (exactly `<worktrees>/<valid name>`, not a symlink, not the
   main checkout, listed by `git worktree list`); the made-by-agent-session marker; TERM (never KILL) to every process
   whose cwd is in the worktree, with survivors named after about 2 s (`== Stopped process ...`, `still running in ...`),
   and only then the repo's teardown hook (so a still-running `bin/test` can't recreate what teardown just dropped;
   `parallel:create` did that to cmrails' `DROP DATABASE ... WITH (FORCE)`. Teardown stays before the removal, since it
   runs with cwd = the worktree);
   `worktree remove --force` up to 3 tries, then always `prune`, a guarded `rm -r -f` of a leftover folder, and prune
   again; the branch step always runs; and `WARNING: <path> is still on disk; delete it by hand` with exit 1 when the
   folder survives. `done` also refuses a **detached HEAD whose commits would be lost** unless `--force`: checked
   against the local `<base>` with `MERGE_TARGET=local` (commits on `origin/<base>`, when it exists, also count as
   kept), or `origin/<base>` with `MERGE_TARGET=origin`. A missing ref is a clean refusal (`<wt> is detached and <ref>
   doesn't exist to check it against (use --force to abandon)`). A teardown that fails or can't be built only warns
   (`warning: .agent-session/teardown failed: <err>`), in `done` and in the rollback.
3. **`ls`, `__ships` and `done` skip or refuse worktrees without the marker.** The marker is a file in the worktree's
   own git dir: the inbox path (`agent-session-inbox`, which `new` writes right after `git worktree add`) or a saved
   Rex ID (`agent-session-rex-id`). A `.env` ID doesn't count, since a `.env` can be copied from an agent's worktree.
   Hand-made worktrees (a `release-*` one) have neither, so `ls` and `__ships` don't list them and `done` says
   `<name> wasn't made by agent-session; not touching it (remove it with: git worktree remove <path>)`. A worktree
   `new` made whose Rex ID was lost, or whose `new` died during setup, still counts through the inbox path. With an
   empty `PREFIX` there is no label fallback anywhere (bare labels are global): a worktree with no saved ID is closed
   to `ls`, `peek`, `panel` and `__ships`, and the controller is found by its recorded ID only. `new` journals only
   the session ID, never the bare label, so a signalled `new`'s replay can't `rex kill` another repo's session. `done` closes no
   session then; if one holds the bare name it warns `no saved Rex ID for <name>; not closing session '<name>' (close
   it by hand if it is this agent's)` and tears down the rest. The Python panel still lists every worktree; that is left as is. Hand-made worktrees such as
   agent-harbor's own `cmrails-migration` drop out of `ls` and are cleaned up by hand.
4. **`controller` resumes instead of saying "already open" when its Claude has exited.** Open now means a live Claude
   (the Agent tab has a block labelled `Claude`; a pane the user split in doesn't count, though `peek`, `panel` and
   `__ships` keep the legacy first-block fallback). It resumes only into a session still labelled as the controller; a renamed session
   with a live Claude is switched to; a renamed session whose Claude exited is left alone and a new controller session
   opens. If the session is gone entirely, the controller starts fresh (a new conversation, not the old one): that is
   an open question for Nate. `--fresh` starts a new conversation when the Claude isn't running (a live one is only switched to). A new
   conversation in an already-open session prints `Controller wasn't running; started a new conversation <id>.`; a new
   session prints `Controller ready in Rex session <id> (tabs: Agent, Shell).` A failed session read dies rather than start a second
   Claude.

Also changed, and visible with the new keys or flags:

- **The usage text.** `new` now reads `agent-session new <name> [--branch <b> | --brief] [--server] [--prompt <text> |
  --prompt-file <path>] [--model <m>] [--advisor <m>]` (was `[--branch <existing-branch>] [--prompt <text> |
  --prompt-file <path>]`), and `controller` reads `agent-session controller [--fresh] [--model <m>] [--advisor <m>]
  [prompt...]` (was `controller [extra prompt...]`). Anything matching the old lines breaks.
- `--server` without a `.agent-session/server` script, `--brief` with `--branch` or `--server`, and `--model` or
  `--advisor` without a value print usage.
- A hook that isn't an executable regular file is ignored (`new` warns; `done` and `controller` skip it silently). Hooks and `LAUNCH_WRAPPER` need
  `git config --local agent-session.runHooks true`; without it `new` and `done` refuse (`done --force` skips teardown
  with a warning), and `controller`, which runs no hooks, refuses to open a new session only when `LAUNCH_WRAPPER` is
  set. The message names the cause: `this repo has .agent-session hooks; allow them with: ...`, or with only a wrapper
  `this repo's .agent-session/config sets LAUNCH_WRAPPER; allow it with: ...`. A repo with neither is unaffected.
- **Hooks contract.** Setup runs in its own process group with no terminal input, so a hook must not prompt or read the
  terminal (`sudo`, password prompts, `mise trust`): one that does stalls `new`. Teardown must be idempotent and cope
  with missing values, because it can run twice when a signal lands mid-rollback. "Values before resources": setup
  writes each value to `$AGENT_SESSION_VALUES` (the final file, `<git-dir>/agent-session-values`) before it creates
  the thing the value names. `new` records `mode=` and `server=` in `<git-dir>/agent-session-launch`, and `done`'s
  teardown gets the same `AGENT_SESSION_MODE` and `AGENT_SESSION_SERVER` that setup got.
- **Ctrl-C during setup:** the launcher stops setup's process group (TERM, CONT, then KILL after about 2 s), then runs
  teardown, then removes the worktree and any branch `new` made. The journal holds the teardown command in two parts
  (`teardown_pre`: wrapper and `/usr/bin/env`; `teardown_post`: hook env and hook) and the replay puts the saved
  values between them, the same order as `hooks.command`, so a saved value beats one the wrapper exports.
- `MERGE_TARGET=origin` checks merges against GitHub (`origin/<base>`) and runs `git fetch origin <base>` first, even
  under `--force`. A failed fetch prints `(couldn't fetch origin/<base>; using the last-known one)` and carries on.
- `PREFIX=` (empty) is allowed, but then `CONTROLLER_LABEL` is required (`config: CONTROLLER_LABEL is required when
  PREFIX is empty`). The state directory is then named after the repo directory instead of the prefix.
- `COPY_FILES` entries that are directories are copied whole with `cp -R <src>/. <dst>/`.

**Task 1 outcome (rex.exec.start under rex do).** `rex.exec.start` streams output while it waits (output arrived ~2 s
before the command exited), so a minutes-long setup shows progress. But its child **survives a SIGINT to `rex do`**:
Rex TERMs only the process it started, not that process's children, which are re-parented to launchd. That is why setup
runs under a job-control shell in its own process group, why the launcher's journal records `setup_pid` and
`setup_pgid`, and why the launcher, not the Lua, stops setup and runs teardown on a signalled `new`. Details in
`rex-lua-notes.md` ("rex.exec.start under rex do").

**Not verified.** Whether a Claude launched as `mise exec -- /usr/bin/env ... claude` is resumable by Rex's `claude`
rule, and what Ruby a restored agent gets. Expected: a restored agent loses the wrapper, as it loses the Claude profile.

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

## Blocked episodes

- **Rule: one report per time Claude reports it's blocked, i.e. Rex's `updated_at`.** The follower keeps
  `<state>/blocked/<name>` (the reported record's `updated_at`, one line); a different `updated_at` is a new
  episode, the same one is not. The marker is removed when a pass sees the agent not blocked (or closed or gone).
  A failed `__ships` call or parse changes nothing. FleetCalls keeps the same `updated_at` in memory per ship; a
  non-blocked snapshot ends the episode. A stale `<name>.key` from an earlier scheme is deleted when seen.
- **The (kind, msg) rule was tried and reverted.** The final review (I1) feared Rex moves `updated_at` whenever
  Claude re-sends an identical `blocked` status, so it keyed episodes on (kind, msg) plus a `.key` file. A live
  check with a real Claude showed it never re-sends its blocked status while waiting: `updated_at` stayed fixed
  for 60 s. Meanwhile (kind, msg) could miss a real alert when the same question is asked twice quickly. So the
  rule went back to `updated_at`.
- **A failed panel read no longer counts as "not blocked" (PR #16 review).** `RexStatus` used to return None on a
  failed or timed-out `__ships` call, so the ship fell back to its transcript status for that poll: its blocked
  flag flickered off, and FleetCalls took the gap as the episode's end, so the next good read (Rex re-dates the
  record) rang the deep cannon again. Now a failed call keeps the last good result; `statuses()` returns None only
  before the first good read or once the last good one is older than `STALE_S` (60 s, six 10 s backoffs).
  `age(root)` says how old it is. The backoff after a failure is unchanged. Cost: for up to a minute after Rex
  really goes away, a ship that was blocked still shows blocked.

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

## Changes every repo sees (panel and Rex, 2026-12-08)

Plan `ai-ops/plans/2026-12-06-panel-rex-integration.md`, Phases 1 to 4.

**New files in a checkout's own git dir** (an agent's worktree, or the main checkout for the controller):

| File | Written by | Holds |
| --- | --- | --- |
| `agent-session-claude-block` | `new` and `controller` (also on resume), right after the session opens | Claude's block ID, one line. Every Claude-block lookup tries it first (`claudeblock.find`), so a renamed block is still found. `solo` writes none. |
| `agent-session-claude` | `agent-stop-hook`, at every turn end | `session_id=<id>` and `transcript_path=<path>`: the panel follows that transcript while it exists. Skipped for a Claude under another Claude, and for a Claude in another block than the saved one. |

Neither is ever written to `.env` (worktrees copy it). A failed write of the block file only warns.

**`__ships --json`** (the inbox follower's and the panel's read): each ship has `name`, `role`, `path`, `session_id`,
`open`, `claude_block`, `status` (the root record: `state`, `kind`, `msg`, `updated_at`, `app`, `effective_app`,
`title`, `progress`, `owner`, absent values null) and `records` (every record, `id` first, root `id` null). Plain
`--json` is pinned byte for byte by `tests/lua/test_ships.lua`.

**`__ships --json --wide`** (the panel's call) adds, after `records`: `tabs` (`{"tests": {"running", "exit"} | null,
"server": {"exit", "ports": [...]} | null}`, null for a closed ship) and `values` (`LS_VALUES` as `ls` shows them,
`[{"label", "value"}]`). An older launcher rejects `--wide` with its usage, and the panel then asks without it.

**The panel** runs the `agent-session` from its own install before the one on PATH, and one `rex do --all
agent_panel/lua/watch.lua` child per panel (read-only, a listed client of every session while it runs).

## Fleet queue

Built 2026-12-08 (plan `ai-ops/plans/2026-12-06-fleet-queue.md`, design `ai-ops/specs/2026-12-04-fleet-queue-design.md`).

**Files.** Lua: `queue.lua` (commands, files, git and Rex facts), `queue_model.lua` (pure rules: ids, linking,
order, suggestions, derived state), `roadmap.lua` (the roadmap parser), `queue_source.lua` (the detached `gh`
refresh and PR lookups), `queue_setup.lua`. Python: `agent_panel/queuedata.py` (the parsed `--json`, a leaf module),
`agent_panel/upnext.py` (Up next's pure renderers and its row budget), the queue read in `rexstatus.py`.

**State, in `$STATE`** (`<state home>/agent-session/<prefix without its dash>`):

| File | Written by | Holds |
| --- | --- | --- |
| `queue.json` | the write commands only, under `queue.lock` | the user's items, or with a source the overlay (links, marks) |
| `queue-suggestions.json` | `suggest`, `apply`, `reject`, under the same lock | suggestions and `next_sid` |
| `queue-seen.json` | reads, only when it changed | branch tips, whether a branch has work of its own, `merged_at`, card ids |
| `queue-source.json` | the `gh` refresh | the Project's cards, in board order |
| `queue-meta.json` | the `gh` refresh | Project fields and PR lookups |
| `queue-refresh.json` | the `gh` refresh | when it was tried and finished, and its errors |
| `queue-refresh.lock` | the `gh` refresh | held while it runs; stale after 120 s |
| `queue-notice-shown` | the first plain command before setup | the first-use notice's marker |

A read never takes a lock and never rewrites `queue.json`. A roadmap file is read fresh, never cached or written.

**The JSON.** `queue --json` is version 1. The panel reads `version`, `exists`, `setup_done` (still "`DEPLOY_MODE` is
set"), `config.nudge`, `config.low`, `source` (`type`, `name`, `project`, `filter`, `age`, `stale`, `error`) and,
per item, `id`, `title`, `agent`, `matches`, `after`, `state`, `finished`, `merged`, `deployed`, `hidden`, `inferred`,
`epic` and `meta`, plus the length of `suggestions`. Each agent worktree no item links appears as an `inferred` row
whose `agent` is itself: it is not a link, so Up next and `todo` skip inferred rows when they look for links.

**The panel's read.** `RexStatus.read(..., queue=True)` runs `[exe, "queue", "--json"]` last in the Rex refresh, on a
controller's main checkout only, at most every 10 s (`BACKOFF_S` after a failure), bounded at 5 s and 1 MiB. A good
view is kept 60 s. Fleet sets `Snapshot.queue` to it, to `UNREAD` once a read finished with no good view, else None.

**`todo`.** `todo.lua` lists stale off-list worktrees after the asks (`stale_off_list`): it calls `queue.view(cfg)`
and changes nothing in `queue.lua`. A worktree's idle time is the newest `*.jsonl` mtime in its transcript dir and,
for an open session, an idle or done Rex record's time.

**Frozen surfaces this changed** (each approved by the user): the usage gains the `queue` line in all five places;
the panel's header drops whole parts in a set order and carries the coal and stale-source cues while Up next is
hidden; ship labels take any `<letters>-<digits>` ticket id (`phase-2-tests` reads `phase-2`); `agent-session todo`
lists stale worktrees last and its `--json` gains `stale`; the panel's read-only promise is reworded for the queue
read. `done`, `ls`, `__ships`, `new` and `controller` print what they printed.
