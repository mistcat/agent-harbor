"""A signal that lands while the Lua's own rollback runs: the launcher still replays the journal (the Lua
never journalled `finished`), but prints the rollback notice only once. The Lua journals `rollback` before
printing it, and the replay skips its echo when that line is there.

The failure is `new` with SHELL empty (after the session opens); the hold point is a one-shot `git` on PATH
that sleeps on the Lua rollback's `worktree remove`.
"""
import os
import shutil
import signal
import subprocess
import time

from tests.test_new_interrupt import NOTICE, assert_nothing_left
from tests.test_outcomes import SESSION, git


def test_signal_during_lua_rollback_prints_one_notice(world):
    d = world.tmp / "slow-git"
    d.mkdir()
    held = world.tmp / "rollback-held"
    (d / "git").write_text(
        "#!/bin/sh\n"
        f'if [ "$3 $4" = "worktree remove" ] && [ ! -e "{held}" ]; then touch "{held}"; exec sleep 30; fi\n'
        f'exec "{shutil.which("git")}" "$@"\n')
    (d / "git").chmod(0o755)
    env = {**world.env, "SHELL": ""}  # empty counts as unset (bash would fill in an unset SHELL)
    env["PATH"] = f"{d}:{env['PATH']}"
    p = subprocess.Popen([str(SESSION), "new", "a1"], cwd=world.repo, env=env, start_new_session=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 30
        while not held.exists() and p.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert held.exists(), p.communicate(timeout=10)
        os.killpg(p.pid, signal.SIGTERM)
        out, err = p.communicate(timeout=30)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
    assert p.returncode == 143, err
    assert err.startswith("agent-session: SHELL is not set\n" + NOTICE), err
    assert err.count(NOTICE) == 1, err
    assert_nothing_left(world)
    assert not git(world.repo, "branch", "--list", "agent/a1")
