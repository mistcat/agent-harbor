"""A signal after `new` has fully set up (here: while it prints "Ready.") must not roll anything back: the
Lua journals that setup is complete before it prints the summary, and the launcher's replay honours it.

The hold point is the summary write itself. A one-shot `git` on PATH parks `new` on the Rex ID save
(`git check-ignore`, after the session opens); the test then fills the launcher's stdout pipe (it holds the
write end too) and lets `new` go on, so the Lua's write of the summary blocks on the full pipe.
"""
import errno
import fcntl
import os
import shutil
import signal
import subprocess
import threading
import time

import pytest

from tests.test_outcomes import SESSION, git


def fill(fd):
    """Write to pipe `fd` until it holds no more, leaving the fd blocking again (the child shares it)."""
    flags = fcntl.fcntl(fd, fcntl.F_GETFL)
    fcntl.fcntl(fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)
    try:
        while True:
            try:
                os.write(fd, b"x" * 512)
            except BlockingIOError:
                break
            except OSError as e:
                if e.errno != errno.EAGAIN:
                    raise
                break
    finally:
        fcntl.fcntl(fd, fcntl.F_SETFL, flags)


@pytest.mark.parametrize("sig,code", [(signal.SIGINT, 130), (signal.SIGTERM, 143)], ids=["INT", "TERM"])
def test_signal_while_printing_ready_keeps_the_agent(world, sig, code):
    d = world.tmp / "hold-git"
    d.mkdir()
    held, release = world.tmp / "save-held", world.tmp / "save-release"
    (d / "git").write_text(
        "#!/bin/sh\n"
        f'if [ "$3" = "check-ignore" ] && [ ! -e "{held}" ]; then\n'
        f'  touch "{held}"\n'
        f'  while [ ! -e "{release}" ]; do sleep 0.05; done\n'
        "fi\n"
        f'exec "{shutil.which("git")}" "$@"\n')
    (d / "git").chmod(0o755)
    env = {**world.env, "PATH": f"{d}:{world.env['PATH']}"}
    rfd, wfd = os.pipe()
    p = subprocess.Popen([str(SESSION), "new", "a1"], cwd=world.repo, env=env, start_new_session=True,
                         stdout=wfd, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    out = bytearray()
    try:
        deadline = time.monotonic() + 30
        while not held.exists() and p.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert held.exists(), p.communicate(timeout=10)
        # Everything `new` printed so far, then a full pipe, so its next write (the summary) blocks.
        fcntl.fcntl(rfd, fcntl.F_SETFL, fcntl.fcntl(rfd, fcntl.F_GETFL) | os.O_NONBLOCK)
        try:
            while True:
                chunk = os.read(rfd, 65536)
                if not chunk:
                    break
                out += chunk
        except BlockingIOError:
            pass
        assert b"== Opening Rex session 'proj-a1'\n" in out, out
        fill(wfd)
        release.touch()
        # Setup finishes (Tests tab opens), then the summary write blocks.
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            sid = world.sid_of("proj-a1")
            if sid and "Tests" in {w["label"] for w in world.server.windows(sid)}:
                break
            time.sleep(0.1)
        time.sleep(1.0)
        assert p.poll() is None, "new finished: the summary write didn't block"
        os.killpg(p.pid, sig)
        # Drain stdout so nothing stays blocked on it, then collect.
        os.close(wfd)
        wfd = -1
        drained = []
        t = threading.Thread(target=lambda: drained.append(_read_all(rfd)), daemon=True)
        t.start()
        _, err = p.communicate(timeout=30)
        t.join(timeout=10)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
        if wfd != -1:
            os.close(wfd)
    os.close(rfd)
    err = err.decode()
    assert p.returncode == code, err
    assert "rolling back" not in err, err
    # Nothing undone: the worktree, its branch and its session are all still there.
    assert world.wt("a1").is_dir()
    assert git(world.repo, "branch", "--list", "agent/a1")
    assert world.sid_of("proj-a1")


def _read_all(fd):
    fcntl.fcntl(fd, fcntl.F_SETFL, fcntl.fcntl(fd, fcntl.F_GETFL) & ~os.O_NONBLOCK)
    data = bytearray()
    while True:
        chunk = os.read(fd, 65536)
        if not chunk:
            return bytes(data)
        data += chunk
