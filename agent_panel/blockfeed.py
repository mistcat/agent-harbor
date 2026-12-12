"""The inbox follower's block feed (feat-9): the part of `agent-session inbox --follow` that notices an agent's
Claude is blocked, decided by the panel's own rule (episodes.EpisodeRule).

    agent-panel __blockfeed --inbox <inbox> --launcher <agent-session> --root <repo> --beat <file> --now <file>
                            [--interval <seconds>]                     the feed, a child of `--follow`
    agent-panel __blockfeed --once --inbox <inbox> --launcher <agent-session> --root <repo> --now <file>
                            [--timeout <seconds>]                      one check, the follower's own poll
    agent-panel __blockfeed --probe                                     prints PROBE_REPLY: this agent-panel has it

bin/agent-session-inbox starts the feed and keeps everything else: printing and claiming the inbox, its heartbeat,
unfurling sessions. The feed reads the repo's ships through RexLive (the watch.lua stream, `__ships` snapshots under
it, polling as RexLive's own fallback). While the follower doesn't trust the feed it runs `--once` each pass instead:
one `__ships` read, the same rule, the same files. Both write, for each new episode of an agent (never the controller;
`new`'s names only; a record Rex dated), an inbox report in the follower's format, then the marker
<state>/blocked/<name>. Report first, marker second: an interrupt can repeat a report, never lose one.

The markers are shared by every writer (the feed, `--once` passes, the follower's pure-bash check when no agent-panel
can be found), so they are safe for two at once:
- A marker holds the episode (the record's updated_at, its first line: what the bash check reads) and the time it was
  written (its second line).
- A report is claimed first: the claim file <state>/blocked/claims/<name>@<episode> is created exclusively (O_EXCL),
  holding the claimant's pid. Only the one that creates it reports; another adopts the episode. A claim whose pid has
  gone without a marker for its episode (a writer killed between claim and marker) is taken over, so a report is
  never lost to a crash.
- A marker is removed only when a read shows the agent listed and not blocked (the episode ENDED), and only by a read
  taken after the marker was written: an older view, served while another writer reported, can't undo it. `done`
  removes an agent's marker and claims too. A ship missing from a listing never ends its episode (one failed
  worktree listing must not repeat a report), so markers have no absence count.

The feed writes two files for the follower, each atomically (a temp file, then a rename):
  --beat (every LOOP_S): pid=<its pid>, at=<epoch seconds>, mode=<stream|starting|poll> (RexLive's),
          view=<ok|none|stale> (whether it has a read to go by: none before the first, stale when the last is over
          VIEW_MAX_S old, as while Rex is down; a stale view decides nothing), age=<the view's age in seconds>. The
          follower trusts the feed only while this is fresh, its pid is the child's and view=ok.
  --now:  the blocked sessions, for the follower's unfurl: `unfurl <session id>` for each agent it may unfold (as
          above), `blocked <session id>` for every blocked agent's session. Written when it changes, and at the first
          read. `--once` writes it every time it reads.
The feed only works when its view changes (a new snapshot, a status line): an idle fleet costs a comparison per loop.
It exits on SIGTERM, SIGINT or SIGHUP once the step under way is done (a report it started is finished), and on its
own when its parent changes (the follower died without stopping it), removing both files. `--once` exits 0 after a
check, 3 when the `__ships` read failed (nothing was decided)."""
import argparse
import os
import re
import signal
import sys
import time
from collections import deque
from pathlib import Path

from agent_panel.episodes import BEGAN, ENDED, EpisodeRule

VIEW_MAX_S = 10.0  # a view older than this decides nothing (the follower's own FEED_STALE_S: it polls instead)
LOOP_S = 0.5  # how often the feed reads its view (RexLive serves it from memory while the stream is live)
ONCE_TIMEOUT_S = 10.0  # `--once`'s `__ships` read may take this long (the follower's own bound: 10 s or 3 intervals)
NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]*")  # `new`'s names, as the Stop hook and the follower check
NAME_MAX = 41
PROBE_REPLY = "blockfeed 1"
REPORTED_MAX = 100
CLAIM_FILL_S = 10.0  # an empty claim file younger than this is a writer between creating and filling it


