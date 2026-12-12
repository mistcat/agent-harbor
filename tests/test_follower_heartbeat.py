"""The inbox follower's heartbeat: `--follow` writes the file agent-session names (<state>/inbox.heartbeat, passed in
AGENT_SESSION_HEARTBEAT) with pid, at and interval at the start of each pass, atomically, and a failed write changes
nothing the follower does. Uses the fake launcher of test_follower_app (no Rex server)."""
import json
import os
import signal
import stat
import subprocess
import time
from pathlib import Path

import pytest

from tests.test_follower_app import Rig
from tests.helpers import WAIT_S, wait_until

HELD_LAUNCHER = r"""#!/bin/sh
d="$(cd "$(dirname "$0")" && pwd)"
case "$1" in
  __ships) echo >>"$d/ships.calls"; while [ -e "$d/hold" ]; do sleep 0.05; done; cat "$d/ships.json" ;;
  *) exit 2 ;;
esac
"""


def beat_of(path: Path) -> dict:
    return dict(line.split("=", 1) for line in path.read_text().splitlines())


DEFAULT = object()


def start(rig: Rig, inbox: Path | str, interval="0.2", cwd=None, beat=DEFAULT) -> subprocess.Popen:
    """The follower as bin/agent-session execs it; `beat` is the heartbeat path it is handed (None: none)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_SESSION_")}
    env["AGENT_SESSION_COLLAPSE_AGENTS"] = "0"
    beat = rig.state / "inbox.heartbeat" if beat is DEFAULT else beat
    if beat is not None:
        env["AGENT_SESSION_HEARTBEAT"] = str(beat)
    return subprocess.Popen([str(rig.dir / "agent-session-inbox"), str(inbox), "--follow", "--interval", interval],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=cwd)


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    (r.dir / "agent-session").write_text(HELD_LAUNCHER)
    procs = []
    r.procs = procs
    yield r
    for p in procs:
        if p.poll() is None:
            p.kill()
            p.wait()


@pytest.mark.load_sensitive
def test_a_beat_lands_at_the_start_of_a_pass_before_ships_answers(rig):
    (rig.dir / "hold").touch()  # __ships hangs until this goes
    p = start(rig, rig.inbox)
    rig.procs.append(p)
    hb = rig.state / "inbox.heartbeat"
    wait_until(hb.exists)
    assert (rig.dir / "hold").exists()  # the first pass is still waiting on __ships
    beat = beat_of(hb)
    assert beat["pid"] == str(p.pid)
    assert abs(int(beat["at"]) - time.time()) <= 2
    assert float(beat["interval"]) == 0.2
    (rig.dir / "hold").unlink()


def test_a_long_interval_is_recorded(rig):
    p = start(rig, rig.inbox, interval="30")
    rig.procs.append(p)
    hb = rig.state / "inbox.heartbeat"
    wait_until(hb.exists)
    assert beat_of(hb)["interval"] == "30"


def test_the_beat_lands_where_it_is_named_never_beside_the_inbox(rig, tmp_path):
    """One source for the path (def-4): the follower writes the file it is handed, so an inbox configured inside a
    repo gets no file beside it."""
    inbox = tmp_path / "repo" / "box"
    inbox.mkdir(parents=True)
    p = start(rig, str(inbox) + "/")
    rig.procs.append(p)
    wait_until((rig.state / "inbox.heartbeat").exists)
    assert beat_of(rig.state / "inbox.heartbeat")["pid"] == str(p.pid)
    assert beat_of(rig.state / "inbox.heartbeat")["inbox"] == str(inbox)  # the watched inbox, trailing slash dropped
    assert sorted(f.name for f in inbox.parent.iterdir()) == ["box"]


def test_without_a_named_path_no_beat_is_written(rig, tmp_path):
    """The follower never derives the path itself: run without AGENT_SESSION_HEARTBEAT, it writes none."""
    out = run_briefly(rig, tmp_path / "s" / "inbox", beat=None)
    assert out[0].startswith("== alpha-100\n") and out[1] == ""
    assert not [f for f in tmp_path.rglob("*heartbeat*")]


def test_the_beat_is_replaced_atomically(rig):
    p = start(rig, rig.inbox)
    rig.procs.append(p)
    hb = rig.state / "inbox.heartbeat"
    wait_until(hb.exists)
    old = rig.state / "old-beat"
    os.link(hb, old)  # a reader holding the old file
    first = old.read_text()
    wait_until(lambda: os.stat(hb).st_ino != os.stat(old).st_ino)  # a later pass renamed a new file over it
    assert old.read_text() == first  # the old file was never rewritten in place
    beat = beat_of(hb)
    assert set(beat) == {"pid", "at", "interval", "inbox", "detector"}  # a later pass: it names its detector
    assert beat["detector"] == "bash"  # no block feed (tests/conftest.py no_block_feed): the follower's own poll
    p.send_signal(signal.SIGTERM)
    p.wait(timeout=5)
    assert not [f for f in rig.state.iterdir() if f.name.endswith(".tmp")]


def run_briefly(rig: Rig, inbox: Path, beat=DEFAULT) -> tuple[str, str, int]:
    """One follower with a report waiting, stopped after a few passes: what it printed and its exit code."""
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / "alpha-100").write_text("agent: alpha\n")
    p = start(rig, inbox, beat=beat)
    rig.procs.append(p)
    wait_until((inbox / "read" / "alpha-100").exists, timeout=15)  # inside the loop, so past the trap
    rig.wait_passes()  # a few more passes (each calls __ships)
    p.send_signal(signal.SIGTERM)
    out, err = p.communicate(timeout=WAIT_S)
    return out, err, p.returncode


def test_an_unwritable_directory_changes_nothing_the_follower_does(rig, tmp_path):
    ok = run_briefly(rig, tmp_path / "ok" / "inbox", beat=tmp_path / "ok" / "inbox.heartbeat")
    assert (tmp_path / "ok" / "inbox.heartbeat").exists()
    locked = tmp_path / "locked"
    (locked / "inbox").mkdir(parents=True)
    locked.chmod(stat.S_IRUSR | stat.S_IXUSR)  # the inbox stays writable; the beat beside it can't land
    try:
        bad = run_briefly(rig, locked / "inbox", beat=locked / "inbox.heartbeat")
    finally:
        locked.chmod(0o755)
    assert not (locked / "inbox.heartbeat").exists()
    assert bad == ok
    assert ok[0].startswith("== alpha-100\n") and ok[1] == ""


def test_the_launcher_and_ships_agree_on_where_the_beat_is(world):
    """Through the real launcher on a private Rex server: the path the panel is given (`__ships --json --wide`'s
    heartbeat key) is the one the follower writes, in the state dir."""
    import json
    from tests.test_agent_session import Follower

    r = world.session("__ships", "--json", "--wide")
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    hb = Path(data["heartbeat"])
    assert hb.parent == Path(data["state"])
    f = Follower(world)
    try:
        wait_until(hb.exists)
        assert beat_of(hb)["pid"].isdigit() and beat_of(hb)["interval"] == "0.2"
    finally:
        f.stop()
        f.proc.wait(timeout=5)


@pytest.mark.parametrize("override", [False, True])
def test_the_panel_reads_watching_only_for_its_own_inbox(world, override):
    """Through the real launcher: a follower on the panel's inbox reads watching; one started with an
    AGENT_SESSION_INBOX the panel doesn't share (a scratch inbox, say) writes the same file but names another inbox
    in it, so the panel reads not watching (def-4 review 1)."""
    import time as _time
    from agent_panel.rexstatus import RexStatus
    from agent_panel.statefiles import inbox_watching
    from tests.test_agent_session import Follower, SESSION

    panel_env = dict(world.env)
    if override:
        world.env["AGENT_SESSION_INBOX"] = str(world.tmp / "elsewhere" / "box")
    f = Follower(world)
    try:
        r = world.session("__ships", "--json")
        hb = Path(json.loads(r.stdout)["heartbeat"])
        wait_until(lambda: hb.exists() and beat_of(hb).get("pid") == str(f.proc.pid), timeout=15)
        rex = RexStatus(exe=str(SESSION), background=False, env=panel_env)
        rex.read(world.repo, heartbeat=True)
        assert inbox_watching(rex.heartbeat(world.repo), _time.time()) is (not override)
    finally:
        f.stop()
        f.proc.wait(timeout=5)


def test_a_missing_directory_for_the_beat_is_made_once_at_start(rig, tmp_path):
    beat = tmp_path / "fresh" / "state" / "inbox.heartbeat"  # nothing of it exists yet
    p = start(rig, tmp_path / "fresh" / "state" / "inbox", beat=beat)
    rig.procs.append(p)
    wait_until(beat.exists)


def test_a_temp_file_left_by_a_killed_follower_is_swept_at_start(rig):
    """A follower killed (SIGKILL) between writing its temp file and the mv leaves <beat>.<pid>.tmp behind. The next
    follower removes those whose pid is gone, and leaves a live one's (another follower mid-write) alone."""
    dead = subprocess.Popen(["true"])
    dead.wait()
    hb = rig.state / "inbox.heartbeat"
    stale = rig.state / f"inbox.heartbeat.{dead.pid}.tmp"
    live = rig.state / f"inbox.heartbeat.{os.getpid()}.tmp"
    other = rig.state / "inbox.heartbeat.notapid.tmp"
    for t in (stale, live, other):
        t.write_text("pid=1\n")
    p = start(rig, rig.inbox)
    rig.procs.append(p)
    wait_until(hb.exists)
    assert not stale.exists()
    assert live.exists() and other.exists()


