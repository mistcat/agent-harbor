"""Outcome tests for bin/agent-session (new, done, ls, peek) against a real private Rex server.

They assert outcomes only (Rex state, git state, files, stdout/stderr, exit codes), never the rex
command lines the script sent, so they must pass unchanged against any implementation. The
`world` fixture is shared with the other outcome-test modules.
"""
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parent.parent / "bin"
SESSION = BIN / "agent-session"
REXCLAUDE = BIN / "rexclaude"
SYSTEM_DIRS = ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]
PREAMBLE_FIRST_LINE = "You are working in an isolated git worktree."


def run(cmd, cwd, env=None, **kw):
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=60, **kw)


def git(cwd, *args):
    r = run(["git", *args], cwd)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _tool_dirs():
    """System dirs plus wherever git and jq live (e.g. Homebrew), after the shim and fakes."""
    dirs = list(SYSTEM_DIRS)
    for tool in ("git", "jq"):
        found = shutil.which(tool)
        assert found, f"{tool} not installed"
        d = str(Path(found).parent)
        if d not in dirs:
            dirs.append(d)
    return dirs


@pytest.fixture(autouse=True)
def _clean_server(rex_server):
    yield
    rex_server.kill_all()


@pytest.fixture
def world(tmp_path, rex_server, fakes):
    origin = tmp_path / "origin.git"
    repo = tmp_path / "proj"
    run(["git", "init", "-q", "--bare", str(origin)], tmp_path)
    run(["git", "init", "-q", "-b", "trunk", str(repo)], tmp_path)
    for k, v in (("user.name", "t"), ("user.email", "t@example.com")):
        git(repo, "config", k, v)
    (repo / ".gitignore").write_text(".env\n.dev.vars\n.agent-session/\n")
    (repo / "README").write_text("hi\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "init")
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-q", "-u", "origin", "trunk")
    git(repo, "remote", "set-head", "origin", "trunk")
    (repo / ".env").write_text("SECRET=1\n")

    state = tmp_path / "state"
    env = {
        "PATH": ":".join([str(rex_server.bin), str(fakes.dir), *_tool_dirs()]),
        "HOME": str(tmp_path),
        "XDG_STATE_HOME": str(state),
        "SHELL": "/bin/sh",
        "LANG": "en_US.UTF-8",
    }

    class W:
        pass

    w = W()
    w.repo, w.env, w.state, w.tmp = repo, env, state, tmp_path
    w.server, w.fakes = rex_server, fakes
    w.worktrees = tmp_path / "proj-worktrees"
    w.inbox = state / "agent-session" / "proj" / "inbox"
    w.session = lambda *args, cwd=None: run([str(SESSION), *args], cwd or repo, env)
    w.rexclaude = lambda *args, cwd=None: run([str(REXCLAUDE), *args], cwd or repo, env)
    w.wt = lambda name: w.worktrees / name

    def sid_of(label):
        return next((s["session_id"] for s in rex_server.sessions() if s.get("label") == label), None)

    w.sid_of = sid_of
    return w


def new(world, name, *args):
    r = world.session("new", name, *args)
    assert r.returncode == 0, r.stderr
    return r


def saved_id(world, name):
    m = re.search(r"^AGENT_SESSION_REX_ID=(.+)$", (world.wt(name) / ".env").read_text(), re.M)
    assert m, "no saved Rex ID in the worktree .env"
    return m.group(1)


def window_blocks(world, sid):
    """{window label: [block labels]} of a live session."""
    return {w["label"]: [b.get("label") for layer in w.get("layers", []) for b in layer.get("blocks", [])]
            for w in world.server.windows(sid)}


def real(p):
    return os.path.realpath(p)


def test_new_opens_session_with_agent_tests_and_panel(world):
    r = new(world, "a1", "--prompt", "do the thing")
    sid = world.sid_of("proj-a1")
    assert sid, world.server.sessions()
    blocks = window_blocks(world, sid)
    assert set(blocks) == {"Agent", "Tests"}
    assert len(blocks["Agent"]) == 2 and "Agents" in blocks["Agent"]

    rec = world.fakes.wait_recorded("claude", 1)
    assert rec, "fake claude never ran"
    c = rec[0]
    assert real(c["cwd"]) == real(world.wt("a1"))
    assert c["env"]["AGENT_SESSION_NAME"] == "a1"
    assert c["env"]["AGENT_SESSION_INBOX"] == str(world.inbox)
    assert c["env"]["CLAUDE_CONFIG_DIR"] == str(world.tmp / ".claude")
    assert c["argv"][-1].startswith(PREAMBLE_FIRST_LINE)
    assert c["argv"][-1].endswith("do the thing")

    panel = world.fakes.wait_recorded("agent-panel", 1)
    assert panel, "fake agent-panel never ran"
    assert real(panel[0]["cwd"]) == real(world.wt("a1"))


def test_new_output_block_unchanged(world):
    r = new(world, "a1")
    wt = world.wt("a1")
    sid = world.sid_of("proj-a1")
    lines = r.stdout.rstrip("\n").split("\n")
    assert lines[-5:] == [
        "Ready.",
        f"  worktree:  {wt}",
        "  branch:    agent/a1",
        f"  rex:       {sid} (proj-a1)",
        "Tear down with: agent-session done a1",
    ]
    assert re.fullmatch(r"session:[0-9a-f-]+", sid)


def test_new_saves_rex_id_matching_live_session(world):
    new(world, "a1")
    sid = world.sid_of("proj-a1")
    assert (world.wt("a1") / ".env").read_text() == f"SECRET=1\nAGENT_SESSION_REX_ID={sid}\n"
    assert saved_id(world, "a1") == sid


def test_prompt_with_quotes_and_newlines_arrives_intact(world):
    prompt = "line one \"double\" 'single'\n$HOME `ls` \\ back\n\nlast line  "
    new(world, "a1", "--prompt", prompt)
    rec = world.fakes.wait_recorded("claude", 1)
    assert rec, "fake claude never ran"
    last = rec[0]["argv"][-1]
    assert last.startswith(PREAMBLE_FIRST_LINE)
    assert last.endswith("Task:\n" + prompt)


def test_failed_setup_rolls_back(world):
    # cp of the ignored .env fails after the worktree and branch exist, so rollback must undo them.
    (world.repo / ".env").chmod(0)
    try:
        r = world.session("new", "x")
    finally:
        (world.repo / ".env").chmod(0o644)
    assert r.returncode != 0
    assert "Setup failed; rolling back" in r.stderr
    assert world.sid_of("proj-x") is None
    assert not world.wt("x").exists()
    assert not git(world.repo, "branch", "--list", "agent/x")
    assert "proj-worktrees" not in git(world.repo, "worktree", "list")


def test_branch_conflict_fails_without_leftovers(world):
    git(world.repo, "branch", "agent/x")  # `new x` wants to create this branch
    r = world.session("new", "x")
    assert r.returncode != 0
    assert world.sid_of("proj-x") is None
    assert not world.wt("x").exists()
    assert git(world.repo, "branch", "--list", "agent/x")  # the user's branch is untouched


def test_done_closes_session_and_removes_worktree(world):
    new(world, "a1")
    sid = world.sid_of("proj-a1")
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert f"== Closing Rex session {sid}" in r.stdout
    assert "== Deleted merged branch agent/a1" in r.stdout
    assert world.sid_of("proj-a1") is None
    assert not world.wt("a1").exists()
    assert not git(world.repo, "branch", "--list", "agent/a1")


def test_done_after_session_closed_by_hand(world):
    new(world, "a1")
    assert world.server.rex("kill", world.sid_of("proj-a1")).returncode == 0
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert "Closing Rex session" not in r.stdout
    assert not world.wt("a1").exists()
    assert not git(world.repo, "branch", "--list", "agent/a1")


def test_done_refuses_uncommitted_and_unmerged(world):
    new(world, "a1")
    wt = world.wt("a1")
    (wt / "scratch.txt").write_text("wip\n")
    r = world.session("done", "a1")
    assert r.returncode == 1
    assert r.stderr == f"agent-session: {wt} has uncommitted changes (use --force to discard)\n"

    git(wt, "add", "scratch.txt")
    git(wt, "commit", "-qm", "agent work")
    sha = git(wt, "log", "--oneline", "-1")
    r = world.session("done", "a1")
    assert r.returncode == 1
    assert r.stderr == (f"agent-session: agent/a1 has commits that aren't merged into trunk "
                        f"(use --force to abandon):\n{sha}\n")
    # Refusals leave everything in place.
    assert world.sid_of("proj-a1") and wt.exists()

    r = world.session("done", "a1", "--force")
    assert r.returncode == 0, r.stderr
    assert "== Kept branch agent/a1 (not merged into trunk)" in r.stdout
    assert world.sid_of("proj-a1") is None and not wt.exists()
    assert git(world.repo, "branch", "--list", "agent/a1")


def _ls_line(world, name):
    out = world.session("ls").stdout
    return next((line for line in out.splitlines() if line.split() and line.split()[0] == name), None)


def test_ls_shows_open_and_closed(world):
    new(world, "a1")
    new(world, "b2")
    assert world.server.rex("kill", world.sid_of("proj-b2")).returncode == 0
    a, b = _ls_line(world, "a1"), _ls_line(world, "b2")
    assert re.fullmatch(r"a1\s+agent/a1\s+rex open", a), a
    assert re.fullmatch(r"b2\s+agent/b2\s+rex closed", b), b


def test_peek_prints_agent_screen_tail(world):
    new(world, "a1")
    assert world.fakes.wait_recorded("claude", 1)
    deadline = time.monotonic() + 10
    while True:
        r = world.session("peek", "a1", "5")
        if "FAKE-AGENT-MARKER claude" in r.stdout or time.monotonic() > deadline:
            break
        time.sleep(0.2)
    assert r.returncode == 0, r.stderr
    assert "FAKE-AGENT-MARKER claude" in r.stdout
    assert len(r.stdout.splitlines()) <= 5


def test_peek_without_open_session_fails(world):
    new(world, "a1")
    world.server.rex("kill", world.sid_of("proj-a1"))
    r = world.session("peek", "a1")
    assert r.returncode == 1
    assert "no open Rex session for 'a1'" in r.stderr


def test_renamed_agent_found_by_saved_id(world):
    new(world, "a1")
    sid = world.sid_of("proj-a1")
    r = world.server.rex("do", "-s", sid, "-e", 'rex.session.set_label{label="renamed-by-hand"}')
    assert r.returncode == 0, r.stderr
    assert world.sid_of("proj-a1") is None and world.sid_of("renamed-by-hand") == sid

    line = _ls_line(world, "a1")
    assert re.fullmatch(r"a1\s+agent/a1\s+rex open", line), line
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert not [s for s in world.server.sessions() if s["session_id"] == sid]
    assert not world.wt("a1").exists()
