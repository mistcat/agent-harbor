"""Each ship's Rex program status, read from `agent-session __ships --json` (spec decision 5). Read-only.

agent-session already finds every ship's Rex session (saved id, label fallback) and its Claude block; the panel
asks it rather than re-deriving any of that. The call never starts a Rex server (AGENT_SESSION_NO_AUTOSTART=1),
is bounded by TIMEOUT_S and runs off the UI thread at most every REFRESH_S on a controller's panel (it plays the
fleet sounds), AGENT_REFRESH_S on a panel beside an agent (one per agent, showing flags only). A failed or timed-out
call keeps the last good result (and its age), so one bad read neither drops a blocked flag nor, for FleetCalls,
ends a blocked episode. Only before the first good read, or once the last good one is older than STALE_S, is the
result None, and the panel then shows exactly what the transcripts say.

The same refresh also reads the inbox follower's heartbeat file (<inbox>.heartbeat, see bin/agent-session-inbox),
found through the read's `inbox` key: the last good read's, so a failed `__ships` call still re-reads it. One small
file, read only, never on the drawing thread, and only for a root whose read asks for it (a controller's main).
The pid in it is checked with signal 0, which sends nothing.

On a controller's panel the refresh also reads the controller's asks, <state>/todo.json (written only by
`agent-session todo`), found through the read's `state` key in the same way. A missing file is an empty list; a file
that can't be read or parsed keeps the last good list.

On a controller's panel the refresh also reads the fleet queue (`agent-session queue --json`, fleet queue Phase B),
last, after the Rex, beat and todo results are stored, so they are never held back by it: at most every
QUEUE_REFRESH_S, bounded at QUEUE_TIMEOUT_S, without autostart. The root stays busy until it ends, so a slow call
delays the next Rex refresh by up to that bound (the user's decision 7). A failed read keeps the last good view
until it is STALE_S old."""
import json
import math
import os
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from agent_panel.queuedata import UpNextView, parse_queue

TIMEOUT_S = 2.0  # one __ships call may take this long
REFRESH_S = 2.0  # how often a controller's panel re-reads the statuses
AGENT_REFRESH_S = 10.0  # how often an agent's panel does
BACKOFF_S = 10.0  # after a failed read (no Rex server, say), wait this long before the next
# How long the last good read stands in for failed ones. Six backoffs: a Rex restart or a few slow reads ride it
# out, while a Rex that has really gone stops flagging ships blocked within a minute.
STALE_S = 60.0
REX_LATE_S = 15.0  # a last good read older than this shows as stale in the panel's header
CLAUDE_STATES = ("idle", "working", "done", "blocked", "error")
CLAUDE_APPS = ("claude-code",)  # a record's effective_app (else app) when it is Claude's
# A record's owner is the terminal's foreground process when the report arrived. It decides only when a record has
# neither app key: the live check (2026-12-07, Rex 1.0.2-preview.1) saw a native install's records owned by a process
# named "claude", but other installs run Claude Code as `node`, or behind a LAUNCH_WRAPPER process.
CLAUDE_OWNER = "claude"
# The follower counts as watching while its pid is alive and its last beat is at most
# min(BEAT_CAP_S, max(BEAT_MIN_S, 5 * interval + BEAT_SLACK_S)) old. A pass beats once, then waits up to
# max(10 s, 3 intervals) on __ships and sleeps one interval, so beats can be 4 intervals (13 s below 3.3 s) apart. The
# slack covers the beat's whole seconds and a panel read up to one back-off old. The cap keeps a huge --interval from
# stretching the window: a follower with an interval over 2 minutes can read as not watching between beats. A beat
# more than BEAT_FUTURE_S ahead of the panel's clock (the clock stepped back) is stale.
BEAT_MIN_S = 30.0
BEAT_SLACK_S = 15.0
BEAT_CAP_S = 600.0
BEAT_FUTURE_S = 5.0
BEAT_MAX_BYTES = 4096
TODO_MAX_BYTES = 1 << 20  # a todo.json past this (its details are free text) is a failed read
QUEUE_TIMEOUT_S = 5.0  # one `queue --json` call may take this long
QUEUE_REFRESH_S = 10.0  # how often a controller's panel re-reads the queue
QUEUE_MAX_BYTES = 1 << 20  # a `queue --json` answer past this is a failed read


def heartbeat_path(inbox) -> Path | None:
    """The follower's heartbeat file for an inbox path: beside it, trailing slashes dropped. None unless absolute."""
    if not isinstance(inbox, str) or not inbox.startswith("/") or not inbox.strip("/"):
        return None
    return Path(inbox.rstrip("/") + ".heartbeat")


