"""The inbox follower with its block feed (feat-9): a copy of bin/agent-session-inbox beside a fake `agent-session`
(as tests/test_follower_app.py's, logging each `__ships` call) and a stub feed named by AGENT_HARBOR_BLOCKFEED.

The stub writes the --beat and --now files the real feed (agent_panel/blockfeed.py) writes, steered by control files
beside it: feed-mode (stream|poll), feed-view (ok|none), feed-now (the --now contents), feed-old (beats 100 s old),
feed-silent (alive, no beats), feed-die (exit 3). It logs `start`, `term` and `die` lines to feed.log. No Rex server is
involved: the follower's choice between the feed and its own `__ships` poll is what is under test."""
import json
import os
import queue
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

import pytest
from tests.helpers import WAIT_S, wait_until

INBOX_SCRIPT = Path(__file__).resolve().parent.parent / "bin" / "agent-session-inbox"

FAKE_LAUNCHER = r"""#!/bin/sh
d="$(cd "$(dirname "$0")" && pwd)"
case "$1" in
  __ships) echo ships >>"$d/ships.log"; cat "$d/ships.json" ;;
  __app) echo "$2 $3" >>"$d/app.log"; exit 0 ;;
  *) exit 2 ;;
esac
"""

STUB_FEED = r"""#!/bin/sh
d="$(cd "$(dirname "$0")" && pwd)"
case " $* " in
  *" --probe "*) [ -e "$d/probe-wrong" ] && { echo "nope"; exit 0; }; echo "blockfeed 1"; exit 0 ;;
esac
all="$*" beat="" now="" once=""
for a in "$@"; do [ "$a" = --once ] && once=1; done
while [ $# -gt 0 ]; do
  case "$1" in --beat) beat="$2"; shift 2 ;; --now) now="$2"; shift 2 ;; *) shift ;; esac
done
if [ -n "$once" ]; then  # one check: the rc in once-rc (5, can't run, unless set), --now from once-now
  echo "once" >>"$d/once.log"; echo "once" >>"$d/events.log"
  [ -e "$d/once-now" ] && cp "$d/once-now" "$now"
  exit "$(cat "$d/once-rc" 2>/dev/null || echo 5)"
fi
echo "start $$ $all" >>"$d/feed.log"
trap 'echo "term $$" >>"$d/feed.log"; echo "term $$" >>"$d/events.log"; rm -f "$beat" "$now"; exit 0' TERM INT
while :; do
  if [ -e "$d/feed-die" ]; then echo "die $$" >>"$d/feed.log"; exit 3; fi
  if [ ! -e "$d/feed-silent" ]; then
    at=$(date +%s); [ -e "$d/feed-old" ] && at=$((at - 100))
    mode=$(cat "$d/feed-mode" 2>/dev/null || echo stream); view=$(cat "$d/feed-view" 2>/dev/null || echo ok)
    printf 'pid=%s\nat=%s\nmode=%s\nview=%s\n' "$$" "$at" "$mode" "$view" >"$beat.t" && mv "$beat.t" "$beat"
    if [ -e "$d/feed-now" ]; then cp "$d/feed-now" "$now.t" && mv "$now.t" "$now"; fi
  fi
  sleep 0.3 &
  wait $!
done
"""


