"""The worktree listing behind `ls` and `__ships` reads the directory itself, so nothing in the caller's
environment that dresses up `ls` output (CLICOLOR/CLICOLOR_FORCE, LS_COLORS) can hide an agent. Same rules as
`"$WORKTREES"/*/`: directories or links to them, no dotfiles, sorted."""
import json
import os

from tests.test_outcomes import ls_line, new

COLOR_ENV = {"CLICOLOR": "1", "CLICOLOR_FORCE": "1", "LS_COLORS": "di=01;34:ln=01;36", "COLUMNS": "20", "TERM": "xterm-256color"}


def test_ls_and_ships_ignore_ls_colour_settings(world):
    new(world, "b2")
    new(world, "a1")
    # Not agents: a dot dir, a plain file, a link to nothing. A link to a directory counts, as `*/` counts it.
    (world.worktrees / ".hidden").mkdir()
    (world.worktrees / "notes.txt").write_text("x\n")
    os.symlink(world.tmp / "nowhere", world.worktrees / "dangling")
    world.env.update(COLOR_ENV)
    r = world.session("ls")
    assert (r.returncode, r.stderr) == (0, "")
    assert r.stdout == ls_line("a1", "agent/a1", "open") + "\n" + ls_line("b2", "agent/b2", "open") + "\n"
    r = world.session("__ships", "--json")
    assert r.returncode == 0, r.stderr
    names = [s["name"] for s in json.loads(r.stdout)["ships"]]
    assert names == ["controller", "a1", "b2"]
