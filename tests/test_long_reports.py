"""Long agent reports: the Stop hook keeps the whole last message on disk (up to 2000 lines, saying what it cut),
and the inbox prints the first 80 lines of a report, then one line naming how many more there are and where the
whole report is. A report of 80 lines or fewer prints whole."""
import json

import pytest

from tests.test_agent_session import HOOK, Follower, run
from tests.test_outcomes import tool_links

MORE = "…"  # …


def lines(n, word="line"):
    return "".join(f"{word} {i}\n" for i in range(1, n + 1))


@pytest.fixture
def hook_env(tmp_path):
    """A Rex-free environment, as the Stop-hook tests in test_agent_session use."""
    return {"PATH": tool_links(tmp_path / "tools"), "HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state"),
            "SHELL": "/bin/sh", "LANG": "en_US.UTF-8"}


def run_hook(env, inbox, payload):
    r = run([str(HOOK)], None, {**env, "AGENT_SESSION_NAME": "a", "AGENT_SESSION_INBOX": str(inbox)},
            input=json.dumps(payload))
    assert r.returncode == 0
    (report,) = [p for p in inbox.iterdir() if not p.name.startswith(".")]
    head, body = report.read_text().split("\n\n", 1)
    assert head.startswith("agent: a\ntime:  ")
    return body


def test_hook_keeps_a_long_message_whole(hook_env, tmp_path):
    msg = lines(150)
    assert run_hook(hook_env, tmp_path / "box", {"last_assistant_message": msg.rstrip("\n")}) == msg


def test_hook_caps_a_message_at_2000_lines_and_says_so(hook_env, tmp_path):
    body = run_hook(hook_env, tmp_path / "box", {"last_assistant_message": lines(2500).rstrip("\n")})
    assert body == lines(2000) + f"{MORE} 500 more lines cut: a report keeps the first 2000 lines\n"


def test_hook_keeps_a_long_transcript_message_whole(hook_env, tmp_path):
    transcript = tmp_path / "t.jsonl"
    entry = {"type": "assistant", "message": {"content": [{"type": "text", "text": lines(150).rstrip("\n")}]}}
    transcript.write_text(json.dumps(entry) + "\n")
    assert run_hook(hook_env, tmp_path / "box", {"transcript_path": str(transcript)}) == lines(150)


@pytest.fixture
def box(world):
    inbox = world.tmp / "box"
    inbox.mkdir()
    world.env["AGENT_SESSION_INBOX"] = str(inbox)
    return inbox


def clipped(name, text, path):
    shown = "".join(text.splitlines(keepends=True)[:80])
    more = len(text.splitlines()) - 80
    return f"== {name}\n{shown}{MORE} {more} more lines: {path}\n\n"


def test_inbox_prints_80_lines_then_where_the_rest_is(world, box):
    text = lines(140)
    (box / "a-100").write_text(text)
    r = world.session("inbox")
    assert (r.returncode, r.stderr) == (0, "")
    assert r.stdout == clipped("a-100", text, box / "read" / "a-100")
    assert (box / "read" / "a-100").read_text() == text  # the file keeps it all


def test_inbox_prints_a_report_of_80_lines_whole(world, box):
    (box / "a-100").write_text(lines(80))
    (box / "b-200").write_text(lines(81))
    r = world.session("inbox")
    assert r.stdout == (f"== a-100\n{lines(80)}\n"
                        + f"== b-200\n{lines(80)}{MORE} 1 more line: {box / 'read' / 'b-200'}\n\n")


def test_peek_clips_and_points_at_the_unread_file(world, box):
    text = lines(100)
    (box / "a-100").write_text(text)
    r = world.session("inbox", "--peek")
    assert r.stdout == clipped("a-100", text, box / "a-100")
    assert (box / "a-100").exists()
    assert world.session("inbox", "--count").stdout == "1\n"


def test_follow_clips_a_long_report(world, box):
    f = Follower(world)
    try:
        text = lines(90)
        (box / "a-100").write_text(text)
        expected = clipped("a-100", text, box / "read" / "a-100")
        assert f.read(expected.count("\n")) == expected
    finally:
        f.stop()