def read_bounded(path: Path, limit: int) -> bytes | None:
    """Up to `limit + 1` bytes of a regular file (so a caller can tell one past its limit), or None when it isn't a
    regular file or can't be read. Raises FileNotFoundError when it is missing. Non-blocking: a FIFO left at the path
    must not hang the refresh."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        raise
    except OSError:
        return None
    try:
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return None
            return f.read(limit + 1)
    except OSError:
        return None


def read_heartbeat(path: Path) -> dict | None:
    """{"pid", "at", "interval"} from a heartbeat file, or None when it is missing, unreadable or malformed."""
    try:
        raw = read_bounded(path, BEAT_MAX_BYTES)
    except FileNotFoundError:
        return None
    if raw is None:
        return None
    text = raw[:BEAT_MAX_BYTES].decode("utf-8", "replace")
    fields = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    try:
        beat = {"pid": int(fields["pid"]), "at": float(fields["at"]), "interval": float(fields["interval"])}
    except (KeyError, ValueError):
        return None
    if not (math.isfinite(beat["at"]) and math.isfinite(beat["interval"]) and beat["interval"] > 0):
        return None
    return beat


def todo_path(state) -> Path | None:
    """The controller's todo store in an agent-session state directory. None unless the path is absolute."""
    if not isinstance(state, str) or not state.startswith("/") or not state.strip("/"):
        return None
    return Path(state.rstrip("/")) / "todo.json"


def read_todo(path: Path) -> tuple[dict, ...] | None:
    """Each item's {"id", "line", "added_at"} from a todo store, in file order: () when the file is missing, None when
    it can't be read (not a regular file, past TODO_MAX_BYTES) or isn't a store `agent-session todo` writes."""
    try:
        raw = read_bounded(path, TODO_MAX_BYTES)
    except FileNotFoundError:
        return ()
    if raw is None or len(raw) > TODO_MAX_BYTES:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return None
    out = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not isinstance(item.get("line"), str):
            return None
        at = item.get("added_at")
        out.append({"id": item["id"], "line": item["line"], "added_at": at if isinstance(at, str) else None})
    return tuple(out)


def pid_alive(pid: int) -> bool:
    """Whether process `pid` exists. Signal 0 sends nothing; another user's process (EPERM) counts as alive."""
    if not isinstance(pid, int) or pid <= 0:  # 0 and negatives name process groups
        return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OverflowError, OSError):  # ProcessLookupError among them
        return False
    return True


def inbox_watching(beat: dict | None, now: float) -> bool:
    """Whether a follower with this last beat still runs, at wall-clock `now` (see BEAT_MIN_S): its pid was alive
    when the beat was read ("alive", set by RexStatus) and the beat is fresh."""
    if beat is None or beat.get("alive") is not True:
        return False
    age = now - beat["at"]
    return -BEAT_FUTURE_S <= age <= min(BEAT_CAP_S, max(BEAT_MIN_S, 5 * beat["interval"] + BEAT_SLACK_S))


def run_bounded(argv, *, timeout, **kw) -> subprocess.CompletedProcess:
    """subprocess.run, except that a timeout stops the launcher's whole process group with SIGTERM first, so
    `rex do` under it ends too and the launcher's own cleanup runs; SIGKILL only if that doesn't do it."""
    with subprocess.Popen(argv, stdout=subprocess.PIPE, text=True, start_new_session=True, **kw) as p:
        try:
            out, _ = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            for sig, wait in ((signal.SIGTERM, 1.0), (signal.SIGKILL, None)):
                try:
                    os.killpg(p.pid, sig)
                except OSError:
                    pass
                try:
                    p.communicate(timeout=wait)
                    break
                except subprocess.TimeoutExpired:
                    continue
            raise
        return subprocess.CompletedProcess(argv, p.returncode, out, None)


def find_agent_session() -> str | None:
    """agent-session from the same install as this panel: beside the running agent-panel script or its Python first
    (a panel and a launcher from two installs would disagree about `__ships`), else on PATH."""
    for d in (Path(sys.argv[0]).parent, Path(sys.argv[0]).resolve().parent, Path(sys.executable).parent):
        f = d / "agent-session"
        if f.is_file() and os.access(f, os.X_OK):
            return str(f)
    return shutil.which("agent-session")


