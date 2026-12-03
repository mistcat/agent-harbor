"""Outcome tests for bin/agent-session (new, done, ls, peek) against a real private Rex server.

They assert outcomes only (Rex state, git state, files, stdout/stderr, exit codes), never the rex
command lines the script sent, so they must pass unchanged against any implementation. The
`world` fixture is shared with the other outcome-test modules.
"""
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parent.parent / "bin"
SESSION = BIN / "agent-session"
REXCLAUDE = BIN / "rexclaude"
SYSTEM_DIRS = ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]
PREAMBLE_FIRST_LINE = "You are working in an isolated git worktree."


def run(cmd, cwd, env=None, **kw):
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=60, **kw)


def git(cwd, *args):
    r = run(["git", *args], cwd)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _tool_dirs():
    """System dirs plus wherever git and jq live (e.g. Homebrew), after the shim and fakes."""
    dirs = list(SYSTEM_DIRS)
    for tool in ("git", "jq"):
        found = shutil.which(tool)
        assert found, f"{tool} not installed"
        d = str(Path(found).parent)
        if d not in dirs:
            dirs.append(d)
    return dirs


@pytest.fixture(autouse=True)
def _clean_server(rex_server):
    yield
    rex_server.kill_all()


@pytest.fixture
def world(tmp_path, rex_server, fakes):
    origin = tmp_path / "origin.git"
    repo = tmp_path / "proj"
    run(["git", "init", "-q", "--bare", str(origin)], tmp_path)
    run(["git", "init", "-q", "-b", "trunk", str(repo)], tmp_path)
    for k, v in (("user.name", "t"), ("user.email", "t@example.com")):
        git(repo, "config", k, v)
    (repo / ".gitignore").write_text(".env\n.dev.vars\n.agent-session/\n")
    (repo / "README").write_text("hi\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "init")
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-q", "-u", "origin", "trunk")
    git(repo, "remote", "set-head", "origin", "trunk")
    (repo / ".env").write_text("SECRET=1\n")

    state = tmp_path / "state"
    env = {
        "PATH": ":".join([str(rex_server.bin), str(fakes.dir), *_tool_dirs()]),
        "HOME": str(tmp_path),
        "XDG_STATE_HOME": str(state),
        "SHELL": "/bin/sh",
        "LANG": "en_US.UTF-8",
    }

    class W:
        pass

    w = W()
    w.repo, w.env, w.state, w.tmp = repo, env, state, tmp_path
    w.server, w.fakes = rex_server, fakes
    w.worktrees = tmp_path / "proj-worktrees"
    w.inbox = state / "agent-session" / "proj" / "inbox"
    w.session = lambda *args, cwd=None: run([str(SESSION), *args], cwd or repo, env)
    w.rexclaude = lambda *args, cwd=None: run([str(REXCLAUDE), *args], cwd or repo, env)
    w.wt = lambda name: w.worktrees / name

    def sid_of(label):
        return next((s["session_id"] for s in rex_server.sessions() if s.get("label") == label), None)

    w.sid_of = sid_of
    return w


def new(world, name, *args):
    r = world.session("new", name, *args)
    assert r.returncode == 0, r.stderr
    return r


def saved_id(world, name):
    m = re.search(r"^AGENT_SESSION_REX_ID=(.+)$", (world.wt(name) / ".env").read_text(), re.M)
    assert m, "no saved Rex ID in the worktree .env"
    return m.group(1)


def window_blocks(world, sid):
    """{window label: [block labels]} of a live session."""
    return {w["label"]: [b.get("label") for layer in w.get("layers", []) for b in layer.get("blocks", [])]
            for w in world.server.windows(sid)}


def real(p):
    return os.path.realpath(p)


def test_new_opens_session_with_agent_tests_and_panel(world):
    new(world, "a1", "--prompt", "do the thing")
    sid = world.sid_of("proj-a1")
    assert sid, world.server.sessions()
    blocks = window_blocks(world, sid)
    assert set(blocks) == {"Agent", "Tests"}
    assert len(blocks["Agent"]) == 2 and "Agents" in blocks["Agent"]

    rec = world.fakes.wait_recorded("claude", 1)
    assert rec, "fake claude never ran"
    c = rec[0]
    assert real(c["cwd"]) == real(world.wt("a1"))
    assert c["env"]["AGENT_SESSION_NAME"] == "a1"
    assert c["env"]["AGENT_SESSION_INBOX"] == str(world.inbox)
    assert c["env"]["CLAUDE_CONFIG_DIR"] == str(world.tmp / ".claude")
    assert c["argv"][-1].startswith(PREAMBLE_FIRST_LINE)
    assert c["argv"][-1].endswith("do the thing")

    panel = world.fakes.wait_recorded("agent-panel", 1)
    assert panel, "fake agent-panel never ran"
    assert real(panel[0]["cwd"]) == real(world.wt("a1"))


def test_new_output_block_unchanged(world):
    r = new(world, "a1")
    wt = world.wt("a1")
    sid = world.sid_of("proj-a1")
    lines = r.stdout.rstrip("\n").split("\n")
    assert lines[-5:] == [
        "Ready.",
        f"  worktree:  {wt}",
        "  branch:    agent/a1",
        f"  rex:       {sid} (proj-a1)",
        "Tear down with: agent-session done a1",
    ]
    assert re.fullmatch(r"session:[0-9a-f-]+", sid)


def test_new_saves_rex_id_matching_live_session(world):
    new(world, "a1")
    sid = world.sid_of("proj-a1")
    assert (world.wt("a1") / ".env").read_text() == f"SECRET=1\nAGENT_SESSION_REX_ID={sid}\n"
    assert saved_id(world, "a1") == sid


def test_prompt_with_quotes_and_newlines_arrives_intact(world):
    prompt = "line one \"double\" 'single'\n$HOME `ls` \\ back\n\nlast line  "
    new(world, "a1", "--prompt", prompt)
    rec = world.fakes.wait_recorded("claude", 1)
    assert rec, "fake claude never ran"
    last = rec[0]["argv"][-1]
    assert last.startswith(PREAMBLE_FIRST_LINE)
    assert last.endswith("Task:\n" + prompt)


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores chmod 0, so the cp would not fail")
def test_failed_setup_rolls_back(world):
    # cp of the ignored .env fails after the worktree and branch exist, so rollback must undo them.
    (world.repo / ".env").chmod(0)
    try:
        r = world.session("new", "x")
    finally:
        (world.repo / ".env").chmod(0o644)
    assert r.returncode != 0
    assert "Setup failed; rolling back" in r.stderr
    assert world.sid_of("proj-x") is None
    assert not world.wt("x").exists()
    assert not git(world.repo, "branch", "--list", "agent/x")
    assert "proj-worktrees" not in git(world.repo, "worktree", "list")


def test_branch_conflict_fails_without_leftovers(world):
    git(world.repo, "branch", "agent/x")  # `new x` wants to create this branch
    r = world.session("new", "x")
    assert r.returncode != 0
    assert world.sid_of("proj-x") is None
    assert not world.wt("x").exists()
    assert git(world.repo, "branch", "--list", "agent/x")  # the user's branch is untouched


def test_done_closes_session_and_removes_worktree(world):
    new(world, "a1")
    sid = world.sid_of("proj-a1")
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert f"== Closing Rex session {sid}" in r.stdout
    assert "== Deleted merged branch agent/a1" in r.stdout
    assert world.sid_of("proj-a1") is None
    assert not world.wt("a1").exists()
    assert not git(world.repo, "branch", "--list", "agent/a1")


def test_done_after_session_closed_by_hand(world):
    new(world, "a1")
    assert world.server.rex("kill", world.sid_of("proj-a1")).returncode == 0
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert "Closing Rex session" not in r.stdout
    assert not world.wt("a1").exists()
    assert not git(world.repo, "branch", "--list", "agent/a1")


def test_done_refuses_uncommitted_and_unmerged(world):
    new(world, "a1")
    wt = world.wt("a1")
    (wt / "scratch.txt").write_text("wip\n")
    r = world.session("done", "a1")
    assert r.returncode == 1
    assert r.stderr == f"agent-session: {wt} has uncommitted changes (use --force to discard)\n"

    git(wt, "add", "scratch.txt")
    git(wt, "commit", "-qm", "agent work")
    sha = git(wt, "log", "--oneline", "-1")
    r = world.session("done", "a1")
    assert r.returncode == 1
    assert r.stderr == (f"agent-session: agent/a1 has commits that aren't merged into trunk "
                        f"(use --force to abandon):\n{sha}\n")
    # Refusals leave everything in place.
    assert world.sid_of("proj-a1") and wt.exists()

    r = world.session("done", "a1", "--force")
    assert r.returncode == 0, r.stderr
    assert "== Kept branch agent/a1 (not merged into trunk)" in r.stdout
    assert world.sid_of("proj-a1") is None and not wt.exists()
    assert git(world.repo, "branch", "--list", "agent/a1")


def _ls_line(world, name):
    out = world.session("ls").stdout
    return next((line for line in out.splitlines() if line.split() and line.split()[0] == name), None)


def test_ls_shows_open_and_closed(world):
    new(world, "a1")
    new(world, "b2")
    assert world.server.rex("kill", world.sid_of("proj-b2")).returncode == 0
    a, b = _ls_line(world, "a1"), _ls_line(world, "b2")
    assert re.fullmatch(r"a1\s+agent/a1\s+rex open", a), a
    assert re.fullmatch(r"b2\s+agent/b2\s+rex closed", b), b


def _agent_screen(world, label):
    """The Agent tab's screen text as the private server reports it ('' if not readable yet)."""
    sid = world.sid_of(label)
    if not sid:
        return ""
    r = world.server.rex("capture", "-s", sid, "-w", "Agent")
    return r.stdout if r.returncode == 0 else ""


def test_peek_prints_agent_screen_tail(world):
    new(world, "a1")
    assert world.fakes.wait_recorded("claude", 1)
    # Wait until the marker is on the agent's screen (read straight from the private server) so a
    # slow start under load cannot make `peek` run early; then peek must show it.
    deadline = time.monotonic() + 30
    while "FAKE-AGENT-MARKER claude" not in _agent_screen(world, "proj-a1") and time.monotonic() < deadline:
        time.sleep(0.2)
    assert "FAKE-AGENT-MARKER claude" in _agent_screen(world, "proj-a1"), "marker never reached the screen"
    r = world.session("peek", "a1", "5")
    assert r.returncode == 0, r.stderr
    assert "FAKE-AGENT-MARKER claude" in r.stdout
    assert len(r.stdout.splitlines()) <= 5


def test_peek_without_open_session_fails(world):
    new(world, "a1")
    world.server.rex("kill", world.sid_of("proj-a1"))
    r = world.session("peek", "a1")
    assert r.returncode == 1
    assert "no open Rex session for 'a1'" in r.stderr


def test_renamed_agent_found_by_saved_id(world):
    new(world, "a1")
    sid = world.sid_of("proj-a1")
    r = world.server.rex("do", "-s", sid, "-e", 'rex.session.set_label{label="renamed-by-hand"}')
    assert r.returncode == 0, r.stderr
    assert world.sid_of("proj-a1") is None and world.sid_of("renamed-by-hand") == sid

    line = _ls_line(world, "a1")
    assert re.fullmatch(r"a1\s+agent/a1\s+rex open", line), line
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert not [s for s in world.server.sessions() if s["session_id"] == sid]
    assert not world.wt("a1").exists()


def test_agent_without_saved_id_falls_back_to_the_label(world):
    new(world, "a1")
    (world.wt("a1") / ".env").write_text("SECRET=1\n")  # a worktree made before IDs were saved
    assert re.fullmatch(r"a1\s+agent/a1\s+rex open", _ls_line(world, "a1"))
    r = world.session("peek", "a1")
    assert r.returncode == 0, r.stderr
    assert world.session("done", "a1").returncode == 0
    assert world.sid_of("proj-a1") is None


def test_config_prefix_labels_session_and_names_inbox(world):
    cfg = world.repo / ".agent-session"
    cfg.mkdir()
    (cfg / "config").write_text('PREFIX="zz-"\n')
    r = new(world, "a1", "--prompt", "x")
    assert world.sid_of("zz-a1") and world.sid_of("proj-a1") is None
    assert "(zz-a1)" in r.stdout
    c = world.fakes.wait_recorded("claude", 1)[0]
    assert c["env"]["AGENT_SESSION_NAME"] == "a1"
    assert c["env"]["AGENT_SESSION_INBOX"] == str(world.state / "agent-session" / "zz" / "inbox")


def test_unknown_config_key_warns_but_runs(world):
    cfg = world.repo / ".agent-session"
    cfg.mkdir()
    (cfg / "config").write_text("# comment\n\nBOGUS=1\nPREFIX='qq-'\n")
    r = new(world, "a1", "--prompt", "x")
    assert "BOGUS" in r.stderr
    assert world.sid_of("qq-a1")


@pytest.mark.parametrize("line", ["PRACTICE_DOC=/etc/passwd", "PRACTICE_DOC=../x.md", "PREFIX=Bad_Prefix",
                                  'CONTROLLER_MODEL=a"b', 'ADVISOR_MODEL=x","y'])
def test_invalid_config_values_are_refused(world, line):
    cfg = world.repo / ".agent-session"
    cfg.mkdir()
    (cfg / "config").write_text(line + "\n")
    r = world.session("controller")
    assert r.returncode != 0
    assert world.server.sessions() == []
    assert world.fakes.recorded("claude") == []


def test_agent_prompt_includes_project_rules_and_task(world):
    cfg = world.repo / ".agent-session"
    cfg.mkdir()
    (cfg / "agent-rules.md").write_text("- MARKER-RULE: never touch the moon.\n")
    new(world, "a1", "--prompt", "build the thing")
    prompt = claude_run(world)["argv"][-1]
    assert "MARKER-RULE: never touch the moon." in prompt
    assert "git branch --show-current" in prompt
    assert prompt.rstrip().endswith("build the thing")
    assert "master" not in prompt


def test_claude_is_launched_by_absolute_path(world):
    fake = str(world.fakes.dir / "claude")
    new(world, "a1")
    assert claude_run(world, 1)["argv"][0] == fake
    controller(world)
    assert claude_run(world, 2)["argv"][0] == fake
    assert world.rexclaude("--solo").returncode == 0
    assert claude_run(world, 3)["argv"][0] == fake


def test_missing_claude_dies_before_opening_anything(world):
    # git and jq may live next to claude (Homebrew), so link just those two into a claude-free dir.
    tools = world.tmp / "tools-no-claude"
    tools.mkdir()
    for tool in ("git", "jq"):
        (tools / tool).symlink_to(shutil.which(tool))
    path = ":".join([str(world.server.bin), str(tools), *SYSTEM_DIRS])
    assert shutil.which("claude", path=path) is None
    r = run([str(SESSION), "new", "a1"], world.repo, {**world.env, "PATH": path})
    assert r.returncode != 0 and "claude not found" in r.stderr
    assert world.server.sessions() == []
    assert not world.wt("a1").exists()


# ---- controller, panel, rexclaude ------------------------------------------------------------

CONTROLLER_READY = re.compile(r"Controller ready in Rex session (session:[0-9a-f-]+) \(tabs: Agent, Shell\)\.")


def with_env(world, extra, cmd, *args, cwd=None):
    """Run `cmd` (a bin script) in the world with extra environment variables."""
    return run([str(cmd), *args], cwd or world.repo, {**world.env, **extra})


def controller(world, *args, extra_env=None, cwd=None):
    r = with_env(world, extra_env or {}, SESSION, "controller", *args, cwd=cwd)
    assert r.returncode == 0, r.stderr
    return r


def controller_sid_from(r):
    m = CONTROLLER_READY.search(r.stdout)
    assert m, r.stdout
    return m.group(1)


def controller_id_file(world):
    return world.state / "agent-session" / "proj" / "controller-rex-id"


def claude_run(world, count=1):
    rec = world.fakes.wait_recorded("claude", count)
    assert len(rec) >= count, "fake claude never ran"
    return rec[count - 1]


def no_panel_ran(world, settle=1.0):
    time.sleep(settle)
    return world.fakes.recorded("agent-panel") == []


def test_controller_session_and_prompt(world):
    r = controller(world)
    sid = controller_sid_from(r)
    assert world.sid_of("proj-controller") == sid
    assert len(world.server.sessions()) == 1

    blocks = window_blocks(world, sid)
    assert set(blocks) == {"Agent", "Shell"}
    assert len(blocks["Agent"]) == 2 and "Agents" in blocks["Agent"]  # claude pane + panel split

    c = claude_run(world)
    assert real(c["cwd"]) == real(world.repo)
    assert c["env"]["CLAUDE_CONFIG_DIR"] == str(world.tmp / ".claude")
    argv = c["argv"]
    assert argv[1:5] == ["--model", "sonnet", "--settings", '{"advisorModel":"fable"}']
    assert len(argv) == 6
    prompt = argv[5]
    assert prompt.startswith("You are the controller for parallel agent sessions on this repo.")
    assert str(BIN.parent / "agent_panel" / "assets" / "controller-practice.md") in prompt
    assert "Monitor" in prompt and "agent-session inbox --follow" in prompt and "--peek" in prompt
    assert prompt.rstrip().endswith("whenever two agents' reports\nconflict.")

    panel = world.fakes.wait_recorded("agent-panel", 1)
    assert panel and real(panel[0]["cwd"]) == real(world.repo)
    assert controller_id_file(world).read_text() == sid + "\n"


def test_controller_uses_project_practice_doc(world):
    doc = world.repo / "ai-ops" / "local-config" / "agent-sessions.md"
    doc.parent.mkdir(parents=True)
    doc.write_text("my practice\n")
    controller(world)
    prompt = claude_run(world)["argv"][-1]
    assert "Read ai-ops/local-config/agent-sessions.md and follow it" in prompt


def test_controller_models_from_config_and_env(world):
    cfg = world.repo / ".agent-session"
    cfg.mkdir()
    (cfg / "config").write_text("CONTROLLER_MODEL=opus\nADVISOR_MODEL=haiku\n")
    controller(world)
    argv = claude_run(world)["argv"]
    assert argv[1:5] == ["--model", "opus", "--settings", '{"advisorModel":"haiku"}']

    world.server.kill_all()
    controller(world, extra_env={"AGENT_SESSION_CONTROLLER_MODEL": "sonnet[1m]",
                                 "AGENT_SESSION_ADVISOR_MODEL": "opus"})
    argv = claude_run(world, 2)["argv"]
    assert argv[1:5] == ["--model", "sonnet[1m]", "--settings", '{"advisorModel":"opus"}']


def test_controller_rules_appended(world):
    cfg = world.repo / ".agent-session"
    cfg.mkdir()
    (cfg / "controller-rules.md").write_text("PROJECT RULE: never merge on Fridays.\n")
    controller(world, "and also", "check the CI")
    prompt = claude_run(world)["argv"][-1]
    rule, advisor = prompt.index("PROJECT RULE: never merge on Fridays."), prompt.index("Call the advisor")
    assert rule < advisor
    assert "inbox --wait" not in prompt and "bin/agent-session" not in prompt and "trunk" in prompt
    assert prompt.endswith("\n\nand also check the CI")


def test_controller_reopen_switches_not_duplicates(world):
    sid = controller_sid_from(controller(world))
    claude_run(world)
    r = controller(world)
    assert r.stdout == f"Controller already open in Rex session {sid}; switched to it.\n"
    assert len(world.server.sessions()) == 1
    assert len(world.fakes.recorded("claude")) == 1


def test_controller_found_by_saved_id_after_rename(world):
    sid = controller_sid_from(controller(world))
    r = world.server.rex("do", "-s", sid, "-e", 'rex.session.set_label{label="renamed-ctl"}')
    assert r.returncode == 0, r.stderr
    r = controller(world)
    assert f"Controller already open in Rex session {sid}; switched to it." in r.stdout
    assert len(world.server.sessions()) == 1


def test_panel_command_beside_controller_and_named_agent(world):
    off = {"AGENT_SESSION_PANEL": "0"}
    csid = controller_sid_from(controller(world, extra_env=off))
    new(world, "a1")  # opens its own panel too
    asid = world.sid_of("proj-a1")
    before = len(world.fakes.wait_recorded("agent-panel", 1))

    r = world.session("panel")
    assert r.returncode == 0, r.stderr
    assert r.stdout == "Panel opened beside the Agent tab of 'proj-controller'.\n"
    assert "Agents" in window_blocks(world, csid)["Agent"]
    rec = world.fakes.wait_recorded("agent-panel", before + 1)
    assert real(rec[-1]["cwd"]) == real(world.repo)

    # a second panel beside the agent's Agent tab
    wt = world.wt("a1")
    r = world.session("panel", "a1")
    assert r.returncode == 0, r.stderr
    assert r.stdout == "Panel opened beside the Agent tab of 'proj-a1'.\n"
    assert window_blocks(world, asid)["Agent"].count("Agents") == 2
    rec = world.fakes.wait_recorded("agent-panel", before + 2)
    assert real(rec[-1]["cwd"]) == real(wt)


def test_panel_errors(world):
    r = world.session("panel")
    assert r.returncode == 1
    assert r.stderr == "agent-session: no Rex session named 'proj-controller' is open\n"
    r = world.session("panel", "nope")
    assert r.returncode == 1
    assert r.stderr == f"agent-session: no worktree at {world.wt('nope')}\n"
    r = world.session("panel", "Bad Name")
    assert r.returncode == 1
    assert r.stderr == "agent-session: name must be lowercase letters, digits and dashes: 'Bad Name'\n"
    new(world, "a1")
    world.server.kill_all()
    r = world.session("panel", "a1")
    assert r.returncode == 1
    assert r.stderr == "agent-session: no Rex session named 'proj-a1' is open\n"


def test_panel_off_by_env_and_config(world):
    sid = controller_sid_from(controller(world, extra_env={"AGENT_SESSION_PANEL": "0"}))
    assert len(window_blocks(world, sid)["Agent"]) == 1
    assert no_panel_ran(world)

    world.server.kill_all()
    cfg = world.repo / ".agent-session"
    cfg.mkdir()
    (cfg / "config").write_text("PANEL=0\n")
    sid = controller_sid_from(controller(world))
    assert len(window_blocks(world, sid)["Agent"]) == 1
    assert no_panel_ran(world)

    # the env var wins over the config file
    world.server.kill_all()
    sid = controller_sid_from(controller(world, extra_env={"AGENT_SESSION_PANEL": "1"}))
    assert len(window_blocks(world, sid)["Agent"]) == 2
    assert world.fakes.wait_recorded("agent-panel", 1)


def _env_without_panel(world):
    """PATH with the fake claude but no agent-panel."""
    d = world.tmp / "claude-only"
    d.mkdir()
    (d / "claude").symlink_to(world.fakes.dir / "claude")
    path = ":".join(str(d) if p == str(world.fakes.dir) else p for p in world.env["PATH"].split(":"))
    return {**world.env, "PATH": path}


def test_missing_agent_panel_never_fails(world):
    env = _env_without_panel(world)
    r = run([str(SESSION), "controller"], world.repo, env)
    assert r.returncode == 0, r.stderr
    sid = controller_sid_from(r)
    assert "agent-session: agent-panel not on PATH, skipping the panel\n" in r.stderr
    assert len(window_blocks(world, sid)["Agent"]) == 1
    assert world.fakes.recorded("agent-panel") == []

    r = run([str(SESSION), "panel"], world.repo, env)
    assert r.returncode == 1
    assert r.stderr == "agent-session: agent-panel not on PATH\n"

    world.server.kill_all()
    r = run([str(REXCLAUDE), "--solo"], world.repo, env)
    assert r.returncode == 0, r.stderr
    assert "rexclaude: agent-panel not on PATH, skipping the panel\n" in r.stderr
    assert re.search(r"Solo session ready in Rex session session:[0-9a-f-]+\.", r.stdout)


def test_rexclaude_in_repo_runs_controller(world):
    r = world.rexclaude()
    assert r.returncode == 0, r.stderr
    sid = controller_sid_from(r)
    assert world.sid_of("proj-controller") == sid
    assert set(window_blocks(world, sid)) == {"Agent", "Shell"}
    assert controller_id_file(world).read_text() == sid + "\n"
    argv = claude_run(world)["argv"]
    assert argv[1:5] == ["--model", "sonnet", "--settings", '{"advisorModel":"fable"}']
    assert argv[5].startswith("You are the controller for parallel agent sessions")


def test_rexclaude_prompt_words_extend_controller_prompt(world):
    world.rexclaude("focus", "on", "the API")
    prompt = claude_run(world)["argv"][-1]
    assert prompt.endswith("\n\nfocus on the API")
    assert "agent-session inbox --follow" in prompt and "inbox --wait" not in prompt
    assert prompt.index("focus on the API") > prompt.index("Call the advisor")


def test_rexclaude_solo_session(world):
    r = world.rexclaude("--solo", "fix the bug")
    assert r.returncode == 0, r.stderr
    sid = world.sid_of("proj-solo")
    assert sid
    assert r.stdout == f"Solo session ready in Rex session {sid}.\n"
    assert set(window_blocks(world, sid)) == {"Agent"}
    assert len(window_blocks(world, sid)["Agent"]) == 2 and "Agents" in window_blocks(world, sid)["Agent"]
    c = claude_run(world)
    assert real(c["cwd"]) == real(world.repo)
    assert c["env"]["CLAUDE_CONFIG_DIR"] == str(world.tmp / ".claude")
    assert c["argv"][1:] == ["--model", "sonnet", "--settings", '{"advisorModel":"fable"}', "fix the bug"]
    panel = world.fakes.wait_recorded("agent-panel", 1)
    assert panel and real(panel[0]["cwd"]) == real(world.repo)
    assert world.sid_of("proj-controller") is None


def test_rexclaude_solo_without_prompt_and_panel_off(world):
    r = with_env(world, {"AGENT_SESSION_PANEL": "0", "AGENT_SESSION_CONTROLLER_MODEL": "opus",
                         "AGENT_SESSION_ADVISOR_MODEL": "haiku"}, REXCLAUDE, "--solo")
    assert r.returncode == 0, r.stderr
    sid = world.sid_of("proj-solo")
    assert len(window_blocks(world, sid)["Agent"]) == 1
    assert claude_run(world)["argv"][1:] == ["--model", "opus", "--settings", '{"advisorModel":"haiku"}']
    assert no_panel_ran(world)


def test_rexclaude_solo_reopen_switches(world):
    world.rexclaude("--solo", "first")
    sid = world.sid_of("proj-solo")
    claude_run(world)
    r = world.rexclaude("--solo", "second")
    assert r.returncode == 0, r.stderr
    assert r.stdout == f"Solo session already open in Rex session {sid}; switched to it.\n"
    assert len(world.server.sessions()) == 1
    assert len(world.fakes.recorded("claude")) == 1


def test_rexclaude_outside_repo_note(world):
    plain = world.tmp / "plain"
    plain.mkdir()
    r = world.rexclaude("hello there", cwd=plain)
    assert r.returncode == 0, r.stderr
    assert r.stderr == "rexclaude: not in a git repo, starting a solo session\n"
    sid = world.sid_of("plain-solo")
    assert sid and r.stdout == f"Solo session ready in Rex session {sid}.\n"
    c = claude_run(world)
    assert real(c["cwd"]) == real(plain)
    assert c["argv"][-1] == "hello there"


def _project_script(world, body=None):
    script = world.repo / "bin" / "agent-session"
    script.parent.mkdir(exist_ok=True)
    out = world.tmp / "project-script-argv"
    script.write_text(body or f'#!/bin/sh\nprintf "%s\\n" "$@" > "{out}"\n')
    script.chmod(0o755)
    return script, out


def test_rexclaude_opt_in_runs_project_script(world):
    script, out = _project_script(world)
    # Without the opt-in the shared controller runs, not the repo's own script.
    r = world.rexclaude("hi")
    assert r.returncode == 0, r.stderr
    assert not out.exists() and "using this repo's" not in r.stdout
    world.server.kill_all()

    git(world.repo, "config", "--local", "agent-session.useProjectScript", "true")
    r = world.rexclaude("some", "extra words")
    assert r.returncode == 0, r.stderr
    assert r.stdout == "rexclaude: using this repo's bin/agent-session\n"
    assert out.read_text().split("\n")[:-1] == ["controller", "some", "extra words"]
    assert world.server.sessions() == []


def test_rexclaude_opt_in_refuses_unusable_script(world):
    git(world.repo, "config", "--local", "agent-session.useProjectScript", "true")
    script = world.repo / "bin" / "agent-session"
    r = world.rexclaude()
    assert r.returncode == 1
    assert r.stderr == (f"rexclaude: agent-session.useProjectScript is true but {script} "
                        f"is not an executable regular file\n")
    script.parent.mkdir()
    script.write_text("#!/bin/sh\n")  # present but not executable
    r = world.rexclaude()
    assert r.returncode == 1 and "is not an executable regular file" in r.stderr
    assert world.server.sessions() == []


def test_rexclaude_solo_passes_claude_config_dir_through(world):
    r = with_env(world, {"CLAUDE_CONFIG_DIR": "/cfg/acct"}, REXCLAUDE, "--solo")
    assert r.returncode == 0, r.stderr
    assert claude_run(world)["env"]["CLAUDE_CONFIG_DIR"] == "/cfg/acct"


def test_rexclaude_works_through_a_symlink(world):
    link = world.tmp / "linkbin" / "rexclaude"
    link.parent.mkdir()
    link.symlink_to(REXCLAUDE)
    r = run([str(link), "--solo"], world.repo, world.env)
    assert r.returncode == 0, r.stderr
    assert world.sid_of("proj-solo")
    assert claude_run(world)["argv"][0] == str(world.fakes.dir / "claude")


def test_rexclaude_solo_ignores_opt_in(world):
    _, out = _project_script(world)
    git(world.repo, "config", "--local", "agent-session.useProjectScript", "true")
    r = world.rexclaude("--solo")
    assert r.returncode == 0, r.stderr
    assert not out.exists() and world.sid_of("proj-solo")


def test_rexclaude_bad_model_env_refused(world):
    bad = 'sonnet","x":"y'
    r = with_env(world, {"AGENT_SESSION_CONTROLLER_MODEL": bad}, REXCLAUDE, "--solo")
    assert r.returncode == 1
    assert r.stderr == f"rexclaude: AGENT_SESSION_CONTROLLER_MODEL may only use a-z 0-9 . [ ] -: '{bad}'\n"
    r = with_env(world, {"AGENT_SESSION_ADVISOR_MODEL": "a b"}, REXCLAUDE, "--solo")
    assert r.returncode == 1
    assert r.stderr == "rexclaude: AGENT_SESSION_ADVISOR_MODEL may only use a-z 0-9 . [ ] -: 'a b'\n"
    r = with_env(world, {"AGENT_SESSION_CONTROLLER_MODEL": bad}, REXCLAUDE)
    assert r.returncode == 1
    assert r.stderr == f"agent-session: AGENT_SESSION_CONTROLLER_MODEL may only use a-z 0-9 . [ ] -: '{bad}'\n"
    assert world.server.sessions() == []
    assert world.fakes.recorded("claude") == []


@pytest.mark.xfail(strict=True, reason="bash bug: ROOT/root come from `awk '{print $2}'` on `git worktree list "
                   "--porcelain`, which truncates a repo path at its first space")
def test_repo_path_with_space(world):
    # NOTE: the steps after the first failing one (controller session, then `new`) have never run
    # green against the bash; they are unverified until the Lua rewrite makes this test pass.
    repo = world.tmp / "my proj"
    run(["git", "init", "-q", "-b", "master", str(repo)], world.tmp)
    for k, v in (("user.name", "t"), ("user.email", "t@example.com")):
        git(repo, "config", k, v)
    (repo / "README").write_text("hi\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "init")

    r = world.rexclaude(cwd=repo)
    assert r.returncode == 0, r.stderr
    sid = controller_sid_from(r)
    assert world.sid_of("my proj-controller") == sid
    assert real(claude_run(world)["cwd"]) == real(repo)

    r = world.session("new", "a1", cwd=repo)
    assert r.returncode == 0, r.stderr
    wt = world.tmp / "my proj-worktrees" / "a1"
    assert wt.is_dir() and world.sid_of("my proj-a1")
    c = claude_run(world, 2)
    assert real(c["cwd"]) == real(wt)
