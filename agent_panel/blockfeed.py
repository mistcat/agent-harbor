"""The inbox follower's block feed (feat-9): the part of `agent-session inbox --follow` that notices an agent's
Claude is blocked, run on the panel's Rex event stream instead of a `__ships` poll every pass.

    agent-panel __blockfeed --inbox <inbox> --launcher <agent-session> --root <repo> --beat <file> --now <file>
                            [--interval <seconds>]

bin/agent-session-inbox starts it as a child of `--follow` and keeps everything else: printing and claiming the inbox,
its heartbeat, unfurling sessions. The feed reads the repo's ships through RexLive (the watch.lua stream, `__ships`
snapshots under it, polling as RexLive's own fallback) and decides episodes with episodes.EpisodeRule, the panel's
rule. For each new episode of an agent (never the controller; `new`'s names only; a record Rex dated) it writes an
inbox report in the follower's format, then the marker <state>/blocked/<name> (the updated_at). Report first, marker
second: an interrupt can repeat a report, never lose one. The markers are the follower's own files, so the feed and
the follower's bash poll (its fallback) can take over from each other: the feed loads them when it starts, and before
it reports a block it reads that agent's marker again and only adopts the episode when the marker already holds it.

A marker is removed when a read lists the agent not blocked (working, idle, closed), or once the agent has been
missing from FORGET_AFTER snapshots in a row: one listing that misses a ship (a failed worktree listing) keeps it, so
the report isn't sent again when the ship is back.

Each loop (LOOP_S) it writes two files for the follower, each atomically (a temp file, then a rename):
  --beat: pid=<its pid>, at=<epoch seconds>, mode=<stream|starting|poll> (RexLive's), view=<ok|none|stale>
          (whether it has a read to go by: none before the first, stale when the last is over VIEW_MAX_S old, as
          while Rex is down; a stale view decides nothing, so an old "not blocked" never clears a marker), age=<the
          view's age in seconds>. The follower trusts the feed only while this is fresh, its pid is the child's and
          view=ok; otherwise it polls `__ships` itself that pass.
  --now:  the blocked sessions, for the follower's unfurl: `unfurl <session id>` for each agent it may unfold (as
          above), `blocked <session id>` for every blocked agent's session. Written when it changes, and at the first
          read.
It exits on SIGTERM, SIGINT or SIGHUP once the step under way is done (a report it started is finished), and on its
own when its parent changes (the follower died without stopping it), removing both files."""
import argparse
import os
import re
import signal
import sys
import time
from pathlib import Path

from agent_panel.episodes import BEGAN, ENDED, EpisodeRule

VIEW_MAX_S = 10.0  # a view older than this decides nothing (the follower's own FEED_STALE_S: it polls instead)
LOOP_S = 0.5  # how often the feed reads its view (RexLive serves it from memory while the stream is live)
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")  # `new`'s names, as the Stop hook and the follower check
NAME_MAX = 41


def valid_name(name) -> bool:
    return isinstance(name, str) and len(name) <= NAME_MAX and bool(NAME_RE.match(name))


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
            return f.readline().rstrip("\n")
    except OSError:
        return None


class BlockFeed:
    """The feed's decisions, one `__ships` view at a time (pure but for the files it writes; see the module
    docstring). `step` returns the --now lines for the view, or None when the view gives nothing to go by."""

    def __init__(self, inbox: Path, pid: int | None = None, clock=time.time):
        self.inbox = inbox
        self.pid = os.getpid() if pid is None else pid
        self.clock = clock
        self.rule = EpisodeRule()
        self.state: Path | None = None
        self._serial = None
        self.reported: list[str] = []  # names reported, in order (tests and the live check read it)

    def _markers(self) -> Path:
        return self.state / "blocked"

    def _load(self, state: Path) -> None:
        """Take the markers as known episodes (a restart, or the follower's poll before us); drop an earlier scheme's
        <name>.key files."""
        self.state = state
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
                continue
            if valid_name(f.name) and f.is_file():
                seen = _first_line(f)
                if seen:
                    self.rule.known[f.name] = seen

    def _remove_marker(self, name: str) -> None:
        try:
            (self._markers() / name).unlink()
        except OSError:
            pass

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

    def _record(self, name: str, updated: str) -> None:
        try:
            self._markers().mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        _write_atomic(self._markers() / name, updated + "\n")

    def step(self, view: dict | None, serial: int = 0) -> list[str] | None:
        if not isinstance(view, dict) or not isinstance(view.get("ships"), list):
            return None
        state = view.get("state")
        if not isinstance(state, str) or not state.startswith("/"):
            return None
        if self.state != Path(state):
            self._load(Path(state))
        unfurl, blocked_sids, present = [], [], set()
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
                    if _first_line(self._markers() / name) == updated:
                        continue  # the follower's poll reported it already
                    if self.report(name, st):
                        self.reported.append(name)
                        self._record(name, updated)
                    else:
                        self.rule.drop(name)  # not reported: the next read tries again
            else:
                self.rule.see(name, False)
                self._remove_marker(name)  # ended (or a marker the follower's poll left): the next block is new
        if serial != self._serial:  # absence counts per snapshot, not per loop over the same one
            self._serial = serial
            for name in self.rule.forget(present):
                self._remove_marker(name)
        return [f"unfurl {s}" for s in unfurl] + [f"blocked {s}" for s in blocked_sids]


def parse_args(argv):
    p = argparse.ArgumentParser(prog="agent-panel __blockfeed")
    p.add_argument("--inbox", type=Path, required=True)
    p.add_argument("--launcher", required=True)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--beat", type=Path, required=True)
    p.add_argument("--now", type=Path, required=True)
    p.add_argument("--interval", type=float, default=2.0)
    return p.parse_args(argv)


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
    last_now = None
    n = 0
    try:
        while not stop and os.getppid() == parent and (loops is None or n < loops):
            n += 1
            view = live.read(args.root, every=max(args.interval, 0.5))
            age = live.age(args.root) if view is not None else None
            fresh = age is not None and age <= VIEW_MAX_S
            lines = feed.step(view, live.serial(args.root)) if fresh else None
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
    return run(parse_args(sys.argv[1:] if argv is None else argv))
