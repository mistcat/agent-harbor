"""`new --prompt-file` from a pipe: /dev/stdin and bash process substitution must reach Claude whole.

Uses the outcome tests' world (a temp repo and a private Rex server). The file is read once on the
client side, so a pipe's text is never half-eaten by an emptiness check before it is read.
"""
import subprocess

import pytest

from tests.test_outcomes import PREAMBLE_FIRST_LINE, SESSION, claude_run, make_world

TEXT = "piped task \"quoted\" 'single'\n$HOME `ls`\n\nlast line"


@pytest.fixture
def world(tmp_path, rex_server, fakes):
    yield make_world(tmp_path, rex_server, fakes)
    rex_server.kill_all()


def test_prompt_file_from_stdin(world):
    r = subprocess.run([str(SESSION), "new", "a1", "--prompt-file", "/dev/stdin"], cwd=world.repo, env=world.env,
                       input=TEXT + "\n", capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    prompt = claude_run(world)["argv"][-1]
    assert prompt.startswith(PREAMBLE_FIRST_LINE)
    assert prompt.endswith("Task:\n" + TEXT)


def test_prompt_file_from_process_substitution(world, tmp_path):
    brief = tmp_path / "brief.md"
    brief.write_text(TEXT + "\n")
    script = f'exec "{SESSION}" new a1 --prompt-file <(cat "{brief}")'
    r = subprocess.run(["bash", "-c", script], cwd=world.repo, env=world.env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert claude_run(world)["argv"][-1].endswith("Task:\n" + TEXT)


def test_empty_stdin_prompt_file_is_refused(world):
    r = subprocess.run([str(SESSION), "new", "a1", "--prompt-file", "/dev/stdin"], cwd=world.repo, env=world.env,
                       input="", capture_output=True, text=True, timeout=60)
    assert (r.returncode, r.stdout, r.stderr) == (1, "", "agent-session: prompt file missing or empty: /dev/stdin\n")
    assert world.server.sessions() == [] and not world.wt("a1").exists()
