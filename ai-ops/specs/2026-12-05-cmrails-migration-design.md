# Move campaignmonitor-rails onto the shared agent-session

Date: 2026-12-05. Status: approved by Nate (2026-12-05). The values-before-resources contract and the widened marker were added after the builder check and approved too; the marker needs a Fable review after the build (plan Task 12, Step 3b).

Sources: `~/Code/claude_tools/agent-harbor-worktrees/cmrails-inventory.md` (the inventory: every
behaviour of campaignmonitor-rails' own tool against the shared one, with file:line; cited below as
"inventory §n") and `handoff-cmrails-migration.md` beside it. Citation keys (`A:n`, `wt:n`, `cfg:n`, ...)
are the inventory's.

## Intent

campaignmonitor-rails ("cmrails") still runs its own bash `bin/agent-session` and `bin/agent-stop-hook`.
The shared tool (agent-harbor, v0.5.0, Lua through `rex do`) has moved past it: Rex-restore-safe
identity, blocked-agent reports, fleet sounds. cmrails gives up its copy and runs on the shared tool,
so there is one tool to improve and the fleet queue (next project) is built once. The switch should be
uneventful: cmrails keeps its names, its habits and everything its agents rely on.

## Decisions Nate made (2026-12-05)

1. **cmrails keeps its names**: controller label `captains-chair`, inbox `tmp/agent-inbox`, bare agent
   labels (`def-029`, not `campaignmonitor-rails-def-029`). The shared tool gains settings to match.
2. **The 105 unread inbox reports were archived unread** (moved to `tmp/agent-inbox/read/`, 821 there now,
   nothing overwritten). Done; no switch step depends on the inbox any more.
3. **Approach A** (below): extend the shared tool, with per-repo setup/teardown scripts.
4. **Repo-supplied commands need a local opt-in**: `git config --local agent-session.runHooks true`,
   the same pattern as rexclaude's `useProjectScript`. A clone can never opt itself in.
5. **Briefs keep landing where they land today** (`docs/defects/` in cmrails), through a setting. The
   material for this one-time migration (this spec, the plan, the inventory, notes) stays outside the
   cmrails repo, in agent-harbor.

## Verified facts (2026-12-05)

- cmrails is clean on `main` at `f0598313`, with no agent worktrees.
- **A Claude shell in cmrails without `mise exec` gets `/usr/bin/ruby` 2.6.10, not 3.4.13**
  (`.ruby-version` says `ruby-3.4.13`). Checked from this Claude's Bash tool in the cmrails checkout.
  `mise` is activated in `~/.zshrc` (line 28), which only takes effect at an interactive prompt. So
  every pane that runs Rails (Claude, Tests, Server, Shell) needs a launch wrapper. This settles
  inventory §4 "undetermined" item 1.
- cmrails' recorded controller session (`tmp/agent-session-controller-rex-id` = `…6b69bb`) is open, but
  under the label `mullvad-vpn-troubleshoot`. It was reused for unrelated work. **It must not be
  carried over** as the controller.
- `rex.exec` children inherit the caller's environment; only panes start fresh (rex-lua-notes.md:216).
  Panes need env passed as `/usr/bin/env K=V prog` and programs by absolute path (rex-lua-notes.md:160-167).
- Every reader of prefix, state dir, inbox and worktrees goes through `config.lua` or `__ships --json`.
  The inbox follower gets its inbox from the launcher (`bin/agent-session:155-159`), the panel from
  `__ships`. So new settings only need to land in `config.lua`.
- `ai-ops/` is tracked in cmrails (not git-ignored), as is `docs/defects/`.

## Goals

1. cmrails runs on the shared `agent-session`, with every behaviour in inventory §1 either kept, moved
   into a cmrails hook, or knowingly changed (each one is listed in "Disposition" below).
2. The generic pieces cmrails has and the shared tool lacks become available to every repo: `--brief`,
   `--model`/`--advisor`, controller resume, a hardened `done`, merge checks against GitHub, folder
   copying, per-agent values in the agent's instructions.
