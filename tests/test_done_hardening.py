"""`done` hardened (spec §4.4): the path guard, the made-by-agent-session marker (also applied by `ls` and
`__ships`), TERM to processes working in the worktree, removal retries, the leftover-folder delete and the
still-on-disk WARNING. Failures are induced for real (a mode-0500 folder, a `chflags uchg` file) and always
undone, so nothing undeletable is left under tmp."""
import json
import os
import subprocess
import threading

import pytest

from tests.test_outcomes import SESSION, git, impostor, ls_line, new, real


def hand_made(world, name="release-1", branch="rel"):
    """A worktree under <worktrees> made with plain git, not `new`: no saved Rex ID, no saved inbox."""
    wt = world.wt(name)
    git(world.repo, "worktree", "add", "-q", str(wt), "-b", branch)
    return wt


def wt_path(world, name):
    """The worktree path as agent-session names it: <real worktrees>/<name> (the last part not resolved)."""
    return f"{real(world.worktrees)}/{name}"


def listed(world, wt):
    return f"worktree {real(wt)}" in git(world.repo, "worktree", "list", "--porcelain")


def test_done_refuses_worktree_without_saved_id(world):
    (world.repo / ".agent-session").mkdir()
    (world.repo / ".agent-session" / "config").write_text("PREFIX=\nCONTROLLER_LABEL=cc\n")
    new(world, "a1")
    wt = hand_made(world)
    other = impostor(world, "release-1")  # a session someone opened under the worktree's name
    r = world.session("done", "release-1")
    assert (r.returncode, r.stdout) == (1, "")
    assert r.stderr == ("agent-session: release-1 wasn't made by agent-session; not touching it "
                        f"(remove it with: git worktree remove {wt_path(world, 'release-1')})\n")
    assert wt.exists() and listed(world, wt)
    assert other in [s["session_id"] for s in world.server.sessions()]
    assert git(world.repo, "branch", "--list", "rel")
    assert world.session("ls").stdout == (ls_line("a1", "agent/a1", "open") + "\n"
                                          + f"{'release-1':<28} {'rel':<36} (not managed)\n")


def test_done_refuses_symlinked_worktree(world):
    new(world, "a1")
    link = world.worktrees / "s1"
    os.symlink(world.wt("a1"), link)
    r = world.session("done", "s1")
    assert (r.returncode, r.stdout) == (1, "")
    assert r.stderr == f"agent-session: {wt_path(world, 's1')} is a symlink; not touching it\n"
    assert world.wt("a1").exists() and world.sid_of("proj-a1")


def test_done_refuses_folder_git_doesnt_list(world):
    """A folder with a saved Rex ID in .env (not a marker: only git-dir files are) that isn't a worktree of this
    repo: the path guard refuses it before the marker is read."""
    world.worktrees.mkdir()
    folder = world.wt("x1")
    folder.mkdir()
    (folder / ".env").write_text("AGENT_SESSION_REX_ID=sid-x\n")
    r = world.session("done", "x1")
    assert (r.returncode, r.stdout) == (1, "")
    assert r.stderr == (f"agent-session: {wt_path(world, 'x1')} isn't a worktree of {real(world.repo)}; "
                        "not touching it\n")
    assert (folder / ".env").exists()


def test_copied_env_does_not_mark_a_hand_made_worktree(world):
    """A hand-made worktree given an agent's .env (with its AGENT_SESSION_REX_ID) isn't an agent: `ls` marks it
    `(not managed)` and `done` refuses it, so the donor agent's session stays open."""
    new(world, "a1")
    donor = world.sid_of("proj-a1")
    wt = hand_made(world, "hotfix", "hotfix")
    (wt / ".env").write_text((world.wt("a1") / ".env").read_text())
    assert world.session("ls").stdout == (ls_line("a1", "agent/a1", "open") + "\n"
                                          + f"{'hotfix':<28} {'hotfix':<36} (not managed)\n")
    r = world.session("done", "hotfix")
    assert (r.returncode, r.stdout) == (1, "")
    assert r.stderr == ("agent-session: hotfix wasn't made by agent-session; not touching it "
                        f"(remove it with: git worktree remove {wt_path(world, 'hotfix')})\n")
    assert wt.exists() and listed(world, wt)
    assert donor in [s["session_id"] for s in world.server.sessions()]


