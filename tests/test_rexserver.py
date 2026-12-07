"""The private Rex server fixture: isolation from the real server, and the recording fakes."""
import os
import uuid

from tests.rexserver import leaked_sessions, real_server_sessions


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


def test_tripwire_flags_only_new_real_sessions_with_test_labels():
    before = [{"session_id": "s1", "label": "proj-a1"}]
    after = before + [{"session_id": "s2", "label": "proj-a1"}, {"session_id": "s3", "label": "mine"}]
    assert leaked_sessions(before, after, {"proj-a1"}) == [{"session_id": "s2", "label": "proj-a1"}]
    # a test prefix counts even if the label never appeared on the private server
    bypass = [{"session_id": "s4", "label": "proj-controller"}, {"session_id": "s5", "label": "zz-a1"}]
    assert leaked_sessions(before, before + bypass, set()) == bypass
    assert leaked_sessions(before, before, {"proj-a1"}) == []  # already there before the run
    assert leaked_sessions(None, after, {"proj-a1"}) == []  # real server not running at start
    assert leaked_sessions(before, None, {"proj-a1"}) == []


def test_fake_shell_records_cwd_and_exits(rex_server, fakes, tmp_path):
    r = rex_server.rex("new", f"sh-{uuid.uuid4().hex[:8]}", "-c", str(tmp_path), "--keep-open", "--",
                       str(fakes.dir / "shell"))
    assert r.returncode == 0, r.stderr
    assert [os.path.realpath(c) for c in fakes.shell_cwds(1)] == [os.path.realpath(tmp_path)]
    rex_server.kill_all()


def test_server_env_drops_the_callers_agent_session_identity():
    """Run from an agent's own pane, the suite must not hand that agent's identity to the private server."""
    from tests.rexserver import server_env
    env = server_env({"PATH": "/bin", "HOME": "/h", "AGENT_SESSION_NAME": "a1", "AGENT_SESSION_INBOX": "/i",
                      "AGENT_SESSION_ROLE": "controller"})
    assert env == {"PATH": "/bin", "HOME": "/h"}


def test_panes_never_see_the_callers_agent_session_name(world):
    """A controller's fake Claude has no AGENT_SESSION_NAME of its own, whatever the test runner's env holds."""
    from tests.test_outcomes import claude_run, controller
    controller(world)
    assert "AGENT_SESSION_NAME" not in claude_run(world)["env"]
