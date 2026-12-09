DECISION: inbox in bash because `rex do` ends a Lua script instantly on SIGINT/SIGTERM (no `pcall` exit or later line runs, even mid-CPU-loop), so a report claimed by `os.rename` but not yet printed would be lost. (Closed stdout alone would be workable: writing via `io.open("/dev/stdout")` returns an error instead of dying; see section 4.)

# Rex Lua: verified behaviour for the agent-harbor rewrite

This file holds Rex findings and spike results as well as how-to rules. They stay here on purpose, as reference
agents read before Rex work (owner decision 2026-12-08).

Task 5 spike, 2026-12-03, Rex 0.1.0-preview.25 (`rex version`: commit b070aae, api revision 24), every probe
against a **private** server. The Lua is **Lua 5.1** (`_VERSION` = "Lua 5.1", no `jit`): no `<close>`
variables (syntax error); tables don't run `__gc` in 5.1. (`goto` and other 5.2+ features not tested.)

## How the probes were run

A Python harness (start a private server, run `rex do`, stop and `rm -rf` the `/tmp/rx.*` dir), reusing
`tests/rexserver.py`:

```python
# harness.py (scratch dir); python = worktree .venv/bin/python
real = find_rex(); root = tempfile.mkdtemp(prefix="rx.", dir="/tmp"); (root/"init.lua").write_text("")
proc = Popen([real, "server", "run", "--listen", f"{root}/s", "--state-dir", f"{root}/state",
              "--restore=false", "--config", f"{root}/init.lua"], start_new_session=True, ...)
s = RexServer(real, root, proc)          # finally: s.kill_all(); s.stop()  (server stop, killpg, rmtree)
do_argv = [real, "-S", f"{root}/s", "--autostart=false", "do", *args]
run(...) = subprocess.run(do_argv, capture_output=True, text=True, timeout=20)
```

Signals went to `rex do` started with `Popen(..., start_new_session=True)` via `proc.send_signal(sig)`,
with a 10 s `communicate` timeout (none hung). After every run: `ls -d /tmp/rx.*` → no matches, and
`pgrep -fl "sleep 60"` → nothing left.

## 1. Exit codes and error messages

`run(s, "-e", <code>)` → (exit, stdout, stderr):

| Script | Exit | stderr |
| --- | --- | --- |
| `error("x", 0)` | 1 | `Error: x` |
| `error("x")` | 1 | `Error: -e:1: x` (file scripts: `Error: /abs/path/f.lua:6: x`) |
| `error({code=3})` | 1 | `Error: table: 0x…` (tables are not useful as errors) |
| `rex.stop(2)` | 2 | (none) |
| `io.stdout:write("a\n"); rex.stop(2)` | 2 | stdout `a\n`: output before `rex.stop` is kept |
| `rex.stop()` | 0 | |
| `os.exit(3)` | 3 | `os.exit` works too |
| `return nil` | 0 | prints nothing |

A returned value prints as JSON on stdout (`--json` indents it). For plain-text output, write with
`io.stdout:write` and return nothing.

## 2. `require` and `package.path`

`modtest/main.lua` next to `modtest/helper.lua` (`return { hi = function() return "helper-ok" end }`):

```lua
local src = debug.getinfo(1,"S").source
local ok, m = pcall(require, "helper")
return { source = src, package_path = package.path, require_plain = ok and m.hi() or tostring(m) }
```

- `rex do /abs/modtest/main.lua` run from cwd `/tmp`, from the script dir, and as `rex do modtest/main.lua`:
  `require("helper")` works in all three without touching `package.path`. **Rex sets `package.path` to
  `<script dir>/?.lua;<script dir>/?/init.lua` only** (absolute; no system Lua paths).
- `debug.getinfo(1,"S").source` is the bare absolute path, **without** the usual `@` prefix.
- `arg` is nil; use `rex.args`.
- **Symlinks are not resolved.** `linkdir/main.lua -> modtest/main.lua`, run as `rex do linkdir/main.lua`:
  `package.path` is `linkdir/?.lua…` and `require("helper")` fails ("module helper not found"). The
  launcher must hand `rex do` the real path of the script (e.g. a bash launcher that resolves its own
  symlink, then `exec rex do "$real_dir/agent-session.lua"`), or the script must fix `package.path` itself.
- A path without `.lua` is still run as a script when it contains a slash (`rex do /abs/noext` →
  `"noext-ok"`).
- `io.popen`/`os.execute` exist as functions but raise: `io.popen is not available in Rex: use rex.exec{…}`.

## 3. Signals (SIGINT, SIGTERM, SIGHUP)

`sig_sleep.lua` (run as `rex do sig_sleep.lua out=<log>`, signal after 0.7 s):

```lua
local f = assert(io.open(rex.args.out, "a"))
local function log(s) f:write(s, "\n"); f:flush() end
log("start " .. _VERSION .. " jit=" .. tostring(jit and jit.version))
local guard = setmetatable({}, { __gc = function() log("gc finalizer ran") end })
local ok, err = pcall(function()
  local i = 0
  while true do i = i + 1; log("tick " .. i); rex.sleep(0.2) end
end)
log("after pcall ok=" .. tostring(ok) .. " err=" .. tostring(err))
log("end of script")
```

`sig_busy.lua`: same logger, then inside a `pcall` a pure-CPU loop for 2 s (`while os.clock()-t0 < 2.0`),
then `log("busy done")`, `rex.sleep(0.1)`, more logs; signal after 0.5 s.

`sig_on.lua`: `rex.every(0.2, function() log("timer "..n) end)` plus a `rex.on("block_created", …)`,
run with `--all`; signal after 0.7 s.