3. A repo with setup needs (databases, ports, toolchains) can describe them in `.agent-session/`
   scripts, with no change to the shared tool.

## Non-goals

- The fleet queue (Task 2 in the handoff; its own spec on `agent/queue`).
- Changing cmrails' worktree path (`<repo>-worktrees/<name>`), branch names (`agent/<name>`, which the
  CI skip in `.github/workflows/ci.yml:97-100` depends on) or the name rule.
- Moving or rewriting historical records in cmrails (inventory §3 "Historical record").
- Dropping per-worker test databases `<suffix>2..N` (FEAT-074). It's retargeted at the teardown script,
  not done here.

## Anti-goals (failure even if it works)

- Any change to what crm or agent-harbor itself sees, unless that repo opts in through config.
  Command output, preamble text, `ls` format, messages and defaults stay byte-for-byte for a repo whose
  config doesn't use a new key. The one exception is listed under "Changes every repo sees".
- A shared tool that runs a repo's commands without the local opt-in.
- Tests that touch the real Rex server or start a real Claude.
- A switch that strands work: lost reports, a second controller, a leaked test database, a branch
  deleted before its PR merged.

## Approaches considered

- **A. Extend the shared tool, with per-repo setup/teardown scripts (chosen by Nate).** New config keys
  for names, launch wrapper, brief folder and merge check. The generic features go in the Lua.
  cmrails' Rails steps go in `.agent-session/setup` and `teardown`, which print values the shared tool
  uses. The next repo with setup needs is just two scripts.
- **B. A thin cmrails wrapper that does the Rails steps around the shared tool.** Rejected: setup must
  run after the worktree exists and before Rex opens, and teardown before the worktree is removed. A
  wrapper can't get between those steps without duplicating them, which is the drift we're ending.
- **C. Hooks as Lua modules run inside Rex.** Rejected: the Rails steps are all shell commands, Rex
  panes don't inherit PATH, and Lua hooks would be harder for the repo to maintain.
- Adopting an outside tool was not a candidate: the shared tool *is* the adopted solution. This project
  closes its gaps.

## Design

### 1. New config keys (`.agent-session/config`, still text, never executed)

| Key | Meaning | Default (unchanged behaviour) | cmrails value |
|---|---|---|---|
| `PREFIX` | may now be **empty** (`PREFIX=`): bare labels. Then `CONTROLLER_LABEL` is required | `<repo basename>-` | (empty) |
| `CONTROLLER_LABEL` | the controller session's label; required when `PREFIX` is empty | `<prefix>controller` | `captains-chair` |
| `INBOX` | inbox dir; relative = to the main checkout. `AGENT_SESSION_INBOX` still wins | `<state>/inbox` | `tmp/agent-inbox` |
| `LAUNCH_WRAPPER` | words put before every pane command (Claude, Tests, Shell, Server). First word resolved to an absolute path at launch, die if not found. **Needs the opt-in** | none | `mise exec --` |
| `MERGE_TARGET` | `local` or `origin`: what `done` checks merges against (§5) | `local` | `origin` |
| `BRIEF_DIR` | where a brief writes its report: relative path in the main checkout | `docs/briefs` | `docs/defects` |
| `PUSH` | `never`: preamble says "Don't push." `task`: "Don't push or open a PR unless the task says to." | `never` | `task` |
| `PANEL_ARGS` | extra words for `agent-panel` (a leading `~/` is expanded) | none | `--also-repo ~/Code/claude_tools/agent-harbor` |
| `LS_VALUES` | extra `ls` columns from the agent's values (§3): `label:KEY` entries | none | `port:AGENT_SESSION_PORT` |

- Known keys only, same validation style and messages as today (`config.lua:29-63`). Each new key
  validates its value: `MERGE_TARGET`/`PUSH` enumerated, `INBOX`/`BRIEF_DIR` relative without `..`
  (or absolute for `INBOX`), `CONTROLLER_LABEL` matching the agent name rule's character set.
