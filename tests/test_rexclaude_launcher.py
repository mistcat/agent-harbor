"""bin/rexclaude's own failures on the solo path: one `rexclaude:` line, never Rex's wording or a Lua trace."""
import re

from tests.test_outcomes import REXCLAUDE, run, tool_links


def test_solo_without_a_rex_server_is_one_line(world):
    dead = world.tmp / "deadrex"
    dead.mkdir()
    (dead / "rex").write_text(f'#!/bin/sh\nexec "{world.server.real}" -S /tmp/rx.no-such-server/s --autostart=false "$@"\n')
    (dead / "rex").chmod(0o755)
    env = {**world.env, "PATH": world.env["PATH"].replace(str(world.server.bin), str(dead))}
    plain = world.tmp / "plain"
    plain.mkdir()
    for args, cwd, note in ((("--solo",), world.repo, ""),
                            ((), plain, "rexclaude: not in a git repo, starting a solo session\n")):
        r = run([str(REXCLAUDE), *args], cwd, env)
        assert r.returncode == 4 and r.stdout == "", (args, r)
        assert r.stderr.startswith(note), r.stderr
        line = r.stderr[len(note):]
        assert line.startswith("rexclaude: ") and line.count("\n") == 1, line
        assert "no Rex server is running" in line, line
        assert not re.search(r"traceback|Error:|\.lua:\d", line, re.I), line
    assert world.server.sessions() == [] and world.fakes.recorded("claude") == []


def test_solo_without_rex(world):
    r = run([str(REXCLAUDE), "--solo"], world.repo, {**world.env, "PATH": tool_links(world.tmp / "tools")})
    assert (r.returncode, r.stdout, r.stderr) == (1, "", "rexclaude: rex not found\n")