| Probe | Exit | stderr | Lua run after the signal |
| --- | --- | --- | --- |
| sleep loop, SIGINT | 130 | `Error: interrupted` | none: log ends at `tick 4`; no "after pcall" |
| sleep loop, SIGTERM | **130** (not 143) | `Error: interrupted` | none |
| sleep loop, SIGHUP | killed by the signal (Popen rc -1) | (none) | none |
| busy CPU loop, SIGINT / SIGTERM | 130 | `Error: interrupted` | none: **"busy done" never logged**, so the script is stopped mid-Lua, not at the next `rex.sleep`/API call |
| `rex.on` + `rex.every`, SIGINT / SIGTERM | 130 | `listening: …; Ctrl-C to stop` then `Error: interrupted` | none |
| any of the above with SIGINT and SIGTERM set to SIG_IGN by the parent (`Popen(restore_signals=False, preexec_fn=…SIG_IGN)`) | 130 | `Error: interrupted` | none: an inherited ignore does not protect the script |

There is no signal event to `rex.on` (`events.md` has none), and `pcall` does not catch the stop. Exiting
130 within ~10 ms of the signal in every case: the process exits immediately; no Lua code can finish a
step it is in the middle of.

## 4. Writing to a closed stdout

`pipe.lua` (`rex do pipe.lua out=<log> mode=write|print`): 40 times, inside `pcall`,
`io.stdout:write("line "..i.."\n")` + `io.stdout:flush()` (or `print`), log the returns, `rex.sleep(0.05)`.
The reader: `p = Popen(..., stdout=PIPE, start_new_session=True); p.stdout.readline(); p.stdout.close()`.

- `line 1` reaches the reader at once (0.02 s): stdout is not held back until exit.
- `io.stdout:write` returns `true` (not the file) while the pipe is open.
- **Write 2, to the closed pipe, kills `rex do` with SIGPIPE (rc -13)**, for both `io.stdout:write` and
  `print`. No `nil, err`, no Lua error, nothing logged after line 1. Same with SIGPIPE ignored by the
  parent (`preexec_fn` SIG_IGN, `restore_signals=False`): still rc -13. (Probably the Go runtime rule for writes to fd 1/2; not confirmed in Rex source.)
- **Workaround that does work:** open stdout afresh. `devstdout.lua`: `local out = io.open("/dev/stdout", "w")`
  then `out:write(...)`. After the reader closes, every write returns
  `nil, "write /dev/stdout: broken pipe"`, the process keeps running, and `rex do` exits 0. So closed
  stdout is detectable from Lua this way, but signals (section 3) are not, which is what settles the inbox.

## 5. Sessions, windows, layouts, terminal options (from Lua)

`layout.lua`, run as `rex do layout.lua --json` with no `-s`:

```lua
local SH = "com.superlogical.terminal.shell"
local probe = { "/bin/sh", "-c", 'echo "FOO=[$FOO] PWD=$(pwd)"; sleep 60' }
local function blk(label, cmd, extra) ... return { block = { flavor = SH, label = label, options = o } } end
local s, err = rex.call("session.create", {
  label = "spike-sess",
  initial_windows = { {
    window_label = "agents",
    layout = { split = { direction = "horizontal", ratio = 0.35,
      before = blk("left", probe, { cwd = "/tmp" }),
      after  = blk("right", { "/bin/echo", "bye-keepopen" }, { exit = { on_completion = false } }) } },
  } },
})
local sid = s.session_id
rex.call("session.attach", { session_id = sid })          -- needed, see below
rex.call("session.new_window", { session_id = sid, window_label = "closes", layout = blk("closer", { "/bin/echo", "bye-closes" }) })
-- one window per env spelling: env={FOO=..}, env={"FOO=.."}, environment={..}, envs={..}, and argv
-- { "/usr/bin/env", "FOO=argv_env", "/bin/sh", "-c", ... }
rex.sleep(1.5)
rex.block.call("com.superlogical.terminal", "format", { session_id = sid, block_id = bid, trim = true })
rex.call("session.view", { session_id = sid }); rex.call("session.list_blocks", { session_id = sid })
```

Results:

- **One call creates a labeled session with a labeled window and a 0.35 split.** The result is
  `{session_id, initial_windows = {{window_id, block_ids = {before, after}, revision}}}`; `block_ids` are in
  layout order (before, then after). `session.view` shows session label `spike-sess`, window label
  `agents`, block labels `left`/`right`, and the split as `direction = "horizontal", ratio = 0.35`
  (rects `[0,0,0.35,1]` and `[0.35,0,0.65,1]`).
- **`session.create` does not attach the script.** Every later call on that session
  (`session.new_window`, `rex.block.call`, `session.view`) fails with
  `stream is not attached to session … (status=409 code=conflict)` until
  `rex.call("session.attach", { session_id = sid })`. A script run with `rex do -s <sid>` is already
  attached. A `rex do` without `-s` gets the same 409 (see the last bullet of this section).
- `options.command` (argv list) works; programs run by absolute path.
- `options.cwd = "/tmp"` works (`PWD=/tmp`). Without `cwd` the pane starts in `$HOME`.
- **Keep-open:** `exit = { on_completion = false }` works: the `right` block stays listed after
  `/bin/echo` exits and its screen still reads `bye-keepopen`. Without it, the `closes` window's block is
  gone from `list_blocks` 1.5 s later.
- **`options.env` does not work in any spelling tried**: `env = {FOO=…}`, `env = {"FOO=…"}`,
  `environment = {…}`, `envs = {…}` are all accepted silently and the pane prints `FOO=[]`. Unknown option
  keys are ignored, not rejected. **`/usr/bin/env FOO=… prog` in `command` works** (`FOO=[argv_env]`).
- **Screen text:** `rex.block.call("com.superlogical.terminal", "format", { session_id = sid, block_id = bid, trim = true })`
  returns `{ content = "<screen text>" }` (the key is `content`). `block_id` and `session_id` go in the
  args table.
- **Blocks outlive the script.** `own3.lua`: `session.create` with an initial window running `/bin/sleep 60`
  (no owner), then `session.attach` and `session.new_window` with another (`list_blocks` in the script:
  `owner = <script's client>`), then return. After `rex do` exits,
  `rex do -s <sid> -e 'return rex.session.list_blocks{}'` still lists both, and `owner` is now unset on the
  second. A launcher script can create panes and exit.
- Without `-s`, `rex do -e 'local r, e = rex.call("session.list_blocks", {session_id=…}); return {r=r, e=e}'`
  returns `e = "… stream is not attached to session … (status=409 code=conflict)"` (exit 0).

