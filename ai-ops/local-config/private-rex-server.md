# A private Rex server for live checks

How to run a live check (a real Claude, a real follower, a server restart) on a Rex server of its own, so nothing
touches the live server that every session, the controller's included, runs on. Worked out in def-5/def-11 and the
feat-9 live runs. A brief can cite this file instead of spelling the recipe out.

## Why each step exists

- **An agent's shell points at the live server.** `REX_SERVER` is set in every Rex pane. Stopping, restarting or
  restoring that server takes every session with it. Never run `rex server stop|run|start` without a private socket,
  and never point a `rex` command that changes state at the live server.
- **A pane on a server started with `--listen` isn't told where that server is.** It has no `REX_SERVER`, so any
  `rex` in it, a Claude's `SessionStart` hook (`rex __internal session-start`) included, reaches the default socket:
  the live server. The fix is to put `REX_SERVER` in the **server's own environment**: panes inherit it, even the
  ones `agent-session new` makes, which can't be given `--env`.
- **An agent's shell also carries its identity.** `AGENT_SESSION_NAME` and `AGENT_SESSION_INBOX` point at the live
  inbox. A follower or a Stop hook started with them would eat or write the controller's reports. Start everything
  under `env -i` with only what it needs.
- **On macOS the default `--state-dir` is the live server's**, `~/Library/Application Support/rex`, and `--restore`
  defaults to true. Always pass `--state-dir`.
- **A Unix socket path is limited to about 104 bytes**, and a scratchpad path is longer than that. Put the socket in
  a short `/tmp` directory; keep everything else in the scratchpad.
- **Only `rex server run` takes `--listen`**; `rex server start` doesn't.

## The recipe

```sh
SCR=<scratchpad>/rexpriv; mkdir -p $SCR/{state,xdg,inbox,logs}; : > $SCR/init.lua   # an empty config
SOCK="$(mktemp -d /tmp/rxp.XXXX)/s.sock"; echo "$SOCK" > $SCR/sock
```

**1. A wrapper for every private `rex` call (`$SCR/prex`).** It has the socket baked in, clears the live variables,
turns autostart off, refuses every `server` subcommand except `status`, and refuses an empty `-b` (an empty block
falls back to whatever block is focused):

```sh
#!/bin/sh
SOCK='/tmp/rxp.XXXX/s.sock'
case "$1" in server) [ "$2" = status ] || { echo "prex: refusing 'server $2'" >&2; exit 2; } ;; esac
prev=; for a in "$@"; do [ "$prev" = -b ] && [ -z "$a" ] && { echo "prex: empty -b" >&2; exit 2; }; prev=$a; done
[ -S "$SOCK" ] || { echo "prex: no private socket" >&2; exit 2; }
exec env -u REX_SERVER -u REX_BLOCK -u REX_SESSION REX_AUTOSTART=0 <abs path to rex> --autostart=false -S "unix://$SOCK" "$@"
```

**2. A scratch environment (`$SCR/penv`)** for the server and anything run against it:

```sh
#!/bin/sh
exec env -i HOME=$HOME USER=$USER LOGNAME=$USER SHELL=/bin/zsh TERM=xterm-256color LANG=en_US.UTF-8 TMPDIR=$TMPDIR \
  PATH=<the PATH the check needs> \
  REX_SERVER=unix://<socket> REX_AUTOSTART=0 XDG_STATE_HOME=$SCR/xdg AGENT_SESSION_INBOX=$SCR/inbox \
  CLAUDE_CONFIG_DIR=<the profile a probe Claude should use> "$@"
```

Add whatever the check itself needs (`AGENT_HARBOR_BLOCKFEED=<a wrapper running this checkout>`, say).

**3. The server**, in the background, under the scratch environment:

```sh
nohup $SCR/penv <abs path to rex> --autostart=false server run --listen "unix://$SOCK" \
  --state-dir $SCR/rexstate --config $SCR/init.lua --max-sessions 6 > $SCR/logs/server-1.log 2>&1 &
echo $! > $SCR/server.pid
```

**4. Gates.** Abort (kill the server by its PID, report) if any of these fails:
- In a pane made **with no `--env` flags** (`prex new gate --cwd $SCR`; the block ID is
  `.initial_windows[0].block_ids[0]` of `--json`), `env | grep -E '^(REX_|AGENT_SESSION|XDG_STATE|CLAUDE_CONFIG)'`
  shows `REX_SERVER` = the private socket and only scratch paths.
- `rex server status` **run inside that pane** reports the private endpoint.
- For an agent-session check: `__ships --json` from the scratch environment names `state`, `inbox` and `heartbeat`
  all under the scratchpad.

**5. Before and after, on the live side, read only:** `rex ls --json` labels; the newest files of the live inbox; the
live `inbox.heartbeat` pid; no stray files from the check in the live state dir. Compare them at the end.

**6. Stop and clean up.** Stop the server **only** by `kill -TERM $(cat $SCR/server.pid)`, after checking that
`ps -p <pid> -o command=` names the private socket; SIGTERM saves the sessions like `rex server stop` does. A restart
for a restore test is the same `server run` line again with the same `--state-dir`. Then remove the scratch tree and
the socket's `/tmp` directory **by literal paths**, and any transcript folder a probe Claude left under
`<profile>/projects/` (list it first).

## Probe Claudes

- Keep them short: `--model haiku`, one or two prompts. A probe in a new folder first shows the folder-trust dialog,
  which Claude reports as `blocked` (permission, "trust this folder"): a free first block. In current Claude Code the
  default is "No, exit", so accept it with Down, then Enter.
- `--permission-mode manual` makes a Bash call stop at a permission prompt; a profile set to auto mode won't.
  `AskUserQuestion` blocks in any mode (`kind=question`).
- `agent-session new` in a scratch repo needs an `origin` (a local bare repo will do) holding the base branch
  (`master`), and `PANEL=0` and `TESTS_TAB=0` in `.agent-session/config`. Don't start a `controller` there: its panel
  plays sounds.

## Useful reads

- `prex block call -b <block> program_status`: a pane's status records (state, kind, msg, updated_at).
- `prex events -s <session> --json`: status changes arrive as `block_event` with `name: program_status_changed`.
- `prex block call -b <block> program_resume_records`: what a restart would resume.
- `prex block call -b <block> resize '{"columns":100,"rows":30}'`: resize a pane with no client attached.
