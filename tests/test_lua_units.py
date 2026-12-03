"""Run the Lua unit suites (tests/lua/test_*.lua, luaunit) with a plain `lua` 5.4 or later.

They cover the pure Lua modules (config parsing, util helpers) without a Rex server. Rex itself
runs Lua 5.1, so the modules stick to 5.1 syntax; the suites only need a `lua` to run them.
"""
import re
import shutil
import subprocess
import sys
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


def test_lua_files_are_package_data(tmp_path):
    """A `uv tool install` gets the Lua next to the installed package and the launcher's helpers in bin/."""
    r = subprocess.run([sys.executable, "-m", "pip", "wheel", str(ROOT), "-w", str(tmp_path), "--no-deps", "-q"],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    (wheel,) = tmp_path.glob("*.whl")
    names = set(zipfile.ZipFile(wheel).namelist())
    lua = ROOT / "agent_panel" / "lua"
    for f in lua.rglob("*.lua"):
        assert f"agent_panel/lua/{f.relative_to(lua).as_posix()}" in names
    assert "agent_panel/lua/agent-session.lua" in names
    assert "agent_panel/lua/agent_session/util.lua" in names
    scripts = {n.split("/")[-1] for n in names if ".data/scripts/" in n}
    assert {"agent-session", "agent-session-inbox", "agent-session-legacy", "agent-session-lib.sh"} <= scripts