## 6. Renaming and switching the app to a session

- **Rename:** `rex.session.set_label{ session_id = sid, label = "renamed-sess" }` and
  `rex.call("session.set_label", { session_id = sid, label = "renamed-again" })` both return
  `{revision = n}`; `rex ls --json` then shows label `renamed-again`. (Empty label restores the
  server-chosen name.)
- **Switching the app (`show_in_app`, `bin/agent-session-lib.sh:32-36`):** not verifiable end to end here,
  since the private server has no app client and the real one is off limits. What was verified:
  - `pcall(rex.client.queue, "session.select", { session_id = sid })` in a script run without `-C` raises
    `rex.client.queue: performing "session.select": no client is targeted. Use -C.` So `client.queue`
    needs `rex -C <client> do …`, the same shape as today.
  - `rex.call("client.list", { kinds = { "app" } })` returns `{clients = {}}` on the private server; the
    app is found the same way as today (`info.kind == "app"`, `connection_state == "connected"`).
  - `rex.call("client.perform", { client_id = <unknown>, action = "session.select", args = { session_id = sid } })`
    returns nil + `client … not found (status=404 code=not_found)`; an all-zero UUID gives
    `client_id is required (status=400 code=bad_request)`.
  - **Not answered: how a Lua script should switch the app.** Untested hypothesis: find the app with
    `client.list{kinds={"app"}}`, then `rex.call("client.perform", { client_id = id, action = "session.select", … })`,
    passing the session either as `args = { session_id = sid }` or as the top-level `session_id` field
    (the schema has both). The schema describes `client.perform` as "Ask another client to perform one of its
    actions", which sounds like what `rex -C <client> do session.select` does, but that link is not verified.
    Known-working fallback: today's `rex -C <client> do session.select session_id=<sid>`
    (`bin/agent-session-lib.sh:32-36`), via `rex.exec` or from the bash launcher. Try it once against the
    real app by hand before Task 8 relies on either.

## 7. Small things

- `rex.every(seconds, fn)` exists (timers).
- `rex.exec{"ls","-1",dir}` is the way to list a directory (no `io.popen`, no `lfs`).
- **`rex.exec` children and a signalled `rex do`** (Task 7 probe, `rex.exec{"/bin/sh","-c",…}` running
  `sleep 30`, with the signal sent to `rex do` alone and to its process group, SIGINT and SIGTERM):
  - The children are in `rex do`'s process group.
  - An ordinary child is already gone when `rex do` exits (130), even when only `rex do` was signalled.
    Rex ends the commands it started as it stops.
  - A child that ignores SIGINT/SIGTERM (`trap "" INT TERM`) outlives `rex do`. Rex doesn't SIGKILL.
  - So git and cp, which don't ignore those signals, have exited before the launcher's journal replay
    runs. The replay still retries `git worktree remove` briefly in case a lock is held.
- `rex.exec` children inherit the caller's environment (`FOO=probe rex do -e 'return rex.exec({"/usr/bin/env"}).stdout'`
  shows `FOO=probe`); only panes start with Rex's fresh environment.
- `com.superlogical.terminal.format` without `max_bytes` fails with `too_large` (status 413) on a few MB of
  scrollback. Pass `max_bytes = 983040`, then read the rest with `blob_read` (`id`, `offset`) until `eof`.

## Live smoke in the real Rex app (2026-12-03, Task 10)

`agent-session new smoke1 --prompt …` from the rewrite (worktree `bin/`) in a scratch repo, against the user's
real Rex server and a real Claude Code 2.1.326: session created in 0.4 s; windows `Agent` (Claude block +
`Agents` panel) and `Tests`; `ls` showed it open; `peek` returned the agent's screen. Claude's first-run
"trust this folder" prompt reported as program status `{"state":"blocked","kind":"permission","msg":"trust this folder"}`,
which confirms `kind=permission` for permission-style waits. `done smoke1 --force` closed the session, removed the
worktree and deleted the merged branch. Not exercised: the app switch (`show_in_app`).

## Which block is Claude (one rule for every reader)

`agent_session/claudeblock.lua` (`claudeblock.find(view, saved_id, strict)`), pure and with no `require`. `rexids`
(`claude_block_in`, `agent_block` with `opts.saved`) delegates to it, and `examples/rex/harbor-actions.lua` loads it
with `dofile` from its own checkout. Phase-3 readers (the bash inbox follower, the Python panel) read `claude_block`
from `agent-session __ships --json` rather than re-implement it:

1. In `session.view`, the window whose label is exactly `Agent`.
2. The block ID `new` or `controller` saved in the checkout's own git dir (`agent-session-claude-block`, one line,
   written right after the session opens or Claude is resumed into it), when a block with that ID is in that window.
   It survives the user renaming the block. A saved ID outside the window (a Claude in the Tests tab) never counts.
   `solo` saves none. The palette action passes none: it scans every session and knows no checkout.
3. Else the block labelled `Claude` (`new`, `controller` and `rexclaude --solo` set that label at creation).
4. Else, unless strict, for sessions made before the label: the first block in that window, layers in order and
   blocks in order, whose label isn't `Agents` (the panel).
5. Never the window's `focused_block_id`: once the user clicks into the panel, focus is the panel, which reports
   no program status. Verified on the private server: after `session.focus_block` on the panel, focus-based
   `peek` printed the panel's screen.

Every lookup passes the saved ID: `__ships`, `ships.blocked` (todo), the queue's state read, `peek`, `panel` and the
controller's liveness check. `debug.getinfo(1, "S").source` names the file under an `init.lua` `dofile` too (checked
2026-12-08 on a private server, Rex 1.0.2-preview.2), which is how the action finds its checkout.

## `agent-session __ships --json`: the boundary phase 3 consumes

Hidden subcommand (not in usage; `agent_session/ships.lua`). One JSON object on stdout, exit 0 even when ships
are closed; a config or session-listing error is one `agent-session:` line on stderr and a nonzero exit:

