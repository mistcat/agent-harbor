"""The real block feed under the real follower (feat-9), end to end on the suite's private Rex server: `agent-session
inbox --follow` runs this checkout's `agent-panel __blockfeed` (through a wrapper named by AGENT_HARBOR_BLOCKFEED),
which reads the server's event stream with the packaged watch.lua. Fake Claudes report their status (STATUS_CLAUDE)."""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.helpers import WAIT_S, wait_until
from tests.test_outcomes import Status, blocked_dedupe, controller, follower, inbox_files, new, read_report

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def status(world):
    return Status(world)


@pytest.fixture
def feed_env(world, tmp_path):
    wrapper = tmp_path / "feed"
    wrapper.write_text(f"#!/bin/sh\nPYTHONPATH={ROOT} exec {sys.executable} -c "
                       "'import sys; from agent_panel.cli import main; sys.exit(main())' \"$@\"\n")
    wrapper.chmod(0o755)
    return {**world.env, "AGENT_HARBOR_BLOCKFEED": str(wrapper)}


@pytest.fixture
def followers():
    started = []
    yield started
    for f in started:
        if f.proc.poll() is None:
            f.proc.kill()
            f.proc.wait()
    for pid in feed_pids_left:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    feed_pids_left.clear()


feed_pids_left: list[int] = []


def state_dir(world) -> Path:
    return world.state / "agent-session" / "proj"


def beat(world) -> dict:
    try:
        text = (state_dir(world) / "inbox.heartbeat").read_text()
    except FileNotFoundError:
        return {}
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def feed_beat(world) -> dict:
    for p in state_dir(world).glob("blockfeed.*.beat"):
        try:
            return dict(line.split("=", 1) for line in p.read_text().splitlines() if "=" in line)
        except FileNotFoundError:
            continue
    return {}


def feed_pid(world) -> int:
    wait_until(lambda: feed_beat(world).get("pid"))
    pid = int(feed_beat(world)["pid"])
    feed_pids_left.append(pid)
    return pid


def children(pid: int) -> list[int]:
    out = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "ppid="], capture_output=True, text=True).stdout
    return [int(a) for a, b in (line.split() for line in out.splitlines()) if int(b) == pid]


def alive(pid: int) -> bool:
    st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(st) and not st.startswith("Z")


def start(world, feed_env, followers, detector="stream"):
    f = follower(world, env=feed_env)
    followers.append(f)
    wait_until(lambda: beat(world).get("detector") == detector, timeout=WAIT_S + 10)
    return f


def test_the_feed_reports_a_block_seen_on_the_stream(world, status, feed_env, followers):
    controller(world)
    new(world, "a1")
    status.set("a1", "working")
    status.wait("a1", "working")
    f = start(world, feed_env, followers)
    pid = feed_pid(world)
    t0 = time.monotonic()
    status.set("a1", "blocked", "question", "Which branch should I use?")
    m = read_report(f)
    latency = time.monotonic() - t0
    assert (m["name"], m["body"]) == ("a1", "blocked (question): Which branch should I use?")
    st = status.wait("a1", "blocked")
    assert blocked_dedupe(world, "a1").read_text().splitlines()[0] == st["updated_at"]
    assert f.quiet(1.5)  # once
    assert latency < 5, latency
    assert beat(world)["detector"] == "stream"
    assert f.stop() == 0
    wait_until(lambda: not alive(pid))  # the feed went with the follower
    assert not list(state_dir(world).glob("blockfeed.*")) and not list(state_dir(world).glob("blocked.*.now"))
    assert f.proc.stderr.read() == ""


def test_a_killed_feed_leaves_the_poll_to_report(world, status, feed_env, followers):
    controller(world)
    new(world, "a1")
    f = start(world, feed_env, followers)
    os.kill(feed_pid(world), signal.SIGKILL)
    status.set("a1", "blocked", "permission", "May I?")
    m = read_report(f)
    assert (m["name"], m["body"]) == ("a1", "blocked (permission): May I?")
    assert f.quiet(3)  # the restarted feed adopts the poll's marker: not reported again
    wait_until(lambda: beat(world).get("detector") == "stream", timeout=WAIT_S + 10)  # back on the stream
    assert len(inbox_files(world)) == 1
    assert f.stop() == 0


def test_a_lost_stream_falls_back_to_the_feeds_poll(world, status, feed_env, followers):
    controller(world)
    new(world, "a1")
    f = start(world, feed_env, followers)
    pid = feed_pid(world)
    for c in children(pid):  # the watch.lua stream child (and any __ships call in flight)
        os.kill(c, signal.SIGKILL)
    wait_until(lambda: beat(world).get("detector") == "poll")
    status.set("a1", "blocked", "question", "Still there?")
    m = read_report(f)
    assert m["body"] == "blocked (question): Still there?"
    assert f.quiet(1.5)
    assert f.stop() == 0