def valid_name(name) -> bool:
    return isinstance(name, str) and len(name) <= NAME_MAX and NAME_RE.fullmatch(name) is not None


def _write_atomic(path: Path, text: str) -> bool:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text)
        os.replace(tmp, path)
        return True
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False


def _lines(path: Path) -> list[str] | None:
    try:
        with open(path) as f:
            return f.read(4096).splitlines()
    except OSError:
        return None


def _pid_gone(pid: str) -> bool:
    if not pid.isdigit() or int(pid) <= 0:
        return True
    try:
        os.kill(int(pid), 0)
    except PermissionError:
        return False
    except OSError:
        return True
    return False


def _safe(episode: str) -> str:
    return re.sub(r"[^A-Za-z0-9.+-]", "_", episode)


class BlockFeed:
    """The feed's decisions, one `__ships` view at a time (see the module docstring). `step(view, at)` takes a view
    known current at wall-clock `at` and returns the --now lines, or None when the view gives nothing to go by."""

    def __init__(self, inbox: Path, pid: int | None = None, clock=time.time):
        self.inbox = inbox
        self.pid = os.getpid() if pid is None else pid
        self.clock = clock
        self.rule = EpisodeRule()
        self.state: Path | None = None
        self.reported: deque = deque(maxlen=REPORTED_MAX)  # names reported, newest last (tests and the live check)
        self.retry = False  # the last step left a report unwritten: the next view must be stepped even if unchanged

    # ---- the shared files ----

    def _markers(self) -> Path:
        return self.state / "blocked"

    def _claims(self) -> Path:
        return self._markers() / "claims"

    def marker(self, name: str) -> tuple[str | None, float | None]:
        """(episode, written at) of an agent's marker: (None, None) when there is none. A marker the bash check wrote
        has no time: it counts as written long ago (0)."""
        lines = _lines(self._markers() / name)
        if not lines or not lines[0]:
            return None, None
        try:
            at = float(lines[1]) if len(lines) > 1 else 0.0
        except ValueError:
            at = 0.0
        return lines[0], at

    def _load(self, state: Path) -> None:
        """A new state dir: a fresh rule, its markers taken as known episodes (a restart, or a `--once` before us);
        an earlier scheme's <name>.key files dropped."""
        self.state, self.rule = state, EpisodeRule()
        try:
            entries = list(self._markers().iterdir())
        except OSError:
            return
        for f in entries:
            if f.name.endswith(".key"):
                try:
                    f.unlink()
                except OSError:
                    pass
            elif valid_name(f.name) and f.is_file():
                episode, _ = self.marker(f.name)
                if episode:
                    self.rule.known[f.name] = episode

    def claim(self, name: str, episode: str) -> bool:
        """Whether this writer may report `name`'s episode: it created the claim file, or took over one whose writer
        is gone without having recorded the marker."""
        try:
            self._claims().mkdir(parents=True, exist_ok=True)
        except OSError:
            return False
        path = self._claims() / f"{name}@{_safe(episode)}"
        for _ in range(2):
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                holder = (_lines(path) or [""])[0]
                if self.marker(name)[0] == episode:
                    return False  # reported: adopt it
                if not holder:  # its writer is between creating and filling it, unless that was long ago
                    try:
                        if time.time() - path.stat().st_mtime < CLAIM_FILL_S:
                            return False
                    except OSError:
                        return False
                elif not _pid_gone(holder):
                    return False  # being reported: adopt it
                try:
                    path.unlink()  # its writer died between claim and marker: take it over
                except OSError:
                    return False
                continue
            except OSError:
                return False
            with os.fdopen(fd, "w") as f:
                f.write(f"{self.pid}\n")
            return True
        return False

    def _unclaim(self, name: str, episode: str | None = None) -> None:
        """Drop `name`'s claims: one episode's (a report that failed), or all (its episode ended)."""
        try:
            claims = list(self._claims().iterdir())
        except OSError:
            return
        for f in claims:
            if f.name == f"{name}@{_safe(episode)}" if episode else f.name.startswith(name + "@"):
                try:
                    f.unlink()
                except OSError:
                    pass

    def _record(self, name: str, episode: str) -> None:
        try:
            self._markers().mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        _write_atomic(self._markers() / name, f"{episode}\n{self.clock():.6f}\n")

    def _end(self, name: str, at: float) -> None:
        """A read at `at` shows `name` listed and not blocked: remove its marker and claims, unless the marker was
        written after that read (another writer saw the block in a newer one)."""
        _, written = self.marker(name)
        if written is not None and written > at:
            return
        try:
            (self._markers() / name).unlink()
        except OSError:
            pass
        self._unclaim(name)

    def report(self, name: str, status: dict) -> bool:
        """The inbox report for a new episode, in the follower's format and with its no-clobber publish."""
        kind, msg = status.get("kind") or "", status.get("msg")
        body = (f"agent: {name}\ntime:  {time.strftime('%Y-%m-%d %H:%M:%S %Z')}\n\n"
                f"blocked{f' ({kind})' if kind else ''}: {'' if msg is None else msg}\n")
        try:
            self.inbox.mkdir(parents=True, exist_ok=True)
        except OSError:
            return False
        file = self.inbox / f"{name}-{int(self.clock())}"
        tmp = self.inbox / f".{file.name}.feed.{self.pid}.tmp"  # this writer's own: the Stop hook writes here too
        try:
            tmp.write_text(body)
        except OSError:
            return False
        try:
            for dest in (file, file.with_name(f"{file.name}.{self.pid}")):
                try:
                    os.link(tmp, dest)  # published without overwriting: the hook can take the name in the same second
                    return True
                except FileExistsError:
                    continue
                except OSError:
                    break
            dest = file.with_name(f"{file.name}.{self.pid}")
            if not dest.exists():
                os.rename(tmp, dest)
                return True
            return False
        except OSError:
            return False
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

    # ---- one view ----

    def step(self, view: dict | None, at: float | None = None) -> list[str] | None:
        if not isinstance(view, dict) or not isinstance(view.get("ships"), list):
            return None
        state = view.get("state")
        if not isinstance(state, str) or not state.startswith("/"):
            return None
        at = self.clock() if at is None else at
        if self.state != Path(state):
            self._load(Path(state))
        try:
            existing = {f.name for f in self._markers().iterdir()}
        except OSError:
            existing = set()
        unfurl, blocked_sids, present = [], [], set()
        self.retry = False
        for ship in view["ships"]:
            if not isinstance(ship, dict) or ship.get("role") != "agent":
                continue
            name, sid = ship.get("name"), ship.get("session_id")
            st = ship.get("status") if isinstance(ship.get("status"), dict) else {}
            blocked = ship.get("open") is True and st.get("state") == "blocked"
            sid = sid if isinstance(sid, str) and sid else None
            if blocked and sid:
                blocked_sids.append(sid)
            if not valid_name(name):
                continue
            present.add(name)
            updated = st.get("updated_at")
            if blocked:
                if not isinstance(updated, str) or not updated:
                    continue  # only records Rex dated (it always does): no episode to go by, nothing ends either
                if sid:
                    unfurl.append(sid)
                if self.rule.see(name, True, updated) == BEGAN:
                    if self.marker(name)[0] == updated or not self.claim(name, updated):
                        continue  # another writer reported it, or is reporting it
                    if self.report(name, st):
                        self.reported.append(name)
                        self._record(name, updated)
                    else:
                        self._unclaim(name, updated)
                        self.rule.drop(name)  # not reported: the next read tries again
                        self.retry = True
            elif self.rule.see(name, False) == ENDED or name in existing:
                self._end(name, at)
        self.rule.forget(present)  # memory only: a missing ship's marker stays (see the module docstring)
        return [f"unfurl {s}" for s in unfurl] + [f"blocked {s}" for s in blocked_sids]