class Rig:
    def __init__(self, tmp):
        self.dir = tmp / "bin"
        self.dir.mkdir()
        shutil.copy(INBOX_SCRIPT, self.dir / "agent-session-inbox")
        for name, body in (("agent-session", FAKE_LAUNCHER), ("feed", STUB_FEED)):
            (self.dir / name).write_text(body)
            (self.dir / name).chmod(0o755)
        self.state = tmp / "state"
        self.state.mkdir()
        self.inbox = tmp / "inbox"
        self.inbox.mkdir()
        self.beat = self.state / "inbox.heartbeat"
        self.set_ships([])
        self.proc = None
        self.lines = queue.Queue()

    def set_ships(self, ships):
        tmp = self.dir / "ships.json.tmp"
        tmp.write_text(json.dumps({"state": str(self.state), "ships": ships}))
        tmp.rename(self.dir / "ships.json")

    def ctl(self, name, text=""):
        (self.dir / name).write_text(text)

    def unctl(self, name):
        (self.dir / name).unlink(missing_ok=True)

    def _lines(self, name):
        p = self.dir / name
        return p.read_text().splitlines() if p.exists() else []

    def ships_calls(self):
        return len(self._lines("ships.log"))

    def wait_polls(self, n=3):
        """Wait until `n` more polling passes have called `__ships`: the positive sign before a "nothing happens"
        assertion, for a follower that polls."""
        target = self.ships_calls() + n
        wait_until(lambda: self.ships_calls() >= target)

    def wait_beats(self, n=3):
        """Wait until the follower has written its heartbeat `n` more times (each pass renames a new file over it):
        the positive sign for a follower that trusts the feed and so doesn't poll."""
        seen = [self._ino()]

        def more():
            ino = self._ino()
            if ino is not None and ino != seen[-1]:
                seen.append(ino)
            return len(seen) > n
        wait_until(more)

    def _ino(self):
        try:
            return os.stat(self.beat).st_ino
        except FileNotFoundError:
            return None

    def feed_log(self):
        return self._lines("feed.log")

    def app_log(self):
        return self._lines("app.log")

    def starts(self):
        return [line for line in self.feed_log() if line.startswith("start ")]

    def beat_of(self):
        try:
            return dict(line.split("=", 1) for line in self.beat.read_text().splitlines())
        except FileNotFoundError:
            return {}

    def start(self, feed="stub", collapse="1", grace=None, beat=True):
        env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_SESSION_")}
        if feed is None:  # unset: the follower looks for agent-panel itself
            env.pop("AGENT_HARBOR_BLOCKFEED", None)
        else:
            env["AGENT_HARBOR_BLOCKFEED"] = str(self.dir / "feed") if feed == "stub" else feed
        env["AGENT_SESSION_COLLAPSE_AGENTS"] = collapse
        if beat:
            env["AGENT_SESSION_HEARTBEAT"] = str(self.beat)
        if grace is not None:
            env["AGENT_HARBOR_FEED_GRACE_S"] = str(grace)
        self.proc = subprocess.Popen([str(self.dir / "agent-session-inbox"), str(self.inbox), "--follow",
                                      "--interval", "0.2"], env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, cwd=self.dir)
        threading.Thread(target=lambda: [self.lines.put(l) for l in self.proc.stdout], daemon=True).start()

    def stop(self):
        self.proc.send_signal(signal.SIGTERM)
        try:
            return self.proc.wait(timeout=WAIT_S)  # as the other followers' helpers: a loaded full run is slow
        except subprocess.TimeoutExpired:  # say what the follower and its children were doing, then fail
            tree = subprocess.run(["ps", "-A", "-o", "pid,ppid,stat,etime,command"], capture_output=True,
                                  text=True).stdout
            mine = [line for line in tree.splitlines() if str(self.proc.pid) in line.split()[:2]]
            raise AssertionError(f"follower {self.proc.pid} didn't stop: {mine}; feed log {self.feed_log()}")


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    yield r
    if r.proc and r.proc.poll() is None:
        r.proc.kill()
        r.proc.wait()
    for line in r.starts():  # no stub left behind, whatever the test did
        pid = int(line.split()[1])
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def ship(name, sid, state="blocked", updated="2026-12-07T10:00:00Z"):
    status = {"state": state, "kind": "question", "msg": "Go?"}
    if updated is not None:
        status["updated_at"] = updated
    return {"name": name, "role": "agent", "open": True, "session_id": sid, "status": status}


def reports(rig):
    return sorted(p.name for p in [*rig.inbox.glob("a*"), *(rig.inbox / "read").glob("a*")])


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()[:1] \
        not in ("", "Z")


def feed_beating(rig):
    """Wait until the feed has written beats for a few passes: a block set after this is seen by a pass that judged
    the feed, not by the first pass (which polls before any beat exists)."""
    wait_until(lambda: list(rig.state.glob("blockfeed.*.beat")))
    rig.wait_polls(2)  # a whole pass after the beat existed (these feeds are never trusted: every pass polls)


def trusted(rig):
    """Wait until the follower trusts the feed: its heartbeat names the feed's detector."""
    wait_until(lambda: rig.beat_of().get("detector") in ("stream", "poll"))


# ---- a healthy feed: the follower stops polling, names the detector, unfurls from --now --------------------

