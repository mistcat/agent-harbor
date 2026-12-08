"""Shared helpers for the fleet queue's outcome tests (`agent-session queue ...`), through the real launcher
against a private Rex server only. Never the real `gh`: the fakes' refusing `gh` is on every test PATH."""
import json
import time

import pytest

from tests.test_outcomes import SESSION, run

QUEUE_USAGE_FIRST = "agent-session queue [--json]\n"


def q(world, *args, env=None):
    return run([str(SESSION), "queue", *args], world.repo, env or world.env)


def qjson(world, env=None):
    r = q(world, "--json", env=env)
    assert (r.returncode, r.stderr) == (0, ""), r.stderr
    return json.loads(r.stdout)


def conf(world, text=""):
    d = world.repo / ".agent-session"
    d.mkdir(exist_ok=True)
    (d / "config").write_text("DEPLOY_MODE=manual\n" + text)


def state_file(world, name):
    return world.state / "agent-session" / "proj" / name


def wait_for(fn, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if fn():
            return
        time.sleep(0.1)
    assert fn(), f"still false after {seconds}s"


def refresh_settled(world, seconds=15):
    """Wait until a refresh a read started (detached) has finished: no refresh lock, and the last attempt finished."""
    lock, rec = state_file(world, "queue-refresh.lock"), state_file(world, "queue-refresh.json")

    def done():
        if lock.exists() or not rec.exists():
            return False
        data = json.loads(rec.read_text())
        return (data.get("finished_at") or 0) >= (data.get("attempted_at") or 0)
    wait_for(done, seconds)


@pytest.fixture(autouse=True)
def setup_done(world):
    """A recorded setup choice, so the first-use notice (Task 12) never reaches these tests' stderr."""
    conf(world)
