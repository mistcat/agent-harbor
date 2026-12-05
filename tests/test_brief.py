"""`new --brief`: a read-only detached checkout whose agent writes its report under BRIEF_DIR."""
from tests.test_hooks import hook, opt_in, runs
from tests.test_outcomes import claude_run, git, new, real

USAGE_START = "agent-session new <name>"


def nothing_made(world, name="b1"):
    assert not world.wt(name).exists()
    assert world.sid_of(f"proj-{name}") is None
    assert not git(world.repo, "branch", "--list", f"agent/{name}")


def test_brief_detached_at_origin_base(world):
    r = new(world, "b1", "--brief", "--prompt", "x")
    wt = world.wt("b1")
    assert git(wt, "branch", "--show-current") == ""
    assert git(wt, "rev-parse", "HEAD") == git(world.repo, "rev-parse", "origin/trunk")
    assert not git(world.repo, "branch", "--list", "agent/b1")
    assert "  branch:    none (detached at origin/trunk, read-only brief)\n" in r.stdout
    prompt = claude_run(world)["argv"][-1]
    assert prompt.startswith(f"You are doing read-only analysis in a detached checkout of origin/trunk at {wt}.")
    assert f"{world.repo}/docs/briefs/" in prompt
    assert prompt.endswith("Task:\nx")


def test_brief_needs_prompt_and_excludes_branch_server(world):
    hook(world, "setup", "exit 0\n")
    hook(world, "server", "exit 0\n")
    opt_in(world)
    r = world.session("new", "b1", "--brief")
    assert (r.returncode, r.stdout, r.stderr) == (1, "", "agent-session: --brief needs --prompt or --prompt-file\n")
    nothing_made(world)
    for extra in (["--branch", "x"], ["--server"]):
        r = world.session("new", "b1", "--brief", "--prompt", "x", *extra)
        assert r.returncode == 1
        assert r.stdout.startswith(USAGE_START)
        nothing_made(world)
    assert runs(world, "setup") == []


def test_brief_mode_reaches_setup(world):
    hook(world, "setup", "exit 0\n")
    opt_in(world)
    new(world, "b1", "--brief", "--prompt", "x")
    (r,) = runs(world, "setup")
    assert r["AGENT_SESSION_MODE"] == "brief"
    assert r["AGENT_SESSION_BRANCH"] == ""


def test_done_teardown_sees_brief_mode(world):
    hook(world, "setup", "exit 0\n")
    hook(world, "teardown", "exit 0\n")
    opt_in(world)
    new(world, "b1", "--brief", "--prompt", "x")
    r = world.session("done", "b1")
    assert r.returncode == 0, r.stderr
    (t,) = runs(world, "teardown")
    assert t["AGENT_SESSION_MODE"] == "brief"


def test_done_brief_skips_merge_and_branch_steps(world):
    new(world, "b1", "--brief", "--prompt", "x")
    r = world.session("done", "b1")
    assert r.returncode == 0, r.stderr
    assert "Deleted" not in r.stdout and "Kept branch" not in r.stdout
    assert "aren't merged" not in r.stderr
    nothing_made(world)


def test_brief_dir_setting(world):
    (world.repo / ".agent-session").mkdir(exist_ok=True)
    cfg = world.repo / ".agent-session" / "config"
    cfg.write_text((cfg.read_text() if cfg.exists() else "") + "BRIEF_DIR=docs/defects\n")
    new(world, "b1", "--brief", "--prompt", "x")
    assert f"{world.repo}/docs/defects/" in claude_run(world)["argv"][-1]