```json
{"state": "<STATE dir>", "inbox": "<inbox>", "worktrees": "<worktrees dir>", "prefix": "<prefix->",
 "ships": [{"name": "controller" | "<agent>", "role": "controller" | "agent", "path": "<checkout>",
            "session_id": "<open session>" | null, "open": true | false, "claude_block": "<block>" | null,
            "status": {"state": …, "kind": …, "msg": …, "updated_at": …, "app": …, "effective_app": …,
                       "title": …, "progress": …, "owner": {"pid": n, "name": "…"} | null} | null,
            "records": [{"id": "<id>" | null, "state": …, … the same keys …}]}]}
```

Every key of `status` and of each record is present, `null` when Rex left it out.

- Controller first, then agents in `ls` order. `session_id` is what `rexids.controller_sid` / `agent_sid`
  return, so it is `null` for a closed ship, never a stale ID. They differ when a saved ID's session has
  closed: `controller_sid` then falls back to the label, `agent_sid` does not (only an agent with no saved ID
  falls back). Task 11 kept this: IDs survive a server restart (see "Restore reproduction").
- **Phase-3 consumers (the bash inbox follower, the Python panel) read ship identity from
  `agent-session __ships --json`; they never re-derive it.** A path-only reader would also get it wrong: a stray
  `AGENT_SESSION_REX_ID=` in the main checkout's `.env` would shadow the controller's git-dir file.
- `claude_block` is the rule above. `status` is that block's root `program_status` record (the one with no
  `id`); Rex returns `msg` already base64-decoded. `records` is every record the block holds, in Rex's order,
  `[]` when there are none (a closed ship too). A session that closes mid-read leaves `claude_block` and
  `status` null instead of failing the snapshot.
- Read-only: lists sessions, reads `session.view` and `program_status`. No create, close, focus or input
  (tests/test_ships.py checks session, block counts and focus are unchanged). It calls
  `session.attach_all` once (`event_scope = "session"`) and then reads every session without attaching to
  each; Rex lists no client for that connection (see "Event stream spike"). When `attach_all` fails (a server
  without it), or a read after it is refused, that session is attached with `session.attach` and read again.
