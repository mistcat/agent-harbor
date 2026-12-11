"""The inbox follower unfurls a collapsed agent's session while its Claude is blocked, and folds it away again.

With COLLAPSE_AGENTS=1 (the default), a ship that becomes blocked gets one `session.expand` on every connected
app; when its episode ends, one `session.collapse`, only for sessions the follower expanded itself. The client
actions go through the fake app of tests/test_collapse.py, which records them.
"""
import time

import pytest

from tests.test_collapse import APP, actions, fake_app
from tests.test_outcomes import controller, follower, new, read_report, write_config, status  # noqa: F401
from tests.test_outcomes import followers  # noqa: F401  (fixture)


def act(name, sid):
    return ["-C", APP, "do", name, f"session_id={sid}"]


def wait_actions(log, count, timeout=10):
    end = time.monotonic() + timeout
    while len(actions(log)) < count and time.monotonic() < end:
        time.sleep(0.1)
    return actions(log)


def started(world, log, *names):
    """Open agents `names`, then forget the collapse each `new` ran: the log starts empty."""
    for n in names:
        new(world, n)
    log.unlink(missing_ok=True)
    return {n: world.sid_of(f"proj-{n}") for n in names}


def test_blocked_agent_expands_once_and_collapses_when_it_ends(world, status, followers):
    log = fake_app(world)
    sids = started(world, log, "a1", "a2")
    status.set("a1", "blocked", "question", "Which branch?")
    status.wait("a1", "blocked")
    f = follower(world)
    followers.append(f)
    assert read_report(f)["body"] == "blocked (question): Which branch?"
    assert wait_actions(log, 1) == [act("session.expand", sids["a1"])]
    assert f.quiet(1.5)  # many polls while it stays blocked: no second expand
    assert actions(log) == [act("session.expand", sids["a1"])]
    status.set("a1", "working")
    status.wait("a1", "working")
    assert wait_actions(log, 2) == [act("session.expand", sids["a1"]), act("session.collapse", sids["a1"])]
    time.sleep(1.5)  # working across polls: nothing more, and a2 (never blocked) is never touched
    assert len(actions(log)) == 2
    assert f.stop() == 0
    assert f.proc.stderr.read() == ""


def test_a_new_episode_expands_again(world, status, followers):
    log = fake_app(world)
    sids = started(world, log, "a1")
    status.set("a1", "blocked", "question", "First?")
    first = status.wait("a1", "blocked")
    f = follower(world)
    followers.append(f)
    read_report(f)
    assert wait_actions(log, 1) == [act("session.expand", sids["a1"])]
    status.set("a1", "working")
    status.wait("a1", "working")
    assert wait_actions(log, 2)[1] == act("session.collapse", sids["a1"])
    status.set("a1", "blocked", "permission", "Second?")
    status.wait("a1", "blocked", after=first["updated_at"])
    read_report(f)
    assert wait_actions(log, 3)[2] == act("session.expand", sids["a1"])
    assert f.stop() == 0


def test_collapse_agents_0_runs_nothing(world, status, followers):
    write_config(world, "config", "COLLAPSE_AGENTS=0\n")
    log = fake_app(world)
    started(world, log, "a1")
    status.set("a1", "blocked", "question", "Go?")
    status.wait("a1", "blocked")
    f = follower(world)
    followers.append(f)
    assert read_report(f)["body"] == "blocked (question): Go?"
    status.set("a1", "working")
    status.wait("a1", "working")
    assert f.quiet(1.5)
    assert actions(log) == []
    assert f.stop() == 0


def test_controller_is_never_touched(world, status, followers):
    log = fake_app(world)
    controller(world)
    started(world, log)
    status.set("controller", "blocked", "permission", "May I run rm?")
    status.wait("controller", "blocked")
    f = follower(world)
    followers.append(f)
    assert f.quiet(2)
    status.set("controller", "working")
    status.wait("controller", "working")
    assert f.quiet(1)
    assert not any(a[3] in ("session.expand", "session.collapse") for a in actions(log)), actions(log)
    assert f.stop() == 0


@pytest.mark.load_sensitive
def test_a_failing_or_hanging_app_changes_nothing_the_follower_does(world, status, followers):
    log = fake_app(world, "hang")
    wrapper = world.tmp / "fake-app" / "rex"
    sids = started(world, log, "a1", "a2")
    status.set("a1", "blocked", "question", "One?")
    status.wait("a1", "blocked")
    f = follower(world)
    followers.append(f)
    t0 = time.monotonic()
    assert read_report(f)["body"] == "blocked (question): One?"
    assert time.monotonic() - t0 < 5
    assert wait_actions(log, 1) == [act("session.expand", sids["a1"])]  # it hangs (cut off at 2 s)
    # While that call hangs, the next agent's report still comes on the next poll.
    status.set("a2", "blocked", "question", "Two?")
    status.wait("a2", "blocked")
    t0 = time.monotonic()
    assert read_report(f)["body"] == "blocked (question): Two?"
    assert time.monotonic() - t0 < 3
    # The hung expand didn't work, so it is tried again; once the app answers, it counts, and the
    # episode's end folds the session away.
    wrapper.write_text(wrapper.read_text().replace("exec sleep 30", "exit 0"))
    end = time.monotonic() + 15
    while actions(log).count(act("session.expand", sids["a1"])) < 2:
        assert time.monotonic() < end, actions(log)
        time.sleep(0.1)
    status.set("a1", "working")
    status.wait("a1", "working")
    end = time.monotonic() + 10
    while act("session.collapse", sids["a1"]) not in actions(log):
        assert time.monotonic() < end, actions(log)
        time.sleep(0.1)
    assert f.quiet(1)
    t0 = time.monotonic()
    assert f.stop() == 0
    assert time.monotonic() - t0 < 2
    assert f.proc.stderr.read() == ""