def test_a_trusted_feed_replaces_the_poll(rig):
    rig.set_ships([ship("a1", "session:s1")])  # a poll would report this: the feed (a stub) never does
    rig.start()
    trusted(rig)
    assert rig.beat_of()["detector"] == "stream"
    calls = rig.ships_calls()
    rig.wait_beats(4)  # several passes
    assert rig.ships_calls() == calls  # no __ships call while the feed is trusted
    (start,) = rig.starts()
    args = start.split()
    assert args[2] == "__blockfeed" and "--inbox" in args and "--launcher" in args and "--root" in args
    assert args[args.index("--interval") + 1] == "0.2"
    assert rig.stop() == 0


def test_the_feeds_poll_mode_is_named(rig):
    rig.ctl("feed-mode", "poll\n")
    rig.start()
    wait_until(lambda: rig.beat_of().get("detector") == "poll")
    assert rig.stop() == 0


def test_unfurl_and_collapse_follow_the_feeds_blocked_sessions(rig):
    rig.ctl("feed-now", "unfurl session:s1\nblocked session:s1\nblocked session:s2\n")
    rig.start()
    wait_until(lambda: "expand session:s1" in rig.app_log())
    assert "expand session:s2" not in rig.app_log()  # blocked, but not one to unfold (no report-able name)
    rig.ctl("feed-now", "")
    wait_until(lambda: "collapse session:s1" in rig.app_log())
    assert rig.stop() == 0


def test_no_now_file_changes_nothing(rig):
    """A trusted feed whose --now file is missing for a pass must not read as "nothing blocked" (a collapse)."""
    rig.ctl("feed-now", "unfurl session:s1\nblocked session:s1\n")
    rig.start()
    wait_until(lambda: "expand session:s1" in rig.app_log())
    rig.unctl("feed-now")
    (rig.state / f"blocked.{rig.proc.pid}.now").unlink()
    rig.wait_beats(3)
    assert "collapse session:s1" not in rig.app_log()
    assert rig.stop() == 0


# ---- the fallback: killed, dying, stale, blind, missing ------------------------------------------------------

def test_a_killed_feed_falls_back_to_the_poll_and_is_started_again(rig):
    rig.start()
    trusted(rig)
    pid = int(rig.starts()[0].split()[1])
    os.kill(pid, signal.SIGKILL)
    rig.set_ships([ship("a1", "session:s1")])
    wait_until(lambda: reports(rig) == ["a1-" + reports(rig)[0].split("-", 1)[1]] if reports(rig) else False)
    assert rig.beat_of().get("detector") in ("bash", "stream")  # bash while it polled; the feed once back
    wait_until(lambda: len(rig.starts()) == 2, timeout=WAIT_S + 5)  # after the first backoff (2 s)
    trusted(rig)
    assert len(reports(rig)) == 1  # reported once, by the poll
    assert rig.stop() == 0


def test_a_feed_that_keeps_dying_is_restarted_with_backoff(rig):
    rig.ctl("feed-die")
    rig.set_ships([ship("a1", "session:s1")])
    t0 = time.monotonic()
    rig.start()
    wait_until(lambda: reports(rig))  # the poll reports meanwhile
    wait_until(lambda: len(rig.starts()) >= 3, timeout=WAIT_S + 10)
    # Starts at 0, then after backoffs of 2 and 4 s: the third comes no sooner than 6 s after the first (a loaded run
    # only makes it later), never one per pass.
    assert time.monotonic() - t0 >= 5
    wait_until(lambda: rig.beat_of().get("detector") == "bash")
    assert rig.stop() == 0


def test_a_stale_beat_falls_back_at_once_and_is_restarted_after_the_grace(rig):
    rig.ctl("feed-old")
    rig.start(grace=5)
    feed_beating(rig)
    rig.set_ships([ship("a1", "session:s1")])
    wait_until(lambda: reports(rig))  # the beat is never trusted: the poll reports
    first = int(rig.starts()[0].split()[1])
    wait_until(lambda: f"term {first}" in rig.feed_log(), timeout=WAIT_S + 5)  # stopped after the grace
    wait_until(lambda: len(rig.starts()) >= 2, timeout=WAIT_S + 5)
    assert not alive(first)
    assert rig.stop() == 0