- The controller's ID is also saved by path in the main checkout's git dir (`<git-dir>/agent-session-rex-id`,
  same format as an agent's), besides `$STATE/controller-rex-id`, so a reader knowing only a checkout path finds
  any ship's saved ID with `rexids.saved`'s rule. A failed write there only warns (the session already exists).
  `controller` switching to an open controller writes the copy too (silently, best effort), which heals
  controllers opened before this change.
- For the bash follower calling it each interval: discard its stderr (a group SIGTERM makes `rex do` print
  `Error: interrupted`, see section 3), and write the report (tmp + rename) **before** the dedupe marker, so an
  interrupt costs a duplicate report, not a lost one.

### `--wide` (panel and Rex plan Task 11, 2026-12-08)

`__ships --json --wide` adds two keys to each ship, after `records`; plain `--json` is unchanged byte for byte
(`tests/lua/test_ships.lua` pins it), since the inbox follower reads it:

```json
"tabs": {"tests": {"running": true | false, "exit": n | null} | null,
         "server": {"exit": n | null, "ports": [n, …]} | null} | null,
"values": [{"label": "port", "value": "3001" | null}]
```

`tabs` is null for a closed ship. A tab is the first block of the window labelled `Tests` or `Server`; no such
window, or a failed `process`/`ports` call, makes it null. `running` is `foreground.pid ~= child.pid` (a command
runs in the shell). `exit` is `last_exit.exit_code`, the exit of the tab's own program (the shell). `values` are
`inspect.ls_values`, what `ls` prints; `[]` for the controller.

Data check on a private server (Rex 1.0.2-preview.2, API 37):
- `process` on a running block: `{child, foreground, home}`, each process `{pid, name, …}`, no `last_exit`. On a
  block whose program exited 3 (`exit = { on_completion = false }`): `{home, last_exit = {exit_code = 3, error =
  "exit status 3"}}`, no `child` or `foreground`.
- A Tests shell at its prompt: `child` and `foreground` are the same shell. After `sleep 60` typed into it (the
  `write` call takes `data`, not `text`), `foreground` is `sleep`.
- `ports` on a block running `python -m http.server <port>`: `{status = "ok", ports = [{port, address, protocol,
  first_seen_at, pid}]}`; on an exited block, `status = "unsupported"` with no ports.
- Closing (or killing) a fake Claude's program removes its block, and the session stays open; the Agent window
  goes with it when Claude's block was its only one. `controller.lua` relies on this.
- Timing, six ships (controller and five agents), five runs each: `__ships --json` 0.25 to 0.27 s, `--json --wide`
  0.25 to 0.33 s. Under the 1 s budget, so the panel asks for `--wide` on every read.

## Restore reproduction (Task 11, 2026-12-03, Rex 0.1.0-preview.25)

What an agent made by `new` keeps across a Rex **server restart** (`--restore=true`, persistent state dir), on
a private server only. A fake `claude` stood in for Claude Code; no real Claude ran.

### How it was run

A Python harness (`.venv/bin/python repro.py`, run from the worktree root so it can import `tests.*`):

- `root = mkdtemp(prefix="rx.", dir="/tmp")`; server
  `rex server run --listen <root>/s --state-dir <root>/state --restore=true --config <root>/init.lua`, every client
  `rex -S <root>/s --autostart=false …`; a `rex` shim first on PATH for `agent-session`.
- `init.lua` adds a trust rule for the fake (the built-in `claude` rule was **not** used, see below):
  `rex.set("resume.trust.fakeclaude", { command = { "<root>/fk/claude", "--resume", rex.match.uuid } })`
- The fake `claude` (Python, on PATH as `claude`) appends `{argv, pid, cwd, has_token, env (AGENT_*, CLAUDE_*,
  REX_*, HOME, SHELL, PATH, TERM*)}` to a log, then, when `OSC7577_TOKEN` is set, reports itself the way Rex's
  Claude hook reports for Claude:
  ```python
  body = "pid=%d:time=%d:argv=%s:cwd=%s" % (os.getpid(), int(time.time()),
         ",".join(b64(a) for a in [SELF, "--resume", UUID]), b64(os.getcwd()))
  mac = hashlib.sha256((body + ":" + tok).encode()).hexdigest()
  sys.stdout.write("\x1b]7577;" + body + ":mac=" + mac + "\x1b\\")
  ```
  then sleeps.
- A temp repo like the outcome tests' world; `agent-session new r1 --prompt "do the thing"` with
  `CLAUDE_CONFIG_DIR=<home>/.claude-agent-profile`, `PANEL=0`. So the pane ran, exactly as `new` launches Claude:
  `/usr/bin/env CLAUDE_CONFIG_DIR=… AGENT_SESSION_NAME=r1 AGENT_SESSION_INBOX=… <fake> "<preamble+prompt>"`.
- Before and after: `rex ls --json`, `rex do -s <sid> -e 'return rex.session.view{}'`, per Agent block
  `rex.block.call("com.superlogical.terminal", "program_resume_records", {session_id=…, block_id=…})`, the fake's
  log, the server log, `agent-session ls` and `__ships --json`. Restart = `rex -S <root>/s --autostart=false server stop`, then
  the same `server run` again. Teardown: `rex kill` each session, `server stop`, `pkill -f <fake>`, `rm -rf <root>`.

### Results

- **IDs and labels survive the restart unchanged:** session id, both window ids, both block ids, session label
  `proj-r1`, window labels `Agent`/`Tests`, block label `Claude`. `agent-session ls` showed `r1 … rex open` and
  `__ships` found the same session and `claude_block` after the restart. (server2's log said
  `restored saved sessions … clean_shutdown=false` after a `rex server stop`; this covers that restart path.)
  **So spec decision 7 keeps today's rule**: `agent_sid` trusts the saved ID and does not fall back to the label
  when the saved session is gone; no label fallback was added.
- **A program launched through `/usr/bin/env K=V prog` is resumable:** `env` execs, so the reporter is the pane's
  first process. Before the restart the record was `{"chosen":true,"trusted":true,"rule":"fakeclaude",
  "command":["<fake>","--resume","<uuid>"],"cwd":"<worktree>","owner":{"name":"Python",…}}`; the log then said
  `terminal: not replaying creation options on restore dropped=[command]` and
  `terminal: resuming saved program program=claude rule=fakeclaude`.
- **Resumed argv:** `<fake> --resume <uuid>` only: the prompt and everything else from the first launch is gone,
  so a restored agent is not re-prompted. cwd was the worktree (from the report's `cwd`).
- **Resumed environment: none of the launch env.** `AGENT_SESSION_NAME` and `AGENT_SESSION_INBOX` were absent.
  The resumed program ran under a **login shell of the account** (screen began `Last login: …`): `HOME` was the
  real home (not the server's `HOME`), `PATH` the user's real one (mise, ~/.local/bin, Homebrew), and
  `CLAUDE_CONFIG_DIR` was whatever the real `~/.zshrc` exports (here `~/.claude-personal`), not the
  `.claude-agent-profile` the agent was launched with. The stand-in `.zshrc`/`.profile` written into the server's
  temp `HOME` were not read. In short: **the launch value of `CLAUDE_CONFIG_DIR` is lost; a resumed Claude gets the
  login shell's.** (This run did execute the user's real `~/.zshrc` once, in a private-server pane; harmless, but expect it from any
  restore test that resumes a program.)
- `OSC7577_TOKEN` was present again after the restart (a fresh one), and the resumed fake's own report was
  accepted (`program resume record set … pid=<new pid>`).

### Not verified (needs one manual check with a real Claude)

The built-in `claude` rule was never exercised: the fake's rule names an absolute path and has no `flags`, so Rex
never read the launch command line. Whether Rex trusts the report its hook (`rex __internal session-start --agent
claude`) makes for a Claude started as `/usr/bin/env CLAUDE_CONFIG_DIR=… AGENT_SESSION_NAME=… AGENT_SESSION_INBOX=…
/abs/claude "<prompt>"` is still open. Not tested with the built-in rule on purpose: a resumed pane gets the user's
real PATH, so a restore would start a real Claude.

One-time manual check, in the real Rex app: start an agent with `agent-session new <name> --prompt …`, wait for
Claude's first prompt, then in that agent's Tests tab (or any shell; `-b` takes the Claude block's id from
`agent-session __ships --json`):

```
rex block call -b <claude block id> program_resume_records
```

Expect one record with `"trusted":true`, `"rule":"claude"`, `"command":["claude","--resume","<uuid>"]`. An
`untrusted_reason` (`wrapped`, `launch_unreadable`, `flag_not_listed`, …) means agents are never resumed and the
pane comes back as a shell in the worktree. If trusted, restart the Rex server once and check the agent's Claude
came back in the same conversation and that its next turn end lands in the inbox.

### Why no launcher wrapper carries the config dir (spec decision 3)

- The built-in `claude` rule (`rex config check --json`, `resume_rules[claude]`) rebuilds the command as
  `claude --resume <uuid>` plus the kept flags; its kept flags include `--settings <1 value>`, `--add-dir`,
  `--model`, `--name`, but nothing that sets the config directory.
- `resume-rules.md`: a rule's program name matches only that name, the reporting process must be the program
  the command starts, and a program running under a non-shell parent is `wrapped` (not resumed). A wrapper
  under another name would need its own trust rule in the user's `init.lua` and would have to report the
  Claude session id itself. That is user config this project must not write, and fragile.
- So the launch profile is a documented limit (README, agent-session-lua.md). Name and inbox don't need the env:
  the Stop hook derives them from the worktree (spec decision 4).

## Attach and detach from a script (Task 14 fix probe, 2026-12-03, Rex 0.1.0-preview.25)

Probed on a private server from `rex do -e` (one connection, three sessions A, B, D):

- Before any attach, `session.view` and `session.list_clients` on every session fail with `conflict`.
- **The connection's first `session.attach` (to any one session) makes it a client of every session**:
  `session.list_clients` lists it on A, B and D, and all of them become readable. This differs from the
  docs ("attaching makes the connection's client one of *the* session's clients").
- `session.detach` leaves only the session it names; the others still list the client. Detaching each
  one in turn ends with no session listing it.
- After a detach, `session.view` on that session still works (it isn't re-checked); use
  `session.list_clients` to see who is attached.
- From a config action run with `rex do <action>`, the not-attached error reads
  `stream is not attached to session …` without the `(status=409 code=conflict)` suffix.

So a read-only scan reads every session first, attaches only the ones whose read conflicted, and
detaches exactly those at the end (`examples/rex/harbor-actions.lua`, `M.blocked`).

## rex.exec.start under rex do (Task 1 spike, 2026-12-05)

Private server as in `tests/rexserver.py` (`rex server run --listen /tmp/rx.XXXXXX/s --restore=false`, empty
`init.lua`); client `rex -S <sock> --autostart=false do spike_stream.lua [cmd=...]` under
`Popen(start_new_session=True)`. The script (scratch, not committed) is
`local h = rex.exec.start({"/bin/sh","-c",sh}, {stdout = function(s) io.stdout:write(s); io.stdout:flush() end}); h:wait()`
and prints `done code=N` after the wait. Times are seconds since the Popen.

| Run | Observed |
| --- | --- |
| `sh = "echo one; sleep 2; echo two"` | `one` at 0.02 s, `two` at 2.03 s, `done code=0` at 2.03 s, rc 0. **Streaming works**: `one` arrives ~2.0 s before exit (needs >= 1.5 s). |
| `sh = "echo one; sleep 30; echo two"`, SIGINT to `rex do` at 1.01 s | `one` at 0.05 s; `Error: interrupted` at 1.01 s; rc 130; `rex do` gone at ~1.0 s. Checked with `ps -axo pid,ppid,etime,command` (an exact `sleep 30` match; `pgrep -f` also matches the harness's own shell): 3 s after the signal, **`sleep 30` was still running, ppid 1** (orphaned). Same on a second run. It outlived the private server's stop too, and had to be killed by hand. |

So: **the child is not killed when `rex do` is interrupted.** The docs say Rex stops commands it started when
the script's top level finishes, but SIGINT stops the script (section 3 above) without that cleanup, and
`detach` was not set. Not checked: whether the `/bin/sh -c` wrapper also survives (the `ps` filter only matched `sleep 30`).

Gate branch for Task 4: streaming works (so no buffered "output follows when it finishes" variant), but the
child survives a signal, so Task 4 journals `setup_pid <pid>` and `replay_journal` sends it TERM before
teardown. Untested caveat: `h.pid` is the `sh` wrapper's pid, which may not be the long-running grandchild; consider `exec`ing the hook or signalling the process group, and test it.

Follow-up (Task 4, 2026-12-05): **Rex sends SIGTERM to the process `rex.exec.start` started** when `rex do` is
interrupted (a `/bin/sh` child that trapped TERM logged it; one that ignored INT still died), **but not to that
process's children**: they survive, re-parented to launchd (ppid 1), still in the launcher's process group. So
`setup_pid` plus a `pgrep -P` walk finds nothing after the signal. The child also runs in the caller's
environment and process group, with stdin `/dev/null`. `hooks.lua` therefore starts setup as a background job of
`/bin/bash -c 'set -m; ...'` (its own process group, journalled as `setup_pgid`), and the launcher's replay TERMs
that group as well as walking `setup_pid`. `/bin/sh` won't do for this: dash refuses `set -m` without a tty, and
bash prints a "Done" job notice on stderr unless `set +m` follows the `&`.

Follow-up (2026-12-06): **never use `pgrep`/`pkill` in the launchers.** On this machine `pgrep`/`pkill` on PATH
are Homebrew's procps (`/opt/homebrew/bin`), and on macOS they answer `-P <pid>` with every process on the
machine while any zombie exists (even for a pid that doesn't exist), the zombie listed as its own child. The
replay's recursive `pgrep -P` walk looped on that zombie until bash gave up (~100 s), so Ctrl-C during setup
waited that long before rolling back; had it returned, it would have TERMed every process. The inbox follower's
`pkill -TERM -P` had the same exposure. Both now read one `command -p ps -A -o pid= -o ppid=` snapshot
(the system ps, which reports a zombie's real parent) and walk it in awk with a visited set. `/usr/bin/pgrep` is
fine; the zombies were the panel's finished `afplay` children, reaped only when that sound next plays.

## Versions in play (2026-12-07)

Read from the running server with read-only calls (`rex version`, `rex --autostart=false api call server.version`,
`rex --autostart=false api list`). The server in use and the `rex` on PATH are **1.0.2-preview.1**, API revision 37
(built 2026-12-04). The Mac app was 1.0.1 on the Preview update channel, with auto-update turned off for the live
checks. The private test servers use the same binary (`tests/rexserver.py:24-34`). The panel and Rex plan's
statement that the server is `0.1.0-preview.21` (API 18) is out of date: there is no older binary to test against,
and no server update is needed first.

`ai-ops/local-library/rex-api/` now holds the 2026-12-07 listing. Against the 2026-12-03 one (preview.25, API 24)
nine methods were added and none removed: `server.pairing.{open,confirm,close,reject,remove}`, `com.superlogical.fs`,
`session.transfer_window`, `client.undo_close` and `focus_history.reverse`.

The plan's open questions, answered by presence in the live listing (behavior is still to be checked by the event
stream spike and the live sitting): `session.attach_all` exists, `com.superlogical.terminal.process` and
`com.superlogical.terminal.ports` exist, and the program-status record carries `owner` alongside `app`,
`effective_app`, `kind`, `msg`, `progress`, `state`, `title` and `updated_at`.

## Live check, 2026-12-07 (Task 3 of the panel and Rex plan)

Run on the real server with a real Claude (Opus 5.5 with the Fable advisor) in a throwaway worktree of a scratch
repo, made by `agent-session new` and removed with `done --force`. Rex was only read: `block call program_status`
every 5 seconds, and the event stream for about a minute. Only this one session's events and field names were kept.

**Claude's status record.** `block call program_status` returns `{"records": [...]}`.
- The root record has no `id`. Its fields are `state`, `app`, `effective_app`, `owner` and `updated_at`, plus `msg`
  at times. `app` and `effective_app` are `claude-code`. `owner` is `{pid, name}` with the name `claude`.
- A subagent or a Monitor adds one more record with an `id`, a `title` (for a subagent, the task description) and its
  own `state`. It disappears when that work ends.
- **`state` is `working` while Claude is busy and `done` when the turn is over.** It is never `idle` here.

**What held.** `working` stayed up with no change event through a foreground subagent (23 s) and one foreground tool
call of 100 s. With the turn ended and a Monitor still running, the root stayed `working` (the Monitor's record
present). It went to `done` about 6 seconds after the Monitor ended and Claude had answered. So Rex's `working` can
drive a ship's running state, and `done` means the turn is over.

**No trust prompt** appeared: the folder was already trusted. A first run in an untrusted folder wasn't checked.

**The Stop hook.** It fired at each turn end, including once while Claude was waiting on a background subagent. It
sees `REX_BLOCK`, `REX_BIN_DIR` and `REX_SERVER`. Its stdin JSON keys are `background_tasks`, `cwd`, `effort`,
`hook_event_name`, `last_assistant_message`, `permission_mode`, `prompt_id`, `scratchpad_dir`, `session_crons`,
`session_id`, `stop_hook_active` and `transcript_path`.

**The event stream.** `rex do --all <script>` with handlers for six event names delivered
`terminal.program_status_changed` and `terminal.program_status_removed` for this session, with no `session.attach`.
A changed event's `record` had `app`, `effective_app`, `owner`, `state`, `updated_at` and, when set, `msg`. Session
created, destroyed, renamed and child-exited events weren't triggered while it ran, so they weren't seen.

**Claude Code's own guard.** A standalone `sleep 90` in a Bash call was blocked by Claude Code, which suggests a
Monitor or a background run. A long foreground wait needs a different command (a script that sleeps).

## Event stream spike (2026-12-07, panel and Rex plan Task 2)

Private server only (`rex server run` as `tests/rexserver.py` starts it), never the server in use. One binary:
`rex 1.0.2-preview.1`, API 37. The `rex` on PATH and the one `find_rex` picks are the same version now, so the
plan's second column is the same run. The harness was a throwaway script in the scratchpad: a stream child
(`rex -S <sock> --autostart=false do --all spike_watch.lua`, read through a pipe), then separate `rex` calls to
create a session whose Claude block prints `state=working`, then `state=blocked:kind=question`, waits, and exits 3,
then rename it, then kill it. A second session made before the stream started was renamed too.

`spike_watch.lua` writes through `io.open("/dev/stdout", "w")` with `rex.json.encode` (it exists in 1.0.2), one
line per event, and a `tick` line from `rex.every(1, …)`. It never calls `session.attach`.

**Events, without any attach:**

| Event | Arrived | `ctx` | Fields on `ev` |
| --- | --- | --- | --- |
| `terminal.program_status_changed` | yes, once per report | `session_id`, `block_id` | `id` (`""` for the root), `reason` (`report`), `record`: `state`, `kind` (blocked only), `msg`, `app`, `effective_app`, `updated_at`, `owner` |
| `terminal.program_status_removed` | yes, when the program exited | `session_id`, `block_id` | `ids` (`[""]`), `reason` (`child_exited`) |
| `terminal.child_exited` | yes | `session_id`, `block_id` | `exit_code` 3, `error` `"exit status 3"` |
| `session_created` | yes | none | `session` (`{session_id, label}`) |
| `session_destroyed` | yes, on `rex kill` | none | `session_id` |
| `session_label_changed` | yes, also for the session made before the stream | `session_id` | `label` |

- `record.owner` is there: `{name, pid}` of the foreground process when the report arrived. Here it was `bash`,
  the block's own script, so `owner.name` is not the program that reports (a fake Claude run by Python would show
  `python3.x`). `app` and `effective_app` were both `claude-code`.
- Every `ev` also carries `type`, `source` and a `payload` copy of its fields. Server events have no
  `ctx.session_id`.
- `rex.every` fires while handlers are registered: about one `tick` a second.
- The stream child is listed by `session.list_clients` on every session, the ones made before it started too.
  Its connection shows as an ordinary `cli` client.

**Reads after `session.attach_all`, from a fresh `rex do -e`:**

- With no attach, `session.view` fails: `stream is not attached to session … (status=409 code=conflict)`.
  `session.set_label` fails the same way.
- `rex.call("session.attach_all", { event_scope = "session" })` returns `{ sessions = … }`. After it,
  `session.view` and the block's `program_status` both work with no `session.attach`.
- `session.list_clients` then lists only the stream child. The `attach_all` connection is not listed, during
  the call or after it.

**Stopping:**

- Reader closes the pipe: the next `tick` write fails, the handler calls `rex.stop(0)`, and the child exits 0
  within 1.2 to 1.7 s.
- SIGTERM: exit 130 at once, `Error: interrupted` on stderr (as section 3).

**Gate (plan Task 2 Step 7), on this binary:**

- Events arrive without attach: Phase 4 as written (no `attach_all` in `watch.lua`).
- Reads after `attach_all` work and leave no client listed: Task 6 builds its Step 5.
- `rex.every` works: Task 14 keeps the heartbeat, and Task 15 keeps its silence rule.
- Not checked here, since it needs the server in use: whether the same holds on an older server. Task 3 checks
  the stream there.

### Re-run on 1.0.2-preview.2 (2026-12-08, before panel and Rex plan Task 14)

The same harness on a private server, binary `1.0.2-preview.2`, API 37 (the real server was still preview.1). No
difference from the table above for anything Tasks 14 and 15 rely on:
- Every event arrived without any attach: `program_status_changed` (working, then blocked with `kind` and the
  decoded `msg`), `program_status_removed` (`ids` `[""]`, `reason` `child_exited`), `child_exited` (`exit_code`
  3), `session_created`, `session_label_changed` (for the session made before the stream too) and
  `session_destroyed`. Terminal events' `ctx` has `session_id`, `block_id` and `origin` (`event`); their `ev` has
  `session_id` and `block_id` too.
- Reads after `session.attach_all` work with no `session.attach`; without it, `session.view` fails.
- Reader's pipe closed: exit 0 after 1.3 s. SIGTERM: exit 130 at once.
- `rex.every` fires about once a second.

New:
- `terminal.process_changed` fires (a block's foreground process changed) and carries `foreground` (`pid`, `name`,
  `path`, …). `terminal.ports_changed` wasn't triggered.
- **Stopping the server ends the stream at once:** exit 4, `Error: server went away: …` on stderr. So a Rex restart
  shows to the panel as the child exiting, not as silence.
- A `rex do` script that returns a table holding functions fails after its top level ends ("cannot encode Lua
  function as JSON") and stops. A long-running script (watch.lua) must return nothing when run by `rex do`.
- `rex rename -s <sid> <label>` is a usage error on this CLI; `session.set_label` from `rex do -s <sid>` works.

## Detached children, exec timeout and stdin (fleet queue Task 1, 2026-12-06)

Run on 2026-12-07 (the plan's heading keeps its own date). A private server only, started as `tests/rexserver.py`
does (`rex server run --listen /tmp/rx.XXXXXX/s --restore=false`, empty `init.lua`), driven through a shim
`rex -S <sock> --autostart=false`. Rex **1.0.2-preview.1**, API revision 37 (`rex version`). The scratch scripts
(`spike.py`, `spike_detach.lua`, `spike_timeout.lua`, `spike_stdin.lua`, `spike_args.lua`) were not committed.
`spike.py` calls the shim through `agent_panel.rexstatus.run_bounded` (stdout pipe, new session), as the panel does.

**`rex.args` is a map.** `rex do x.lua mode=job out=/p` gives `rex.args.mode == "job"` and `rex.args.out == "/p"`,
not a list of `k=v` strings.

Detach probes. The child is `/bin/sh -c "sleep N; echo done > <out>"`; the script starts it and calls `os.exit(0)`.
- `option`: `rex.exec.start({...}, { detach = true, stdout = false, stderr = false })`.
- `job`: `rex.exec({ "/bin/bash", "-c", 'set -m; "$@" </dev/null >/dev/null 2>&1 & set +m', "queue-refresh", ... })`.

| Run | option | job |
| --- | --- | --- |
| plain (child sleeps 3 s) | rc 0 in 0.04 s; no `out` yet; `out` appears | rc 0 in 0.04 s; no `out` yet; `out` appears |
| the child also prints to stdout and stderr | rc 0 in 0.06 s; `out` appears | rc 0 in 0.08 s; `out` appears |
| the script sleeps 10 s after starting a 7 s child, so `run_bounded(timeout=5)` kills the whole group | killed at 5.0 s; no `out` yet; `out` appears at ~7 s | killed at 5.0 s; no `out` yet; `out` appears at ~7 s |

So both modes pass: the read is not held open by the child's pipes, and the child outlives both a normal
`os.exit` and a TERM/KILL of the caller's process group. (A first version of the third run used a 3 s child,
which finished before the 5 s kill and so proved nothing; it was rerun with 7 s.) No spike process was left
afterwards (`ps -A`).

Timeout probe: `rex.exec({ "/bin/sleep", "30" }, { timeout = 1 })` returned `ok=false timed_out=true code=-1
signal=SIGTERM` after 1 s (the whole `rex do` took 2.05 s). The fallback also works: `h:wait(1)` on a started
`sleep 30` returns `nil, "timeout"`, and `h:kill()` then `h:wait(4)` gives `code=-1 signal=SIGTERM`.

Stdin probe: under a pty, `rex do spike_stdin.lua` (`print(io.read("*l"))`) printed `read: yes` after `yes\n` was
written. With stdin `/dev/null` it printed `read: nil` and returned in 0.04 s.

**Gate answers:**
- `DETACH = "job"`. Both passed; the plan prefers `job` (its own process group, no reliance on a newer Rex).
- `EXEC_TIMEOUT = true`. Task 9's `bounded` can use `rex.exec`'s `timeout` and read `timed_out`
  (`util.run` drops `timed_out` today: Task 9 passes it through).
- `LUA_STDIN = true`. Task 12 can ask its questions from Lua with `io.read`.

Not checked: a refresh started from a Rex pane's environment (the panel's case; the plan's Task 19 step 5), and
whether `detach = true` puts the child in a new session or only a new process group.

## Live check of the panel and Rex work (2026-12-08, plan Task 16)

Run by the controller and Nate on the real server (`1.0.2-preview.1`, API 37), with the feat-1 worktree's `bin/`,
`.venv` and Stop hook in a throwaway repo: a controller and two agents.

Seen to work:
- Two agents at Claude's folder trust prompt, before any transcript: each had a row with `⚑ permission` and
  `trust this folder · waited 2m`, an item in Your turn, a "blocked" line in the ship's log and a flag on its boat.
- A working agent with a background `sleep`: `1 shell still running`, then `checked in 17s ago · +0`.
- The ship's log: one "checked in" per turn end (four turn ends, four lines). An AskUserQuestion showed its question
  and options in the log and in Your turn, and answering cleared both.
- The pin: after `/clear` and one prompt, `agent-session-claude` named the new session and the agent's panel header
  showed its id. (`ctx` stayed near 59k: a fresh session's overhead is about that size, so `ctx` can't show a
  switch.)
- `/exit` in Claude: `Claude exited`, steady, with no flicker. `done`: the row went. A session closed by hand:
  `session closed`.
- The stream: one `rex do --all` child per panel; quitting a panel (ctrl+q) removed its child within 3 s.

Gaps (proposed for the roadmap): a hand-closed session's own panel (and its stream child) ran on for 1 to 3 minutes
at about 7% CPU before exiting; "Claude exited" showed no exit code; the ship's log printed Markdown raw
(`**Red**`); the follower's signal test fails under heavy load.

Not checked: stopping the Rex server (skipped with Nate; the private-server restart test covers it), and whether
the Rex app lists the stream as a client of every session.

**Standing rule: ignore unknown states and fields.** Rex's status protocol and event shapes are young. Every reader
here (`ships.lua`, `watch.lua`, `rexstatus.claude_record`, `RexLive`) skips a state, record key, event or line type
it doesn't know, and never treats one as an error.
