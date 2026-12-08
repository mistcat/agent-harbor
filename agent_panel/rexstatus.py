"""Each ship's Rex program status, read from `agent-session __ships --json` (spec decision 5). Read-only.

agent-session already finds every ship's Rex session (saved id, label fallback) and its Claude block; the panel
asks it rather than re-deriving any of that. The call never starts a Rex server (AGENT_SESSION_NO_AUTOSTART=1),
is bounded by TIMEOUT_S and runs off the UI thread at most every REFRESH_S on a controller's panel (it plays the
fleet sounds), AGENT_REFRESH_S on a panel beside an agent (one per agent, showing flags only). A failed or timed-out
call keeps the last good result (and its age), so one bad read neither drops a blocked flag nor, for FleetCalls,
ends a blocked episode. Only before the first good read, or once the last good one is older than STALE_S, is the
result None, and the panel then shows exactly what the transcripts say."""
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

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
# A record's owner is the terminal's foreground process when the report arrived. The live check (2026-12-07,
# Rex 1.0.2-preview.1) saw every record of a real Claude owned by a process named "claude".
CLAUDE_OWNER = "claude"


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
    """agent-session from the same install as this panel: on PATH, else beside the running agent-panel script or
    its Python (a Rex pane runs the panel with the login shell's PATH, which may lack the install's bin dir)."""
    found = shutil.which("agent-session")
    if found:
        return found
    for d in (Path(sys.argv[0]).parent, Path(sys.argv[0]).resolve().parent, Path(sys.executable).parent):
        f = d / "agent-session"
        if f.is_file() and os.access(f, os.X_OK):
            return str(f)
    return None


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
    """The ship's root status record when it speaks for Claude: a known state, an effective_app (else app) in
    CLAUDE_APPS, and an owner named CLAUDE_OWNER. A record without the app keys, or without an owner, passes that
    check (a server that doesn't send them). Else None, so a record another program left in the block can't drive
    the ship. Child records (a subagent's, a Monitor's) never count: only the root record is the ship's state."""
    st = ship.get("status") if isinstance(ship, dict) else None
    if not isinstance(st, dict) or st.get("state") not in CLAUDE_STATES:
        return None
    app = st.get("effective_app") or st.get("app")
    if app is not None and app not in CLAUDE_APPS:
        return None
    owner = st.get("owner")
    name = owner.get("name") if isinstance(owner, dict) else None
    return st if name is None or os.path.basename(str(name)) == CLAUDE_OWNER else None


def _statuses(data: dict) -> dict[str, dict]:
    """Each ship's path -> its root status record ({state, kind, msg, updated_at}), for ships that have one."""
    return {str(s["path"]): s["status"] for s in data["ships"] if isinstance(s.get("status"), dict) and s.get("path")}


class RexStatus:
    """`read(root)` -> the whole `__ships` object for the repo whose main checkout is `root`: the last good read,
    or None before there was one or once it is older than STALE_S (`age(root)` says how old it is).
    `statuses(root)` -> {ship path: status record}, derived from it. Both return the last result at once; a
    refresh, when due, runs in a background thread (or inline with background=False, for tests)."""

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
        self._lock = threading.Lock()

    def fetch(self, root: Path) -> dict | None:
        """One `__ships --json` call, now."""
        if not self.exe:
            return None
        env = {**(os.environ if self.base_env is None else self.base_env), "AGENT_SESSION_NO_AUTOSTART": "1"}
        try:
            r = self.runner([self.exe, "__ships", "--json"], cwd=str(root), env=env, stdin=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, timeout=TIMEOUT_S)
        except (OSError, subprocess.SubprocessError):
            return None
        return _parse(r.stdout or "") if r.returncode == 0 else None

    def _refresh(self, root: Path, every: float) -> None:
        result = self.fetch(root)
        with self._lock:
            now = self.clock()
            if result is not None:  # a failed read keeps the last good one
                self._results[root], self._read_at[root] = result, now
            self._due[root] = now + (every if result is not None else BACKOFF_S)
            self._busy.discard(root)
            self._tried.add(root)

    def read(self, root: Path, every: float = REFRESH_S) -> dict | None:
        """The last good `__ships` object; a refresh starts when `every` seconds have passed since the last one."""
        if not self.exe:
            return None
        with self._lock:
            start = root not in self._busy and self.clock() >= self._due.get(root, float("-inf"))
            if start:
                self._busy.add(root)
        if start:
            if self.background:
                threading.Thread(target=self._refresh, args=(root, every), daemon=True).start()
            else:
                self._refresh(root, every)
        with self._lock:
            age = self._age(root)
            return self._results.get(root) if age is not None and age <= STALE_S else None

    def statuses(self, root: Path, every: float = REFRESH_S) -> dict[str, dict] | None:
        """{ship path: root status record} from `read`, under the same rules."""
        data = self.read(root, every)
        return None if data is None else _statuses(data)

    def _age(self, root: Path) -> float | None:
        at = self._read_at.get(root)
        return None if at is None else self.clock() - at

    def tried(self, root: Path) -> bool:
        """Whether a read for `root` has finished, good or failed."""
        with self._lock:
            return root in self._tried

    def age(self, root: Path) -> float | None:
        """Seconds since the last good read for `root`, or None if there has been none."""
        with self._lock:
            return self._age(root)