def fingerprint(view) -> tuple | None:
    """What of a view the feed decides on: a step is skipped while this is unchanged (an idle fleet)."""
    if not isinstance(view, dict) or not isinstance(view.get("ships"), list):
        return None
    out = [view.get("state")]
    for s in view["ships"]:
        if isinstance(s, dict):
            st = s.get("status") if isinstance(s.get("status"), dict) else {}
            out.append((s.get("role"), s.get("name"), s.get("session_id"), s.get("open"), st.get("state"),
                        st.get("updated_at"), st.get("kind"), st.get("msg")))
    return tuple(out)


def parse_args(argv):
    p = argparse.ArgumentParser(prog="agent-panel __blockfeed")
    p.add_argument("--probe", action="store_true")
    p.add_argument("--once", action="store_true")
    p.add_argument("--inbox", type=Path)
    p.add_argument("--launcher")
    p.add_argument("--root", type=Path)
    p.add_argument("--beat", type=Path)
    p.add_argument("--now", type=Path)
    p.add_argument("--interval", type=float, default=2.0)
    p.add_argument("--timeout", type=float, default=ONCE_TIMEOUT_S)
    a = p.parse_args(argv)
    need = [] if a.probe else ["inbox", "launcher", "root", "now"] + ([] if a.once else ["beat"])
    missing = [f"--{n}" for n in need if getattr(a, n) is None]
    if missing:
        p.error("missing " + ", ".join(missing))
    return a


