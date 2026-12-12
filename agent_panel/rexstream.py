"""One Rex event stream per panel (panel and Rex plan Task 15). Read-only.

`Stream` runs `rex --autostart=false do --all <agent_panel/lua/watch.lua>` as the panel's child: it only listens, and
prints one JSON line per Rex event (see watch.lua). It is started without a new session, so closing the pane ends it
with the panel, and a panel that dies closes its pipe: the child's next write fails and it stops (within a heartbeat).

`RexLive` wraps the panel's RexStatus with the surface Fleet uses (read, age, serial, tried, inbox, heartbeat, todo,
todo_stale, queue, queue_tried, exe). While the stream is live it skips only the `__ships` call: the heartbeat file,
todo.json and `queue --json` are still read on their own cadence by the wrapped RexStatus. The ships come from a
`__ships` snapshot taken after the stream's hello, after a fleet change (at most every RESNAP_MIN_S) and every
RESYNC_S, with each event line applied on top. Every line received since a root's last snapshot is replayed onto the
next one, and a status line never replaces a record with a newer updated_at, so a snapshot landing between lines
never steps back. A stream that goes quiet for SILENT_S, exits (a Rex restart ends it at once) or never says hello
is stopped, the panel polls `__ships` as it does without a stream, and a new stream is tried after BACKOFF_S. Until a
newer read lands, the last view keeps being served, aged from its last line, so a fallback never shows a gap."""
import copy
import json
from collections import deque
import math
import os
import queue
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from agent_panel.rexstatus import REFRESH_S, STALE_S, RexStatus
from agent_panel.session import _epoch

WATCH_LUA = Path(__file__).resolve().parent / "lua" / "watch.lua"
SILENT_S = 15.0  # no line for this long (three missed heartbeats): the stream is dead
HELLO_WAIT_S = 5.0  # a child that hasn't said hello by then has failed to start
BACKOFF_S = (1, 2, 4, 8, 15, 30)  # seconds before the next start, after each failure in a row (the last repeats)
STABLE_S = 30.0  # a stream up this long since its hello resets the backoff
RESNAP_MIN_S = 2.0  # a fleet change asks for a __ships snapshot at most this often per root
RESYNC_S = 60.0  # every root is re-read this often anyway
BUFFER_MAX = 500  # state lines kept per root since its last snapshot, for the replay (the oldest drop first)
REPLAYED = ("status", "status_removed", "exit")  # the lines that change a ship's state; the rest only ask for reads
RECORD_KEYS = ("state", "kind", "msg", "updated_at", "app", "effective_app", "title", "progress", "owner")


def find_rex() -> str | None:
    """The `rex` on PATH, for RexLive's default (tests replace this lookup: see tests/conftest.py)."""
    return shutil.which("rex")


WHOAMI_TIMEOUT_S = 3.0
HOME_RETRY_S = 5.0  # an unknown home session is asked for again this often (and at once on a stream hello)
HOME_CHECK_S = 10.0  # without a live stream, the home session is checked this often (the stream says it at once)
DORMANT_CHECK_S = 5.0  # a dormant panel asks this often whether its session came back
MAX_HOLD_S = 600.0  # Rex holds a session closed by hand at most this long before closing it for good
HOME_GRACE_S = 60.0  # dormant past MAX_HOLD_S and this, the panel ends itself (Rex normally ends it first)
HERE, DORMANT, ENDED = "here", "dormant", "ended"


def whoami(rex: str, env=None, run: Callable[..., subprocess.CompletedProcess] = subprocess.run
           ) -> tuple[bool, str | None]:
    """(whether Rex answered, the session holding this pane's block) from `rex --autostart=false whoami --json`.
    Rex answers without a session_id while the pane's session is closed but held for an undo, and with it again
    once the close is undone; (False, None) when it doesn't answer at all."""
    try:
        r = run([rex, "--autostart=false", "whoami", "--json"], stdin=subprocess.DEVNULL, capture_output=True,
                text=True, timeout=WHOAMI_TIMEOUT_S, env=os.environ if env is None else env)
        d = json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return False, None
    if not isinstance(d, dict) or "instance_id" not in d:
        return False, None
    sid = d.get("session_id")
    return True, sid if isinstance(sid, str) and sid else None