- **State dir name with an empty prefix.** Today it's the prefix minus its dash (`config.lua:105`).
  With `PREFIX=` it would collapse to the shared root. Rule: the prefix minus its dash when the prefix
  isn't empty, else the repo's basename. cmrails' state dir becomes
  `~/.local/state/agent-session/campaignmonitor-rails/` (controller id, conversation id, `blocked/`).
- **Bare labels are global in Rex.** `new` already refuses a name whose label exists (`wt:107-109`).
  Lookup is by saved ID first, and `new` always saves one, so the label fallback in `agent_sid`
  only applies to worktrees with no saved ID. Ruled at the PR #17 review (Ruling A, replacing the
  `done`-only Ruling 19): with an empty `PREFIX` there is **no label fallback anywhere**.
  `agent_sid` returns nothing for a worktree with no saved ID, so `ls` shows it closed, `peek`,
  `panel` and `__ships` find no session, and `done` closes none. `controller_sid` uses the
  recorded ID only. When a session does hold the bare name, `done` warns
  `no saved Rex ID for <name>; not closing session '<label>' (close it by hand if it is this agent's)`
  and carries on with the teardown. A bare `controller` label would be just as global, so
  `config.load` dies with `config: CONTROLLER_LABEL is required when PREFIX is empty`. Tested: a
  foreign session holding a bare agent label or the controller label is never found or touched.

### 2. The opt-in (Nate's decision 4)

- `git -C <root> config --local --get agent-session.runHooks` must be `true` before the shared tool
  runs `.agent-session/setup`, `teardown`, `server`, or applies `LAUNCH_WRAPPER`.
- Without it, if the repo has any of those, `new` refuses before making anything:
  `agent-session: this repo has .agent-session hooks; allow them with: git config --local agent-session.runHooks true`,
  or, when only `LAUNCH_WRAPPER` is set,
  `agent-session: this repo's .agent-session/config sets LAUNCH_WRAPPER; allow it with: git config --local agent-session.runHooks true`.
  `done` refuses the same way, because skipping teardown would leak (a DB, a port); `done --force`
  skips the teardown with a warning that says what was skipped. `controller` never runs hooks, so it
  needs the opt-in only when `LAUNCH_WRAPPER` is set.
- A repo with no hooks and no wrapper is unaffected (crm, agent-harbor).

### 3. Setup and teardown scripts

Files in the **main checkout's** `.agent-session/` (never the worktree's copy: an old `--branch` may
lack them or carry an old version). Each one must be an executable regular file.

**Environment for every hook**: the caller's environment (`rex.exec` children inherit it), plus
`AGENT_SESSION_NAME`, `AGENT_SESSION_ROOT` (main checkout), `AGENT_SESSION_WORKTREE`,
`AGENT_SESSION_BRANCH` (empty for a brief), `AGENT_SESSION_MODE` (`agent` or `brief`),
`AGENT_SESSION_SERVER` (`1` with `--server`, else `0`), and `AGENT_SESSION_VALUES` (a file path, see
below). It runs through `LAUNCH_WRAPPER`, with cwd = the worktree.

**`setup`** runs in `new` after the git-ignored copy and `direnv allow`, before the Rex session opens.
- Non-zero exit fails `new` into the normal rollback (which then runs teardown, see below).
- It may write `KEY=VALUE` lines to `$AGENT_SESSION_VALUES` (KEY `^[A-Z][A-Z0-9_]*$`, one-line value).
  It may also write `ready <label>=<text>` lines, which become extra lines in the `Ready.` block, in
  order, formatted like the existing ones (`"  " .. pad(label .. ":", 11) .. text`).
- `$AGENT_SESSION_VALUES` **is** the final file, in the worktree's own git dir
  (`<gitdir>/agent-session-values`), and the shared tool creates it empty before setup runs. So
  `done`, `ls`, `teardown` and a rollback read the same values, including after a setup that failed or
  was interrupted partway. That's why the port teardown frees is the port setup chose (ROADMAP
  "Later" 2).