def test_a_silent_feed_is_stopped_after_the_grace(rig):
    rig.start(grace=2)
    trusted(rig)
    rig.ctl("feed-silent")
    first = int(rig.starts()[0].split()[1])
    wait_until(lambda: rig.beat_of().get("detector") == "bash", timeout=WAIT_S + 5)  # stale after FEED_STALE_S
    wait_until(lambda: f"term {first}" in rig.feed_log(), timeout=WAIT_S + 5)
    assert rig.stop() == 0


@pytest.mark.parametrize("view", ["none", "stale"])
def test_a_blind_feed_is_not_trusted(rig, view):
    rig.ctl("feed-view", view + "\n")
    rig.start()
    feed_beating(rig)
    rig.set_ships([ship("a1", "session:s1")])
    wait_until(lambda: reports(rig))
    wait_until(lambda: rig.beat_of().get("detector") == "bash")  # the beat after the pass that reported
    assert rig.stop() == 0


def test_a_missing_feed_command_is_the_plain_poll(rig):
    rig.set_ships([ship("a1", "session:s1")])
    rig.start(feed=str(rig.dir / "no-such-feed"))
    wait_until(lambda: reports(rig))
    wait_until(lambda: rig.beat_of().get("detector") == "bash")
    assert rig.feed_log() == []
    assert rig.stop() == 0
    assert rig.proc.stderr.read() == ""


def test_an_empty_switch_means_no_feed(rig):
    rig.start(feed="")
    wait_until(lambda: rig.beat_of().get("detector") == "bash")
    assert rig.feed_log() == []
    assert rig.stop() == 0


def test_no_heartbeat_path_means_no_feed(rig):
    rig.set_ships([ship("a1", "session:s1")])
    rig.start(beat=False)
    wait_until(lambda: reports(rig))
    rig.wait_polls()
    assert rig.feed_log() == []
    assert rig.stop() == 0


# ---- the follower's end takes the feed with it -----------------------------------------------------------------

def test_sigterm_stops_the_feed_and_removes_its_files(rig):
    rig.ctl("feed-now", "")
    rig.start()
    trusted(rig)
    pid = int(rig.starts()[0].split()[1])
    assert rig.stop() == 0
    assert f"term {pid}" in rig.feed_log()
    assert not alive(pid)
    assert list(rig.state.glob("blockfeed.*")) == [] and list(rig.state.glob("blocked.*.now")) == []


def test_a_stuck_feed_is_killed_when_the_follower_stops(rig):
    stubborn = STUB_FEED.replace("trap 'echo \"term $$\" >>\"$d/feed.log\"; rm -f \"$beat\" \"$now\"; exit 0' TERM INT",
                                 "trap '' TERM INT")
    (rig.dir / "feed").write_text(stubborn)
    rig.start()
    trusted(rig)
    pid = int(rig.starts()[0].split()[1])
    assert rig.stop() == 0
    wait_until(lambda: not alive(pid))


def test_files_of_a_gone_follower_are_swept_at_start(rig):
    dead = subprocess.Popen(["true"])
    dead.wait()
    for name in (f"blockfeed.{dead.pid}.beat", f"blocked.{dead.pid}.now"):
        (rig.state / name).write_text("x\n")
    rig.start(feed="")
    wait_until(lambda: not list(rig.state.glob(f"*.{dead.pid}.*")))
    assert rig.stop() == 0


# ---- the poll's absent-listing fix (the feed's rule, in the fallback too) ------------------------------------

def test_a_ship_missing_from_one_listing_keeps_its_marker_in_the_poll(rig):
    rig.set_ships([ship("a1", "session:s1")])
    rig.start(feed="")
    wait_until(lambda: len(reports(rig)) == 1)
    rig.set_ships([])  # a listing without a1 (a failed worktree listing)
    rig.wait_polls()
    assert (rig.state / "blocked" / "a1").exists()
    rig.set_ships([ship("a1", "session:s1")])
    rig.wait_polls()
    assert len(reports(rig)) == 1  # not reported again
    rig.set_ships([ship("a1", "session:s1", state="working")])
    wait_until(lambda: not (rig.state / "blocked" / "a1").exists())  # listed, not blocked: the episode is over
    assert rig.stop() == 0


