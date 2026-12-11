"""COLLAPSE_AGENTS: `new` collapses the agent's session in the Rex app's sidebar, as its last step.

A private server has no app, so a `rex` wrapper ahead of the test shim on PATH stands in for one: it answers
`rex client ls --json` with a canned listing (one app client, plus a CLI client) and records every
`rex -C <client> ...` it is asked to run, which it then answers as the test says (ok, fail or hang). Anything
else goes through to the shim and the private server.
"""
import json
import subprocess
import sys
import time

import pytest

from tests.test_outcomes import SESSION, run, write_config

APP = "client:app-1"
LISTING = {"clients": [
    {"client_id": "client:cli-1", "info": {"kind": "cli"}, "connection_state": "connected"},
    {"client_id": APP, "info": {"kind": "app", "label": "studio"}, "connection_state": "connected"},
]}


def fake_app(world, mode="ok", apps=LISTING):
    """Put the wrapper on world.env's PATH; returns the log of client actions (one JSON argv per line)."""
    d = world.tmp / "fake-app"
    d.mkdir()
    log = world.tmp / "client-actions.log"
    (d / "listing.json").write_text(json.dumps(apps))
    (d / "python3").symlink_to(sys.executable)
    answer = {"ok": "exit 0", "fail": 'echo "Error: Remote Control is off" >&2; exit 1',
              "hang": "exec sleep 30"}[mode]
    (d / "rex").write_text(
        "#!/bin/sh\n"
        f'if [ "$1 $2" = "client ls" ]; then cat "{d}/listing.json"; exit 0; fi\n'
        'if [ "$1" = "-C" ]; then\n'
        f'  "{d}/python3" -c "import json, sys; print(json.dumps(sys.argv[1:]))" "$@" >> "{log}"\n'
        f"  {answer}\n"
        "fi\n"
        f'exec "{world.server.bin}/rex" "$@"\n')
    (d / "rex").chmod(0o755)
    world.env["PATH"] = f"{d}:{world.env['PATH']}"
    return log


def actions(log):
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def new_ok(world, *args):
    r = run([str(SESSION), "new", *args], world.repo, world.env)
    assert r.returncode == 0, r.stderr
    return r


def test_new_collapses_its_session_by_default(world):
    log = fake_app(world)
    r = new_ok(world, "a1")
    sid = world.sid_of("proj-a1")
    assert actions(log) == [["-C", APP, "do", "session.collapse", f"session_id={sid}"]]
    assert r.stderr == ""
    # Collapsed last: the tabs were all there by then (and still are).
    assert [w["label"] for w in world.server.windows(sid)] == ["Agent", "Tests"]


def test_collapse_agents_0_runs_nothing(world):
    log = fake_app(world)
    write_config(world, "config", "COLLAPSE_AGENTS=0\n")
    new_ok(world, "a1")
    assert actions(log) == []


def test_brief_and_server_sessions_collapse_too(world):
    log = fake_app(world)
    hook = world.repo / ".agent-session" / "server"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 0\n")
    hook.chmod(0o755)
    run(["git", "config", "--local", "agent-session.runHooks", "true"], world.repo)
    new_ok(world, "a1", "--server")
    new_ok(world, "b1", "--brief", "--prompt", "look")
    assert actions(log) == [["-C", APP, "do", "session.collapse", f"session_id={world.sid_of('proj-a1')}"],
                            ["-C", APP, "do", "session.collapse", f"session_id={world.sid_of('proj-b1')}"]]


def test_every_connected_app_gets_it(world):
    two = {"clients": [*LISTING["clients"],
                       {"client_id": "client:app-2", "info": {"kind": "app"}, "connection_state": "connected"}]}
    log = fake_app(world, apps=two)
    new_ok(world, "a1")
    assert sorted(a[1] for a in actions(log)) == [APP, "client:app-2"]  # side by side: any order