def test_a_live_temp_file_survives_a_ps_shadowed_on_the_path(rig, tmp_path):
    """The sweep asks the system's ps (`command -p ps`), as the rest of the follower does: a ps on PATH that fails
    (Homebrew procps, a stub) must not make a live follower's temp file look dead."""
    shadow = tmp_path / "shadow"
    shadow.mkdir()
    (shadow / "ps").write_text("#!/bin/sh\nexit 1\n")
    (shadow / "ps").chmod(0o755)
    live = rig.state / f"inbox.heartbeat.{os.getpid()}.tmp"
    live.write_text("pid=1\n")
    old_path = os.environ["PATH"]
    os.environ["PATH"] = f"{shadow}:{old_path}"
    try:
        p = start(rig, rig.inbox)
    finally:
        os.environ["PATH"] = old_path
    rig.procs.append(p)
    wait_until((rig.state / "inbox.heartbeat").exists)
    assert live.exists()


def test_a_dead_followers_beat_beside_its_inbox_is_removed_at_start(rig):
    """Migration (def-4 review 1): an older follower wrote <inbox>.heartbeat and its temp files beside the inbox. A
    new follower removes them at start when their pid has gone, and leaves a live one's alone."""
    dead = subprocess.Popen(["true"])
    dead.wait()
    old = rig.inbox.parent / "inbox.heartbeat"
    old.write_text(f"pid={dead.pid}\nat=1\ninterval=2\n")
    stale = rig.inbox.parent / f"inbox.heartbeat.{dead.pid}.tmp"
    live = rig.inbox.parent / f"inbox.heartbeat.{os.getpid()}.tmp"
    for t in (stale, live):
        t.write_text("pid=1\n")
    p = start(rig, str(rig.inbox) + "/")
    rig.procs.append(p)
    wait_until((rig.state / "inbox.heartbeat").exists)
    assert not old.exists() and not stale.exists()
    assert live.exists()


def test_a_live_followers_beat_beside_its_inbox_stays(rig):
    old = rig.inbox.parent / "inbox.heartbeat"
    old.write_text(f"pid={os.getpid()}\nat=1\ninterval=2\n")  # an older follower still running
    p = start(rig, rig.inbox)
    rig.procs.append(p)
    wait_until((rig.state / "inbox.heartbeat").exists)
    assert old.exists()
