"""An interrupted `new` (Ctrl-C or SIGTERM to its process group) still rolls back, as bash's EXIT trap
did: `rex do` stops the Lua dead on a signal, so the launcher undoes what the Lua's journal says it
made, prints the notice and exits 130/143.

The hold point is a fake `direnv` on PATH (run by `new` after the worktree and branch exist, before
the Rex session) that says it started, then sleeps.
"""
import os
import signal
import subprocess
import time

import pytest

from tests.test_outcomes import SESSION, git

NOTICE = "== Setup failed; rolling back\n"


def interrupted_new(world, sig, *args):
    d = world.tmp / "slow-direnv"
    d.mkdir()
    started = world.tmp / "direnv-started"
    (d / "direnv").write_text(f'#!/bin/sh\ntouch "{started}"\nexec sleep 30\n')
    (d / "direnv").chmod(0o755)
    env = {**world.env, "PATH": f"{d}:{world.env['PATH']}"}
    p = subprocess.Popen([str(SESSION), "new", "a1", *args], cwd=world.repo, env=env, start_new_session=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 30
        while not started.exists() and p.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert started.exists(), p.communicate(timeout=10)
        os.killpg(p.pid, sig)
        out, err = p.communicate(timeout=30)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
    return p.returncode, out, err


def assert_nothing_left(world):
    assert not world.wt("a1").exists()
    assert "proj-worktrees" not in git(world.repo, "worktree", "list")
    assert world.server.sessions() == []


@pytest.mark.parametrize("sig,code", [(signal.SIGINT, 130), (signal.SIGTERM, 143)], ids=["INT", "TERM"])
def test_interrupted_new_rolls_back(world, sig, code):
    rc, out, err = interrupted_new(world, sig)
    assert rc == code, err
    assert "== Copying git-ignored files\n" in out and "Ready." not in out
    assert err.endswith(NOTICE), err
    assert_nothing_left(world)
    assert not git(world.repo, "branch", "--list", "agent/a1")


def test_interrupted_new_on_existing_branch_keeps_it(world):
    git(world.repo, "branch", "feature")
    sha = git(world.repo, "rev-parse", "feature")
    rc, _, err = interrupted_new(world, signal.SIGINT, "--branch", "feature")
    assert rc == 130, err
    assert err.endswith(NOTICE), err
    assert_nothing_left(world)
    assert git(world.repo, "rev-parse", "feature") == sha  # the user's branch survives


@pytest.mark.parametrize("prefix", ["", "proj-"], ids=["bare", "prefixed"])
def test_bare_labels_are_never_journalled(world, prefix):
    """Ruling A: with PREFIX= the journal never holds the session's label, only its ID once known, so the replay
    can never `rex kill` a bare (global) label that another repo's session may hold. Under a prefix, the label is
    journalled as before. The hold point is a one-shot `git` on PATH that parks `new` on the Rex ID save
    (`git check-ignore`, after the session opens and its ID is journalled); the journal is read there."""
    import shutil
    if prefix == "":
        (world.repo / ".agent-session").mkdir()
        (world.repo / ".agent-session" / "config").write_text("PREFIX=\nCONTROLLER_LABEL=cc\n")
    tmpdir = world.tmp / "launcher-tmp"
    tmpdir.mkdir()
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
    env = {**world.env, "PATH": f"{d}:{world.env['PATH']}", "TMPDIR": str(tmpdir)}
    p = subprocess.Popen([str(SESSION), "new", "a1"], cwd=world.repo, env=env, start_new_session=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 30
        while not held.exists() and p.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert held.exists(), p.communicate(timeout=10)
        (journal,) = tmpdir.glob("agent-session-journal.*")
        lines = journal.read_text().splitlines()
        release.touch()
        out, err = p.communicate(timeout=30)
    finally:
        release.touch()
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
    assert p.returncode == 0, err
    assert any(line.startswith("sid ") for line in lines), lines
    labels = [line for line in lines if line.startswith("label ")]
    assert labels == ([] if prefix == "" else [f"label {prefix}a1"]), lines