@pytest.mark.parametrize("force", [False, True], ids=["plain", "force"])
def test_done_without_saved_id_leaves_a_bare_label_session_open(world, force):
    """Spec §1: with PREFIX= labels are global, so a session holding the bare label may be another repo's.
    `done` on a marked worktree with no saved ID doesn't close it; it says so and tears down the rest."""
    (world.repo / ".agent-session").mkdir()
    (world.repo / ".agent-session" / "config").write_text("PREFIX=\nCONTROLLER_LABEL=cc\n")
    new(world, "a1")
    assert world.server.rex("kill", world.sid_of("a1")).returncode == 0
    (world.wt("a1") / ".env").write_text("SECRET=1\n")  # no saved ID; the git-dir inbox marker stays
    other = impostor(world, "a1")
    args = ("done", "a1", "--force") if force else ("done", "a1")
    r = world.session(*args)
    assert r.returncode == 0, r.stderr
    assert r.stderr == ("agent-session: no saved Rex ID for a1; not closing session 'a1' "
                        "(close it by hand if it is this agent's)\n")
    assert "Closing Rex session" not in r.stdout
    assert other in [s["session_id"] for s in world.server.sessions()]
    assert not world.wt("a1").exists()
    assert not git(world.repo, "branch", "--list", "agent/a1")


def test_bare_label_without_saved_id_is_never_this_agents_session(world):
    """Ruling A: with PREFIX= there is no label fallback. A foreign session holding the bare name is not the
    agent's: `ls` shows it closed, `peek` finds no session, `__ships` reports none, and `done` leaves it open."""
    (world.repo / ".agent-session").mkdir()
    (world.repo / ".agent-session" / "config").write_text("PREFIX=\nCONTROLLER_LABEL=cc\n")
    new(world, "a1")
    assert world.server.rex("kill", world.sid_of("a1")).returncode == 0
    (world.wt("a1") / ".env").write_text("SECRET=1\n")  # no saved ID
    other = impostor(world, "a1")
    before = json.dumps(world.server.view(other), sort_keys=True)
    assert world.session("ls").stdout == ls_line("a1", "agent/a1", "closed") + "\n"
    r = world.session("peek", "a1")
    assert (r.returncode, r.stdout) == (1, "")
    assert r.stderr == "agent-session: no open Rex session for 'a1' (saved ID or label 'a1')\n"
    r = world.session("__ships", "--json")
    assert r.returncode == 0, r.stderr
    a1 = next(s for s in json.loads(r.stdout)["ships"] if s["name"] == "a1")
    assert (a1["session_id"], a1["open"], a1["claude_block"]) == (None, False, None)
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert r.stderr == ("agent-session: no saved Rex ID for a1; not closing session 'a1' "
                        "(close it by hand if it is this agent's)\n")
    assert other in [s["session_id"] for s in world.server.sessions()]
    assert json.dumps(world.server.view(other), sort_keys=True) == before
    assert not world.wt("a1").exists()


def test_done_refuses_detached_with_commits(world):
    new(world, "a1")
    wt = world.wt("a1")
    git(wt, "checkout", "-q", "--detach")
    (wt / "work.txt").write_text("work\n")
    git(wt, "add", "work.txt")
    git(wt, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "detached work")
    sha = git(wt, "log", "--oneline", "-1")
    r = world.session("done", "a1")
    assert (r.returncode, r.stdout) == (1, "")
    assert r.stderr == (f"agent-session: {wt_path(world, 'a1')} has commits on a detached HEAD that would be lost "
                        f"(use --force to abandon):\n{sha}\n")
    assert wt.exists() and world.sid_of("proj-a1")
    r = world.session("done", "a1", "--force")
    assert r.returncode == 0, r.stderr
    assert not wt.exists()


def detach_with_commit(wt):
    git(wt, "checkout", "-q", "--detach")
    (wt / "work.txt").write_text("work\n")
    git(wt, "add", "work.txt")
    git(wt, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "detached work")
    return git(wt, "log", "--oneline", "-1")


def local_only(world, base="master"):
    """No origin any more (and so no origin/HEAD: the base falls back to master), trunk renamed to base."""
    git(world.repo, "remote", "remove", "origin")
    if base != "trunk":
        git(world.repo, "branch", "-m", "trunk", base)