def _parse(stdout: str) -> dict | None:
    """The whole `__ships` object, or None unless it holds a list of ships, each a dict."""
    try:
        data = json.loads(stdout)
    except ValueError:
        return None
    ships = data.get("ships") if isinstance(data, dict) else None
    if not isinstance(ships, list) or not all(isinstance(s, dict) for s in ships):
        return None
    return data


def state_fresh_s(every: float) -> float:
    """How old a read may be and still decide running and idle for a ship with a transcript (older: the transcript),
    for a panel that reads every `every` seconds: one refresh, plus one failed or slow call (its timeout and the
    back-off after it) and the next call's timeout. 16 s on a controller's panel, 24 s on an agent's."""
    return every + BACKOFF_S + 2 * TIMEOUT_S


def claude_record(ship: dict) -> dict | None:
    """The ship's root status record when it speaks for Claude: a known state, and an effective_app (else app) in
    CLAUDE_APPS, whatever its owner. Only a record with neither app key falls back to its owner, which must be named
    CLAUDE_OWNER or be absent (a server that sends none of these). Else None, so a record another program left in the
    block can't drive the ship. Child records (a subagent's, a Monitor's) never count: only the root record is the
    ship's state."""
    st = ship.get("status") if isinstance(ship, dict) else None
    if not isinstance(st, dict) or st.get("state") not in CLAUDE_STATES:
        return None
    app = st.get("effective_app") or st.get("app")
    if app is not None:
        return st if app in CLAUDE_APPS else None
    owner = st.get("owner")
    name = owner.get("name") if isinstance(owner, dict) else None
    return st if name is None or os.path.basename(str(name)) == CLAUDE_OWNER else None


