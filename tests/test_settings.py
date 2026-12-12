"""Outcome tests for the per-repo settings that change names, launch commands and panel args:
PREFIX, CONTROLLER_LABEL, INBOX, LAUNCH_WRAPPER, PANEL_ARGS (and, in tests/lua, PUSH)."""
import json
import os
import sys
import time

from tests.test_outcomes import USAGE, claude_run, controller, git, new, real, run  # noqa: F401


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


def test_empty_prefix_needs_controller_label(world):
    write_config(world, "PREFIX=\n")
    r = world.session("controller")
    assert (r.returncode, r.stdout, r.stderr) == (
        1, "", "agent-session: config: CONTROLLER_LABEL is required when PREFIX is empty\n")
    assert world.server.sessions() == []


def test_bare_controller_label_never_falls_back_to_a_foreign_session(world):
    """Ruling A: with PREFIX= the controller is only the session it recorded. A foreign session labelled
    CONTROLLER_LABEL, with no recorded ID, is never switched to or touched; a new controller session opens."""
    from tests.test_outcomes import controller_sid_from, impostor
    write_config(world, "PREFIX=\nCONTROLLER_LABEL=cc\n")
    other = impostor(world, "cc")
    before = json.dumps(world.server.view(other), sort_keys=True)
    r = controller(world)
    sid = controller_sid_from(r)
    assert sid != other
    assert sorted(s["session_id"] for s in world.server.sessions()) == sorted([sid, other])
    assert json.dumps(world.server.view(other), sort_keys=True) == before
    assert claude_run(world)


def test_new_refuses_label_taken_by_other_session(world):
    write_config(world, "PREFIX=\nCONTROLLER_LABEL=cc\n")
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


WRAPPER_OPT_IN_MSG = ("agent-session: this repo's .agent-session/config sets LAUNCH_WRAPPER; allow it with: "
                      "git config --local agent-session.runHooks true\n")


def test_wrapper_only_opt_in_message_names_the_wrapper(world):
    install_wrapper(world)
    write_config(world, "LAUNCH_WRAPPER=mywrap --\n")
    for cmd in ("new", "controller"):
        r = world.session(cmd, "a1") if cmd == "new" else world.session(cmd)
        assert (r.returncode, r.stdout, r.stderr) == (1, "", WRAPPER_OPT_IN_MSG), cmd
    assert world.fakes.recorded("claude") == []


def test_controller_needs_no_opt_in_for_hooks_alone(world):
    """The controller never runs hooks, so a repo with hooks but no LAUNCH_WRAPPER needs no opt-in for it."""
    from tests.test_hooks import hook
    hook(world, "setup", "exit 0\n")
    r = controller(world)
    assert "Controller ready in Rex session" in r.stdout
    assert claude_run(world)


def test_wrapper_not_found_dies(world):
    write_config(world, "LAUNCH_WRAPPER=nosuchwrap --\n")
    opt_in(world)
    c = world.session("controller")
    assert c.returncode == 1
    assert "LAUNCH_WRAPPER program not found: nosuchwrap" in c.stderr


def test_wrapper_tilde_is_home(world):
    """LAUNCH_WRAPPER's "~/" words are $HOME, as in PANEL_ARGS, so a wrapper off PATH (mise in ~/.local/bin,
    for a shell that lacks it) can be named in full."""
    wrap, log = install_wrapper(world)
    world.env["PATH"] = world.env["PATH"].split(":", 1)[1]  # the wrapper's folder is off PATH again
    assert wrap == str(world.tmp / "wrapbin" / "mywrap") and world.env["HOME"] == str(world.tmp)
    write_config(world, "LAUNCH_WRAPPER=~/wrapbin/mywrap --\n")
    opt_in(world)
    new(world, "a1")
    runs = wrapped(log, 2)
    assert len(runs) == 2, runs
    assert all(r[:2] == [wrap, "--"] for r in runs)


