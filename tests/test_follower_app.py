"""The inbox follower's unfurl logic on its own: a copy of bin/agent-session-inbox beside a fake `agent-session`.

The fake answers `__ships --json` with whatever ships.json holds (the test rewrites it between polls) and
logs each `__app <action> <session id>` call as a `start` and an `end` line, after an optional delay
(`delay-<action>` or `delay`, seconds) and with exit codes taken one per call from `rc-<action>` (0 once that is used up).
No Rex server is involved.
"""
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
  __ships) echo >>"$d/ships.calls"; cat "$d/ships.json" ;;
  __app)
    echo "start $2 $3" >>"$d/app.log"
    if [ -s "$d/delay-$2" ]; then sleep "$(cat "$d/delay-$2")"; elif [ -s "$d/delay" ]; then sleep "$(cat "$d/delay")"; fi
    rc=0
    f="$d/rc-$2"
    if [ -s "$f" ]; then rc="$(head -n 1 "$f")"; tail -n +2 "$f" >"$f.t"; mv "$f.t" "$f"; fi
    echo "end $2 $3" >>"$d/app.log"
    exit "$rc" ;;
  *) exit 2 ;;
esac
"""


class Rig:
    def __init__(self, tmp):
        self.dir = tmp / "bin"
        self.dir.mkdir()
        shutil.copy(INBOX_SCRIPT, self.dir / "agent-session-inbox")
        (self.dir / "agent-session").write_text(FAKE_LAUNCHER)
        (self.dir / "agent-session").chmod(0o755)
        self.state = tmp / "state"
        self.state.mkdir()
        self.inbox = tmp / "inbox"
        self.inbox.mkdir()
        self.set_ships([])
        self.proc = None
        self.lines = queue.Queue()

    def set_ships(self, ships):
        tmp = self.dir / "ships.json.tmp"
        tmp.write_text(json.dumps({"state": str(self.state), "ships": ships}))
        tmp.rename(self.dir / "ships.json")

    def log(self):
        p = self.dir / "app.log"
        return p.read_text().splitlines() if p.exists() else []

    def passes(self):
        """How many passes have called `__ships` (one each)."""
        p = self.dir / "ships.calls"
        return len(p.read_text()) if p.exists() else 0

    def wait_passes(self, n=3):
        """Wait until `n` more passes have started: the ones before the last are over. The positive sign a "nothing
        happens" assertion waits for, instead of a fixed sleep (a loaded run can be slower than any sleep)."""
        target = self.passes() + n
        wait_until(lambda: self.passes() >= target)

    def wait_log(self, check, timeout=WAIT_S):
        wait_until(lambda: check(self.log()), timeout)
        return self.log()

    def start(self, collapse="unset"):
        env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_SESSION_")}
        if collapse != "unset":
            env["AGENT_SESSION_COLLAPSE_AGENTS"] = collapse
        self.proc = subprocess.Popen([str(self.dir / "agent-session-inbox"), str(self.inbox), "--follow",
                                      "--interval", "0.2"], env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True)
        threading.Thread(target=lambda: [self.lines.put(l) for l in self.proc.stdout], daemon=True).start()

    def output(self):
        out = []
        while not self.lines.empty():
            out.append(self.lines.get())
        return "".join(out)

    def stop(self):
        self.proc.send_signal(signal.SIGTERM)
        return self.proc.wait(timeout=WAIT_S)


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    yield r
    if r.proc and r.proc.poll() is None:
        r.proc.kill()
        r.proc.wait()


def ship(name, sid, state="blocked", updated="2026-12-07T10:00:00Z"):
    status = {"state": state, "kind": "question", "msg": "Go?"}
    if updated is not None:
        status["updated_at"] = updated
    return {"name": name, "role": "agent", "open": True, "session_id": sid, "status": status}


def reports(rig):
    return sorted(p.name for p in [*rig.inbox.glob("a*"), *(rig.inbox / "read").glob("a*")])


# ---- 1: a blocked agent with no updated_at is handled as before the unfurl work -----------------------

def test_blocked_agent_without_updated_at_gets_no_report_and_no_expand(rig):
    rig.set_ships([ship("a1", "session:s1", updated=None)])
    rig.start()
    rig.wait_passes()  # past the trap, and passes that saw the ship are over
    assert reports(rig) == []
    assert not (rig.state / "blocked" / "a1").exists()
    assert rig.log() == []
    assert rig.stop() == 0


# ---- 4: the follower's default is COLLAPSE_AGENTS's default, 1 ---------------------------------------

def test_follower_unfurls_by_default_without_the_variable(rig):
    rig.set_ships([ship("a1", "session:s1")])
    rig.start()
    rig.wait_log(lambda log: "end expand session:s1" in log)
    assert rig.stop() == 0


def test_follower_with_collapse_0_runs_nothing(rig):
    rig.set_ships([ship("a1", "session:s1")])
    rig.start("0")
    wait_until(lambda: reports(rig))  # still reported
    rig.wait_passes()
    assert rig.log() == []
    assert rig.stop() == 0


# ---- 6: tracked by session id, expanded only once it worked, a failed expand retried (bounded) ------

