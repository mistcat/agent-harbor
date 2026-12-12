# agent-session

Run parallel Claude agents on one repo from any git repo. Each agent gets its own worktree
(`../<repo>-worktrees/<name>`, branch `agent/<name>` off the base branch, origin's default) and Rex session; a
controller session coordinates them.

Every subcommand runs as Lua through `rex do`, so Rex must be running. Only `inbox` is still bash. For where the
Lua differs from the old bash version, see `ai-ops/local-config/agent-session-lua.md`.

```bash
agent-session new <name> [--branch B | --brief] [--server] [--prompt TEXT | --prompt-file FILE] [--model M] [--advisor M]
agent-session done <name> [--force]
agent-session ls
agent-session peek <name> [lines]
agent-session inbox [--wait [--timeout SECONDS] | --follow [--interval SECONDS] | --peek | --count]
agent-session controller [--fresh] [--model M] [--advisor M] [prompt...]
agent-session panel [name] [--restart]
agent-session todo [--json | add LINE [--detail TEXT | --detail-file FILE] [--where TEXT] | done ID]
```

## Where `new` starts

`new` fetches `origin/<base>` first and fails if it can't. It then branches from the local `<base>` when that is
strictly ahead of `origin/<base>`: the controller merges agent branches locally and pushes later, so origin often
lags. When the local base is behind, has diverged, is equal or doesn't exist, `new` branches from `origin/<base>`, so
a stale checkout never wins. With `MERGE_TARGET=origin` (branches merge through PRs) it always uses `origin/<base>`.
`new --brief` follows the same rule. `new` prints which one it used, for example
`== Starting from master (3 commits ahead of origin/master)` or `== Starting from origin/master`. It checks out the
commit it measured, so a tag named like the base can't take its place. `--branch B`
checks out that branch as it is and prints no such line.

## Briefs, models and the panel

`new --brief` makes a read-only analysis session instead of a coding one. It needs `--prompt` or `--prompt-file`
and can't be combined with `--branch` or `--server`. The worktree is a detached checkout of `origin/<base>`, or of the local base when it is ahead
(see [Where `new` starts](#where-new-starts)), with no branch. Its preamble tells the agent to write only the files its task names, under
`<repo>/<BRIEF_DIR>/` (default `docs/briefs`), to revert any experiments so `git status --porcelain` is empty, and not to commit, push, open a PR or
comment on GitHub. Put project rules for briefs in `.agent-session/brief-rules.md`. A brief's report leaves the main
checkout's tree dirty until the controller commits or moves it. `done` on a brief skips the merge check and the
branch step, but refuses a detached HEAD that has commits that would be lost unless you pass `--force` (see [What `done` does](#what-done-does)).

`new --model M` and `--advisor M` start that agent's Claude on that model, with that advisor (`--settings
{"advisorModel":"..."}`); each applies only when given. `--server` needs a `.agent-session/server` script (see
[Hooks](project-config.md#hooks)); without one it prints usage. `controller` takes `--model` and `--advisor` too, which override the
environment and the config, and any other word starting with `-` is a usage error rather than prompt text.

`new` and `controller` also open `agent-panel` in a split beside the Agent tab's Claude, following that
checkout. Turn it off with `AGENT_SESSION_PANEL=0` or `PANEL=0` in `.agent-session/config`; if `agent-panel`
isn't on PATH it is skipped with a note, and a panel problem never fails the command. `agent-session panel`
opens one by hand beside the controller, or beside agent session `<name>`. If that Agent tab already has a panel,
it leaves that panel alone (and doesn't move the focus) instead of opening a second, and closes any extra panels
stacked there; `--restart` replaces it with a new one.

`new` also opens a Tests tab, a shell beside the Agent tab. It is most useful with worktrees, since it opens in that
agent's worktree with setup's values in its environment, so nobody has to find the directory and open a terminal
there. Set `TESTS_TAB=0` in `.agent-session/config` to skip it. `--server` opens its Server tab either way.

`new` collapses each agent's session in the Rex app's sidebar as its last step, so the sidebar stays short. The
panel's boats are the better guide to what each agent is doing. A collapsed session shows no activity dot in the
sidebar. This needs the Rex app connected with Remote Control turned on in its settings. Without that, `new` skips
it silently. Every connected app gets it. The controller's session is never collapsed. Set `COLLAPSE_AGENTS=0` in
`.agent-session/config` to leave sessions expanded.

The sidebar hides a collapsed session's activity dot, so a blocked agent unfurls itself. While `inbox --follow` runs,
an agent whose Claude is blocked (a question, a permission prompt, a login) gets its session expanded once, and
collapsed again when it is no longer blocked. The follower only collapses sessions it expanded itself, and an
expand counts only once the app has done it. A failed one is tried again, up to three times per episode, but
not when no app is connected. Rex can't say whether a session is already open in the sidebar. So if you open an
agent's session by hand and that agent then blocks, the follower folds it away again once the block clears. It keeps that
list in memory only. A restarted follower forgets it: a session expanded before the restart stays expanded,
unless the agent is still blocked, which the new follower then handles as its own. It never touches the
controller's session. This also needs the Rex app connected with Remote Control on, and `COLLAPSE_AGENTS=0` turns
it off too.

`controller` records its Rex session's ID beside the inbox (`controller-rex-id`), so `controller` and `panel`
still find the controller after something renames its session; they fall back to the `CONTROLLER_LABEL` label (default
`<prefix>controller`), except with an empty `PREFIX`, where only the recorded ID counts.
Agent sessions work the same way, since Rex renames sessions: `new` saves the agent's Rex session ID as
`AGENT_SESSION_REX_ID` in the worktree's `.env` (creating it when there was none to copy), or, in a repo that
doesn't git-ignore `.env`, in the worktree's own git dir (`agent-session-rex-id`), so the tree stays clean. `done`,
`ls`, `peek` and `panel <name>` look the session up by that ID; a saved session that has closed counts as closed,
whatever now holds its label. Only a worktree with no saved ID falls back to the `<prefix><name>` label, and only when
`PREFIX` isn't empty. A bare label is global in Rex, so it may be another repo's session: with `PREFIX=` and no saved ID,
`ls` shows the agent as closed, `peek` and `panel` find no session, and `done` closes nothing. When a session does hold the
bare name, `done` warns `no saved Rex ID for <name>; not closing session '<name>' (close it by hand if it is this
agent's)` and tears down the rest.

## Reporting back: the Stop hook

Agents report back through a Claude Code Stop hook. `agent-stop-hook` does nothing unless `agent-session`
started the Claude, so wire it once in your user-level Claude settings. At each turn end it also writes two lines,
`session_id=<id>` and `transcript_path=<path>`, to `agent-session-claude` in the checkout's git dir (an agent's or
the controller's), so agent-panel follows that Claude's own transcript. It skips that file for a Claude started
under another Claude, and for a Claude in another block than the one `new` or `controller` saved
(`agent-session-claude-block`), such as a second Claude in the Tests tab:

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "f=\"$HOME/.local/bin/agent-stop-hook\"; [ -x \"$f\" ] || f=\"$(command -v agent-stop-hook)\"; [ -n \"$f\" ] && \"$f\" || true",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

The command names `~/.local/bin` in full because Rex starts pane commands in your login environment, which
doesn't read `~/.zshrc`: if only `~/.zshrc` adds `~/.local/bin` to PATH, the agent's Claude can't find the hook
by name and every report is silently lost. (Adding `~/.local/bin` in `~/.zprofile` also fixes it, and lets
panes find `mise` and the other tools there.)

Agents restored by Rex keep reporting. After a Rex server restart, Rex's resume rule for Claude should bring
an agent's Claude back in the same conversation (`claude --resume <id>`). That depends on Rex trusting the
way `new` launches Claude (through `env`), which hasn't been checked with a real Claude yet; the one-time
check is in `ai-ops/local-config/rex-lua-notes.md` ("Not verified"). When it does resume, it comes back in a fresh login environment: the `AGENT_SESSION_NAME` and
`AGENT_SESSION_INBOX` that `new` launched it with are gone. So `new` also saves the resolved inbox path in the
worktree's git dir (`agent-session-inbox`), and when the env vars are missing the hook takes the name from the
worktree (`<repo>-worktrees/<name>`) and the inbox from that file. It does this only in a worktree `new` made:
one holding a saved Rex ID and a saved inbox. Env vars, when set, still win.
So any Claude you start by hand inside such a worktree (e.g. in its Tests tab) also reports to the inbox as that agent.

One thing a restore can't keep is the Claude profile. A resumed Claude gets the `CLAUDE_CONFIG_DIR` your
login shell sets (e.g. in `~/.zshrc`), not the one the agent was started with; Rex's resume rule for Claude
has no way to carry it. An agent started under another profile comes back under the login shell's, and its
Stop hook only fires if that profile's settings wire `agent-stop-hook`. Wire the hook in every Claude profile
you run agents under.

A project whose `.claude/settings.json` or `.claude/settings.local.json` runs its own copy of the hook from
its `hooks` keeps it: the user-level hook stands down there, so each stop reports once. Only commands under
`hooks` count, and only ones that run a different file: a bare `agent-stop-hook`, `~/.local/bin/agent-stop-hook`
and any path that resolves to the installed hook are the user-level install, not a copy, and a `permissions`
entry or any other mention never counts. So a `bin/agent-stop-hook` that the project's settings don't run,
such as the one in each of this repo's worktrees, changes nothing. Two layouts still report twice per stop:
project settings that run the installed hook (by `~/.local/bin` or by its real path) on top of the user-level
wiring, and a project copy that is only a symlink to the installed hook. Both wire the same hook twice; drop
one of the two wirings.

## The inbox

`<state>` below means `${XDG_STATE_HOME:-~/.local/state}/agent-session/<state dir>`, where `<state dir>` is the prefix without its trailing dash (the repo directory's name for an empty prefix).

Reports land in `${XDG_STATE_HOME:-~/.local/state}/agent-session/<state dir>/inbox` (override with
`AGENT_SESSION_INBOX`); `agent-session inbox` prints and archives them, oldest first, moving each to
`inbox/read/`. To watch them arrive, run `agent-session inbox --follow` once, in the background, for the
whole session: it prints each report as it lands (checking every `--interval` seconds, default 2), prints
nothing while the inbox is empty, and runs until SIGINT or SIGTERM. `agent-session inbox --wait` is the
one-shot form: it blocks until there is a report, prints that batch and exits (exit 2 after `--timeout`
seconds, default 3600). `--follow` and `--wait` can't be combined. `agent-session inbox --peek` prints the
unread reports without archiving them and `--count` prints how many there are; use these for anything that
only checks the inbox, so it never eats a report meant for the controller.

`--follow` also reports agents that are waiting on someone. Whenever an agent's Claude turns `blocked` in Rex
(a question or a permission prompt), the follower writes a report into the inbox whose body is
`blocked (<kind>): <the question or prompt text>`. It reports once per time Claude reports it's
blocked (Rex's `updated_at`): the same record read again isn't reported twice, a new one is, even with the same
question, and a restarted follower doesn't repeat one it already reported (it records the `updated_at` in
`<state>/blocked/<name>`, and removes it when it sees the agent not blocked). The controller's own Claude is
never reported.
These are ordinary report files, so plain `inbox`, `--peek` and `--count` see them too, though only a
running `--follow` writes them. While Rex is down the follower skips this check and never starts Rex.

The controller is told to run its one `inbox --follow` under Claude Code's Monitor tool, which wakes it on
each report. A plain background command wakes Claude only when it exits, and `--follow` never exits. A
monitor expires after 30 minutes at most, so the controller starts it again each time it expires.

`--follow` also writes a heartbeat, so the controller's panel can show whether a follower is running. At the
start of each pass it writes `<state>/inbox.heartbeat`. The file stays in the state dir when `INBOX` or
`AGENT_SESSION_INBOX` moves the inbox, so no heartbeat lands inside a repo. It holds the follower's pid, the time of
the beat in epoch seconds, its `--interval` and the inbox it watches, one `key=value` per line. The panel counts the
follower as watching only when that inbox is the panel's own. The follower writes the file through a temp file and
`mv`. A write that fails changes nothing else the follower does. The file stays after the follower exits. The panel
checks the pid in it and the age of the beat, so a follower killed with `kill -9` reads as stopped too. A follower
killed between the temp file and the `mv` leaves the temp file, and the next follower removes it when it starts.
Older followers wrote `<inbox>.heartbeat` beside the inbox. A follower removes that file, and its temp files, when it
starts, once the follower that wrote them has gone.

A report holds the agent's last message, from the hook input or, failing that, the last assistant text in
its transcript (so a stop that ends on a tool call repeats the last thing the agent said). A stop with no
message at all writes no report. The file keeps the whole message, up to 2,000 lines and 1 MiB. A longer one keeps
what fits and ends with `… N more lines cut: a report keeps the first 2000 lines`, or `… N more bytes cut: a report
keeps the first 1 MiB`. A cut falls between lines, or inside the first line at a character when that line alone is
too long.

`inbox`, `--wait`, `--follow` and `--peek` print a report whole when it fits 80 lines and 16 KiB (counting its
`agent:` and `time:` lines). A longer one prints what fits, cut the same way, then one more line naming the file that
holds all of it: `… N more lines: <path>`, or `… N more bytes: <path>` when the byte limit cut it. The path is the
archived copy in `inbox/read/`, or for `--peek` the unread one.

Read the output with something that keeps reading until the command ends, such as a terminal or
Claude Code's Monitor tool, not `| head`. A report counts as read once it is written to the output: if the
reader has already gone, that write fails, the report goes back to the inbox and the command exits 1. But
reports already accepted by a pipe's buffer when the reader quits are archived unseen.

## What waits on you: `todo`

`agent-session todo` lists what waits on you in this repo. It lists every agent whose Claude is blocked first: its
name, the kind of wait, how long it has waited and its whole question, as Rex has it. Then it lists the controller's
asks, oldest first. Each ask shows its id, its age, its one line, where to answer and its detail. Last come the
agent worktrees to clean up: one that no queue item links or matches (see "Up next and the queue") and that has been
idle for more than 5 days reads `▸ review & delete: deps-gems (idle 6d)`. Idle runs from the newer of its newest
transcript file and, while its session is open, Rex's idle or done record. An agent whose Claude is working, blocked
or in error is never listed. The first line says the list covers this
repo only. `todo --json` prints the same list as JSON, for scripts, with those worktrees under `"stale"` as
`{"name", "idle_s"}`. If they can't be worked out (the queue can't be read, say), `todo` leaves them out and warns
once; it never fails for them.

When Rex can't be read, `todo` says on its second line that blocked agents couldn't be read, never
`nothing waits on you`. Its JSON has `"blocked_read": false` (`true` when the read worked), and it exits 2. A
`todo.json` that can't be parsed makes it exit 1, and its JSON then has `"items_read": false`.

The controller keeps its asks with two more forms:

- `agent-session todo add "approve merge: label-fix" --detail "What it merges and what I recommend" --where "controller chat"`
  adds an ask and prints its id (`t1`, `t2`, and so on). The detail can come from a file instead, with
  `--detail-file`. The line is what the panel shows, so keep it to about 60 characters. The line and `--where`
  are kept to one line each. Bytes that aren't valid UTF-8 become `�`, and a detail longer than 64 KiB is cut,
  with a note saying how long it was.
- `agent-session todo done t1` removes an ask once you have answered it. An unknown id is an error.

The asks live in `todo.json` in the repo's agent-session state directory (`~/.local/state/agent-session/<repo>/`),
never in the repo. Writes go through a temp file and a rename, holding a lock: a `todo.json.lock` directory beside
the file. A write waits up to 5 seconds for another to finish, and clears a lock more than a minute old, which a
write that died left behind. Only one waiter at a time clears a stale lock, and each write removes only its own lock. Ids are never reused.
`add` and `done` refuse in an agent's session: one with `AGENT_SESSION_NAME` set, or one whose checkout is a
worktree in `<repo>-worktrees/` (an agent Rex restored has lost its variables). Only the controller writes asks. A file that can't be parsed is
reported and left as it is, and `add` won't overwrite it. A controller's agent-panel shows the same list in its Your
turn box.

One known limit: a write suspended for longer than a minute (a laptop asleep in the middle of one, say) can lose its
lock to the next write as a stale one. It then saves over that write's change when it wakes.

## Controller resume

Run `agent-session controller` again after the controller's Claude has exited and it resumes
the saved conversation instead of reporting "already open". The controller's Claude runs with
`AGENT_SESSION_ROLE=controller`, and `agent-stop-hook` then writes the current conversation id (it follows a `/clear`)
to `<state>/controller-claude-id` at the end of each turn. "Open" means a live Claude: the session exists and its Agent
tab has a block labelled `Claude`. A pane you split into the Agent tab yourself doesn't count. The cases:

- Session open with a live Claude: switch to it. Extra words or flags you gave are ignored, with a warning.
- Session open but its Claude has exited, and it still carries the controller's label: Claude resumes in it
  (`claude --resume <id> [prompt...]`, beside the panel in the Agent tab, or in a new Agent tab if that is gone) and it
  prints `Controller wasn't running; resumed conversation <id>.`
- The recorded session has been renamed (reused for other work): with a live Claude it is switched to as before; with
  none, it is left alone and a new controller session opens.
- No session at all: a fresh controller starts, with a new conversation. It does not resume the old conversation
  into a new session.
- `--fresh` starts a new conversation when the controller's Claude isn't running. With a live Claude it only switches, and `--fresh` is listed as ignored. With no saved conversation id, a new one starts anyway.
  Either way, a new conversation in a session that was already open prints
  `Controller wasn't running; started a new conversation <id>.` A brand-new session prints
  `Controller ready in Rex session <id> (tabs: Agent, Shell).`

A session that can't be read dies rather than start a second Claude.

## Controller models and practice

The controller runs on Opus with a Fable advisor. Override with `AGENT_SESSION_CONTROLLER_MODEL` and
`AGENT_SESSION_ADVISOR_MODEL`, or set `CONTROLLER_MODEL` / `ADVISOR_MODEL` in the project config. Its standing
practice is [agent_panel/assets/controller-practice.md](../agent_panel/assets/controller-practice.md).

Agents run on Claude Code's own models unless `AGENT_MODEL` / `AGENT_ADVISOR` in the project config, or
`AGENT_SESSION_AGENT_MODEL` / `AGENT_SESSION_AGENT_ADVISOR`, set defaults (the environment wins). `new --model` and
`--advisor` beat both. Each default stands alone, and the controller never uses them. An environment override that is
set but empty (`AGENT_SESSION_AGENT_MODEL=`) means Claude Code's own model, whatever the config says. The overrides are
checked only by `new`, so a bad one never breaks `ls`, `peek`, `done` or `inbox`. The controller's Claude gets them in
its environment, so `AGENT_SESSION_AGENT_MODEL=haiku rexclaude` reaches the agents it starts.

Per-project settings, hooks and the opt-in are in [project-config.md](project-config.md).

## Which worktrees count

Right after `git worktree add`, `new` saves the inbox path in the worktree's own git dir (`agent-session-inbox`), so
even a `new` killed during setup leaves a worktree `done --force` can finish. A worktree whose git dir holds that file or
a saved Rex ID (`agent-session-rex-id`) counts as made by `agent-session`. A `.env` doesn't count, because it can be
copied from an agent's worktree; nothing a user copies reaches the git dir. `ls` lists every worktree of the repo
except the main checkout. Its agents are the ones the panel shows, so the two agree even when git's record of a folder
is stale. The others, from `git worktree list` (a hand-made `release-*` one, say), say `(not managed)` in place of the
Rex column. Those in `../<repo>-worktrees/` sort by name with the agents; any elsewhere follow, by path, and one of
those that `new` made (an agent moved with `git worktree move`) shows its Rex state. A worktree git marks prunable, its
folder gone, isn't listed. `done` leaves the others alone, and on one it says `<name> wasn't made by agent-session; not touching it (remove it with: git worktree remove
<path>)`. `done` also refuses a name whose path isn't
exactly `<worktrees>/<name>`, is a symlink, or isn't a linked worktree of this repo.

## What `done` does

In order, each step surviving the failure of the one before: the checks (uncommitted changes, unmerged or unpushed
commits, a detached HEAD with commits that would be lost; `--force` skips them); closes the Rex session; sends TERM
(never KILL) to every process whose working directory is inside the worktree, then names any survivor after about 2
seconds; runs teardown (after the processes, so a test run still going can't recreate what teardown drops); `git worktree remove --force` (up to 3 tries, 1 second apart); `git worktree prune`; a
guarded `rm -r -f` of a leftover folder git no longer lists; prune again; the branch step (deleted only if merged). If
the folder is still on disk it prints `WARNING: <path> is still on disk; delete it by hand` and exits 1.

A teardown that fails, or can't even be built (say the `LAUNCH_WRAPPER` program is gone from PATH), is only a warning:
`warning: .agent-session/teardown failed: ...`. The removal goes on.

A detached HEAD is checked against the merge target. With `MERGE_TARGET=local` that is the local `<base>`; commits
already on `origin/<base>` (when it exists) count as kept too, since a brief starts there
unless the local base is ahead, and the local base can lag it.
With `MERGE_TARGET=origin` it is `origin/<base>`. When the ref to check against doesn't exist (a repo with no origin and
no local `<base>`), `done` refuses: `<path> is detached and <ref> doesn't exist to check it against (use --force to
abandon)`.

## Up next and the queue

`agent-session queue` keeps what the fleet works on next, in order. The controller's panel shows its top open items
as Up next. The queue never writes to GitHub or to a roadmap file, and never runs `git fetch`.

```text
agent-session queue [--json]                     the list (the panel reads --json)
agent-session queue add "<title>" [--id <id>] [--agent <name>] [--after <id>] [--at <N>]
agent-session queue order <id> <N>               move an item to position N
agent-session queue link <id> <agent>            link an agent by hand
agent-session queue after <id> <other>           id waits for other
agent-session queue done <id> [--deployed]       mark an item done by hand
agent-session queue rm <id>
agent-session queue suggest <add|order|link|after|done> ...   a suggestion, for the user to apply or reject
agent-session queue suggestions                  the suggestions waiting
agent-session queue apply <sid>                  only when the user says yes
agent-session queue reject <sid>
agent-session queue setup [...]                  where the order lives, how a merge and a deploy are told
agent-session queue sync                         read the GitHub Project and PRs now
```

**Linking.** An agent links to an item by its name, whole token by whole token: `feat-23-csv-export` and
`x-feat-23` link to `feat-23`, `feat-230-bulk` doesn't. An id `#23` links to any name with a word followed by `23`.
When two agents match one item, neither is linked, and the list says `feat-23 matches 2 agents; queue link one`.
`queue link` always wins.

**States.** Each item reads, first match wins: `finished` (a roadmap row marked done), `deployed`, `merged`, `done`,
the linked agent's Rex state (`working`, `blocked`, `idle`), `open` or `closed` (its session), `waiting` (an id in its
`after` is not merged yet), `next` (the first unstarted item free to start), else `queued`. Merged means its branch has
commits of its own and they reached the base (`MERGE_TARGET` picks local or `origin/<base>`), or `MERGE_CHECK=gh` found
a merged PR whose head is the branch's tip, or `done` saw it merged. With no items, the list shows each agent
worktree in branch order, with `stacks on` for a branch built on another.

**Sources.** `QUEUE_SOURCE` in `.agent-session/config` moves the order out of the queue (see
[project-config.md](project-config.md)). Then `add`, `order` and `rm` refuse with "this repo's order comes from
...". `link` still works, and with a GitHub Project so do `after` and `done`; they are kept beside the source in the
state directory. A roadmap file holds its own `After` and `Status` columns, so there `after` refuses too and `done`
says to mark the row done in the file.

- `QUEUE_SOURCE=gh-project acme/7 List=Focus`: the non-archived cards of GitHub Project 7 of user `acme` whose
  `List` field is `Focus`, in board order. An issue or PR card's id is `#<number>`, unless its title starts with a
  ticket key such as `FEAT-23`. Reads answer from a cache at once and start one background `gh` read a minute when
  it is due; `queue sync` reads now. A cache more than 2 minutes old is stale.
- `QUEUE_SOURCE=roadmap-file ROADMAP.md`: the first table under the first `Roadmap` heading, read fresh on every call
  in the main checkout (an edit on an agent's branch doesn't count until merged). A third word names another
  heading. Columns match by header name, in any order; only `ID` and `Title` are required:

  | ID | Title | Status | Done in | Epic | After | Description |
  |---|---|---|---|---|---|---|
  | feat-23 | CSV export | | | reports | | Export the report as CSV. |
  | def-41 | Login redirect loop | | | | feat-23 | Signing in from a deep link loops. |

  A row whose Status starts with `done` is finished. A row with no id, a repeated id or a bad id is skipped, and the
  list names it with its line. When a row's branch is merged, the list says `feat-23 merged; mark it done in
  ROADMAP.md`. [examples/ROADMAP.md](../examples/ROADMAP.md) is a starter file.

**Setup.** `queue setup` asks, on a terminal, where the order lives, how a merge is told (`MERGE_CHECK=git`, `gh`
or `manual`) and how a deploy is told (`DEPLOY_REF=production`, `DEPLOY_TAG_PATTERN=v*`, or by hand), then writes
those keys. The controller can pass them as flags instead: `--source "roadmap-file ROADMAP.md"`, `--merge-check gh`,
`--deploy-tag 'v*'`, `--meta "project:Kind pr"`. With a roadmap file that has no table yet, it prints one to paste.
Until setup has run, the first plain `queue` command prints a short notice.

**Nudges.** With `QUEUE_NUDGE=1` (the default), Up next says `Up next is empty while 2 agents are idle` or `Up next
has 1 item left while 1 agent is idle`, then how to feed it. "Left" counts unstarted items; `QUEUE_LOW` (default 1)
sets how few.

**Details from GitHub.** `QUEUE_META=project:Kind pr` adds each item's Project field `Kind` and its branch's PR
(number, state, review, checks) to the list and to `--json`. With `MERGE_CHECK=gh`, a PR merged by squash counts as
merged. These reads share the background `gh` read and its limits: 4 seconds a call, and a branch's PR looked up at
most every 5 minutes. A closed PR whose head is the branch's tip, or a merged PR whose head isn't, is looked up at
most hourly until the branch gets a new commit.

**For scripts.** `queue --json` is version 1: `exists`, `setup_done`, `config`, `source` (with `age`, `stale`,
`error` and the skipped rows under `warnings`), `items` (each with `id`, `title`, `agent`, `matches`, `after`,
`state`, `finished`, `merged`, `deployed`, `epic`, `description`, `meta`, and `inferred` for the worktree rows),
`epics` and `suggestions`. It reads each open agent's Rex state as `__ships` does: through one
`session.attach_all`, attaching to a single session only when that call is missing or Rex refuses a read. It
creates, closes, focuses and types into nothing.

## rexclaude

```bash
rexclaude [prompt...]         # in a git repo: open (or switch to) the agent-session controller
rexclaude --solo [prompt...]  # a normal session "<dir>-solo" in the current directory
```

`rexclaude` is a small launcher: the work runs as Lua through `rex do`, so Rex is required for both forms.

Both run Claude on `AGENT_SESSION_CONTROLLER_MODEL` (default opus) with the advisor on
`AGENT_SESSION_ADVISOR_MODEL` (default fable), under the same `CLAUDE_CONFIG_DIR`, and open `agent-panel` beside
it (`AGENT_SESSION_PANEL=0` skips that). In controller mode the prompt words are appended to the controller's
prompt. Outside a git repo the default is `--solo`, with a note. A solo session that is already open is switched
to instead of duplicated.

**Using a repo's own `agent-session`.** If a repo ships its own `bin/agent-session` (say, one that also sets up a
database per agent), opt that repo in once, in your own checkout:

```bash
git config agent-session.useProjectScript true   # writes to the repo's local .git/config
```

From then on, plain `rexclaude [prompt...]` in that repo prints `rexclaude: using this repo's bin/agent-session`
and runs `<repo>/bin/agent-session controller [prompt...]` instead of the shared script (it errors if that file
isn't an executable regular file). `--solo` is unaffected. The opt-in is read only from local git config on
purpose: `.git/config` is never part of a clone, so a repo you clone can't opt itself in and get its script
run when you type `rexclaude`.
