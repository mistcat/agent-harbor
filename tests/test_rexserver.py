"""The private Rex server fixture: isolation from the real server, and the recording fakes."""
import subprocess
import uuid

from tests.rexserver import real_server_sessions


def test_private_server_is_isolated(rex_server):
    label = f"iso-{uuid.uuid4().hex[:8]}"
    r = rex_server.rex("new", label, "--json", "--", "/bin/sleep", "600")
    assert r.returncode == 0, r.stderr
    assert any(s.get("label") == label for s in rex_server.sessions())
    real = real_server_sessions()  # None when the real server is not running
    if real is not None:
        assert all(s.get("label") != label for s in real)


def test_fake_claude_records_argv_and_env(rex_server, fakes):
    fake = fakes.dir / "claude"
    marker = uuid.uuid4().hex
    r = rex_server.rex("new", f"fk-{marker[:8]}", "--", "env", f"AGENT_SESSION_NAME={marker}",
                       "CLAUDE_CONFIG_DIR=/tmp/cfg", str(fake), "--flag", "value")
    assert r.returncode == 0, r.stderr
    rec = fakes.wait_recorded("claude", 1)
    assert rec, "fake claude never ran"
    assert rec[0]["argv"][1:] == ["--flag", "value"]
    assert rec[0]["env"]["AGENT_SESSION_NAME"] == marker
    assert rec[0]["env"]["CLAUDE_CONFIG_DIR"] == "/tmp/cfg"
    assert rec[0]["cwd"]