class Home:
    """The panel's own Rex session (def-13): found with `whoami`, on a helper thread so it never waits on the
    drawing thread, and asked again until it is known. A session closed by hand is held, hidden and still running,
    for up to MAX_HOLD_S so the close can be undone; `session_destroyed` goes out at once, and `whoami` answers
    without the session until an undo brings it back. `state()`: HERE, DORMANT (closed, maybe held: since when,
    in `gone_at`) or ENDED (held longer than Rex ever holds). Only a positive answer makes it DORMANT: a Rex that
    doesn't answer changes nothing. Outside a Rex pane (no REX_BLOCK) or without a `rex`, it is never asked."""

    def __init__(self, rex: str | None, env=None, run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
                 background: bool = True, clock: Callable[[], float] = time.monotonic):
        self.rex, self.env, self._run, self.background, self.clock = rex, env, run, background, clock
        self.sid: str | None = None
        self.gone_at: float | None = None
        self._busy = False
        self._asked_at = -math.inf
        self._lock = threading.Lock()

    @property
    def active(self) -> bool:
        return bool(self.rex) and bool((os.environ if self.env is None else self.env).get("REX_BLOCK"))

    def ask(self, every: float, now: float | None = None) -> None:
        """A `whoami` now, unless one runs or the last was asked for less than `every` seconds ago (0: now)."""
        if not self.active:
            return
        now = self.clock() if now is None else now
        with self._lock:
            if self._busy or now - self._asked_at < every:
                return
            self._busy, self._asked_at = True, now
        if self.background:
            threading.Thread(target=self._probe, args=(now,), daemon=True).start()
        else:
            self._probe(now)

    def _probe(self, started: float) -> None:
        answered, sid = False, None
        try:
            answered, sid = whoami(self.rex, self.env, self._run)
        finally:
            with self._lock:
                self._busy = False
                if answered and sid is not None:
                    if self.gone_at is None or started > self.gone_at:  # not an answer from before the close
                        self.sid, self.gone_at = sid, None
                elif answered and self.sid is not None and self.gone_at is None:
                    self.gone_at = self.clock()

    def destroyed(self, sid) -> None:
        """The stream says session `sid` was destroyed."""
        with self._lock:
            if sid is not None and sid == self.sid and self.gone_at is None:
                self.gone_at = self.clock()

    def state(self) -> str:
        with self._lock:
            if self.gone_at is None:
                return HERE
            return ENDED if self.clock() - self.gone_at > MAX_HOLD_S + HOME_GRACE_S else DORMANT


def watch_argv(rex: str) -> list[str]:
    return [rex, "--autostart=false", "do", "--all", os.path.realpath(WATCH_LUA)]


class Stream:
    """The stream child. `lines()` drains what has arrived without blocking (unparsable lines are skipped); `stop()`
    signals the child and reaps it on a helper thread, so it never waits on the caller's (the drawing) thread."""

    def __init__(self, argv: list[str], popen: Callable[..., subprocess.Popen] = subprocess.Popen):
        self.argv, self._popen = argv, popen
        self._p: subprocess.Popen | None = None
        self._q: queue.Queue = queue.Queue()

    def start(self) -> None:
        self._p = self._popen(self.argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              text=True, bufsize=1)
        threading.Thread(target=self._pump, args=(self._p,), daemon=True).start()

    def _pump(self, p: subprocess.Popen) -> None:
        try:
            for line in p.stdout:
                self._q.put(line)
        except (OSError, ValueError):
            pass

    def lines(self) -> list[dict]:
        out = []
        while True:
            try:
                line = self._q.get_nowait()
            except queue.Empty:
                return out
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict):
                out.append(d)

    def alive(self) -> bool:
        return self._p is not None and self._p.poll() is None  # poll() also reaps a child that has exited

    def stop(self) -> None:
        p = self._p
        if p is None or p.poll() is not None:
            return
        try:
            p.terminate()
        except OSError:
            return
        threading.Thread(target=self._reap, args=(p,), daemon=True).start()

    @staticmethod
    def _reap(p: subprocess.Popen) -> None:
        try:
            p.wait(1)
        except subprocess.TimeoutExpired:
            try:
                p.kill()
                p.wait(5)
            except (OSError, subprocess.TimeoutExpired):
                pass


