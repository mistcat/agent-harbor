# Per-project config and hooks

Everything here is optional. It shapes what [`agent-session`](agent-session.md) does in one repo.

## Files

Everything is optional, in `<repo root>/.agent-session/`:

| File | Purpose |
| --- | --- |
| `config` | Plain `KEY=value` lines (never executed; unknown keys warn). The keys are in the table below. |
| `agent-rules.md` | Bullets inserted into every agent's preamble (live-write rules, the project's test commands). `{{KEY}}` is replaced by a value setup saved |
| `brief-rules.md` | The same for `new --brief`, inserted into the brief preamble |
| `controller-rules.md` | Text added to the controller's prompt |
| `setup`, `teardown`, `server` | Hooks, see below. They need a local opt-in |

Config keys. A value with no default listed behaves as if the key were absent.

| Key | Meaning | Default |
| --- | --- | --- |
| `PREFIX` | Prefix of every session label (`<prefix><name>`). Lowercase letters, digits, dashes, starting with a letter or digit, at most 21 characters. May be empty (`PREFIX=`) for bare labels, which then requires `CONTROLLER_LABEL` (`config: CONTROLLER_LABEL is required when PREFIX is empty`). Bare labels are global in Rex, so with `PREFIX=` sessions are found by their saved IDs only, never by label. The state directory (`<state dir>` in [agent-session.md](agent-session.md#the-inbox)) is the prefix without its trailing dash, or the repo directory's name when the prefix is empty | `<repo dir>-` |
| `CONTROLLER_LABEL` | The controller session's label. Same rules as an agent name: lowercase letters, digits and dashes, starting with a letter or digit. Required when `PREFIX` is empty | `<prefix>controller` |
| `COPY_FILES` | Space-separated git-ignored files copied into each new worktree. Relative paths, no `..`. An entry that is a directory (or ends in `/`) is copied whole, modes kept | `.env` |
| `INBOX` | Inbox directory. Relative means relative to the main checkout, no `..`; absolute is allowed. `AGENT_SESSION_INBOX` still wins | `${XDG_STATE_HOME:-~/.local/state}/agent-session/<state dir>/inbox`, e.g. `agent-session/repo/inbox` for `PREFIX=repo-` |
| `PRACTICE_DOC` | The controller's practice doc, relative path | `ai-ops/local-config/agent-sessions.md` if present, else the shipped doc |
| `CONTROLLER_MODEL`, `ADVISOR_MODEL` | Models for the controller and its advisor (`AGENT_SESSION_CONTROLLER_MODEL` / `AGENT_SESSION_ADVISOR_MODEL` and the `--model` / `--advisor` flags override) | `opus`, `fable` |
| `AGENT_MODEL`, `AGENT_ADVISOR` | Default models for each agent `new` opens and its advisor (`AGENT_SESSION_AGENT_MODEL` / `AGENT_SESSION_AGENT_ADVISOR` override, and `new --model` / `--advisor` beat both). Each stands alone: one left unset (or empty) leaves that model to Claude Code, and so does an override set but empty. The controller never uses them | none: Claude Code's own |
| `PANEL` | `0` or `1`: open `agent-panel` beside Claude | `1` |
| `PANEL_ARGS` | Extra words for `agent-panel` (a leading `~/` is expanded) | none |
| `TESTS_TAB` | `0` or `1`: open a Tests tab with every agent, a shell in that agent's worktree. It is most useful with worktrees, since it opens there with setup's values in its environment, so nobody has to find the directory and open a terminal there. Set `TESTS_TAB=0` to skip it. `--server` opens its Server tab either way | `1` |
| `COLLAPSE_AGENTS` | `0` or `1`: collapse each new agent's session in the Rex app's sidebar (a collapsed session shows no activity dot; the panel's boats show what each agent is doing). Needs the Rex app connected with Remote Control on, and is skipped silently without it. The controller's session is never collapsed | `1` |
| `PUSH` | `never`: the preamble says "Don't push." `task`: "Don't push or open a PR unless the task says to." | `never` |
| `MERGE_TARGET` | `local` or `origin`: what `done` checks merges against (see below), and where `new` starts: with `local` it starts from the local base when that is ahead of `origin/<base>`, with `origin` always from `origin/<base>` | `local` |
| `BRIEF_DIR` | Where a brief writes its report: a relative path in the main checkout, no `..` | `docs/briefs` |
| `LAUNCH_WRAPPER` | Words put before every pane command (Claude, Tests, Shell, Server) and before every hook. A leading `~/` is expanded. The first word is resolved to an absolute path at launch, and `new` dies if it isn't found. Needs the opt-in. A restored agent loses the wrapper, as it loses the Claude profile | none |
| `LS_VALUES` | Extra `ls` columns from setup's values: space-separated `label:KEY` entries, e.g. `port:AGENT_SESSION_PORT` | none |
| `DEPLOY_MODE` | `branch`, `tag` or `manual`: how the queue tells a merged item is deployed. `queue setup` records it, so setup isn't asked again | none (the first `queue` use prints a notice) |
| `DEPLOY_REF` | A local ref (e.g. `production`): a merged item whose landed commit is an ancestor of it is deployed. Letters, digits, `.`, `_`, `/`, `-`, not starting with `-` | none |
| `DEPLOY_TAG_PATTERN` | A tag glob without spaces (e.g. `v*`): a merged item is deployed once a matching tag contains it. With `DEPLOY_REF` too, either one counts | none |
| `MERGE_CHECK` | `git`, `gh` or `manual`: how the queue tells an item is merged. `git` reads ancestry; `gh` also asks GitHub for a merged PR (for squash merges); `manual` asks GitHub nothing: ancestry still counts, and `done` and `queue done` mark the rest | `git` |
| `QUEUE_NUDGE` | `0` or `1`: the panel's nudge when the queue runs low | `1` |
| `QUEUE_LOW` | A whole number: nudge when this many or fewer unstarted items are left while an agent is idle | `1` |
| `QUEUE_SOURCE` | Where the queue's order comes from: `gh-project <owner>/<number> [<field>=<value>]` (a GitHub Project, optionally only the cards whose field has that value) or `roadmap-file <path> ["<heading>"]` (a table under that heading in a Markdown file; relative path, no `..`). Without it, the order is the one `agent-session queue` keeps | none (local) |
| `QUEUE_META` | Extra item details from GitHub, one word per provider: `project:<Field>,<Field>` (fields of the item's Project card) and `pr` (the branch's PR, its review and checks). An unknown provider is an error | none |
| `QUEUE_META_PROJECT` | `<owner>/<number>`: the Project `QUEUE_META=project` reads when `QUEUE_SOURCE` isn't a `gh-project` | none |

`MERGE_TARGET=origin` is for repos whose branches merge through GitHub, where local trunk lags. `done` first runs
`git fetch origin <base>` (even with `--force`; if it fails it says it is using the last-known `origin/<base>`).
Unmerged work is then commits not on the branch's upstream (`@{u}..HEAD`), or on `origin/<base>` when there is no
upstream: it refuses with `<branch> has commits that aren't pushed or merged (use --force to abandon)` and the list.
The branch is deleted only if it is an ancestor of `origin/<base>`; otherwise `done` prints
`== Kept branch <branch> (not merged into origin/<base>)`. With `local`, the checks and messages are the same as
before the key existed.

`examples/crm/.agent-session/` is a worked example, and `examples/hooks/.agent-session/` has sample `setup` and
`teardown` scripts. The base branch is detected from `origin/HEAD`, falling back to `master`.

## Hooks

A repo can run its own commands around an agent's life: `.agent-session/setup` (in `new`, after the git-ignored files
are copied and before the Rex session opens), `.agent-session/teardown` (in `done`, and when `new` fails or is
interrupted after setup started) and `.agent-session/server` (the Server tab, with `new --server`). Typical uses are a
per-agent test database and a dev-server port. Each hook is read from the **main checkout's** `.agent-session/`, never
the worktree's copy, and must be an executable regular file (not a symlink); one that isn't is ignored. Only `new` warns about it; `done` and `controller` skip it silently.

**Opt-in.** Hooks and `LAUNCH_WRAPPER` run repo code, so a repo has to be allowed, per clone:

```bash
git config --local agent-session.runHooks true
```

A clone can't opt itself in. Without it, a repo that has any hook or a wrapper makes `new` refuse before it
creates anything, and `done` refuse too, because skipping teardown would leak what setup made. The message names the
cause: `this repo has .agent-session hooks; allow them with: ...` when there are hooks, and `this repo's
.agent-session/config sets LAUNCH_WRAPPER; allow it with: ...` when there is only a wrapper. `done --force` skips
teardown with a warning. The controller never runs hooks, so `controller` needs the opt-in only when `LAUNCH_WRAPPER`
is set: then it refuses to open a new session, but still switches to an open one. A repo with no hooks and no wrapper
is unaffected.

**What a hook gets.** Your environment, plus `AGENT_SESSION_NAME`, `AGENT_SESSION_ROOT` (the main checkout),
`AGENT_SESSION_WORKTREE`, `AGENT_SESSION_BRANCH` (empty for a brief), `AGENT_SESSION_MODE` (`agent` or `brief`),
`AGENT_SESSION_SERVER` (`1` with `--server`, else `0`) and `AGENT_SESSION_VALUES`. The working directory is the
worktree, and the command runs through `LAUNCH_WRAPPER`. Output is shown as progress. `new` records `mode=` and
`server=` in `<git-dir>/agent-session-launch`, so teardown in `done` gets the same `AGENT_SESSION_MODE` and
`AGENT_SESSION_SERVER` that setup got.

**Values.** `AGENT_SESSION_VALUES` is a file, `<git-dir>/agent-session-values` in the worktree's own git dir, which
`new` creates empty before setup runs. Setup writes `KEY=VALUE` lines to it (`KEY` matches `[A-Z][A-Z0-9_]*`, one-line
value) and may write `ready <label>=<text>` lines. The values are then:

- added to the environment of the Claude, Tests and Server panes;
- substituted for `{{KEY}}` in `agent-rules.md` and `brief-rules.md` (an unknown `{{KEY}}` is left as is, with a warning);
- shown as extra lines in the `Ready.` block (after `branch:`, before `rex:`), from the `ready` lines;
- shown as `ls` columns, with `LS_VALUES`.

Teardown gets each saved value as an environment variable too. Any other line in the file is ignored with a warning.

**Rules for hooks.**

- Values before resources. Write each value to `$AGENT_SESSION_VALUES` before you create the thing it names (write the
  suffix, then create the database). That file is the final one, so a teardown after a setup that failed or was
  interrupted halfway still finds what exists.
- Setup must not prompt or read the terminal (`sudo`, password prompts, `mise trust`). It runs in its own process
  group with no terminal input, and one that waits for input stalls `new`.
- Teardown must be idempotent and cope with missing values. It can run twice (a signal can land during a rollback),
  and after a setup that stopped before writing anything. A non-zero exit from teardown only warns.
- A non-zero exit from setup fails `new` into its normal rollback, which runs teardown.

**Interrupts.** Ctrl-C (SIGINT or SIGTERM) during setup: the launcher stops setup's process group (TERM, then CONT, then
KILL after about 2 seconds), then runs teardown with the saved values, then removes the worktree. A signalled `new`
leaves no half-made worktree behind.

**`server`** is optional: `new --server` opens a third tab, `Server` (kept open, not focused), running
`LAUNCH_WRAPPER /usr/bin/env <values> <root>/.agent-session/server` in the worktree.