def test_done_local_only_repo_checks_detached_head_against_local_base(world):
    """MERGE_TARGET=local compares a detached HEAD with the local base, so a repo with no origin works."""
    new(world, "a1")
    new(world, "a2")
    local_only(world)
    sha = detach_with_commit(world.wt("a1"))
    r = world.session("done", "a1")
    assert (r.returncode, r.stdout) == (1, "")
    assert r.stderr == (f"agent-session: {wt_path(world, 'a1')} has commits on a detached HEAD that would be lost "
                        f"(use --force to abandon):\n{sha}\n")
    git(world.wt("a2"), "checkout", "-q", "--detach")  # no commits of its own
    r = world.session("done", "a2")
    assert r.returncode == 0, r.stderr
    assert not world.wt("a2").exists()


def test_done_untouched_brief_passes_when_local_base_lags_origin(world):
    """A brief is detached at origin/<base>. With the local base behind origin, the commits it has beyond the
    local base are on origin/<base>, so nothing would be lost and `done` (MERGE_TARGET=local) passes."""
    from tests.test_outcomes import push_from_elsewhere
    push_from_elsewhere(world, "trunk")
    new(world, "b1", "--brief", "--prompt", "x")
    r = world.session("done", "b1")
    assert r.returncode == 0, r.stderr
    assert not world.wt("b1").exists()


def test_done_detached_without_a_base_ref_refuses_cleanly(world):
    """The ref to check against doesn't exist (no origin, no local master): a clean refusal, never git's fatal."""
    new(world, "a1")
    local_only(world, base="trunk")  # keeps trunk; the base is now master, which doesn't exist
    detach_with_commit(world.wt("a1"))
    r = world.session("done", "a1")
    assert (r.returncode, r.stdout) == (1, "")
    assert r.stderr == (f"agent-session: {wt_path(world, 'a1')} is detached and master doesn't exist to check it "
                        "against (use --force to abandon)\n")
    assert world.wt("a1").exists()
    assert world.session("done", "a1", "--force").returncode == 0


def test_done_stops_processes_in_worktree(world):
    new(world, "a1")
    wt = world.wt("a1")
    proc = subprocess.Popen(["sleep", "300"], cwd=wt)
    # Reaped as soon as it exits, so a TERMed sleep isn't left a zombie that still answers kill -0.
    reaper = threading.Thread(target=proc.wait)
    reaper.start()
    try:
        # Run from inside the worktree, under a shell also working there: the shell, the launcher and
        # `rex do` all have their cwd inside, and none of them may be stopped.
        r = subprocess.run(["/bin/sh", "-c", '"$1" done a1; echo "exit $?"; echo survived', "sh", str(SESSION)],
                           cwd=wt, env=world.env, capture_output=True, text=True, timeout=60)
    finally:
        if proc.poll() is None:
            proc.kill()
        reaper.join(10)
    assert proc.returncode == -15, proc.returncode
    assert f"== Stopped process {proc.pid} (sleep)\n" in r.stdout
    assert "still running" not in r.stdout
    assert r.stdout.endswith("exit 0\nsurvived\n"), (r.stdout, r.stderr)
    assert not wt.exists() and not listed(world, wt)
    assert "== Deleted merged branch agent/a1" in r.stdout