def test_a_missing_ship_keeps_its_marker_however_long(rig):
    """No absence count (follow-up 1): a marker goes only when a read lists the agent unblocked, or by `done`."""
    rig.set_ships([ship("a1", "session:s1")])
    rig.start(feed="")
    wait_until(lambda: (rig.state / "blocked" / "a1").exists())
    rig.set_ships([])
    rig.wait_polls(25)  # more passes than the old FORGET_AFTER
    assert (rig.state / "blocked" / "a1").exists()
    assert rig.stop() == 0


def test_the_bash_check_marker_is_the_episode_alone(rig):
    rig.set_ships([ship("a1", "session:s1")])
    rig.start(feed="")
    wait_until(lambda: (rig.state / "blocked" / "a1").exists())
    assert (rig.state / "blocked" / "a1").read_text() == "2026-12-07T10:00:00Z\n"
    assert rig.stop() == 0


def test_the_bash_check_keeps_the_marker_of_a_ship_with_no_status(rig):
    """A listed ship with `status: null` is a gap in the reads, not an end (as the feed's rule)."""
    rig.set_ships([ship("a1", "session:s1")])
    rig.start(feed="")
    wait_until(lambda: (rig.state / "blocked" / "a1").exists())
    gap = ship("a1", "session:s1")
    gap["status"] = None
    rig.set_ships([gap])
    rig.wait_polls(3)
    assert (rig.state / "blocked" / "a1").exists()
    rig.set_ships([ship("a1", "session:s1")])
    rig.wait_polls(3)
    assert len(reports(rig)) == 1
    assert rig.stop() == 0


# ---- finding the feed with the switch unset: the install the controller runs ---------------------------------

def place_agent_panel(rig, where: Path):
    """A stub `agent-panel` at `where`, logging and reading its controls in the rig's bin/ wherever it sits."""
    where.parent.mkdir(parents=True, exist_ok=True)
    where.write_text(STUB_FEED.replace('d="$(cd "$(dirname "$0")" && pwd)"', f'd="{rig.dir}"'))
    where.chmod(0o755)


def test_unset_finds_the_agent_panel_beside_the_launcher(rig):
    """A venv install: agent-session, agent-session-inbox and agent-panel share bin/."""
    place_agent_panel(rig, rig.dir / "agent-panel")
    rig.start(feed=None)
    trusted(rig)
    (start,) = rig.starts()
    assert start.split()[2] == "__blockfeed"
    assert rig.stop() == 0


def test_unset_finds_the_clones_venv(rig):
    """A clone: bin/ beside .venv/bin/agent-panel (how ~/.local/bin's symlinks resolve)."""
    place_agent_panel(rig, rig.dir.parent / ".venv" / "bin" / "agent-panel")
    rig.start(feed=None)
    trusted(rig)
    assert rig.starts()[0].split()[2] == "__blockfeed"
    assert rig.stop() == 0


# ---- follow-up 1: one hiccup, --once, the probe, temp files ---------------------------------------------------

def test_one_untrusted_beat_after_long_trust_does_not_kill_the_feed(rig):
    """The grace runs from the last good beat, not the feed's start: a feed trusted past the grace window survives a
    hiccup shorter than the grace (the follower waits it out: no check of its own beside a live feed)."""
    rig.start(grace=4)
    trusted(rig)
    t0 = time.monotonic()
    while time.monotonic() - t0 < 5:  # trusted for longer than the grace
        rig.wait_beats(1)
    rig.ctl("feed-old")  # its beats read old: not trusted
    wait_until(lambda: rig.beat_of().get("detector") == "waiting")
    rig.unctl("feed-old")
    wait_until(lambda: rig.beat_of().get("detector") == "stream")
    assert len(rig.starts()) == 1 and not [l for l in rig.feed_log() if l.startswith("term ")]
    assert rig.ships_calls() == 0 and rig._lines("once.log") == []  # nothing checked beside it
    assert rig.stop() == 0


def test_nothing_checks_beside_a_live_untrusted_feed_and_it_is_stopped_first(rig):
    """One writer at a time: while a feed it doesn't trust lives, the follower runs neither --once nor the bash
    check; when the grace is over it stops the feed, and only then checks."""
    rig.ctl("feed-view", "none\n")
    rig.ctl("once-rc", "0\n")
    rig.start(grace=3)
    wait_until(lambda: list(rig.state.glob("blockfeed.*.beat")))
    wait_until(lambda: rig.beat_of().get("detector") == "waiting")
    assert rig._lines("once.log") == [] and rig.ships_calls() == 0
    wait_until(lambda: rig._lines("once.log"), timeout=WAIT_S + 5)
    events = rig._lines("events.log")
    first = int(rig.starts()[0].split()[1])
    assert events[0] == f"term {first}" and events[1] == "once", events  # stopped first, then checked
    assert rig.stop() == 0