def test_failed_expand_is_retried_and_then_collapsed(rig):
    (rig.dir / "rc-expand").write_text("1\n")
    rig.set_ships([ship("a1", "session:s1")])
    rig.start("1")
    rig.wait_log(lambda log: log.count("end expand session:s1") == 2)
    rig.wait_passes()
    assert rig.log().count("start expand session:s1") == 2  # worked the second time: no third
    rig.set_ships([ship("a1", "session:s1", state="working")])
    rig.wait_log(lambda log: "end collapse session:s1" in log)
    assert rig.stop() == 0
    assert rig.proc.stderr.read() == ""


def test_an_expand_that_never_works_stops_retrying_and_is_never_collapsed(rig):
    (rig.dir / "rc-expand").write_text("1\n" * 20)
    rig.set_ships([ship("a1", "session:s1")])
    rig.start("1")
    rig.wait_log(lambda log: log.count("end expand session:s1") >= 3)
    rig.wait_passes()
    assert rig.log().count("start expand session:s1") == 3
    rig.set_ships([ship("a1", "session:s1", state="working")])
    rig.wait_passes()
    assert not any("collapse" in l for l in rig.log())
    assert rig.stop() == 0


def test_a_recreated_agent_with_a_new_session_is_unfurled(rig):
    rig.set_ships([ship("a1", "session:s1")])
    rig.start("1")
    rig.wait_log(lambda log: "end expand session:s1" in log)
    rig.set_ships([ship("a1", "session:s2", updated="2026-12-07T11:00:00Z")])
    log = rig.wait_log(lambda log: "end expand session:s2" in log and "end collapse session:s1" in log)
    assert log.count("start expand session:s2") == 1
    assert rig.stop() == 0


# ---- 2: one action at a time per session, in order, without holding up the polls ----------------------

@pytest.mark.load_sensitive
def test_collapse_waits_for_a_slow_expand_and_polls_go_on(rig):
    (rig.dir / "delay").write_text("1.5\n")
    rig.set_ships([ship("a1", "session:s1")])
    rig.start("1")
    rig.wait_log(lambda log: "start expand session:s1" in log)
    rig.set_ships([ship("a1", "session:s1", state="working"), ship("a2", "session:s2")])
    # The next poll still runs while the expand is in flight: a2's report comes at once.
    end = time.monotonic() + 1.0
    while not any(r.startswith("a2-") for r in reports(rig)):
        assert time.monotonic() < end, "a2's report waited for a1's expand"
        time.sleep(0.05)
    log = rig.wait_log(lambda log: "end collapse session:s1" in log)
    s1 = [l for l in log if l.endswith("session:s1")]
    assert s1 == ["start expand session:s1", "end expand session:s1",
                  "start collapse session:s1", "end collapse session:s1"]
    assert rig.stop() == 0


def test_expand_waits_for_a_slow_collapse_of_the_same_session(rig):
    (rig.dir / "delay-collapse").write_text("1.5\n")
    rig.set_ships([ship("a1", "session:s1")])
    rig.start("1")
    rig.wait_log(lambda log: "end expand session:s1" in log)
    rig.set_ships([ship("a1", "session:s1", state="working")])
    rig.wait_log(lambda log: "start collapse session:s1" in log)
    rig.set_ships([ship("a1", "session:s1", updated="2026-12-07T12:00:00Z")])  # blocked again at once
    log = rig.wait_log(lambda log: log.count("end expand session:s1") == 2)
    assert log == ["start expand session:s1", "end expand session:s1", "start collapse session:s1",
                   "end collapse session:s1", "start expand session:s1", "end expand session:s1"]
    assert rig.stop() == 0


# ---- still blocked means not collapsed, whatever the report filters say ---------------------------

@pytest.mark.parametrize("still", [ship("a1", "session:s1", updated=None), ship("Not_A_Name", "session:s1")],
                         ids=["no-updated_at", "bad-name"])
def test_an_owned_session_still_blocked_is_not_collapsed(rig, still):
    rig.set_ships([ship("a1", "session:s1")])
    rig.start("1")
    rig.wait_log(lambda log: "end expand session:s1" in log)
    rig.set_ships([still])
    rig.wait_passes()
    assert rig.log() == ["start expand session:s1", "end expand session:s1"]
    rig.set_ships([ship("a1", "session:s1", state="working")])
    rig.wait_log(lambda log: "end collapse session:s1" in log)  # it does fold once it is really unblocked
    assert rig.stop() == 0


# ---- no app is final for the episode: no retry ------------------------------------------------------

def test_no_app_is_not_retried_but_a_new_episode_tries_again(rig):
    (rig.dir / "rc-expand").write_text("3\n")
    rig.set_ships([ship("a1", "session:s1")])
    rig.start("1")
    rig.wait_log(lambda log: "end expand session:s1" in log)
    rig.wait_passes()
    assert rig.log() == ["start expand session:s1", "end expand session:s1"]
    rig.set_ships([ship("a1", "session:s1", state="working")])
    rig.wait_passes()
    assert not any("collapse" in l for l in rig.log())  # never expanded, so never collapsed
    rig.set_ships([ship("a1", "session:s1", updated="2026-12-07T13:00:00Z")])
    rig.wait_log(lambda log: log.count("end expand session:s1") == 2)
    assert rig.stop() == 0