def test_panel_args_passed(world):
    write_config(world, "PANEL_ARGS=--also-repo ~/x\n")
    new(world, "a1")
    rec = world.fakes.wait_recorded("agent-panel", 1)
    assert rec[0]["argv"][-2:] == ["--also-repo", str(world.tmp) + "/x"]
    r = world.session("panel", "a1", "--restart")
    assert r.returncode == 0, r.stderr
    rec = world.fakes.wait_recorded("agent-panel", 2)
    assert len(rec) == 2
    assert rec[1]["argv"][-2:] == ["--also-repo", str(world.tmp) + "/x"]


def test_new_model_flags(world):
    new(world, "a1", "--prompt", "go", "--model", "opus", "--advisor", "fable")
    argv = claude_run(world)["argv"]
    assert argv[1:5] == ["--model", "opus", "--settings", '{"advisorModel":"fable"}']
    assert argv[5].endswith("\ngo")
    new(world, "a2", "--prompt", "go")
    argv = claude_run(world, 2)["argv"]
    assert "--model" not in argv and "--settings" not in argv and len(argv) == 2


def test_new_one_model_flag_only(world):
    new(world, "a1", "--prompt", "go", "--advisor", "fable")
    argv = claude_run(world)["argv"]
    assert argv[1:3] == ["--settings", '{"advisorModel":"fable"}'] and "--model" not in argv


def test_new_agent_models_from_config(world):
    write_config(world, "AGENT_MODEL=sonnet\nAGENT_ADVISOR=opus\n")
    new(world, "a1", "--prompt", "go")
    argv = claude_run(world)["argv"]
    assert argv[1:5] == ["--model", "sonnet", "--settings", '{"advisorModel":"opus"}']


def test_new_agent_model_env_beats_config_and_flag_beats_env(world):
    write_config(world, "AGENT_MODEL=sonnet\nAGENT_ADVISOR=opus\n")
    world.env["AGENT_SESSION_AGENT_MODEL"] = "haiku"
    world.env["AGENT_SESSION_AGENT_ADVISOR"] = "sonnet[1m]"
    new(world, "a1", "--prompt", "go")
    argv = claude_run(world)["argv"]
    assert argv[1:5] == ["--model", "haiku", "--settings", '{"advisorModel":"sonnet[1m]"}']
    new(world, "a2", "--prompt", "go", "--model", "opus")
    argv = claude_run(world, 2)["argv"]
    assert argv[1:5] == ["--model", "opus", "--settings", '{"advisorModel":"sonnet[1m]"}']


def test_new_agent_model_only_one_set(world):
    # Each default stands alone: an advisor with no model leaves the model to Claude Code.
    write_config(world, "AGENT_ADVISOR=fable\nAGENT_MODEL=\n")
    new(world, "a1", "--prompt", "go")
    argv = claude_run(world)["argv"]
    assert argv[1:3] == ["--settings", '{"advisorModel":"fable"}'] and "--model" not in argv


def test_new_agent_model_bad_env(world):
    world.env["AGENT_SESSION_AGENT_MODEL"] = 'x"y'
    r = world.session("new", "a1", "--prompt", "go")
    assert (r.returncode, r.stdout, r.stderr) == (
        1, "", "agent-session: AGENT_SESSION_AGENT_MODEL may only use a-z 0-9 . [ ] -: 'x\"y'\n")
    assert world.server.sessions() == []


def test_new_agent_model_empty_env_means_claude_codes_default(world):
    # Set but empty: Claude Code's own model, whatever the config says.
    write_config(world, "AGENT_MODEL=sonnet\nAGENT_ADVISOR=opus\n")
    world.env["AGENT_SESSION_AGENT_MODEL"] = ""
    new(world, "a1", "--prompt", "go")
    argv = claude_run(world)["argv"]
    assert argv[1:3] == ["--settings", '{"advisorModel":"opus"}'] and "--model" not in argv


def test_bad_agent_model_env_only_breaks_new(world):
    new(world, "a1", "--prompt", "go")
    world.env["AGENT_SESSION_AGENT_MODEL"] = "Bad Model"
    for cmd in (("ls",), ("peek", "a1"), ("inbox", "--count")):
        r = world.session(*cmd)
        assert r.returncode == 0, (cmd, r.stderr)
    r = world.session("new", "a2", "--prompt", "go")
    assert r.returncode == 1 and "AGENT_SESSION_AGENT_MODEL may only use" in r.stderr


