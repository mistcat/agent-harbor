"""Switching to an open controller or solo session needs no `claude`: it is looked up only when a
new session is about to be made (parked from the Task 0 review)."""
import shutil

from tests.test_outcomes import REXCLAUDE, SESSION, SYSTEM_DIRS, controller, controller_sid_from, run


def _env_without_claude(world):
    """PATH with the private rex shim, git and jq, and agent-panel, but no claude."""
    tools = world.tmp / "tools-no-claude"
    tools.mkdir()
    for tool in ("git", "jq"):
        (tools / tool).symlink_to(shutil.which(tool))
    (tools / "agent-panel").symlink_to(world.fakes.dir / "agent-panel")
    path = ":".join([str(world.server.bin), str(tools), *SYSTEM_DIRS])
    assert shutil.which("claude", path=path) is None
    return {**world.env, "PATH": path}


def test_controller_switches_without_claude(world):
    sid = controller_sid_from(controller(world))
    r = run([str(SESSION), "controller"], world.repo, _env_without_claude(world))
    assert (r.returncode, r.stdout, r.stderr) == (
        0, f"Controller already open in Rex session {sid}; switched to it.\n", "")
    assert len(world.server.sessions()) == 1


def test_controller_without_claude_still_dies_when_none_is_open(world):
    r = run([str(SESSION), "controller"], world.repo, _env_without_claude(world))
    assert (r.returncode, r.stdout, r.stderr) == (1, "", "agent-session: claude not found\n")
    assert world.server.sessions() == []


def test_rexclaude_solo_switches_without_claude(world):
    assert world.rexclaude("--solo").returncode == 0
    sid = world.sid_of("proj-solo")
    r = run([str(REXCLAUDE), "--solo"], world.repo, _env_without_claude(world))
    assert (r.returncode, r.stdout, r.stderr) == (
        0, f"Solo session already open in Rex session {sid}; switched to it.\n", "")
    assert len(world.server.sessions()) == 1


def test_rexclaude_solo_without_claude_still_dies_when_none_is_open(world):
    r = run([str(REXCLAUDE), "--solo"], world.repo, _env_without_claude(world))
    assert (r.returncode, r.stdout, r.stderr) == (1, "", "rexclaude: claude not found\n")
    assert world.server.sessions() == []