def once(args, fetch=None) -> int:
    """One check (`--once`): read `__ships`, step, write --now. 3 when the read failed."""
    from agent_panel.launcher import run_bounded
    from agent_panel.rexstatus import RexStatus

    if fetch is None:
        def runner(argv, **kw):
            return run_bounded(argv, **{**kw, "timeout": args.timeout})
        status = RexStatus(runner=runner, exe=args.launcher, background=False)
        fetch = status.fetch
    at = time.time()
    view = fetch(args.root)
    lines = BlockFeed(args.inbox).step(view, at)
    if lines is None:
        return 3
    _write_atomic(args.now, "".join(f"{x}\n" for x in lines))
    return 0


def run(args, live=None, loop_s: float = LOOP_S, loops: int | None = None) -> int:
    """The feed's loop (see the module docstring). `live`, `loop_s` and `loops` (a bound on the loops) are for tests."""
    from agent_panel.rexstatus import RexStatus
    from agent_panel.rexstream import RexLive

    stop = []
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: stop.append(1))
    parent = os.getppid()
    live = live or RexLive(RexStatus(exe=args.launcher))
    feed = BlockFeed(args.inbox)
    last_now = last_print = None
    n = 0
    try:
        while not stop and os.getppid() == parent and (loops is None or n < loops):
            n += 1
            view = live.read(args.root, every=max(args.interval, 0.5))
            age = live.age(args.root) if view is not None else None
            fresh = age is not None and age <= VIEW_MAX_S
            lines = None
            if fresh:
                print_ = fingerprint(view)
                if print_ is not None and print_ == last_print and last_now is not None:
                    lines = last_now  # nothing changed: nothing to decide
                else:
                    lines = feed.step(view, time.time() - age)
                    last_print = print_ if lines is not None and not feed.retry else None
            if lines is not None and lines != last_now:
                if _write_atomic(args.now, "".join(f"{x}\n" for x in lines)):
                    last_now = lines
            _write_atomic(args.beat, f"pid={os.getpid()}\nat={int(time.time())}\nmode={live.mode}\n"
                                     f"view={'ok' if lines is not None else 'stale' if view is not None else 'none'}\n"
                                     f"age={-1 if age is None else round(age, 1)}\n")
            end = time.monotonic() + loop_s
            while not stop and time.monotonic() < end:
                time.sleep(min(0.1, max(end - time.monotonic(), 0)))
    finally:
        live.stop()
        for f in (args.beat, args.now):
            try:
                f.unlink()
            except OSError:
                pass
    return 0


def main(argv=None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.probe:
        print(PROBE_REPLY)
        return 0
    if args.once:
        return once(args)
    return run(args)
