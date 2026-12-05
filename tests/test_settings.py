"""Outcome tests for the per-repo settings that change names, launch commands and panel args:
PREFIX, CONTROLLER_LABEL, INBOX, LAUNCH_WRAPPER, PANEL_ARGS (and, in tests/lua, PUSH)."""
import json
import os
import sys
import time

from tests.test_outcomes import git, new, real, run  # noqa: F401


def write_config(world, text):
    d = world.repo / ".agent-session"
    d.mkdir(exist_ok=True)
    (d / "config").write_text(text)


def opt_in(world):
    git(world.repo, "config", "--local", "agent-session.runHooks", "true")


def install_wrapper(world):
    """A `mywrap` on PATH that records its argv (JSON, one line per run), drops the leading `--`
    and execs the rest. Returns (its absolute path, its log)."""
    d = world.tmp / "wrapbin"
    d.mkdir()
    log = world.tmp / "mywrap.log"
    script = d / "mywrap"
    script.write_text(
        f'#!{sys.executable}\nimport json, os, sys\n'
        f'open({str(log)!r}, "a").write(json.dumps(sys.argv) + "\\n")\n'
        'rest = sys.argv[2:] if sys.argv[1:2] == ["--"] else sys.argv[1:]\n'
        'os.execv(rest[0], rest)\n')
    script.chmod(0o755)
    world.env["PATH"] = str(d) + ":" + world.env["PATH"]
    return str(script), log


def wrapped(log, count, timeout=8):
    deadline = time.monotonic() + timeout
    while True:
        runs = [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []
        if len(runs) >= count or time.monotonic() > deadline:
            return runs
        time.sleep(0.1)


def test_bare_labels_and_controller_label(world):
    write_config(world, "PREFIX=\nCONTROLLER_LABEL=captains-chair\n")
    r = new(world, "a1")
    assert world.sid_of("a1")
    assert "(a1)\n" in r.stdout
    c = world.session("controller")
    assert c.returncode == 0, c.stderr
    assert world.sid_of("captains-chair")


def test_new_refuses_label_taken_by_other_session(world):
    write_config(world, "PREFIX=\n")
    world.server.rex("new", "a1")
    r = world.session("new", "a1")
    assert r.returncode == 1
    assert "a Rex session named 'a1' already exists" in r.stderr
    assert not world.worktrees.exists() or not world.wt("a1").exists()


def test_inbox_setting_reaches_agent_env(world):
    write_config(world, "INBOX=tmp/agent-inbox\n")
    new(world, "a1")
    rec = world.fakes.wait_recorded("claude", 1)
    assert rec
    assert rec[0]["env"]["AGENT_SESSION_INBOX"] in (str(world.repo / "tmp/agent-inbox"),
                                                     real(world.repo) + "/tmp/agent-inbox")


def test_launch_wrapper_wraps_every_pane(world):
    wrap, log = install_wrapper(world)
    world.env["SHELL"] = str(world.fakes.dir / "shell")
    write_config(world, "LAUNCH_WRAPPER=mywrap --\n")
    opt_in(world)
    new(world, "a1")
    runs = wrapped(log, 2)
    assert len(runs) == 2, runs
    assert all(r[:2] == [wrap, "--"] for r in runs)
    assert any(str(world.fakes.dir / "claude") in r for r in runs)
    assert any(r[-1] == world.env["SHELL"] for r in runs)
    assert world.fakes.wait_recorded("claude", 1)
    c = world.session("controller")
    assert c.returncode == 0, c.stderr
    runs = wrapped(log, 4)
    assert len(runs) == 4, runs
    assert all(r[:2] == [wrap, "--"] for r in runs)
    assert sum(1 for r in runs if str(world.fakes.dir / "claude") in r) == 2
    assert sum(1 for r in runs if r[-1] == world.env["SHELL"]) == 2
    assert len(world.fakes.wait_recorded("claude", 2)) == 2


def test_wrapper_without_opt_in_refuses(world):
    install_wrapper(world)
    write_config(world, "LAUNCH_WRAPPER=mywrap --\n")
    r = world.session("new", "a1")
    assert r.returncode == 1
    assert "agent-session.runHooks true" in r.stderr
    assert not world.worktrees.exists() or not world.wt("a1").exists()
    c = world.session("controller")
    assert c.returncode == 1
    assert "agent-session.runHooks true" in c.stderr
    assert world.fakes.recorded("claude") == []


def test_wrapper_not_found_dies(world):
    write_config(world, "LAUNCH_WRAPPER=nosuchwrap --\n")
    opt_in(world)
    c = world.session("controller")
    assert c.returncode == 1
    assert "LAUNCH_WRAPPER program not found: nosuchwrap" in c.stderr


def test_panel_args_passed(world):
    write_config(world, "PANEL_ARGS=--also-repo ~/x\n")
    new(world, "a1")
    rec = world.fakes.wait_recorded("agent-panel", 1)
    assert rec[0]["argv"][-2:] == ["--also-repo", str(world.tmp) + "/x"]
    r = world.session("panel", "a1")
    assert r.returncode == 0, r.stderr
    rec = world.fakes.wait_recorded("agent-panel", 2)
    assert len(rec) == 2
    assert rec[1]["argv"][-2:] == ["--also-repo", str(world.tmp) + "/x"]
