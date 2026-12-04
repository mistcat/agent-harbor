DECISION: inbox in bash because `rex do` ends a Lua script instantly on SIGINT/SIGTERM (no `pcall` exit or later line runs, even mid-CPU-loop), so a report claimed by `os.rename` but not yet printed would be lost. (Closed stdout alone would be workable: writing via `io.open("/dev/stdout")` returns an error instead of dying; see section 4.)

# Rex Lua: verified behaviour for the agent-harbor rewrite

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

`rexids.agent_block(sid)` / `rexids.claude_block_in(view)`, used by `peek`, `panel` and `__ships`. Phase-3
readers (the bash inbox follower, the Python panel) must use this rule, or better, read `claude_block` from
`agent-session __ships --json` rather than re-implement it:

1. In `session.view`, the window whose label is exactly `Agent`.
2. In it, the block labelled `Claude` (`new`, `controller` and `rexclaude --solo` set that label at creation).
3. Else, for sessions made before the label: the first block in that window, layers in order and blocks in
   order, whose label isn't `Agents` (the panel).
4. Never the window's `focused_block_id`: once the user clicks into the panel, focus is the panel, which reports
   no program status. Verified on the private server: after `session.focus_block` on the panel, focus-based
   `peek` printed the panel's screen.


## `agent-session __ships --json`: the boundary phase 3 consumes

Hidden subcommand (not in usage; `agent_session/ships.lua`). One JSON object on stdout, exit 0 even when ships
are closed; a config or session-listing error is one `agent-session:` line on stderr and a nonzero exit:

```json
{"state": "<STATE dir>", "inbox": "<inbox>", "worktrees": "<worktrees dir>", "prefix": "<prefix->",
 "ships": [{"name": "controller" | "<agent>", "role": "controller" | "agent", "path": "<checkout>",
            "session_id": "<open session>" | null, "open": true | false, "claude_block": "<block>" | null,
            "status": {"state": …, "kind": … | null, "msg": … | null, "updated_at": …} | null}]}
```

- Controller first, then agents in `ls` order. `session_id` is what `rexids.controller_sid` / `agent_sid`
  return, so it is `null` for a closed ship, never a stale ID. They differ when a saved ID's session has
  closed: `controller_sid` then falls back to the label, `agent_sid` does not (only an agent with no saved ID
  falls back). Pre-existing; phase 3 Task 11 decides the restore case.
- **Phase-3 consumers (the bash inbox follower, the Python panel) read ship identity from
  `agent-session __ships --json`; they never re-derive it.** A path-only reader would also get it wrong: a stray
  `AGENT_SESSION_REX_ID=` in the main checkout's `.env` would shadow the controller's git-dir file.
- `claude_block` is the rule above. `status` is that block's root `program_status` record (the one with no
  `id`); Rex returns `msg` already base64-decoded. A session that closes mid-read leaves `claude_block` and
  `status` null instead of failing the snapshot.
- Read-only: lists sessions, attaches, reads `session.view` and `program_status`. No create, close, focus or
  input (tests/test_ships.py checks session, block counts and focus are unchanged).
- The controller's ID is also saved by path in the main checkout's git dir (`<git-dir>/agent-session-rex-id`,
  same format as an agent's), besides `$STATE/controller-rex-id`, so a reader knowing only a checkout path finds
  any ship's saved ID with `rexids.saved`'s rule. A failed write there only warns (the session already exists).
  `controller` switching to an open controller writes the copy too (silently, best effort), which heals
  controllers opened before this change.
- For the bash follower calling it each interval: discard its stderr (a group SIGTERM makes `rex do` print
  `Error: interrupted`, see section 3), and write the report (tmp + rename) **before** the dedupe marker, so an
  interrupt costs a duplicate report, not a lost one.