- **Contract for setup scripts:** record a value *before* creating the resource it names (write the
  suffix, then create the DB), so a teardown after a partial setup can find what exists. A teardown
  must also cope with values that are missing.
- Its stdout and stderr are shown to the user as progress (`== Running .agent-session/setup` first).

**Values are used in four places:**
- the agent's environment: each `KEY=VALUE` is added to the Claude pane's `/usr/bin/env` list;
- `{{KEY}}` in `agent-rules.md` and `brief-rules.md` is replaced (an unknown `{{X}}` is left as is
  and warned about once);
- the `Ready.` block (`ready` lines);
- `ls` columns (`LS_VALUES`).

**`server`** (optional): with `new --server`, a third tab `Server` (keep-open, not focused) runs
`LAUNCH_WRAPPER /usr/bin/env <values> <root>/.agent-session/server` in the worktree. `--server`
without that script is a usage error. cmrails' script runs `PORT=$AGENT_SESSION_PORT bin/dev -m all=1,jobs=0`.

**`teardown`** runs never fatally (a non-zero exit only warns). Its cwd is the worktree, and it gets
the same env as setup plus each saved value as an env var; `$AGENT_SESSION_VALUES` points at the same
file. It runs:
- in `done`, after the session closes and before processes are stopped and the worktree removed;
- in the Lua rollback (`worktree.lua:19-34`), before the worktree is removed, only if setup started;
- **in the launcher's journal replay** (`bin/agent-session:162-211`) for a signalled `new`: the Lua
  journals that setup started, and the replay runs teardown (with wrapper, env and values) before
  `worktree remove`. A signalled `new` must not leak a test DB. The replay builds teardown in the
  same order as `hooks.command`: wrapper, `/usr/bin/env`, the saved values, the hook env, the hook.
  The journal holds the parts before and after the values slot (`teardown_pre`, `teardown_post`).

### 4. Generic features in the shared Lua

