"""`ls` lists every linked worktree of the repo, not only the ones `new` made: a hand-made one is marked
`(not managed)` in place of the Rex column. Lines for managed worktrees stay exactly as they were, and `done`
still refuses the others."""
import shutil

from tests.test_hooks import hook, opt_in
from tests.test_outcomes import git, ls_line, new


def unmanaged_line(name, branch, cols=""):
    return f"{name:<28} {branch:<36} {cols}(not managed)"


def test_ls_lists_hand_made_worktrees(world):
    new(world, "b2")
    world.worktrees.mkdir(exist_ok=True)
    git(world.repo, "worktree", "add", "-q", "-b", "queue", str(world.worktrees / "queue"), "trunk")
    git(world.repo, "worktree", "add", "-q", "--detach", str(world.worktrees / "a0"), "trunk")
    outside = world.tmp / "elsewhere" / "spare"
    git(world.repo, "worktree", "add", "-q", "-b", "spare", str(outside), "trunk")
    r = world.session("ls")
    assert (r.returncode, r.stderr) == (0, "")
    # Sorted by name inside the worktrees folder, then worktrees elsewhere, by path.
    assert r.stdout == (unmanaged_line("a0", "") + "\n"
                        + ls_line("b2", "agent/b2", "open") + "\n"
                        + unmanaged_line("queue", "queue") + "\n"
                        + unmanaged_line(str(outside), "spare") + "\n")


def test_ls_skips_a_worktree_whose_folder_is_gone(world):
    world.worktrees.mkdir(exist_ok=True)
    git(world.repo, "worktree", "add", "-q", "-b", "gone", str(world.worktrees / "gone"), "trunk")
    git(world.repo, "worktree", "add", "-q", "-b", "kept", str(world.worktrees / "kept"), "trunk")
    shutil.rmtree(world.worktrees / "gone")  # prunable now
    r = world.session("ls")
    assert (r.returncode, r.stdout, r.stderr) == (0, unmanaged_line("kept", "kept") + "\n", "")


def test_done_still_refuses_a_hand_made_worktree(world):
    world.worktrees.mkdir(exist_ok=True)
    wt = world.worktrees / "queue"
    git(world.repo, "worktree", "add", "-q", "-b", "queue", str(wt), "trunk")
    r = world.session("done", "queue")
    assert r.returncode == 1
    assert "queue wasn't made by agent-session; not touching it" in r.stderr
    assert wt.exists()


def test_ls_values_columns_on_a_hand_made_worktree(world):
    hook(world, "setup", 'echo PORT_X=3101 >> "$AGENT_SESSION_VALUES"\n')
    (world.repo / ".agent-session" / "config").write_text("LS_VALUES=port:PORT_X\n")
    opt_in(world)
    new(world, "a1")
    git(world.repo, "worktree", "add", "-q", "-b", "queue", str(world.worktrees / "queue"), "trunk")
    r = world.session("ls")
    assert r.returncode == 0, r.stderr
    assert r.stdout == ("%-28s %-36s port %-5s rex %s\n" % ("a1", "agent/a1", "3101", "open")
                        + unmanaged_line("queue", "queue", "port %-5s " % "-") + "\n")


def test_ls_lists_a_dot_named_hand_made_worktree(world):
    new(world, "a1")
    git(world.repo, "worktree", "add", "-q", "-b", "scratch", str(world.worktrees / ".scratch"), "trunk")
    r = world.session("ls")
    assert (r.returncode, r.stderr) == (0, "")
    assert r.stdout == unmanaged_line(".scratch", "scratch") + "\n" + ls_line("a1", "agent/a1", "open") + "\n"