@pytest.mark.load_sensitive
@pytest.mark.parametrize("mode", ["fail", "hang"])
def test_a_failing_or_hanging_app_changes_nothing(world, mode):
    log = fake_app(world, mode)
    start = time.monotonic()
    r = new_ok(world, "a1")
    took = time.monotonic() - start
    assert len(actions(log)) == 1
    assert r.stderr == ""
    assert "Ready." in r.stdout and "Error" not in r.stdout
    assert world.sid_of("proj-a1")
    assert took < 15, took  # the hung action was cut short (2 s, then TERM and KILL), not waited out


def test_without_an_app_nothing_is_run(world):
    log = fake_app(world, apps={"clients": [LISTING["clients"][0]]})
    r = new_ok(world, "a1")
    assert actions(log) == [] and r.stderr == ""


def test_controller_is_never_collapsed(world):
    log = fake_app(world)
    r = run([str(SESSION), "controller"], world.repo, world.env)
    assert r.returncode == 0, r.stderr
    assert not any(a[3] == "session.collapse" for a in actions(log)), actions(log)


def lua_step(world, *argv):
    """Run agent-session.lua's step `argv` straight through `rex do`; returns its stdout."""
    from tests.test_outcomes import BIN
    args = {"argv": list(argv), "cwd": str(world.repo), "bin_dir": str(BIN), "journal": "",
            "env": {k: world.env[k] for k in ("HOME", "XDG_STATE_HOME", "PATH")}}
    lua = BIN.parent / "agent_panel" / "lua" / "agent-session.lua"
    r = world.server.rex("do", str(lua.resolve()), "--args", json.dumps(args))
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_inbox_step_prints_only_the_path(world):
    # bin/agent-session takes the whole of this stdout as the inbox path, so nothing else may be on it.
    write_config(world, "config", "COLLAPSE_AGENTS=0\n")
    assert lua_step(world, "inbox") == str(world.inbox) + "\n"


@pytest.mark.parametrize("line,value", [("", "1"), ("COLLAPSE_AGENTS=0\n", "0"), ("COLLAPSE_AGENTS=1\n", "1")])
def test_follow_env_step_prints_the_setting_then_the_heartbeat(world, line, value):
    # One step for `inbox --follow`'s two settings (def-4 review 1): COLLAPSE_AGENTS, then the heartbeat path, last
    # so a path is the whole rest of the output.
    write_config(world, "config", line)
    collapse, beat = lua_step(world, "__follow_env").split("\n", 1)
    assert collapse == value
    assert beat.startswith(str(world.state) + "/") and beat.endswith("/inbox.heartbeat\n")


def test_ready_prints_first_and_the_collapse_is_bounded(world):
    two = {"clients": [*LISTING["clients"],
                       {"client_id": "client:app-2", "info": {"kind": "app"}, "connection_state": "connected"}]}
    log = fake_app(world, "hang", apps=two)
    p = subprocess.Popen([str(SESSION), "new", "a1"], cwd=world.repo, env=world.env, text=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    ready_at = None
    for line in p.stdout:
        if line.startswith("Ready.") and ready_at is None:
            ready_at = time.monotonic()
    p.wait(timeout=30)
    done_at = time.monotonic()
    assert p.returncode == 0, p.stderr.read()
    assert ready_at is not None
    assert len(actions(log)) == 2
    # The two hung calls ran side by side after the summary, and were cut off together.
    assert 0.6 <= done_at - ready_at < 2.5, done_at - ready_at


@pytest.mark.parametrize("mode,apps,code", [("ok", LISTING, 0), ("fail", LISTING, 1),
                                            ("ok", {"clients": [LISTING["clients"][0]]}, 3)],
                         ids=["worked", "failed", "no-app"])
def test_app_step_exit_status_says_whether_an_app_did_it(world, mode, apps, code):
    # The follower marks a session expanded only when this says an app did it.
    log = fake_app(world, mode, apps=apps)
    r = run([str(SESSION), "__app", "expand", "session:s1"], world.repo, world.env)
    assert (r.returncode, r.stdout, r.stderr) == (code, "", "")
    assert len(actions(log)) == (0 if code == 3 else 1)  # 3: no app connected, nothing to try
