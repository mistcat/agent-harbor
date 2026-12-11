"""Run the Lua unit suites (tests/lua/test_*.lua, luaunit) twice: with a plain host `lua` 5.4 or
later, and inside `rex do` on the private test server, which is the Lua 5.1 the modules really run on.

They cover the pure Lua modules (config parsing, util helpers); in both runs `rex` is the suites'
stub, so no Rex API is called.
"""
import os
import re
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SUITES = sorted((ROOT / "tests" / "lua").glob("test_*.lua"))


def find_lua():
    for name in ("lua5.4", "lua54", "lua", "/opt/homebrew/bin/lua"):
        path = shutil.which(name)
        if not path:
            continue
        out = subprocess.run([path, "-v"], capture_output=True, text=True)
        m = re.search(r"Lua (\d+)\.(\d+)", out.stdout + out.stderr)
        if m and (int(m.group(1)), int(m.group(2))) >= (5, 4):
            return path
    return None


def test_lua_unit_suites():
    lua = find_lua()
    if lua is None:
        pytest.skip("no lua 5.4 or later found")
    assert SUITES, "no tests/lua/test_*.lua suites"
    for suite in SUITES:
        r = subprocess.run([lua, str(suite)], cwd=ROOT, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, f"{suite.name} failed:\n{r.stdout}\n{r.stderr}"


def test_lua_unit_suites_under_rex(rex_server):
    assert SUITES, "no tests/lua/test_*.lua suites"
    for suite in SUITES:
        r = rex_server.rex("do", os.path.realpath(suite), timeout=60)
        assert r.returncode == 0, f"{suite.name} failed under rex do:\n{r.stdout}\n{r.stderr}"
        assert "OK" in r.stdout, r.stdout


@pytest.fixture(scope="module")
def wheel_names(tmp_path_factory):
    """The file names in a wheel built from a clean copy of the checkout's non-ignored files. Never built in the checkout:
    setuptools reuses a git-ignored build/ there, which can ship scripts deleted since (and the build would
    leave one behind)."""
    tmp = tmp_path_factory.mktemp("wheel")
    src, out = tmp / "src", tmp / "out"
    # Tracked plus untracked-but-not-ignored files: a new module not yet `git add`ed is still in the build.
    files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                           capture_output=True, check=True).stdout
    for rel in filter(None, files.decode().split("\0")):
        f = ROOT / rel
        if f.is_file():  # tracked but deleted in the working tree: leave it out
            (src / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, src / rel)
    r = subprocess.run([sys.executable, "-m", "pip", "wheel", str(src), "-w", str(out), "--no-deps", "-q"],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    (wheel,) = out.glob("*.whl")
    return set(zipfile.ZipFile(wheel).namelist())


def test_lua_files_are_package_data(wheel_names):
    """A `uv tool install` gets the Lua next to the installed package and the launcher's helpers in bin/."""
    names = wheel_names
    lua = ROOT / "agent_panel" / "lua"
    for f in lua.rglob("*.lua"):
        assert f"agent_panel/lua/{f.relative_to(lua).as_posix()}" in names
    assert "agent_panel/lua/agent-session.lua" in names
    assert "agent_panel/lua/agent_session/util.lua" in names
    assert "agent_panel/lua/rexclaude.lua" in names
    assert "agent_panel/lua/watch.lua" in names  # the panel's Rex event stream
    scripts = {n.split("/")[-1] for n in names if ".data/scripts/" in n}
    assert {"agent-session", "agent-session-inbox", "rexclaude"} <= scripts


def test_wheel_ships_only_the_listed_scripts(wheel_names):
    """A fresh build's scripts are exactly pyproject's script-files (no leftovers such as a deleted
    agent-session-legacy)."""
    listed = {Path(f).name for f in tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["script-files"]}
    scripts = {n.split("/")[-1] for n in wheel_names if ".data/scripts/" in n}
    assert scripts == listed


@pytest.mark.load_sensitive
def test_watch_lua_runs_under_rex_do_all(rex_server):
    """The real watch.lua, as the panel starts it: it finds its modules, says hello, then beats."""
    import json
    import time
    lua = ROOT / "agent_panel" / "lua" / "watch.lua"
    p = subprocess.Popen([str(rex_server.bin / "rex"), "do", "--all", os.path.realpath(lua)], stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True)
    try:
        assert json.loads(p.stdout.readline()) == {"t": "hello", "v": 1}
        t = time.monotonic()
        assert json.loads(p.stdout.readline()) == {"t": "hb"}
        assert time.monotonic() - t < 7
    finally:
        p.terminate()
        p.wait(5)