def test_an_absent_feed_command_is_todays_follower(world, status, followers):
    """No feed (the suite's default, AGENT_HARBOR_BLOCKFEED empty): the poll alone, detector=bash."""
    controller(world)
    new(world, "a1")
    f = follower(world)
    followers.append(f)
    status.set("a1", "blocked", "question", "Poll me")
    m = read_report(f)
    assert m["body"] == "blocked (question): Poll me"
    wait_until(lambda: beat(world).get("detector") == "bash")
    assert not list(state_dir(world).glob("blockfeed.*"))
    assert f.stop() == 0


def test_a_follower_killed_hard_takes_its_feed_and_the_next_sweeps_its_files(world, status, feed_env, followers):
    """A follower ended with SIGKILL (no trap runs): its feed sees its parent change and exits; the next follower
    sweeps the files it left and doesn't repeat a report the first one made."""
    controller(world)
    new(world, "a1")
    f = start(world, feed_env, followers)
    pid = feed_pid(world)
    status.set("a1", "blocked", "question", "Once only?")
    read_report(f)
    dead = f.proc.pid
    f.proc.kill()
    f.proc.wait()
    wait_until(lambda: not alive(pid))  # the feed noticed its parent went
    g = follower(world, env=feed_env)
    followers.append(g)
    wait_until(lambda: not list(state_dir(world).glob(f"*.{dead}.*")))  # swept
    wait_until(lambda: beat(world).get("detector") == "stream" and beat(world).get("pid") == str(g.proc.pid),
               timeout=WAIT_S + 10)
    feed_pid(world)  # the new feed, for cleanup
    assert g.quiet(2)  # the episode is the same one: not reported again
    assert g.stop() == 0


def test_done_removes_the_marker(world, status, feed_env, followers):
    """A missing ship never ends an episode, so `done` does: it removes its agent's marker, and a re-made agent of
    that name starts clean."""
    controller(world)
    new(world, "a1")
    f = start(world, feed_env, followers)
    feed_pid(world)
    status.set("a1", "blocked", "question", "Done soon?")
    read_report(f)
    wait_until(blocked_dedupe(world, "a1").exists)
    r = world.session("done", "a1", "--force")
    assert r.returncode == 0, r.stderr
    assert not blocked_dedupe(world, "a1").exists()
    assert f.stop() == 0


def test_an_agent_panel_that_breaks_mid_run_drops_to_the_bash_check(world, status, feed_env, followers, tmp_path):
    """Present but broken: the agent-panel answered the probe and ran the feed, then its Python breaks (an upgrade
    under it: it now dies on import). The feed dies, every --once dies, and the pure-bash check reports the block in
    the same pass."""
    broken = tmp_path / "broken"
    wrapper = Path(feed_env["AGENT_HARBOR_BLOCKFEED"])
    body = wrapper.read_text()
    wrapper.write_text(body.replace("#!/bin/sh\n", f"#!/bin/sh\n[ -e {broken} ] && exec {sys.executable} -c "
                                                   "'import agent_panel_gone_after_an_upgrade'\n", 1))
    controller(world)
    new(world, "a1")
    f = start(world, feed_env, followers)
    pid = feed_pid(world)
    broken.write_text("")
    os.kill(pid, signal.SIGKILL)  # the running feed goes too
    status.set("a1", "blocked", "question", "Still reported?")
    m = read_report(f)
    assert m["body"] == "blocked (question): Still reported?"
    wait_until(lambda: beat(world).get("detector") == "bash")
    assert f.quiet(1.5)
    assert f.stop() == 0


def test_a_gone_agents_marker_is_swept(world, status, feed_env, followers):
    """With the real launcher's `__ships`: a marker of an agent that is neither listed nor has a worktree goes when
    the feed first reads, and the launcher's layout (each worktree under `worktrees`) is the one the sweep relies on.
    (A not-listed agent whose worktree is there keeps its marker: tests/test_blockfeed.py.)"""
    controller(world)
    new(world, "a1")
    blocked = state_dir(world) / "blocked"
    blocked.mkdir(parents=True, exist_ok=True)
    (blocked / "ghost").write_text("2026-12-01T00:00:00Z\n")
    (blocked / "a1").write_text("2026-12-01T00:00:00Z\n")
    status.set("a1", "working")
    status.wait("a1", "working")
    start(world, feed_env, followers)
    wait_until(lambda: not (blocked / "ghost").exists())
    ships = json.loads(world.session("__ships", "--json").stdout)
    a1 = next(s for s in ships["ships"] if s["name"] == "a1")
    assert Path(a1["path"]).parent == Path(ships["worktrees"])  # the layout the sweep relies on
    assert followers[0].stop() == 0
