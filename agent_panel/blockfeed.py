"""The inbox follower's block feed (feat-9): the part of `agent-session inbox --follow` that notices an agent's
Claude is blocked, decided by the panel's own rule (episodes.EpisodeRule).

    agent-panel __blockfeed --inbox <inbox> --launcher <agent-session> --root <repo> --beat <file> --now <file>
                            [--interval <seconds>] [--timeout <seconds>]     the feed, a child of `--follow`
    agent-panel __blockfeed --once --inbox <inbox> --launcher <agent-session> --root <repo> --now <file>
                            [--timeout <seconds>]                            one check, the follower's own pass
    agent-panel __blockfeed --probe                                           prints PROBE_REPLY: it has the feed

bin/agent-session-inbox starts the feed and keeps everything else: printing and claiming the inbox, its heartbeat,
unfurling sessions. The feed reads the repo's ships through RexLive (the watch.lua stream, plain `__ships --json`
snapshots under it, polling as RexLive's own fallback). When the follower has no feed it can use (none running, or
one it has just stopped) it runs `--once` instead: one `__ships` read, the same rule, the same files. Both write, for
each new episode of an agent (never the controller; `new`'s names only; a record Rex dated), an inbox report in the
follower's format, then the marker <state>/blocked/<name>, one line: the episode (the record's updated_at). Report
first, marker second: an interrupt can repeat a report, never lose one.

One writer at a time: the follower never runs `--once` (or its pure-bash check) while a feed process lives; it stops
a feed before it checks itself. So the markers need no locking: a writer that starts (a new feed, a `--once`) loads
them, and a writer killed between report and marker can only repeat that report.

A marker is removed when a read lists the agent and shows its Claude not blocked (the episode ENDED). A listed ship
with no status record (`status: null`) is a gap in the reads, not an end: its marker stays, as the panel's rule keeps
an episode through a missing read. A ship missing from a listing keeps its marker too (one failed worktree listing
must not repeat a report). Markers of agents that are gone (not listed, and their worktree folder doesn't exist) are
swept when a writer first reads a state dir; `done` removes its agent's marker as well.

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

VIEW_MAX_S = 10.0  # a view older than this decides nothing (the follower's own FEED_STALE_S: it checks instead)
LOOP_S = 0.5  # how often the feed reads its view (RexLive serves it from memory while the stream is live)
SHIPS_TIMEOUT_S = 10.0  # one `__ships` read may take this long (the follower's bound: 10 s or 3 intervals)
NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]*")  # `new`'s names, as the Stop hook and the follower check
NAME_MAX = 41
PROBE_REPLY = "blockfeed 1"
REPORTED_MAX = 100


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


def _first_line(path: Path) -> str | None:
    try:
        with open(path) as f:
            return f.readline().rstrip("\n") or None
    except OSError:
        return None


class BlockFeed:
    """The feed's decisions, one `__ships` view at a time (see the module docstring). `step(view)` returns the --now
    lines, or None when the view gives nothing to go by."""

    def __init__(self, inbox: Path, pid: int | None = None, clock=time.time):
        self.inbox = inbox
        self.pid = os.getpid() if pid is None else pid
        self.clock = clock
        self.rule = EpisodeRule()
        self.state: Path | None = None
        self.reported: deque = deque(maxlen=REPORTED_MAX)  # names reported, newest last (tests and the live check)
        self.retry = False  # the last step left a report unwritten: the next view must be stepped even if unchanged

    def _markers(self) -> Path:
        return self.state / "blocked"

    def _load(self, view: dict, state: Path) -> None:
        """A state dir read for the first time: a fresh rule, its markers taken as known episodes (a restart, or a
        `--once` before us); an earlier scheme's <name>.key files dropped, and the markers of agents that are gone
        (not listed in `view`, no folder under its `worktrees`) swept."""
        self.state, self.rule = state, EpisodeRule()
        try:
            entries = list(self._markers().iterdir())
        except OSError:
            return
        listed = {s.get("name") for s in view["ships"] if isinstance(s, dict)}
        trees = view.get("worktrees")
        trees = Path(trees) if isinstance(trees, str) and trees.startswith("/") else None
        for f in entries:
            if f.name.endswith(".key"):
                self._unlink(f)
            elif valid_name(f.name) and f.is_file():
                if f.name not in listed and trees is not None and not (trees / f.name).exists():
                    self._unlink(f)  # its agent is gone: its episode with it
                    continue
                episode = _first_line(f)
                if episode:
                    self.rule.known[f.name] = episode

    @staticmethod
    def _unlink(f: Path) -> None:
        try:
            f.unlink()
        except OSError:
            pass

    def _record(self, name: str, episode: str) -> None:
        try:
            self._markers().mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        _write_atomic(self._markers() / name, episode + "\n")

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
            self._unlink(tmp)

    def step(self, view: dict | None) -> list[str] | None:
        if not isinstance(view, dict) or not isinstance(view.get("ships"), list):
            return None
        state = view.get("state")
        if not isinstance(state, str) or not state.startswith("/"):
            return None
        if self.state != Path(state):
            self._load(view, Path(state))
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
            st = ship.get("status")
            read = isinstance(st, dict)
            st = st if read else {}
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
                    if _first_line(self._markers() / name) == updated:
                        continue  # reported before this writer started (its marker was written meanwhile)
                    if self.report(name, st):
                        self.reported.append(name)
                        self._record(name, updated)
                    else:
                        self.rule.drop(name)  # not reported: the next read tries again
                        self.retry = True
            elif not read:
                self.rule.see(name, False, read=False)  # no record for it: a gap, not an end
            elif self.rule.see(name, False) == ENDED or name in existing:
                self._unlink(self._markers() / name)
        self.rule.forget(present)  # memory only: a missing ship's marker stays (see the module docstring)
        return [f"unfurl {s}" for s in unfurl] + [f"blocked {s}" for s in blocked_sids]


def fingerprint(view) -> tuple | None:
    """What of a view the feed decides on: a step is skipped while this is unchanged (an idle fleet)."""
    if not isinstance(view, dict) or not isinstance(view.get("ships"), list):
        return None
    out = [view.get("state")]
    for s in view["ships"]:
        if isinstance(s, dict):
            st = s.get("status") if isinstance(s.get("status"), dict) else None
            out.append((s.get("role"), s.get("name"), s.get("session_id"), s.get("open"), st is None,
                        *((st or {}).get(k) for k in ("state", "updated_at", "kind", "msg"))))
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
    p.add_argument("--timeout", type=float, default=SHIPS_TIMEOUT_S)
    a = p.parse_args(argv)
    need = [] if a.probe else ["inbox", "launcher", "root", "now"] + ([] if a.once else ["beat"])
    missing = [f"--{n}" for n in need if getattr(a, n) is None]
    if missing:
        p.error("missing " + ", ".join(missing))
    return a


def ships_status(args, background: bool):
    """A RexStatus for plain `__ships --json` (no --wide: the feed needs none of it) bounded at --timeout, the
    follower's own bound."""
    from agent_panel.launcher import run_bounded
    from agent_panel.rexstatus import RexStatus

    def runner(argv, **kw):
        return run_bounded(argv, **{**kw, "timeout": args.timeout})
    return RexStatus(runner=runner, exe=args.launcher, background=background, wide=False)


def once(args, fetch=None) -> int:
    """One check (`--once`): read `__ships`, step, write --now. 3 when the read failed."""
    fetch = fetch or ships_status(args, background=False).fetch
    lines = BlockFeed(args.inbox).step(fetch(args.root))
    if lines is None:
        return 3
    _write_atomic(args.now, "".join(f"{x}\n" for x in lines))
    return 0


def run(args, live=None, loop_s: float = LOOP_S, loops: int | None = None) -> int:
    """The feed's loop (see the module docstring). `live`, `loop_s` and `loops` (a bound on the loops) are for tests."""
    from agent_panel.rexstream import RexLive

    stop = []
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: stop.append(1))
    parent = os.getppid()
    live = live or RexLive(ships_status(args, background=True))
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
                    lines = feed.step(view)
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
            BlockFeed._unlink(f)
    return 0


def main(argv=None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.probe:
        print(PROBE_REPLY)
        return 0
    if args.once:
        return once(args)
    return run(args)