1. **`new --brief`** (A:246-260, 274-276; RM:8): needs a prompt; can't be combined with `--branch` or
   `--server`.
   - It fetches `origin/<base>` and adds a **detached** worktree at it. No branch is made, so rollback
     and `done` delete none.
   - Setup runs with `AGENT_SESSION_MODE=brief`.
   - The brief preamble is a fixed shared text ported from A:218-237, made generic. It covers:
     - the detached, read-only checkout;
     - write only the files its task names under `<root>/<BRIEF_DIR>/` (built that way: no
       `<name>/` subfolder; Task 12's fix);
     - revert experiments so `git status --porcelain` is empty;
     - no commit, push, PR or GitHub comment;
     - report as the last message, and never type into another pane.

     Then come `brief-rules.md` (if present), and then `Task:`.
   - `new`'s branch line reads `none (detached at origin/<base>, read-only brief)`.
   - `done` on a brief skips the merge check and the branch step. It still refuses a detached HEAD
     whose commits would be lost: checked against the local `<base>` with `MERGE_TARGET=local`
     (commits on `origin/<base>`, when it exists, count as kept, since a brief starts there and the
     local base can lag it), or `origin/<base>` with `MERGE_TARGET=origin`. A missing ref refuses
     with `<wt> is detached and <ref> doesn't exist to check it against (use --force to abandon)`.
2. **`--model <m>` / `--advisor <m>`** on `new` (passed to Claude as `--model m` and
   `--settings {"advisorModel":"a"}`, each only when given) and on `controller` (overriding env and
   config). Checked with `check_model`. `controller` now rejects any other `-…` option with usage
   (today such words become prompt text, ctl:14-19).
3. **Controller resume** (A:607-706, AH:15-44):
   - **Launch.** The controller is launched with `AGENT_SESSION_ROLE=controller` and
     `AGENT_SESSION_CONTROLLER_ID_FILE=<state>/controller-claude-id` in its env, and with
     `--session-id <new uuid>` on a fresh start.
   - **Stop hook.** The hook gets the controller role: with that role and no agent identity, it
     writes the hook input's `session_id` (validated `^[a-zA-Z0-9][a-zA-Z0-9-]*$`) atomically to that
     file. It skips this when it has two or more `claude` ancestors (a `claude -p` child). An agent
     identity always wins.
   - **Open means a live Claude.** The session is found (recorded ID, else `CONTROLLER_LABEL` when
     `PREFIX` isn't empty) **and** its Agent window has a block labelled `Claude`
     (`rexids.claude_block_in` in strict mode: a pane the user split in doesn't count; `peek`,
     `panel` and `__ships` keep the legacy first-block fallback). A session that exists but has no
     Claude block counts as not running.
   - **Resume.** In that case Claude is resumed in it: beside the panel in the Agent window, or in a
     new Agent window if that window is gone. It runs `claude --resume <id> [extra words]` and prints
     `Controller wasn't running; resumed conversation <id>.` With no recorded id, or with `--fresh`, a
     new conversation starts instead, and it prints
     `Controller wasn't running; started a new conversation <id>.` A brand-new session keeps
     `Controller ready in Rex session <id> (tabs: Agent, Shell).`
   - **Refusals.** A failed session read dies rather than start a second Claude. A session with no
     Claude block is never treated as the controller unless it is the recorded ID or carries
     `CONTROLLER_LABEL`.
   - **Messages.** "Already open" keeps today's line. Flags or extra words given to an open controller
     get a warning that they were ignored.
4. **Hardened `done`** (A:138-154, 389-414, 417-507; inventory §2 item 1). No step after the checks
   aborts a later one:
   - **Path guard first.** The path must be exactly `<realpath worktrees>/<valid name>`, not a
     symlink, not the root, and listed by `git worktree list` as a linked worktree of this repo.
   - **Made-by-agent-session marker.** The worktree's own git dir must hold a non-empty
     `agent-session-inbox` or `agent-session-rex-id`. `new` writes the inbox file right after
     `git worktree add`, and a failed write rolls `new` back, so a `new` that dies later (even with
     no rollback) leaves a worktree `done --force` can finish. A `.env` ID doesn't count: a `.env`
     can be copied from an agent's worktree, and the git dir can't (Fable's marker review). That
     keeps hand-made `release-*` worktrees (AP:141) out of `ls`, `__ships` and `done`. cmrails'
     old-tool worktrees, which carry their ID only in `.env`, don't qualify; §8 step 0 makes sure
     none is left. A shared-tool worktree whose ID was lost still qualifies. `ls`/`__ships` apply the
     same marker. The refusal names the way out:
     `<name> wasn't made by agent-session; not touching it (remove it with: git worktree remove <path>)`. The Python panel keeps listing every worktree, which is cosmetic and left as is.
   - Then the existing refusals: uncommitted changes, and the merge check from §5.
   - Close the session.
   - **Stop processes.** TERM (never KILL) every process whose cwd is inside the worktree, never
     itself or its ancestors. Wait about 2 s, then name the survivors. A's port half (A:446-458) isn't
     needed: a listener under a worktree process is one of those processes.
   - **Run teardown**, after the processes are stopped (changed 2026-12-05: a `bin/test` still running
     could recreate the databases teardown had just dropped). Still before the worktree is removed,
     since teardown runs with cwd = the worktree.
   - **Remove the worktree.** `git worktree remove --force`, up to 3 tries 1 s apart. Then always
     `prune`. Then a guarded `rm -rf` of a leftover dir that git no longer lists (3 tries). Then prune
     again.
   - **Branch step** (§5). Finally, if the folder still exists, print
     `WARNING: <wt> is still on disk; delete it by hand` and exit 1.
   - Messages follow A's wording (`== Stopped process …`, `still running in …`) where A had them.
5. **`COPY_FILES` folders.** An entry that is a directory in the main checkout (or ends in `/`) is
   copied with `cp -R <src>/. <dst>/`, keeping modes. A missing entry still warns, as today.

### 5. Merge check (`MERGE_TARGET`)

- `local` (default): today's rules and messages, unchanged (`wt:178-183, 199-207`).
- `origin`: `done` first runs `git fetch origin <base>`. On failure it says it is using the last-known
  one.
  - **Unpushed check:** use `@{u}..HEAD` if the branch has an upstream, else `origin/<base>..HEAD`.
    The message is `<branch> has commits that aren't pushed or merged (use --force to abandon):`
    followed by the list.
  - **Branch delete:** only if `merge-base --is-ancestor <branch> origin/<base>`. It prints
    `== Deleted merged branch …` or `== Kept branch … (not merged into origin/<base>)`.

### 6. The cmrails side

New files in cmrails' `.agent-session/` (tracked; the scripts are Rails-specific and belong to the repo):

- `config`: the values in the §1 table.
- **`setup`** (bash) keeps A's steps and messages:
  - It checks that `.env` and `config/master.key` were copied, and fails into rollback if either is
    missing (A treated them as fatal; the shared copy only warns).
  - `bundle check || bundle install --quiet`, then `bin/rails tailwindcss:build`, then
    `npm ci --silent --no-audit --no-fund`.
  - **Port** 3100-3199: taken ports are every sibling worktree's saved `AGENT_SESSION_PORT` plus `lsof`
    listeners. The first free port wins (A:111-120). It is chosen first, as A did (A:268).
  - **Values before resources.** It writes `TEST_DB_SUFFIX` and `AGENT_SESSION_PORT` to
    `$AGENT_SESSION_VALUES`, and appends the same two to the worktree `.env` under the
    `# --- bin/agent-session ---` header (A:293-298). Rails and `bin/test` read them from there
    (`config/database.yml:59-63`, `bin/test:124`). Both happen before any database is created.
  - `TEST_DB_SUFFIX=_<name with - as _>`. It checks the name through Rails against
    `campaignmonitor_rails_test<suffix>` (A:122-124), then runs `db:test:prepare`.
  - Last, it writes `ready test db=…` and `ready port=<port>[ (Server tab running)]`.
- **`teardown`** (bash): runs A's guarded `drop_test_db` (A:126-136), with the suffix derived from
  `AGENT_SESSION_NAME` (the same rule as setup). So it works even when setup died before writing
  anything. A port needs no teardown: freeing it is stopping the worktree's processes, which `done`
  does. FEAT-074 (worker DBs) is not part of this.
- `server`: `exec env PORT="$AGENT_SESSION_PORT" bin/dev -m all=1,jobs=0`.
- **`agent-rules.md`**: A's definition of done (A:203-207), which covers:
  - a failing spec first;
  - `bin/test changed/fast` while working, then `bin/test full` with its last line quoted;
  - `bin/rubocop`, `ruby script/design_lint.rb` and `bin/brakeman --no-pager`;
  - the private test DB;
  - the dev server on port `{{AGENT_SESSION_PORT}}` (`PORT={{AGENT_SESSION_PORT}} bin/dev -m all=1,jobs=0`, no `bin/jobs`);
  - "keep your Rex label".
- `brief-rules.md`: private DB, no dev server or jobs, keep label (A:218-237's project parts).
- `controller-rules.md`: the advisor before merging a PR and before a deploy (A:577-599's extras), and
  `bin/test` for verification.
- `bin/agent-session` becomes a thin wrapper that execs the shared `agent-session` (the crm pattern,
  ROADMAP "Done"). Every `bin/agent-session …` in cmrails' docs keeps working.

### 7. Disposition of every inventory §1 difference

Kept by the shared tool as is (B's behaviour accepted for cmrails):
- usage text, Lua errors, and Rex being required (§1.1);
- `rex:` line format `rex: <sid> (<label>)`. With bare labels that's `(<name>)`. The controller reads
  this as text, not by parsing;
- `Tear down with: agent-session done <name>`;
- `== Copying git-ignored files`;
- `peek` reading the `Claude` block;
- the inbox's B+ behaviour (`--follow` under Monitor);
- the panel built into the layout.

Matched through new settings: names (§1), `--also-repo` (`PANEL_ARGS`), the push line (`PUSH`), the
`ls` port column (`LS_VALUES`), inbox path (`INBOX`), merge check (`MERGE_TARGET`), Tests/Shell/Server
under mise (`LAUNCH_WRAPPER`).

Moved to cmrails' hooks and rules: everything in inventory §1.9.

Changed for cmrails on purpose:
- the copy of `.env`/`master.key` is checked by setup rather than by the copy step;
- `ls` shows `release-*` worktrees no longer (marker rule; A skipped them by `.env`);
- `--model` without a value prints usage.

**Changes every repo sees** (record in `agent-session-lua.md`):
- `controller` rejects unknown `-…` options;
- `done`'s added steps (guard, marker, TERM, retries, WARNING);
- `ls`/`__ships`/`done` skip worktrees without the made-by-agent-session marker (§4.4);
- `controller` resumes instead of saying "already open" when Claude has exited.

### 8. The switch (cmrails)

Order matters. Pushing, merging and installing are Nate's call each time. cmrails changes land as
**two GitHub PRs** (Nate, 2026-12-05), as all its changes do.

0. **Ship gate, checked first:** no agents in flight, no old-tool worktrees left (open or closed),
   and the current release has deployed (RM:7). Changing the teardown or inbox path mid-release is
   risk for no gain. Re-check the worktrees just before PR 2 merges: the old tool stays live until
   then. A survivor is adopted, then removed with the shared `done`:
   `printf '%s\n' "$HOME/Code/campaignmonitor-rails/tmp/agent-inbox" > "$(git -C <wt> rev-parse --absolute-git-dir)/agent-session-inbox"`.
1. **agent-harbor first.** The agent-harbor PR merges. Nate runs `install.sh` from the main checkout
   (never from a worktree).
2. **Housekeeping in cmrails** (no commit):
   - delete `tmp/agent-session-controller-rex-id`, which points at the reused VPN session;
   - delete `tmp/agent-session-controller-claude-id`; that conversation can be resumed by hand with
     `claude --resume a004d398-…` if wanted;
   - `git config --local agent-session.runHooks true`;
   - `git config --local --unset agent-session.useProjectScript`.
3. **PR 1, add `.agent-session/`.** This is inert for the old script, which ignores the folder. Nate
   merges it, and the main checkout pulls it (the hooks run from the main checkout).
   Then a **throwaway agent** run with the shared tool directly
   (`~/.local/bin/agent-session new zz-switch --server --prompt "<check task>"`). Check that:
   - the Tests tab says Ruby 3.4.13 and `bin/test fast` passes;
   - the agent has its own test DB and port, and the Server tab serves on that port;
   - its report lands in `tmp/agent-inbox` (the old project Stop hook still reports at this point,
     using the env the shared tool passes);
   - `done` drops the DB, stops `bin/dev`, removes the worktree and keeps the unmerged branch;
   - a signalled `new` rolls back, DB included.
4. **PR 2, the flip**, all in one PR:
   - replace `bin/agent-session` with the wrapper;
   - delete `bin/agent-stop-hook` and the Stop-hook entry in `.claude/settings.json:78-86`, keeping
     the notification hook;
   - delete `spec/bin/agent_session_spec.rb` and `spec/bin/agent_stop_hook_spec.rb`;
   - update every "Must change" consumer in inventory §3 (`CLAUDE.md:59-63`, `agent-sessions.md`,
     `config/database.yml:59-63` comment, `docs/defects/README.md:20`, FEAT-074 retargeted).
5. **Check PR 2 before it merges.** A second throwaway agent starts on the PR's own branch
   (`agent-session new zz-flip --branch <pr2 branch> --prompt …`). Its worktree carries the flipped
   files, with no project Stop hook, so its report landing in `tmp/agent-inbox` proves the user-level
   hook reports there. A worktree cut from `origin/main` before the merge would still carry the old
   hook, and the shared hook stands down in that case (`bin/agent-stop-hook:57-71`), so the check
   would prove nothing. Then `done zz-flip --force`: the branch is the PR's, and `--branch` never
   deletes it.
6. **Nate merges PR 2**, and the main checkout pulls. Then `rexclaude` in cmrails opens
   `captains-chair` through the shared tool.
   - Branch names and any ledger or release-note entries follow cmrails' practice doc. That's for the
     plan to read, not this spec.
   - A non-`agent/` branch runs the full RSpec CI job (ci.yml:97-100). That's expected, and PR 2's
     deleted `spec/bin/*` must leave it green.

## Testing

- **agent-harbor:** outcome tests first, on a private Rex server only (`tests/rexserver.py`), with
  fakes for `claude`, `agent-panel` and the hook scripts. The fakes record argv and env. The tests
  cover:
  - every new config key, with its default unchanged and its validation messages;
  - the opt-in refusal;
  - hook order, env, values, `{{KEY}}`, `Ready.` lines and `ls` columns;
  - teardown in done, rollback and signal replay;
  - `--brief` and `--server`;
  - `--model`/`--advisor`;
  - controller resume, with the live-Claude check and `--fresh`;
  - the Stop hook's controller role;
  - `done` hardening: the guard, the marker, TERM, the retry path, and the WARNING;
  - `MERGE_TARGET=origin` against a bare "origin" repo;
  - folder copies;
  - crm's golden output unchanged.
- **cmrails:** the hook scripts' logic (suffix rule, port choice, guarded drop name) gets a small spec
  in cmrails, replacing the deleted script specs where they covered that logic. The switch itself is
  checked by the two throwaway agents in §8.

## Builder's discretion

- Module layout, helper names, and how values and journal entries are encoded.
- How `{{KEY}}` substitution and the `Ready.` padding are implemented, as long as output matches §3.
- Process discovery for the TERM step (`lsof` or another read-only way).

## Open for the builder to verify before relying on it

- Whether `rex.exec` has a time limit or buffers output in a way that breaks a minutes-long setup
  (bundle, `npm ci`, `db:test:prepare`). If it does, the launcher runs the hooks in bash instead, with
  Lua handing over the steps through the journal or a second `rex do` phase.
- Whether a Claude launched as `mise exec -- /usr/bin/env … claude` is still resumable by Rex's
  `claude` rule, and what Ruby a restored agent gets. Expected: it loses the wrapper (a known limit, like
  the profile, agent-session-lua.md:91-97). Record what's found.

## Calls made by Claude (check these)

- The main checkout's `.agent-session/` scripts run, never the worktree's copy.
- `done` refuses without the opt-in when the repo has hooks; `--force` skips teardown with a warning.
- The state dir name falls back to the repo basename when `PREFIX` is empty.
- (Nate, 2026-12-05) `BRIEF_DIR` defaults to `docs/briefs` inside the project, unless it is set
  explicitly. A brief report leaves the main checkout's tree dirty until the controller commits or
  moves it.
- The "keep your Rex label" line goes in cmrails' `agent-rules.md`, not the shared preamble (that would
  change crm's preamble).
- The marker rule (saved Rex ID or saved inbox path) replaces A's "has a `.env`" rule for hiding release worktrees.
- The old controller conversation isn't carried over; it can be resumed by hand.
- cmrails' `bin/agent-session` stays as a thin wrapper rather than being deleted, so its docs' commands
  keep working. `useProjectScript` is unset because it's no longer needed.
- The switch is two PRs with a throwaway agent for each, not one (Nate confirmed the shape; the
  pre-merge check of PR 2 via `--branch` is Claude's mechanism).
- The ship gate is a precondition (step 0), not a last step.
- Hand-made worktrees without the marker (e.g. agent-harbor's own `cmrails-migration` and `queue`)
  drop out of `ls`/`__ships`, and `done` refuses them. They get cleaned up by hand.
- `controller` with `LAUNCH_WRAPPER` set and no opt-in refuses the same way `new` does.
- `ready` lines print after `branch:` and before `rex:` in the `Ready.` block.
- The Tests and Server tabs get the agent's values in their env too, not only Claude.