class RexStatus:
    """`read(root)` -> the whole `__ships` object for the repo whose main checkout is `root`: the last good read,
    or None before there was one or once it is older than STALE_S (`age(root)` says how old it is). It returns the
    last result at once; a refresh, when due, runs in a background thread (or inline with background=False, for
    tests). Each ship's status record is read through `claude_record`."""

    def __init__(self, runner: Callable[..., subprocess.CompletedProcess] = run_bounded, exe: str | None = "",
                 background: bool = True, clock: Callable[[], float] = time.monotonic, env: dict | None = None):
        self.runner = runner
        self.exe = find_agent_session() if exe == "" else exe
        self.base_env = env  # None: the panel's own environment
        self.background = background
        self.clock = clock
        self._results: dict[Path, dict] = {}  # each root's last good read
        self._read_at: dict[Path, float] = {}  # and when it was made
        self._tried: set[Path] = set()  # roots with at least one finished read, good or failed
        self._due: dict[Path, float] = {}
        self._busy: set[Path] = set()
        self._beats: dict[Path, dict | None] = {}  # each root's last heartbeat read (None: no usable file)
        self._todos: dict[Path, tuple[dict, ...]] = {}  # each root's last good todo list
        self._todo_sigs: dict[Path, tuple[int, int] | None] = {}  # and the file's (size, mtime) when it was read
        self._todo_stale: dict[Path, bool] = {}  # the last todo read failed after a good one
        self._queues: dict[Path, UpNextView] = {}  # each root's last good queue view
        self._queue_at: dict[Path, float] = {}  # and when it was read
        self._queue_due: dict[Path, float] = {}
        self._queue_tried: set[Path] = set()  # roots with at least one finished queue read, good or failed
        self._serials: dict[Path, int] = {}  # each root's count of good reads (a new read, not a repeated last one)
        self._wide = True  # ask for --wide until a launcher refuses it and then answers without it
        self._wanted: dict[Path, float] = {}  # roots whose __ships read was asked for (request), and when
        self._lock = threading.Lock()

    def fetch(self, root: Path) -> dict | None:
        """One `__ships --json --wide` call, now. An older agent-session rejects `--wide` with its usage (exit 1, the
        usage text on stdout): then plain `--json` once more in the same refresh, and after that works, never `--wide`
        again from this RexStatus. A failure with nothing on stdout (no Rex, say) is not a refusal: one call only."""
        if not self.exe:
            return None
        env = {**(os.environ if self.base_env is None else self.base_env), "AGENT_SESSION_NO_AUTOSTART": "1"}

        def call(wide: bool):
            argv = [self.exe, "__ships", "--json", *(["--wide"] if wide else [])]
            try:
                r = self.runner(argv, cwd=str(root), env=env, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=TIMEOUT_S)
            except subprocess.TimeoutExpired:
                return None, False  # slow, not refused: no second call in this refresh
            except (OSError, subprocess.SubprocessError):
                return None, False
            return (_parse(r.stdout or "") if r.returncode == 0 else None), r.returncode != 0 and bool(r.stdout)

        wide = self._wide
        result, refused = call(wide)
        if result is None and wide and refused:
            result, _ = call(False)
            if result is not None:
                self._wide = False
        return result

    def _named(self, root: Path, result: dict | None, key: str):
        """`key` of this read, else of the last good read for `root` (a failed __ships call still names its files)."""
        with self._lock:
            last = result if result is not None else self._results.get(root)
        return (last or {}).get(key)

    def _beat(self, root: Path, result: dict | None) -> dict | None:
        """The heartbeat named by this read's inbox (else the last good read's), its pid checked; None on any error,
        so a strange path or file can never end the refresh."""
        try:
            hb = heartbeat_path(self._named(root, result, "inbox"))
            beat = read_heartbeat(hb) if hb is not None else None
            if beat is not None:
                beat["alive"] = pid_alive(beat["pid"])
            return beat
        except Exception:
            return None

    def _todo(self, root: Path, result: dict | None) -> tuple[tuple[dict, ...] | None, tuple[int, int] | None]:
        """The todo list in the state directory this read names (else the last good read's), and the file's (size,
        mtime) it was read at; (None, None) on any error. A file with the same size and mtime as the last good read
        is not parsed again."""
        try:
            path = todo_path(self._named(root, result, "state"))
            if path is None:
                return None, None
            try:
                st = os.stat(path)
                sig = (st.st_size, st.st_mtime_ns)
            except FileNotFoundError:
                sig = None
            with self._lock:
                if sig is not None and self._todo_sigs.get(root) == sig and root in self._todos:
                    return self._todos[root], sig
            return read_todo(path), sig
        except Exception:
            return None, None

    def fetch_queue(self, root: Path) -> UpNextView | None:
        """One `queue --json` call, now: its view, or None on any failure (an exception, a non-zero exit, a timeout,
        an answer past QUEUE_MAX_BYTES, one that doesn't parse)."""
        env = {**(os.environ if self.base_env is None else self.base_env), "AGENT_SESSION_NO_AUTOSTART": "1"}
        try:
            r = self.runner([self.exe, "queue", "--json"], cwd=str(root), env=env, stdin=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, timeout=QUEUE_TIMEOUT_S)
            out = r.stdout or ""
            if r.returncode != 0 or len(out.encode("utf-8", "replace")) > QUEUE_MAX_BYTES:
                return None
            return parse_queue(out)
        except Exception:
            return None

    def _read_queue(self, root: Path) -> None:
        """The queue read, when due for `root`; stores a good view, and always the time of the next."""
        with self._lock:
            if self.clock() < self._queue_due.get(root, float("-inf")):
                return
        view = None
        try:
            view = self.fetch_queue(root)
        finally:
            with self._lock:
                now = self.clock()
                if view is not None:  # a failed read keeps the last good view
                    self._queues[root], self._queue_at[root] = view, now
                self._queue_due[root] = now + (QUEUE_REFRESH_S if view is not None else BACKOFF_S)
                self._queue_tried.add(root)

    def request(self, root: Path) -> None:
        """Ask for a `__ships` read of `root` as soon as one can start (now, or when the refresh under way ends), even
        from a caller that otherwise skips it (RexLive while its stream is live)."""
        with self._lock:
            self._wanted[root] = self.clock()
            if root not in self._busy:
                self._due[root] = min(self._due.get(root, float("inf")), self.clock())

    def _refresh(self, root: Path, every: float, heartbeat: bool = False, todo: bool = False,
                 queue: bool = False, fetch: bool = True, started: float = 0.0) -> None:
        try:
            self._refresh_rex(root, every, heartbeat, todo, fetch, started)
            if queue:  # last, once the Rex, beat and todo results are stored
                self._read_queue(root)
        finally:  # whatever happened, the root is free for its next refresh
            with self._lock:
                self._busy.discard(root)

    def _refresh_rex(self, root: Path, every: float, heartbeat: bool, todo: bool, fetch: bool = True,
                     started: float = 0.0) -> None:
        result = beat = items = sig = None
        todo_read = False
        try:
            result = self.fetch(root) if fetch else None
            beat = self._beat(root, result) if heartbeat else None
            if todo:
                items, sig = self._todo(root, result)
                todo_read = True
        finally:  # whatever happened, the results are stored
            with self._lock:
                now = self.clock()
                if heartbeat:  # a read that wasn't asked for the beat (an --also-repo one) keeps the stored one
                    self._beats[root] = beat
                if items is not None:  # a read not asked for the list, or one that failed, keeps the last good one
                    self._todos[root], self._todo_sigs[root], self._todo_stale[root] = items, sig, False
                elif todo_read:  # failed: what is kept is stale, if there was a good read before
                    self._todo_stale[root] = root in self._todos
                if result is not None:  # a failed read keeps the last good one
                    self._results[root], self._read_at[root] = result, now
                    self._serials[root] = self._serials.get(root, 0) + 1
                    if self._wanted.get(root, float("inf")) <= started:  # this read started after the request
                        self._wanted.pop(root, None)
                failed = fetch and result is None
                self._due[root] = now + (BACKOFF_S if failed else every)
                if root in self._wanted and not failed:  # asked for while this refresh ran: start the next one now
                    self._due[root] = now
                if fetch:  # a refresh that skipped __ships (RexLive waiting for its stream) hasn't tried Rex
                    self._tried.add(root)

    def read(self, root: Path, every: float = REFRESH_S, heartbeat: bool = False, todo: bool = False,
             queue: bool = False, ships: bool = True) -> dict | None:
        """The last good `__ships` object; a refresh starts when `every` seconds have passed since the last one.
        With `heartbeat`, that refresh also reads the inbox follower's heartbeat (see `heartbeat`); with `todo`, the
        controller's todo list (see `todo`); with `queue`, the fleet queue when it is due (see `queue`). With
        `ships` false (RexLive while its stream is live) the refresh skips the `__ships` call unless one was
        requested, and does the rest on the same cadence."""
        if not self.exe:
            return None
        with self._lock:
            start = root not in self._busy and self.clock() >= self._due.get(root, float("-inf"))
            fetch = ships or root in self._wanted
            started = self.clock()
            if start:
                self._busy.add(root)
        if start:
            args = (root, every, heartbeat, todo, queue, fetch, started)
            if self.background:
                threading.Thread(target=self._refresh, args=args, daemon=True).start()
            else:
                self._refresh(*args)
        with self._lock:
            age = self._age(root)
            return self._results.get(root) if age is not None and age <= STALE_S else None

    def _age(self, root: Path) -> float | None:
        at = self._read_at.get(root)
        return None if at is None else self.clock() - at

    def tried(self, root: Path) -> bool:
        """Whether a read for `root` has finished, good or failed."""
        with self._lock:
            return root in self._tried

    def latest(self, root: Path) -> tuple[int, dict | None, float | None]:
        """(serial, the last good `__ships` object, its age), taken together, so a read landing in between can't pair
        one read with another's serial."""
        with self._lock:
            return self._serials.get(root, 0), self._results.get(root), self._age(root)

    def serial(self, root: Path) -> int:
        """How many good reads there have been for `root` (0: none): it changes only when a new read lands."""
        with self._lock:
            return self._serials.get(root, 0)

    def age(self, root: Path) -> float | None:
        """Seconds since the last good read for `root`, or None if there has been none."""
        with self._lock:
            return self._age(root)

    def inbox(self, root: Path) -> str | None:
        """The inbox path from the last good read for `root` (however old), when it has a heartbeat path."""
        with self._lock:
            inbox = (self._results.get(root) or {}).get("inbox")
        return inbox if heartbeat_path(inbox) is not None else None

    def heartbeat(self, root: Path) -> dict | None:
        """The follower's heartbeat as the last refresh for `root` read it ({"pid", "at", "interval", "alive"}),
        or None: no usable file, or that refresh wasn't asked to read it."""
        with self._lock:
            return self._beats.get(root)

    def todo(self, root: Path) -> tuple[dict, ...] | None:
        """The controller's todo list as the last good read for `root` found it ({"id", "line", "added_at"} each), or
        None before one has been read."""
        with self._lock:
            return self._todos.get(root)

    def todo_stale(self, root: Path) -> bool:
        """Whether the last todo read for `root` failed after a good one, so `todo(root)` may be out of date."""
        with self._lock:
            return self._todo_stale.get(root, False)

    def queue(self, root: Path) -> UpNextView | None:
        """The last good queue view for `root` while it is at most STALE_S old, else None."""
        with self._lock:
            at = self._queue_at.get(root)
            return self._queues.get(root) if at is not None and self.clock() - at <= STALE_S else None

    def queue_tried(self, root: Path) -> bool:
        """Whether a queue read for `root` has finished, good or failed."""
        with self._lock:
            return root in self._queue_tried
