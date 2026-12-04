"""An editable install (`pip install -e .`) copies the launchers into the venv's bin/ but puts no package
under site-packages, so the copies must ask the Python beside them where the shipped Lua is."""
import json
import shutil
import sys
from pathlib import Path

from tests.test_outcomes import BIN, REXCLAUDE, SESSION, run

VENV_PYTHON = Path(sys.executable)
VENV = VENV_PYTHON.parent.parent  # the worktree's .venv, where agent_panel is installed editable


def editable_bin(world):
    """<tmp>/venv/bin with regular-file copies of the launchers and a python that imports agent_panel."""
    bin_dir = world.tmp / "venv" / "bin"
    bin_dir.mkdir(parents=True)
    for name in ("agent-session", "agent-session-inbox", "rexclaude"):
        shutil.copy(BIN / name, bin_dir / name)
    (bin_dir / "python").symlink_to(VENV_PYTHON)
    # Make the fake venv a real one: its own pyvenv.cfg, sharing the worktree venv's installed packages.
    shutil.copy(VENV / "pyvenv.cfg", bin_dir.parent / "pyvenv.cfg")
    (bin_dir.parent / "lib").symlink_to(VENV / "lib")
    return bin_dir


def test_copied_launchers_find_the_lua_through_the_python_beside_them(world):
    bin_dir = editable_bin(world)
    session = run([str(bin_dir / "agent-session")], world.repo, world.env)
    assert session.returncode == 1 and "can't find" not in session.stderr, session
    assert "agent-session" in session.stderr + session.stdout

    helped = run([str(bin_dir / "rexclaude"), "--help"], world.repo, world.env)
    assert helped.returncode == 0 and helped.stdout.startswith("Start Claude in a Rex session"), helped

    ships = run([str(bin_dir / "agent-session"), "__ships", "--json"], world.repo, world.env)
    assert ships.returncode == 0, ships.stderr
    assert isinstance(json.loads(ships.stdout), (dict, list))

    # Same answers as the clone's own launchers.
    assert run([str(SESSION), "__ships", "--json"], world.repo, world.env).stdout == ships.stdout
    assert run([str(REXCLAUDE), "--help"], world.repo, world.env).stdout == helped.stdout


def test_a_copy_with_no_python_beside_it_says_the_old_error(world):
    bin_dir = editable_bin(world)
    (bin_dir / "python").unlink()
    r = run([str(bin_dir / "agent-session"), "__ships", "--json"], world.repo, world.env)
    assert (r.returncode, r.stdout, r.stderr) == (1, "", "agent-session: can't find the shipped agent-session.lua\n")
    # rexclaude --help doesn't need the Lua; its solo path does.
    r = run([str(bin_dir / "rexclaude"), "--solo"], world.repo, world.env)
    assert (r.returncode, r.stderr) == (1, "rexclaude: can't find the shipped rexclaude.lua\n")
