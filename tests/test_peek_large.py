"""`peek` on an agent with megabytes of scrollback: more than one Rex reply holds, so the screen text
must come in parts and still match what `rex capture --trim --unwrap` prints.

Uses the outcome tests' world (a temp repo and a private Rex server).
"""
import subprocess
import time

import pytest

from tests.test_outcomes import SESSION, make_world


@pytest.fixture
def world(tmp_path, rex_server, fakes):
    yield make_world(tmp_path, rex_server, fakes)
    rex_server.kill_all()


def test_peek_reads_a_scrollback_larger_than_one_reply(world):
    d = world.tmp / "loud-claude"
    d.mkdir()
    fake = d / "claude"
    # About 4.7 MB: 30000 lines of 156 characters, then END.
    fake.write_text('#!/bin/sh\ni=0\nwhile [ $i -lt 30000 ]; do printf "%05d %0150d\\n" $i 0; i=$((i+1)); done\n'
                    "echo END\nexec sleep 600\n")
    fake.chmod(0o755)
    env = {**world.env, "PATH": f"{d}:{world.env['PATH']}"}
    r = subprocess.run([str(SESSION), "new", "a1"], cwd=world.repo, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    sid = world.sid_of("proj-a1")
    deadline = time.monotonic() + 90
    capture = ""
    while time.monotonic() < deadline:
        c = world.server.rex("capture", "-s", sid, "-w", "Agent", "--trim", "--unwrap", timeout=60)
        capture = c.stdout if c.returncode == 0 else ""
        if capture.endswith("END\n"):
            break
        time.sleep(1)
    assert capture.endswith("END\n") and len(capture) > 2_000_000, len(capture)

    r = world.session("peek", "a1", "3")
    assert (r.returncode, r.stderr) == (0, "")
    assert r.stdout == "".join(capture.splitlines(keepends=True)[-3:])
    assert r.stdout.startswith("29998 ")