@dataclass
class _Root:
    view: dict | None = None  # the served `__ships` object: the last snapshot with every line since applied
    status_serial: int = 0  # RexStatus.serial of the snapshot the view was built from
    serial: int = 0  # snapshots taken into the view (RexLive.serial)
    fresh_at: float | None = None  # when the view was last known current (a snapshot, or a stream line)
    buffer: deque = field(default_factory=lambda: deque(maxlen=BUFFER_MAX))  # state lines since the last snapshot
    dirty: bool = False  # a fleet change since the last request
    asked_at: float = -math.inf  # the last snapshot request
    landed_at: float | None = None  # the last snapshot taken in


def _newer(rec: dict, old) -> bool:
    """Whether `rec` may replace `old`: it isn't older by updated_at (local-offset times, so parsed, not compared as
    text). A record without a time that can be compared counts as newer."""
    if not isinstance(old, dict):
        return True
    new_at, old_at = _epoch(rec.get("updated_at")), _epoch(old.get("updated_at"))
    return new_at is None or old_at is None or new_at >= old_at


class RexLive:
    """See the module docstring. `mode` is "stream" (live), "starting" (a child that hasn't said hello) or "poll"."""

    def __init__(self, status: RexStatus, rex: str | None = "", stream: Callable[..., Stream] = Stream,
                 clock: Callable[[], float] = time.monotonic, home: "Home | bool | None" = None):
        self.status = status
        self.rex = find_rex() if rex == "" else rex
        # The panel's own Rex session (def-13): True builds one on this RexLive's `rex`. While it is closed the
        # panel is dormant: no stream child, no reads (home_state).
        self.home = Home(self.rex, clock=clock) if home is True else home or None
        self._dormant = False
        self._make = stream
        self.clock = clock
        self.mode = "poll"
        self._stream = None
        self._started_at = self._hello_at = self._last_line = None
        self._backoff = 0
        self._retry_at = -math.inf
        self._roots: dict[Path, _Root] = {}
        # Claude exits the stream saw, by session: (the block that exited, its code). Claude's block closes when its
        # program exits, so the snapshots after it show no block and no code: the code is put back on them until the
        # session has a Claude block again.
        self._exits: dict[str, tuple[str, int | None]] = {}

    # ---- the surface Fleet uses ----

    @property
    def exe(self):
        return self.status.exe

    def read(self, root: Path, every: float = REFRESH_S, heartbeat: bool = False, todo: bool = False,
             queue: bool = False) -> dict | None:
        r = self._roots.setdefault(root, _Root())
        now = self.clock()
        self._tick(now)
        if self.home is not None:  # unknown: until it is known; else, without a live stream, now and then
            if self.home.sid is None:
                self.home.ask(HOME_RETRY_S)
            elif self.mode != "stream":
                self.home.ask(HOME_CHECK_S)
        if self.mode == "stream":
            # A fleet change re-reads at most once per RESNAP_MIN_S, and never more often than this panel would poll
            # (an agent's panel: every 10 s), so a busy Tests tab can't make the stream busier than polling.
            floor = max(RESNAP_MIN_S, every)
            if (r.landed_at is None and now - r.asked_at >= RESNAP_MIN_S) or (
                    r.landed_at is not None and now - r.landed_at >= RESYNC_S and now - r.asked_at >= floor) \
                    or (r.dirty and now - r.asked_at >= floor):
                self._request(root, r, now)
            self.status.read(root, every, heartbeat, todo, queue, ships=False)
        elif self.mode == "starting" and r.view is None:
            # The panel's first moments: the snapshot waits for the stream's hello, so it can't miss an event.
            self.status.read(root, every, heartbeat, todo, queue, ships=False)
        else:
            self.status.read(root, every, heartbeat, todo, queue)
        self._take(root, r, now)
        return self._serve(r, now)

    def age(self, root: Path) -> float | None:
        """Seconds since the view was last known current. None until a first snapshot is in (the sounds and the
        ship's log take their baseline on the first age)."""
        r = self._roots.get(root)
        if r is None or r.view is None or r.fresh_at is None:
            return None
        return max(self.clock() - r.fresh_at, 0.0)

    def serial(self, root: Path) -> int:
        r = self._roots.get(root)
        return 0 if r is None else r.serial

    def tried(self, root: Path) -> bool:
        return self.status.tried(root)

    def inbox(self, root: Path):
        return self.status.inbox(root)

    def heartbeat(self, root: Path):
        return self.status.heartbeat(root)

    def todo(self, root: Path):
        return self.status.todo(root)

    def todo_stale(self, root: Path) -> bool:
        return self.status.todo_stale(root)

    def queue(self, root: Path):
        return self.status.queue(root)

    def queue_tried(self, root: Path) -> bool:
        return self.status.queue_tried(root)

    def stop(self) -> None:
        """Stop the stream child (the panel is closing)."""
        if self._stream is not None:
            self._stream.stop()
            self._stream = None
        self.mode = "poll"
        self._retry_at = math.inf

    def home_state(self) -> str:
        """HERE, DORMANT or ENDED (Home.state). Going dormant stops the stream child and takes no reads; a dormant
        panel asks every DORMANT_CHECK_S whether its session came back, and waking up starts the stream again at
        once, with a fresh snapshot of every root. Without a Home, always HERE."""
        if self.home is None:
            return HERE
        state = self.home.state()
        if state == HERE:
            if self._dormant:
                self._dormant = False
                self._retry_at, self._backoff = self.clock(), 0
                for root in self._roots:
                    self.status.request(root)
            return HERE
        if not self._dormant:
            self._dormant = True
            if self._stream is not None:
                self._stream.stop()
                self._stream = None
            self.mode, self._hello_at, self._retry_at = "poll", None, math.inf
        self.home.ask(DORMANT_CHECK_S)
        return state

    def retry_in(self) -> float:
        """Seconds until the next stream start is tried (0 when one runs)."""
        return 0.0 if self._stream is not None else max(self._retry_at - self.clock(), 0.0)

    # ---- the stream ----

    def _tick(self, now: float) -> None:
        if not self.rex or not self.status.exe:
            return
        if self._stream is None:
            if now < self._retry_at:
                return
            self._stream = self._make(watch_argv(self.rex))
            self._started_at, self._hello_at, self._last_line = now, None, now
            self.mode = "starting"
            try:
                self._stream.start()
            except Exception:
                self._fail(now)
                return
        try:
            lines = self._stream.lines()
        except Exception:
            lines = []
        if lines:
            self._last_line = now
        for line in lines:
            try:
                self._apply(line, now)
            except Exception:  # a line of a shape we don't know is no reason to lose the stream
                continue
        if lines and self.mode == "stream":
            for r in self._roots.values():
                if r.view is not None:
                    r.fresh_at = now
        try:
            alive = self._stream.alive()
        except Exception:
            alive = False
        if (not alive or (self.mode == "starting" and now - self._started_at > HELLO_WAIT_S)
                or (self.mode == "stream" and now - self._last_line > SILENT_S)):
            self._fail(now)

    def _fail(self, now: float) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
            except Exception:
                pass
        self._stream = None
        if self._hello_at is not None and now - self._hello_at >= STABLE_S:
            self._backoff = 0  # it stayed up: this is a new run of failures
        self._retry_at = now + BACKOFF_S[min(self._backoff, len(BACKOFF_S) - 1)]
        self._backoff += 1
        self._hello_at = None
        self.mode = "poll"
        for root in self._roots:
            self.status.request(root)  # a poll read now, to take over from the stream's view

    def _request(self, root: Path, r: _Root, now: float) -> None:
        self.status.request(root)
        r.asked_at, r.dirty = now, False

    def _take(self, root: Path, r: _Root, now: float) -> None:
        """A newer `__ships` read for `root`, if one has landed: it becomes the view, with every line since the last
        one replayed on top."""
        serial, result, age = self.status.latest(root)
        if serial == r.status_serial or result is None:
            return
        view = copy.deepcopy(result)
        for line in r.buffer:
            try:
                _apply_to(view, line)
            except Exception:
                continue
        self._mark_exits(view)
        r.view, r.status_serial = view, serial
        r.buffer.clear()
        r.serial += 1
        r.landed_at = now
        r.fresh_at = now - (age or 0.0)

    def _mark_exits(self, view: dict) -> None:
        """Put each remembered Claude exit back on its ship when a snapshot shows the session open with no Claude
        block; forget it once the session has a Claude block again (a resumed Claude) or no longer has a ship."""
        for sid, (block, code) in list(self._exits.items()):
            ship = _ship(view, sid)
            if ship is None or ship.get("claude_block") is not None:
                if ship is not None or not any(_ship(r.view, sid) for r in self._roots.values() if r.view):
                    del self._exits[sid]
                continue
            ship["exit_code"] = code

    def _serve(self, r: _Root, now: float) -> dict | None:
        if r.view is None or r.fresh_at is None or now - r.fresh_at > STALE_S:
            return None
        return r.view

    def _apply(self, line: dict, now: float) -> None:
        if not isinstance(line, dict):
            return
        kind = line.get("t")
        if kind == "hello":
            self.mode, self._hello_at = "stream", now
            if self.home is not None and self.home.sid is None:
                self.home.ask(0)  # Rex is up: a good moment to learn which session this panel is in
            for root, r in self._roots.items():
                self._request(root, r, now)
            return
        if kind not in ("status", "status_removed", "exit", "session", "changed"):
            return  # a heartbeat, or a line type this panel doesn't know
        if kind == "session" and line.get("what") == "destroyed" and self.home is not None:
            self.home.destroyed(line.get("sid"))
        if kind == "exit" and isinstance(line.get("sid"), str) and isinstance(line.get("block"), str):
            for r in self._roots.values():
                ship = _ship(r.view, line["sid"], line["block"]) if r.view is not None else None
                if ship is not None:  # Claude's own block: its exit is remembered for the snapshots after it
                    code = line.get("code")
                    self._exits[line["sid"]] = (line["block"], code if isinstance(code, int)
                                                and not isinstance(code, bool) else None)
        for r in self._roots.values():
            if kind in REPLAYED:
                r.buffer.append(line)  # a full buffer drops its oldest line: the newest state always replays
            if r.view is not None and _apply_to(r.view, line):
                r.dirty = True
            elif kind == "session" and line.get("what") == "created":
                r.dirty = True  # a session no view knows yet: maybe a new ship