def run_done_and_on(world, line, action, *args):
    """Run `done` and call action() once `line` appears on its stdout. Returns (code, stdout, stderr)."""
    p = subprocess.Popen([str(SESSION), "done", *args], cwd=world.repo, env=world.env,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out = []
    try:
        for got in p.stdout:
            out.append(got)
            if got.rstrip("\n") == line:
                action()
        err = p.stderr.read()
        p.wait(60)
    finally:
        if p.poll() is None:
            p.kill()
    return p.returncode, "".join(out), err


def test_done_retries_and_cleans_leftover(world):
    new(world, "a1")
    wt = world.wt("a1")
    locked = wt / "zlock"
    locked.mkdir()
    (locked / "f").write_text("x\n")
    locked.chmod(0o500)
    timer = threading.Timer(1.5, lambda: locked.exists() and locked.chmod(0o700))
    try:
        code, out, err = run_done_and_on(world, "   (git worktree remove failed, try 1 of 3)", timer.start,
                                         "a1", "--force")
    finally:
        timer.cancel()
        if timer.is_alive():
            timer.join()
        if locked.exists():
            locked.chmod(0o700)
    assert code == 0, (out, err)
    assert "   (git worktree remove failed, try 1 of 3)\n" in out
    assert f"== Deleted leftover folder {real(world.worktrees)}/a1\n" in out
    assert not wt.exists() and not listed(world, wt)
    assert "== Deleted merged branch agent/a1\n" in out


def test_done_warns_when_folder_survives(world):
    new(world, "a1")
    wt = world.wt("a1")
    stuck = wt / "stuck"
    stuck.write_text("x\n")
    subprocess.run(["chflags", "uchg", str(stuck)], check=True)
    try:
        r = world.session("done", "a1", "--force")
        assert r.returncode == 1, (r.stdout, r.stderr)
        path = wt_path(world, "a1")
        assert r.stderr.endswith(f"agent-session: WARNING: {path} is still on disk; "
                                 f"delete it by hand (rm -r -f -- '{path}')\n"), r.stderr
        assert "   (git worktree remove failed, try 3 of 3)\n" in r.stdout
        assert wt.exists() and not listed(world, wt)  # pruned, so `new` could reuse the name once it's gone
        assert "== Deleted merged branch agent/a1\n" in r.stdout
    finally:
        subprocess.run(["chflags", "-R", "nouchg", str(wt)], check=False)
    subprocess.run(["rm", "-rf", str(wt)], check=True)
    assert not wt.exists()


def test_ships_skips_unmarked_worktrees(world):
    new(world, "a1")
    hand_made(world)
    r = world.session("__ships", "--json")
    assert r.returncode == 0, r.stderr
    assert [s["name"] for s in json.loads(r.stdout)["ships"]] == ["controller", "a1"]


def origin_mode(world):
    (world.repo / ".agent-session").mkdir(exist_ok=True)
    (world.repo / ".agent-session" / "config").write_text("MERGE_TARGET=origin\n")


def commit_work(wt, name="work.txt"):
    (wt / name).write_text("work\n")
    git(wt, "add", name)
    git(wt, "commit", "-qm", "agent work")
    return git(wt, "log", "--oneline", "-1")


def test_done_origin_accepts_branch_merged_only_on_origin(world):
    origin_mode(world)
    new(world, "a1")
    commit_work(world.wt("a1"))
    other = world.tmp / "other"
    subprocess.run(["git", "clone", "-q", str(world.tmp / "origin.git"), str(other)], check=True)
    for k, v in (("user.name", "t"), ("user.email", "t@example.com")):
        git(other, "config", k, v)
    git(other, "checkout", "-q", "trunk")
    git(other, "fetch", "-q", str(world.repo), "agent/a1")
    git(other, "merge", "-q", "--no-edit", "FETCH_HEAD")
    git(other, "push", "-q", "origin", "trunk")
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert "== Deleted merged branch agent/a1\n" in r.stdout
    assert not git(world.repo, "branch", "--list", "agent/a1")


def test_done_origin_refuses_unpushed(world):
    origin_mode(world)
    new(world, "a1")
    sha = commit_work(world.wt("a1"))
    r = world.session("done", "a1")
    assert r.returncode == 1
    assert r.stderr == (f"agent-session: agent/a1 has commits that aren't pushed or merged "
                        f"(use --force to abandon):\n{sha}\n")
    assert world.wt("a1").exists() and world.sid_of("proj-a1")


def test_done_origin_uses_upstream_when_set(world):
    origin_mode(world)
    new(world, "a1")
    wt = world.wt("a1")
    commit_work(wt)
    git(wt, "push", "-q", "-u", "origin", "agent/a1")
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert "== Kept branch agent/a1 (not merged into origin/trunk)\n" in r.stdout
    assert git(world.repo, "branch", "--list", "agent/a1")


def test_done_origin_fetch_fails_uses_last_known(world):
    origin_mode(world)
    new(world, "a1")
    git(world.repo, "remote", "set-url", "origin", str(world.tmp / "missing.git"))
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert "   (couldn't fetch origin/trunk; using the last-known one)\n" in r.stdout
    assert "== Deleted merged branch agent/a1\n" in r.stdout
