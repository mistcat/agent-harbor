"""`new` (and `new --brief`) start from the local base when it is strictly ahead of origin/<base>: this repo
merges agent branches locally and pushes later, so origin lags. Behind, diverged, equal, no local base, or
MERGE_TARGET=origin: origin/<base>, as before. `new` prints which one it used."""
from tests.test_done_hardening import origin_mode
from tests.test_outcomes import claude_run, git, new, push_from_elsewhere


def commit_on_trunk(world, n=1):
    """n local commits on trunk that origin doesn't have (as a local merge leaves them)."""
    for i in range(n):
        (world.repo / f"merged-{i}.txt").write_text("merged\n")
        git(world.repo, "add", f"merged-{i}.txt")
        git(world.repo, "commit", "-qm", f"merged work {i}")
    return git(world.repo, "rev-parse", "trunk")


def creating(world, name):
    return f"== Creating worktree {world.wt(name)}\n"


def test_local_base_ahead_of_origin_is_used(world):
    local = commit_on_trunk(world, 3)
    r = new(world, "a1")
    assert git(world.wt("a1"), "rev-parse", "HEAD") == local != git(world.repo, "rev-parse", "origin/trunk")
    assert r.stdout.startswith(creating(world, "a1")
                               + "== Starting from trunk (3 commits ahead of origin/trunk)\n")


def test_one_commit_ahead_is_singular(world):
    commit_on_trunk(world, 1)
    r = new(world, "a1")
    assert "== Starting from trunk (1 commit ahead of origin/trunk)\n" in r.stdout


def test_equal_uses_origin(world):
    r = new(world, "a1")
    assert git(world.wt("a1"), "rev-parse", "HEAD") == git(world.repo, "rev-parse", "origin/trunk")
    assert r.stdout.startswith(creating(world, "a1") + "== Starting from origin/trunk\n")


def test_local_behind_uses_origin(world):
    upstream = push_from_elsewhere(world, "trunk")
    r = new(world, "a1")
    assert git(world.wt("a1"), "rev-parse", "HEAD") == upstream
    assert "== Starting from origin/trunk\n" in r.stdout


def test_diverged_uses_origin(world):
    upstream = push_from_elsewhere(world, "trunk")
    commit_on_trunk(world, 2)
    r = new(world, "a1")
    assert git(world.wt("a1"), "rev-parse", "HEAD") == upstream
    assert "== Starting from origin/trunk\n" in r.stdout


def test_no_local_base_uses_origin(world):
    git(world.repo, "checkout", "-q", "-b", "other")
    git(world.repo, "branch", "-q", "-D", "trunk")
    r = new(world, "a1")
    assert git(world.wt("a1"), "rev-parse", "HEAD") == git(world.repo, "rev-parse", "origin/trunk")
    assert "== Starting from origin/trunk\n" in r.stdout


def test_main_checkout_on_another_branch_still_measures_the_base(world):
    local = commit_on_trunk(world, 2)
    git(world.repo, "checkout", "-q", "-b", "side", "origin/trunk")
    r = new(world, "a1")
    assert git(world.wt("a1"), "rev-parse", "HEAD") == local
    assert "== Starting from trunk (2 commits ahead of origin/trunk)\n" in r.stdout


def test_merge_target_origin_keeps_origin(world):
    origin_mode(world)
    commit_on_trunk(world, 2)
    r = new(world, "a1")
    assert git(world.wt("a1"), "rev-parse", "HEAD") == git(world.repo, "rev-parse", "origin/trunk")
    assert "== Starting from origin/trunk\n" in r.stdout


def test_brief_from_local_base_ahead(world):
    local = commit_on_trunk(world, 2)
    r = new(world, "b1", "--brief", "--prompt", "x")
    wt = world.wt("b1")
    assert git(wt, "rev-parse", "HEAD") == local
    assert git(wt, "branch", "--show-current") == ""
    assert r.stdout.startswith(creating(world, "b1")
                               + "== Starting from trunk (2 commits ahead of origin/trunk)\n")
    assert "  branch:    none (detached at trunk, read-only brief)\n" in r.stdout
    prompt = claude_run(world)["argv"][-1]
    assert prompt.startswith(f"You are doing read-only analysis in a detached checkout of trunk at {wt}.")
    # Nothing to lose: `done` checks a brief against the local base.
    assert world.session("done", "b1").returncode == 0


def test_brief_diverged_and_origin_mode_use_origin(world):
    upstream = push_from_elsewhere(world, "trunk")
    commit_on_trunk(world, 1)
    r = new(world, "b1", "--brief", "--prompt", "x")
    assert git(world.wt("b1"), "rev-parse", "HEAD") == upstream
    assert "== Starting from origin/trunk\n" in r.stdout
    assert "  branch:    none (detached at origin/trunk, read-only brief)\n" in r.stdout
    origin_mode(world)
    r = new(world, "b2", "--brief", "--prompt", "x")
    assert git(world.wt("b2"), "rev-parse", "HEAD") == upstream
    assert "== Starting from origin/trunk\n" in r.stdout


def test_branch_option_prints_no_base_line(world):
    commit_on_trunk(world, 1)
    git(world.repo, "branch", "feat")
    r = new(world, "a1", "--branch", "feat")
    assert "== Starting from" not in r.stdout


def test_a_tag_named_like_the_base_does_not_win(world):
    """The commit measured is the one checked out: a tag called `trunk` (at an older commit) is not used."""
    old = git(world.repo, "rev-parse", "origin/trunk")
    git(world.repo, "tag", "trunk", old)
    commit_on_trunk(world, 2)
    local = git(world.repo, "rev-parse", "refs/heads/trunk")
    r = new(world, "a1")
    assert git(world.wt("a1"), "rev-parse", "HEAD") == local != old
    assert "== Starting from trunk (2 commits ahead of origin/trunk)\n" in r.stdout
    r = new(world, "b1", "--brief", "--prompt", "x")
    assert git(world.wt("b1"), "rev-parse", "HEAD") == local


def test_measures_against_what_the_fetch_brought(world):
    """With a narrow fetch refspec only FETCH_HEAD moves: a stale origin/trunk must not make the local base look
    ahead when it has really diverged from origin."""
    upstream = push_from_elsewhere(world, "trunk")
    git(world.repo, "config", "remote.origin.fetch", "+refs/heads/none:refs/remotes/origin/none")
    stale = git(world.repo, "rev-parse", "origin/trunk")
    commit_on_trunk(world, 2)
    r = new(world, "a1")
    assert git(world.repo, "rev-parse", "origin/trunk") == stale != upstream  # the fetch left it stale
    assert git(world.wt("a1"), "rev-parse", "HEAD") == upstream
    assert "== Starting from origin/trunk\n" in r.stdout