def test_controller_pane_carries_the_agent_model_overrides(world):
    world.env["AGENT_SESSION_AGENT_MODEL"] = "haiku"
    world.env["AGENT_SESSION_AGENT_ADVISOR"] = ""
    controller(world)
    run = claude_run(world)
    assert run["argv"][1:5] == ["--model", "opus", "--settings", '{"advisorModel":"fable"}']
    assert run["env"].get("AGENT_SESSION_AGENT_MODEL") == "haiku"
    assert run["env"].get("AGENT_SESSION_AGENT_ADVISOR") == ""


def test_controller_ignores_agent_models(world):
    write_config(world, "AGENT_MODEL=haiku\nAGENT_ADVISOR=haiku\n")
    controller(world)
    argv = claude_run(world)["argv"]
    assert argv[1:5] == ["--model", "opus", "--settings", '{"advisorModel":"fable"}']


def test_new_bad_model(world):
    for flag in ("--model", "--advisor"):
        r = world.session("new", "a1", flag, 'x"y', "--prompt", "go")
        assert (r.returncode, r.stdout, r.stderr) == (
            1, "", f"agent-session: {flag} may only use a-z 0-9 . [ ] -: 'x\"y'\n"), flag
        assert not world.worktrees.exists() or not world.wt("a1").exists()
        assert world.server.sessions() == []


def test_controller_model_flags(world):
    controller(world, "--model", "opus", "--advisor", "haiku", "focus", "here")
    argv = claude_run(world)["argv"]
    assert argv[1:5] == ["--model", "opus", "--settings", '{"advisorModel":"haiku"}']
    assert argv[5] == "--session-id" and argv[7].endswith("\n\nfocus here")


def test_controller_bad_model(world):
    r = world.session("controller", "--model", "A B")
    assert (r.returncode, r.stdout) == (1, "")
    assert "--model may only use" in r.stderr
    assert world.server.sessions() == []


def test_controller_rejects_unknown_option(world):
    for args in (("--nope",), ("--resume",), ("hello", "--nope"), ("--model",)):
        r = world.session("controller", *args)
        assert (r.returncode, r.stdout, r.stderr) == (1, USAGE, ""), args
    assert world.server.sessions() == []
    assert world.fakes.recorded("claude") == []


def test_controller_flags_on_open_controller_warn(world):
    first = controller(world)
    sid = first.stdout.split("Rex session ")[1].split(" ")[0]
    r = world.session("controller", "--model", "opus")
    assert r.returncode == 0
    assert r.stdout == f"Controller already open in Rex session {sid}; switched to it.\n"
    assert r.stderr == "warning: controller is already open; ignored: --model opus\n"
    r = world.session("controller")
    assert r.stderr == ""


def test_copy_files_folder(world):
    write_config(world, "COPY_FILES=.env .secrets/\n")
    secrets = world.repo / ".secrets"
    secrets.mkdir()
    (secrets / "key.json").write_text("{}\n")
    (secrets / "key.json").chmod(0o600)
    (secrets / ".gitkeep").write_text("")
    r = new(world, "a1")
    assert r.returncode == 0, r.stderr
    wt = world.wt("a1")
    assert (wt / ".env").read_text().startswith("SECRET=1\n")
    assert (wt / ".secrets" / "key.json").read_text() == "{}\n"
    assert (wt / ".secrets" / ".gitkeep").exists()
    assert (wt / ".secrets" / "key.json").stat().st_mode & 0o777 == 0o600
    assert not (wt / ".secrets" / ".secrets").exists()


def test_copy_files_folder_without_trailing_slash(world):
    write_config(world, "COPY_FILES=.secrets\n")
    (world.repo / ".secrets").mkdir()
    (world.repo / ".secrets" / "key.json").write_text("{}\n")
    r = new(world, "a1")
    assert r.returncode == 0, r.stderr
    assert (world.wt("a1") / ".secrets" / "key.json").read_text() == "{}\n"


def test_copy_files_missing_folder_warns(world):
    write_config(world, "COPY_FILES=.nope/\n")
    r = new(world, "a1")
    assert r.stderr == f"agent-session: warning: .nope/ not found in {world.repo}, not copied\n"