def test_an_untrusted_pass_runs_the_rule_once_not_the_bash_check(rig):
    rig.ctl("feed-view", "none\n")
    rig.ctl("once-rc", "0\n")
    rig.ctl("once-now", "unfurl session:s1\nblocked session:s1\n")
    rig.set_ships([ship("a1", "session:s1")])  # a bash check would report this: --once (a stub) doesn't
    rig.start()
    wait_until(lambda: len(rig._lines("once.log")) >= 3)
    wait_until(lambda: "expand session:s1" in rig.app_log())  # unfurled from --once's blocked sessions
    assert rig.ships_calls() == 0 and reports(rig) == []
    assert rig.stop() == 0


def test_a_once_that_cannot_read_rex_skips_the_pass(rig):
    rig.ctl("feed-view", "none\n")
    rig.ctl("once-rc", "3\n")
    rig.set_ships([ship("a1", "session:s1")])
    rig.start()
    wait_until(lambda: len(rig._lines("once.log")) >= 3)
    assert rig.ships_calls() == 0 and reports(rig) == []
    assert rig.stop() == 0


@pytest.mark.parametrize("rc", ["1", "5"])
def test_a_once_that_cannot_run_falls_back_to_the_bash_check(rig, rc):
    """A present but broken agent-panel (it exits 1, as a Python dying on import does) drops that same pass to the
    pure-bash check: the block is still reported."""
    rig.ctl("feed-view", "none\n")
    rig.ctl("once-rc", rc + "\n")
    rig.set_ships([ship("a1", "session:s1")])
    rig.start()
    wait_until(lambda: reports(rig))
    assert rig.ships_calls() >= 1
    assert rig.stop() == 0


def test_a_feed_without_blockfeed_is_said_once_and_not_restarted(rig):
    rig.ctl("probe-wrong")
    rig.set_ships([ship("a1", "session:s1")])
    rig.start()
    wait_until(lambda: reports(rig))
    rig.wait_polls(5)
    assert rig.starts() == [] and rig._lines("once.log") == []
    wait_until(lambda: rig.beat_of().get("detector") == "bash")
    assert rig.stop() == 0
    err = rig.proc.stderr.read()
    assert err.count("has no block feed") == 1, err


def test_the_feeds_temp_files_are_swept_by_dead_pid(rig):
    dead = subprocess.Popen(["true"])
    dead.wait()
    live = os.getpid()
    gone = [rig.state / f"blockfeed.{live}.beat.{dead.pid}.tmp", rig.state / f"blocked.{live}.now.{dead.pid}.tmp"]
    kept = rig.state / f"blockfeed.{live}.beat.{live}.tmp"
    for f in (*gone, kept):
        f.write_text("x\n")
    rig.start(feed="")
    wait_until(lambda: not any(f.exists() for f in gone))
    assert kept.exists()  # its writer is alive
    assert rig.stop() == 0


# ---- upgrade: an old follower and the new markers ----------------------------------------------------------

PRE_FEAT_9 = "5f130e0"  # master before feat-9: its follower wrote one-line markers


def test_an_old_follower_reads_new_markers_as_reported(rig):
    """A follower started before the upgrade keeps running: it reads a marker's first line, the episode, so the new
    two-line marker (episode, then when) reads as already reported."""
    old = subprocess.run(["git", "-C", str(INBOX_SCRIPT.parent.parent), "show", f"{PRE_FEAT_9}:bin/agent-session-inbox"],
                         capture_output=True, text=True)
    if old.returncode != 0:
        pytest.skip(f"{PRE_FEAT_9} isn't in this clone's history")
    (rig.dir / "agent-session-inbox").write_text(old.stdout)
    (rig.state / "blocked").mkdir()
    (rig.state / "blocked" / "a1").write_text("2026-12-07T10:00:00Z\n1797040000.000000\n")
    rig.set_ships([ship("a1", "session:s1")])
    rig.start(feed="")
    rig.wait_polls(3)
    assert reports(rig) == []
    assert rig.stop() == 0