def _ship(view: dict, sid, block=None) -> dict | None:
    """The ship in a view whose session is `sid` (and, with `block`, whose Claude block it is), or None."""
    if not isinstance(sid, str):
        return None
    for s in view.get("ships") or []:
        if isinstance(s, dict) and s.get("session_id") == sid and (block is None or s.get("claude_block") == block):
            return s
    return None


def _records(ship: dict) -> list:
    recs = ship.get("records")
    if not isinstance(recs, list):  # a launcher before records: start from the root record
        recs = [{"id": None, **ship["status"]}] if isinstance(ship.get("status"), dict) else []
        ship["records"] = recs
    return recs


def _apply_to(view: dict, line: dict) -> bool:
    """Apply one stream line to a `__ships` view in place. True when it is a fleet change that wants a new snapshot
    (a session event for a session this view has, a Claude that exited, another block's process or ports)."""
    kind = line.get("t")
    sid, block = line.get("sid"), line.get("block")
    if kind == "status":
        rec, rid = line.get("record"), line.get("id")
        ship = _ship(view, sid, block) if isinstance(block, str) else None
        if ship is None:
            return _ship(view, sid) is not None  # another block of a known session (Claude resumed into a new one)
        if not isinstance(rec, dict) or not (rid is None or isinstance(rid, str)):
            return False
        rec = {k: rec.get(k) for k in RECORD_KEYS}
        recs = _records(ship)
        if rid is None:
            if not _newer(rec, ship.get("status")):
                return False
            ship["status"] = rec
        old = next((x for x in recs if isinstance(x, dict) and x.get("id") == rid), None)
        if old is None:
            recs.append({"id": rid, **rec})
        elif _newer(rec, old):
            recs[recs.index(old)] = {"id": rid, **rec}
        return False
    if kind == "status_removed":
        ids = line.get("ids")
        ship = _ship(view, sid, block) if isinstance(block, str) else None
        if ship is None or not isinstance(ids, list):
            return False
        gone = {None if i == "" else i for i in ids if isinstance(i, str)}
        if None in gone:
            ship["status"] = None
        ship["records"] = [x for x in _records(ship) if not (isinstance(x, dict) and x.get("id") in gone)]
        return False
    if kind == "exit":
        ship = _ship(view, sid, block) if isinstance(block, str) else None
        if ship is None:
            return _ship(view, sid) is not None  # another block of a known session: its Tests or Server tab
        code = line.get("code")
        ship["exit_code"] = code if isinstance(code, int) and not isinstance(code, bool) else None
        ship["claude_block"], ship["status"], ship["records"] = None, None, []
        return True
    if kind == "session":
        return _ship(view, sid) is not None
    if kind == "changed":
        ship = _ship(view, sid)
        return ship is not None and isinstance(block, str) and block != ship.get("claude_block")
    return False
