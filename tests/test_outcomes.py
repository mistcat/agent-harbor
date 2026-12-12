"""Outcome tests for bin/agent-session and bin/rexclaude against a real private Rex server.

They assert outcomes only (Rex state, git state, files, stdout/stderr, exit codes), never the rex
command lines the script sent, so they must pass unchanged against any implementation. The
`world` fixture is shared with the other outcome-test modules.
"""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from tests.helpers import wait_until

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


def tool_links(directory):
    """System dirs plus `directory`, holding links to git and jq only: a PATH with no rex on it."""
    directory.mkdir()
    for tool in ("git", "jq"):
        found = shutil.which(tool)
        assert found, f"{tool} not installed"
        (directory / tool).symlink_to(found)
    path = ":".join([*SYSTEM_DIRS, str(directory)])
    assert shutil.which("rex", path=path) is None
    return path


@pytest.fixture
def world(tmp_path, rex_server, fakes):
    return make_world(tmp_path, rex_server, fakes)


def make_world(tmp_path, rex_server, fakes):
    """The temp repo, env and helpers behind `world` (also used by tests/test_agent_session.py)."""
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
        "AGENT_HARBOR_BLOCKFEED": "",  # no block feed unless a test names one (tests/conftest.py no_block_feed)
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
    r = world.session("peek", "a1")
    assert r.returncode == 0, r.stderr
    r = world.session("panel", "a1")
    assert (r.returncode, r.stdout) == (0, "Panel already open beside the Agent tab of 'proj-a1'; use --restart to replace it.\n"), \
        r.stderr
    assert window_blocks(world, sid)["Agent"].count("Agents") == 1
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


@pytest.mark.parametrize("line,tabs", [("", ["Agent", "Tests"]), ("TESTS_TAB=1\n", ["Agent", "Tests"]),
                                       ("TESTS_TAB=0\n", ["Agent"])],
                         ids=["default", "on", "off"])
def test_tests_tab_follows_config(world, line, tabs):
    write_config(world, "config", line)
    new(world, "a1")
    sid = world.sid_of("proj-a1")
    assert [w["label"] for w in world.server.windows(sid)] == tabs


def test_new_without_tests_tab_needs_no_shell(world):
    # SHELL is only for the Tests tab: with TESTS_TAB=0, an unset SHELL doesn't stop `new`.
    write_config(world, "config", "TESTS_TAB=0\n")
    r = with_env(world, {"SHELL": ""}, SESSION, "new", "a1")
    assert r.returncode == 0, r.stderr
    assert [w["label"] for w in world.server.windows(world.sid_of("proj-a1"))] == ["Agent"]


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


def write_config(world, name, text):
    cfg = world.repo / ".agent-session"
    cfg.mkdir(exist_ok=True)
    (cfg / name).write_text(text)
    return cfg / name


def test_unknown_config_key_warns_but_runs(world):
    path = write_config(world, "config", "# comment\n\nBOGUS=1\nno equals sign here\nPREFIX='qq-'\n")
    r = new(world, "a1", "--prompt", "x")
    assert r.stderr == (f"agent-session: ignoring unknown config key 'BOGUS' in {path}\n"
                        "agent-session: ignoring config line without '=': no equals sign here\n")
    assert world.sid_of("qq-a1")


BAD_CONFIG = [
    ("PRACTICE_DOC=/etc/passwd",
     "agent-session: config: PRACTICE_DOC entries must be relative paths without '..': '/etc/passwd'"),
    ("PRACTICE_DOC=../x.md", "agent-session: config: PRACTICE_DOC entries must be relative paths without '..': '../x.md'"),
    ("PREFIX=Bad_Prefix", "agent-session: config: PREFIX must match ^[a-z0-9][a-z0-9-]{0,20}$: 'Bad_Prefix'"),
    ('CONTROLLER_MODEL=a"b', "agent-session: config: CONTROLLER_MODEL may only use a-z 0-9 . [ ] -: 'a\"b'"),
    ('ADVISOR_MODEL=x","y', "agent-session: config: ADVISOR_MODEL may only use a-z 0-9 . [ ] -: 'x\",\"y'"),
    ('AGENT_MODEL=a b', "agent-session: config: AGENT_MODEL may only use a-z 0-9 . [ ] -: 'a b'"),
    ('AGENT_ADVISOR=x"y', "agent-session: config: AGENT_ADVISOR may only use a-z 0-9 . [ ] -: 'x\"y'"),
    ("PANEL=yes", "agent-session: config: PANEL must be 0 or 1: 'yes'"),
    ("TESTS_TAB=2", "agent-session: config: TESTS_TAB must be 0 or 1: '2'"),
    ("TESTS_TAB=yes", "agent-session: config: TESTS_TAB must be 0 or 1: 'yes'"),
    ("TESTS_TAB=", "agent-session: config: TESTS_TAB must be 0 or 1: ''"),
    ("COLLAPSE_AGENTS=2", "agent-session: config: COLLAPSE_AGENTS must be 0 or 1: '2'"),
    ("COLLAPSE_AGENTS=", "agent-session: config: COLLAPSE_AGENTS must be 0 or 1: ''"),
    ("COPY_FILES=.env ../x", "agent-session: config: COPY_FILES entries must be relative paths without '..': '../x'"),
    ("COPY_FILES=/etc/passwd", "agent-session: config: COPY_FILES entries must be relative paths without '..': '/etc/passwd'"),
    ("COPY_FILES=a/../b", "agent-session: config: COPY_FILES entries must be relative paths without '..': 'a/../b'"),
]


@pytest.mark.parametrize("line,message", BAD_CONFIG, ids=[b[0] for b in BAD_CONFIG])
def test_invalid_config_values_are_refused(world, line, message):
    write_config(world, "config", line + "\n")
    for cmd in (("controller",), ("new", "a1")):
        r = world.session(*cmd)
        assert (r.returncode, r.stdout, r.stderr) == (1, "", message + "\n"), cmd
    assert world.server.sessions() == []
    assert world.fakes.recorded("claude") == []
    assert not world.wt("a1").exists()
    assert not git(world.repo, "branch", "--list", "agent/a1")


def test_config_is_never_executed(world):
    # Each line would run `touch` if the file were sourced or eval'd; each value passes validation.
    write_config(world, "config", "COPY_FILES=.env $(touch pwned1)\nPRACTICE_DOC=`touch pwned2`\n$(touch pwned3)\n"
                                  "BOGUS=x; touch pwned4\ntouch pwned5\n")
    r = world.session("new", "a1", "--prompt", "x")
    assert r.returncode == 0, r.stderr
    assert (world.wt("a1") / ".env").exists()  # the copy loop ran over the parsed entries
    r = world.session("controller")
    assert r.returncode == 0, r.stderr
    # The agent's Claude starts asynchronously and may record after the controller's: pick by prompt.
    claude_run(world, 2)
    (prompt,) = [c["argv"][-1] for c in world.fakes.recorded("claude")
                 if c["argv"][-1].startswith("You are the controller")]
    assert "Read `touch pwned2` and follow it" in prompt  # kept as text
    assert not list(world.tmp.rglob("pwned*"))


def test_config_with_command_substitution_in_prefix_is_refused_not_run(world):
    write_config(world, "config", "PREFIX=zz-$(touch pwned)\n")
    for cmd in (("new", "a1"), ("controller",)):
        r = world.session(*cmd)
        assert (r.returncode, r.stdout, r.stderr) == (
            1, "", "agent-session: config: PREFIX must match ^[a-z0-9][a-z0-9-]{0,20}$: 'zz-$(touch pwned)'\n"), cmd
    assert world.server.sessions() == []
    assert not list(world.tmp.rglob("pwned*"))


def test_panel_command_ignores_panel_off(world):
    # `panel` opens a panel by hand: PANEL=0 (config or env) only stops the automatic one.
    write_config(world, "config", "PANEL=0\n")
    sid = controller_sid_from(controller(world, extra_env={"AGENT_SESSION_PANEL": "0"}))
    assert len(window_blocks(world, sid)["Agent"]) == 1
    r = with_env(world, {"AGENT_SESSION_PANEL": "0"}, SESSION, "panel")
    assert (r.returncode, r.stdout) == (0, "Panel opened beside the Agent tab of 'proj-controller'.\n"), r.stderr
    assert window_blocks(world, sid)["Agent"].count("Agents") == 1
    assert world.fakes.wait_recorded("agent-panel", 1)



def _agent_window(world, sid):
    return next(w for w in world.server.windows(sid) if w["label"] == "Agent")


def _panel_ids(world, sid):
    return [b["block_id"] for layer in _agent_window(world, sid).get("layers", [])
            for b in layer.get("blocks", []) if b.get("label") == "Agents"]


def test_panel_when_one_is_open_leaves_it_alone(world):
    # def-9: `panel` beside an Agent tab that already has one opens no second, and doesn't move the focus (the
    # controller's Claude runs it while the user types to the controller).
    sid = controller_sid_from(controller(world))
    world.fakes.wait_recorded("agent-panel", 1)
    [panel_id] = _panel_ids(world, sid)
    focused = _agent_window(world, sid).get("focused_block_id")
    assert focused and focused != panel_id
    r = world.session("panel")
    assert (r.returncode, r.stdout, r.stderr) == (
        0, "Panel already open beside the Agent tab of 'proj-controller'; use --restart to replace it.\n", "")
    assert _panel_ids(world, sid) == [panel_id]
    assert _agent_window(world, sid).get("focused_block_id") == focused
    assert len(world.fakes.recorded("agent-panel")) == 1


def test_panel_restart_replaces_the_open_panel(world):
    sid = controller_sid_from(controller(world))
    world.fakes.wait_recorded("agent-panel", 1)
    [old] = _panel_ids(world, sid)
    r = world.session("panel", "--restart")
    assert (r.returncode, r.stdout, r.stderr) == (
        0, "Panel restarted beside the Agent tab of 'proj-controller'.\n", "")
    world.fakes.wait_recorded("agent-panel", 2)
    ids = _panel_ids(world, sid)
    assert len(ids) == 1 and ids[0] != old


def test_panel_rejects_unknown_option(world):
    for args in (("--nope",), ("a1", "--nope"), ("a1", "a2")):
        r = world.session("panel", *args)
        assert (r.returncode, r.stdout) == (1, USAGE), args


USAGE = """agent-session new <name> [--branch <b> | --brief] [--server] [--prompt <text> | --prompt-file <path>] [--model <m>] [--advisor <m>]
agent-session done <name> [--force]
agent-session ls
agent-session peek <name> [lines]
agent-session inbox [--wait [--timeout <seconds>] | --follow [--interval <seconds>] | --peek | --count]
agent-session controller [--fresh] [--model <m>] [--advisor <m>] [prompt...]
agent-session panel [name] [--restart]
agent-session todo [--json | add "<line>" [--detail <text> | --detail-file <path>] [--where <text>] | done <id>]
agent-session queue [add|order|link|after|done|rm|suggest|suggestions|apply|reject|setup|sync|help] ...
"""


@pytest.mark.parametrize("args", [(), ("bogus",), ("new",), ("new", "a1", "--bogus"), ("done",), ("peek",),
                                  ("inbox", "--bogus")])
def test_usage_text_and_exit_code(world, args):
    r = world.session(*args)
    assert (r.returncode, r.stdout, r.stderr) == (1, USAGE, "")
    assert world.server.sessions() == [] and not world.worktrees.exists()


def test_usage_outside_a_repo(world):
    plain = world.tmp / "plain"
    plain.mkdir()
    for args in ((), ("bogus",)):
        r = world.session(*args, cwd=plain)
        assert (r.returncode, r.stdout, r.stderr) == (1, USAGE, "")
    for sub in ("new", "done", "ls", "peek", "inbox", "controller", "panel"):
        r = world.session(sub, cwd=plain)
        assert (r.returncode, r.stdout, r.stderr) == (1, "", "agent-session: not inside a git repository\n"), sub


def test_errors_are_one_line_no_traceback(world):
    # No Rex server to talk to (and autostart off): one `agent-session:` line, never Rex's own
    # wording or a Lua trace, and nothing done.
    dead = world.tmp / "deadrex"
    dead.mkdir()
    (dead / "rex").write_text(f'#!/bin/sh\nexec "{world.server.real}" -S /tmp/rx.no-such-server/s --autostart=false "$@"\n')
    (dead / "rex").chmod(0o755)
    env = {**world.env, "PATH": world.env["PATH"].replace(str(world.server.bin), str(dead))}
    for args in ((), ("ls",), ("inbox",), ("inbox", "--follow"), ("new", "a1"), ("controller",), ("panel",)):
        r = run([str(SESSION), *args], world.repo, env)
        assert r.returncode != 0 and r.stdout == "", args
        assert r.stderr.startswith("agent-session: ") and r.stderr.count("\n") == 1, (args, r.stderr)
        assert "no Rex server is running" in r.stderr, (args, r.stderr)
        assert not re.search(r"traceback|Error:|\.lua:\d", r.stderr, re.I), (args, r.stderr)
    assert not world.worktrees.exists() and world.fakes.recorded("claude") == []

    # No rex at all (git's and jq's own dirs could hold a real one, so only links to them).
    r = run([str(SESSION), "ls"], world.repo, {**world.env, "PATH": tool_links(world.tmp / "tools")})
    assert (r.returncode, r.stdout, r.stderr) == (1, "", "agent-session: rex not found\n")


REXCLAUDE_HELP = """Start Claude in a Rex session, with the agent-panel beside it.

rexclaude [prompt...]          in a git repo: open (or switch to) the agent-session controller
rexclaude --solo [prompt...]   a normal working session "<dir>-solo" in the current directory
rexclaude -h | --help

Outside a git repo the default behaves like --solo. Both run Claude on
$AGENT_SESSION_CONTROLLER_MODEL (default opus) with the advisor on
$AGENT_SESSION_ADVISOR_MODEL (default fable). The prompt words are appended to the
controller's generated prompt, or are the solo session's opening prompt. A solo session
that is already open is switched to, not duplicated (its prompt is then ignored).
In a repo that opted in (git config --local agent-session.useProjectScript true), the
controller is the repo's own bin/agent-session instead of the shared one.
AGENT_SESSION_PANEL=0 skips the panel; a panel problem never fails the launch.
"""


@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_rexclaude_help(world, flag):
    for cwd in (world.repo, world.tmp):
        r = world.rexclaude(flag, cwd=cwd)
        assert (r.returncode, r.stdout, r.stderr) == (0, REXCLAUDE_HELP, "")
    assert world.server.sessions() == []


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
    assert argv[1:5] == ["--model", "opus", "--settings", '{"advisorModel":"fable"}']
    assert len(argv) == 8 and argv[5] == "--session-id" and re.fullmatch(r"[0-9a-f-]{36}", argv[6])
    prompt = argv[7]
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
    r = world.session("panel")
    assert (r.returncode, r.stdout) == (
        0, "Panel already open beside the Agent tab of 'proj-controller'; use --restart to replace it.\n"), r.stderr
    assert window_blocks(world, sid)["Agent"].count("Agents") == 1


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

    # the agent's Agent tab has its panel already: --restart replaces it with one running in the worktree
    wt = world.wt("a1")
    r = world.session("panel", "a1", "--restart")
    assert r.returncode == 0, r.stderr
    assert r.stdout == "Panel restarted beside the Agent tab of 'proj-a1'.\n"
    assert window_blocks(world, asid)["Agent"].count("Agents") == 1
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


def test_new_panel_off_by_config_and_env(world):
    write_config(world, "config", "PANEL=0\n")
    new(world, "a1")  # off by the config
    (world.repo / ".agent-session" / "config").unlink()
    r = with_env(world, {"AGENT_SESSION_PANEL": "0"}, SESSION, "new", "b2")  # off by the env
    assert r.returncode == 0, r.stderr
    for name in ("a1", "b2"):
        assert len(window_blocks(world, world.sid_of(f"proj-{name}"))["Agent"]) == 1, name
    assert no_panel_ran(world)


def test_new_without_agent_panel(world):
    r = run([str(SESSION), "new", "a1"], world.repo, _env_without_panel(world))
    assert r.returncode == 0, r.stderr
    assert r.stderr == "agent-session: agent-panel not on PATH, skipping the panel\n"
    assert len(window_blocks(world, world.sid_of("proj-a1"))["Agent"]) == 1
    assert world.fakes.recorded("agent-panel") == []


def test_rexclaude_in_repo_runs_controller(world):
    r = world.rexclaude()
    assert r.returncode == 0, r.stderr
    sid = controller_sid_from(r)
    assert world.sid_of("proj-controller") == sid
    assert set(window_blocks(world, sid)) == {"Agent", "Shell"}
    assert controller_id_file(world).read_text() == sid + "\n"
    argv = claude_run(world)["argv"]
    assert argv[1:5] == ["--model", "opus", "--settings", '{"advisorModel":"fable"}']
    assert argv[5] == "--session-id" and argv[7].startswith("You are the controller for parallel agent sessions")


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
    assert c["argv"][1:] == ["--model", "opus", "--settings", '{"advisorModel":"fable"}', "fix the bug"]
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
    r = with_env(world, {"AGENT_SESSION_ADVISOR_MODEL": "a b"}, REXCLAUDE)
    assert r.returncode == 1
    assert r.stderr == "agent-session: AGENT_SESSION_ADVISOR_MODEL may only use a-z 0-9 . [ ] -: 'a b'\n"
    assert world.server.sessions() == []
    assert world.fakes.recorded("claude") == []


def test_repo_path_with_space(world):
    repo = world.tmp / "my proj"
    origin = world.tmp / "my origin.git"
    run(["git", "init", "-q", "--bare", str(origin)], world.tmp)
    run(["git", "init", "-q", "-b", "master", str(repo)], world.tmp)
    for k, v in (("user.name", "t"), ("user.email", "t@example.com")):
        git(repo, "config", k, v)
    (repo / "README").write_text("hi\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "init")
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-q", "-u", "origin", "master")
    git(repo, "remote", "set-head", "origin", "master")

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


@pytest.mark.parametrize("value", ["yes", "1", "True", "true "])
def test_rexclaude_opt_in_must_be_exactly_true(world, value):
    _, out = _project_script(world)
    git(world.repo, "config", "--local", "agent-session.useProjectScript", value)
    r = world.rexclaude()
    assert r.returncode == 0, r.stderr
    assert not out.exists() and "using this repo's" not in r.stdout
    assert world.sid_of("proj-controller") == controller_sid_from(r)


def test_stale_controller_id_falls_back_to_label(world):
    sid = controller_sid_from(controller(world, extra_env={"AGENT_SESSION_PANEL": "0"}))
    controller_id_file(world).write_text("session:00000000-0000-0000-0000-000000000000\n")
    r = world.session("panel")
    assert (r.returncode, r.stdout) == (0, "Panel opened beside the Agent tab of 'proj-controller'.\n"), r.stderr
    assert "Agents" in window_blocks(world, sid)["Agent"]
    r = controller(world)
    assert r.stdout == f"Controller already open in Rex session {sid}; switched to it.\n"
    assert len(world.server.sessions()) == 1


# ---- the saved Rex session ID ----------------------------------------------------------------

def impostor(world, label):
    """A session someone else opened under `label` (with an Agent tab, like ours)."""
    r = world.server.rex("new", label, "--window", "Agent", "--json", "--", "/bin/sleep", "600")
    assert r.returncode == 0, r.stderr
    return world.sid_of(label)


def ls_line(name, branch, state):
    return f"{name:<28} {branch:<36} rex {state}"


def test_rex_id_saved_with_no_env_to_copy(world):
    (world.repo / ".env").unlink()
    r = new(world, "a1")
    assert f"agent-session: warning: .env not found in {world.repo}, not copied\n" in r.stderr
    sid = world.sid_of("proj-a1")
    assert (world.wt("a1") / ".env").read_text() == f"AGENT_SESSION_REX_ID={sid}\n"
    assert git(world.wt("a1"), "status", "--porcelain") == ""  # .env is ignored: the tree stays clean


@pytest.mark.parametrize("override", [None, "absolute", "relative"])
def test_new_saves_inbox_path(world, override):
    """`new` saves the resolved inbox, as an absolute path, in the worktree's git dir (never .env), so the Stop
    hook of an agent Rex restored without its env still reports where the controller reads."""
    inbox = world.inbox
    if override == "absolute":
        inbox = world.tmp / "my box"
        world.env["AGENT_SESSION_INBOX"] = str(inbox)
    elif override == "relative":  # resolved against the directory `new` ran in (the repo)
        inbox = world.repo / "rel box"
        world.env["AGENT_SESSION_INBOX"] = "rel box"
    new(world, "a1")
    wt = world.wt("a1")
    gitdir = Path(git(wt, "rev-parse", "--absolute-git-dir"))
    saved = (gitdir / "agent-session-inbox").read_text()
    assert saved.startswith("/") and saved.endswith("\n") and real(saved[:-1]) == real(inbox)
    assert "AGENT_SESSION_INBOX" not in (wt / ".env").read_text()
    # A restored agent's turn end: no AGENT_SESSION_* in the hook's env, only the project dir Claude sets.
    env = {k: v for k, v in world.env.items() if not k.startswith("AGENT_SESSION_")}
    env["CLAUDE_PROJECT_DIR"] = str(wt)
    r = subprocess.run([str(BIN / "agent-stop-hook")], env=env, input=json.dumps({"last_assistant_message": "back"}),
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0
    (report,) = [p for p in inbox.iterdir() if p.is_file()]
    assert report.read_text().startswith("agent: a1\n") and "back" in report.read_text()


def test_rex_id_in_worktree_git_dir_when_env_not_ignored(world):
    # A repo that doesn't ignore .env: a new .env would dirty the tree and block `done`.
    (world.repo / ".gitignore").write_text(".agent-session/\n")
    git(world.repo, "commit", "-qam", "track nothing")
    git(world.repo, "push", "-q", "origin", "trunk")
    (world.repo / ".env").unlink()
    new(world, "a1")
    wt = world.wt("a1")
    sid = world.sid_of("proj-a1")
    assert not (wt / ".env").exists()
    assert git(wt, "status", "--porcelain") == ""
    gitdir = Path(git(wt, "rev-parse", "--absolute-git-dir"))
    assert (gitdir / "agent-session-rex-id").read_text() == sid + "\n"
    # the saved ID is what finds it: rename the session away from its label
    assert world.server.rex("do", "-s", sid, "-e", 'rex.session.set_label{label="renamed"}').returncode == 0
    assert world.session("ls").stdout == ls_line("a1", "agent/a1", "open") + "\n"
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert world.server.sessions() == [] and not wt.exists()


def test_saved_id_gone_while_label_taken(world):
    new(world, "a1")
    assert world.server.rex("kill", world.sid_of("proj-a1")).returncode == 0
    other = impostor(world, "proj-a1")  # someone else's session took the label
    assert world.session("ls").stdout == ls_line("a1", "agent/a1", "closed") + "\n"
    r = world.session("peek", "a1")
    assert (r.returncode, r.stdout) == (1, "")
    assert r.stderr == "agent-session: no open Rex session for 'a1' (saved ID or label 'proj-a1')\n"
    r = world.session("panel", "a1")
    assert (r.returncode, r.stderr) == (1, "agent-session: no Rex session named 'proj-a1' is open\n")
    assert len(window_blocks(world, other)["Agent"]) == 1  # no panel added to the impostor


def test_done_never_kills_an_impostor(world):
    new(world, "a1")
    assert world.server.rex("kill", world.sid_of("proj-a1")).returncode == 0
    other = impostor(world, "proj-a1")
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert r.stdout == "== Removing worktree\n== Deleted merged branch agent/a1\n"
    assert [s["session_id"] for s in world.server.sessions()] == [other]
    assert not world.wt("a1").exists()


def test_done_on_detached_head_keeps_branch(world):
    new(world, "a1")
    sid = world.sid_of("proj-a1")
    git(world.wt("a1"), "checkout", "-q", "--detach")
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert r.stdout == f"== Closing Rex session {sid}\n== Removing worktree\n"
    assert git(world.repo, "branch", "--list", "agent/a1")
    assert world.server.sessions() == [] and not world.wt("a1").exists()


def test_rex_id_on_its_own_line_after_env_without_final_newline(world):
    (world.repo / ".env").write_text("SECRET=1")
    new(world, "a1")
    sid = world.sid_of("proj-a1")
    assert (world.wt("a1") / ".env").read_text() == f"SECRET=1\nAGENT_SESSION_REX_ID={sid}\n"


@pytest.mark.parametrize("line", ['AGENT_SESSION_REX_ID="{sid}"\r\n', "AGENT_SESSION_REX_ID='{sid}'\r\n",
                                  "AGENT_SESSION_REX_ID={sid} \r\n"])
def test_crlf_and_quoted_rex_id_read_back_clean(world, line):
    new(world, "a1")
    sid = world.sid_of("proj-a1")
    (world.wt("a1") / ".env").write_text("SECRET=1\r\n" + line.format(sid=sid))  # edited on another machine
    assert world.server.rex("do", "-s", sid, "-e", 'rex.session.set_label{label="renamed"}').returncode == 0
    assert world.session("ls").stdout == ls_line("a1", "agent/a1", "open") + "\n"
    r = world.session("done", "a1", "--force")
    assert r.returncode == 0, r.stderr
    assert f"== Closing Rex session {sid}\n" in r.stdout and world.server.sessions() == []


# ---- new: base branch, copied files, options, refusals, rollback ------------------------------

def push_from_elsewhere(world, branch, name="upstream.txt"):
    """Commit on origin/<branch> from another clone, so the local branch lags origin."""
    other = world.tmp / f"other-{branch}"
    if not other.exists():
        run(["git", "clone", "-q", str(world.tmp / "origin.git"), str(other)], world.tmp)
        for k, v in (("user.name", "u"), ("user.email", "u@example.com")):
            git(other, "config", k, v)
    git(other, "fetch", "-q", "origin")
    git(other, "checkout", "-q", "-B", branch, f"origin/{branch}")
    (other / name).write_text("from elsewhere\n")
    git(other, "add", name)
    git(other, "commit", "-qm", "upstream work")
    git(other, "push", "-q", "origin", branch)
    return git(other, "rev-parse", "HEAD")


def test_new_full_output(world):
    r = new(world, "a1")
    wt, sid = world.wt("a1"), world.sid_of("proj-a1")
    assert r.stdout == (f"== Creating worktree {wt}\n"
                        "== Starting from origin/trunk\n"
                        "== Copying git-ignored files\n"
                        "== Opening Rex session 'proj-a1'\n"
                        "\n"
                        "Ready.\n"
                        f"  worktree:  {wt}\n"
                        "  branch:    agent/a1\n"
                        f"  rex:       {sid} (proj-a1)\n"
                        "Tear down with: agent-session done a1\n")
    assert r.stderr == ""


def test_new_starts_from_origin_base_not_the_stale_local_one(world):
    upstream = push_from_elsewhere(world, "trunk")
    local = git(world.repo, "rev-parse", "trunk")
    new(world, "a1")
    head = git(world.wt("a1"), "rev-parse", "HEAD")
    assert head == upstream != local
    assert git(world.wt("a1"), "branch", "--show-current") == "agent/a1"


def test_new_falls_back_to_master_without_origin_head(world):
    git(world.repo, "remote", "set-head", "origin", "-d")
    git(world.repo, "push", "-q", "origin", "trunk:master")
    upstream = push_from_elsewhere(world, "master")
    new(world, "a1")
    assert git(world.wt("a1"), "rev-parse", "HEAD") == upstream


def test_new_no_track(world):
    new(world, "a1")
    r = run(["git", "rev-parse", "--abbrev-ref", "agent/a1@{u}"], world.wt("a1"))
    assert r.returncode != 0


def test_copy_files_several_entries_and_subdirectory(world):
    write_config(world, "config", "COPY_FILES=.env worker/.dev.vars missing.txt\n")
    (world.repo / "worker").mkdir()
    (world.repo / "worker" / ".dev.vars").write_text("X=1\n")
    r = new(world, "a1")
    wt = world.wt("a1")
    assert r.stderr == f"agent-session: warning: missing.txt not found in {world.repo}, not copied\n"
    assert (wt / ".env").read_text().startswith("SECRET=1\n")
    assert (wt / "worker" / ".dev.vars").read_text() == "X=1\n"
    assert not (wt / "missing.txt").exists()


def test_new_on_existing_branch(world):
    git(world.repo, "branch", "feature")
    git(world.repo, "checkout", "-q", "feature")
    (world.repo / "f.txt").write_text("f\n")
    git(world.repo, "add", "f.txt")
    git(world.repo, "commit", "-qm", "feature work")
    sha = git(world.repo, "rev-parse", "HEAD")
    git(world.repo, "checkout", "-q", "trunk")
    # feature is not on origin, so the fetch fails: that is fine for --branch
    r = new(world, "a1", "--branch", "feature")
    wt = world.wt("a1")
    assert git(wt, "branch", "--show-current") == "feature"
    assert git(wt, "rev-parse", "HEAD") == sha
    assert "  branch:    feature\n" in r.stdout and r.stderr == ""
    assert not git(world.repo, "branch", "--list", "agent/a1")
    assert world.sid_of("proj-a1")


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores chmod 0, so the cp would not fail")
def test_branch_option_rollback_keeps_user_branch(world):
    git(world.repo, "branch", "feature")
    sha = git(world.repo, "rev-parse", "feature")
    (world.repo / ".env").chmod(0)
    try:
        r = world.session("new", "a1", "--branch", "feature")
    finally:
        (world.repo / ".env").chmod(0o644)
    assert r.returncode != 0
    assert "== Setup failed; rolling back\n" in r.stderr
    assert git(world.repo, "rev-parse", "feature") == sha  # the user's branch survives the rollback
    assert not world.wt("a1").exists() and world.server.sessions() == []
    assert "proj-worktrees" not in git(world.repo, "worktree", "list")


def test_failure_after_session_creation_rolls_back(world):
    # A read-only .env is copied read-only, so saving the Rex ID into it fails after the session opened.
    (world.repo / ".env").chmod(0o444)
    try:
        r = world.session("new", "a1")
    finally:
        (world.repo / ".env").chmod(0o644)
    assert r.returncode != 0
    assert "== Opening Rex session 'proj-a1'\n" in r.stdout and "Ready." not in r.stdout
    assert "== Setup failed; rolling back\n" in r.stderr
    assert world.server.sessions() == []
    assert not world.wt("a1").exists()
    assert not git(world.repo, "branch", "--list", "agent/a1")
    assert "proj-worktrees" not in git(world.repo, "worktree", "list")


def test_new_fails_when_fetch_fails(world):
    git(world.repo, "remote", "remove", "origin")
    r = world.session("new", "a1")
    assert r.returncode == 128  # git fetch's own status, passed through
    assert r.stdout == f"== Creating worktree {world.wt('a1')}\n"
    assert r.stderr.startswith("fatal: 'origin' does not appear to be a git repository\n")
    assert "rolling back" not in r.stderr
    assert not world.wt("a1").exists()
    assert not git(world.repo, "branch", "--list", "agent/a1")
    assert "proj-worktrees" not in git(world.repo, "worktree", "list")
    assert world.server.sessions() == []
    assert world.fakes.recorded("claude") == []


def test_new_prompt_file(world):
    text = "line one \"double\" 'single'\n$HOME `ls` \\ back\n\nlast line"
    f = world.tmp / "brief.md"
    f.write_text(text + "\n")
    new(world, "a1", "--prompt-file", str(f))
    prompt = claude_run(world)["argv"][-1]
    assert prompt.startswith(PREAMBLE_FIRST_LINE)
    assert prompt.endswith("Task:\n" + text)  # the file's final newline is dropped


def test_new_prompt_file_missing_or_empty(world):
    missing = world.tmp / "nope.md"
    empty = world.tmp / "empty.md"
    empty.write_text("")
    for f in (missing, empty):
        r = world.session("new", "a1", "--prompt-file", str(f))
        assert (r.returncode, r.stdout, r.stderr) == (1, "", f"agent-session: prompt file missing or empty: {f}\n")
    assert world.server.sessions() == [] and not world.wt("a1").exists()
    assert not git(world.repo, "branch", "--list", "agent/a1")


def test_new_without_prompt_gives_claude_no_argument(world):
    new(world, "a1")
    assert claude_run(world)["argv"] == [str(world.fakes.dir / "claude")]


def test_new_refuses_existing_worktree_path(world):
    wt = world.wt("a1")
    wt.mkdir(parents=True)
    r = world.session("new", "a1")
    assert (r.returncode, r.stdout, r.stderr) == (1, "", f"agent-session: {wt} already exists\n")
    assert world.server.sessions() == [] and not git(world.repo, "branch", "--list", "agent/a1")


def test_new_refuses_existing_session_label(world):
    other = impostor(world, "proj-a1")
    r = world.session("new", "a1")
    assert (r.returncode, r.stdout, r.stderr) == (
        1, "", "agent-session: a Rex session named 'proj-a1' already exists\n")
    assert [s["session_id"] for s in world.server.sessions()] == [other]
    assert not world.wt("a1").exists() and not git(world.repo, "branch", "--list", "agent/a1")


# ---- layout: panel geometry, focus, active tab, the shell tab ---------------------------------

def _rect_of(node, block_id):
    if not isinstance(node, dict):
        return None
    if node.get("block_id") == block_id:
        return node.get("rect")
    split = node.get("split") or {}
    return _rect_of(split.get("before"), block_id) or _rect_of(split.get("after"), block_id)


def assert_agent_layout(world, sid, claude_block, panel_block):
    """The Agent tab is active and focused on Claude, with the panel on its right 35%."""
    view = world.server.view(sid)
    agent = next(w for w in view["windows"] if w["label"] == "Agent")
    assert view["active_window_id"] == agent["window_id"]
    assert agent["focused_block_id"] == claude_block
    rect = next((r for layer in agent["layers"] if (r := _rect_of(layer.get("layout"), panel_block))), None)
    assert rect, agent
    x, _, width, _ = rect
    assert abs(x - 0.65) <= 0.02 and abs(width - 0.35) <= 0.02, rect


def blocks_of(world, sid, window):
    return [b["block_id"] for w in world.server.windows(sid) if w["label"] == window
            for layer in w.get("layers", []) for b in layer.get("blocks", [])]


def test_new_layout_and_tests_tab(world):
    shell = str(world.fakes.dir / "shell")
    r = with_env(world, {"SHELL": shell}, SESSION, "new", "a1")
    assert r.returncode == 0, r.stderr
    sid = world.sid_of("proj-a1")
    claude = claude_run(world)["env"]["REX_BLOCK"]
    panel = world.fakes.wait_recorded("agent-panel", 1)[0]["env"]["REX_BLOCK"]
    assert_agent_layout(world, sid, claude, panel)
    assert [real(c) for c in world.fakes.shell_cwds(1)] == [real(world.wt("a1"))]
    time.sleep(1)  # the shell has exited; its tab stays open
    assert len(blocks_of(world, sid, "Tests")) == 1


def test_controller_layout_and_shell_tab(world):
    shell = str(world.fakes.dir / "shell")
    sid = controller_sid_from(controller(world, extra_env={"SHELL": shell}))
    claude = claude_run(world)["env"]["REX_BLOCK"]
    panel = world.fakes.wait_recorded("agent-panel", 1)[0]["env"]["REX_BLOCK"]
    assert_agent_layout(world, sid, claude, panel)
    assert [real(c) for c in world.fakes.shell_cwds(1)] == [real(world.repo)]
    time.sleep(1)
    assert len(blocks_of(world, sid, "Shell")) == 1


def test_rexclaude_solo_layout(world):
    assert world.rexclaude("--solo").returncode == 0
    sid = world.sid_of("proj-solo")
    claude = claude_run(world)["env"]["REX_BLOCK"]
    panel = world.fakes.wait_recorded("agent-panel", 1)[0]["env"]["REX_BLOCK"]
    assert_agent_layout(world, sid, claude, panel)


def test_panel_command_layout(world):
    sid = controller_sid_from(controller(world, extra_env={"AGENT_SESSION_PANEL": "0"}))
    claude = claude_run(world)["env"]["REX_BLOCK"]
    assert world.session("panel").returncode == 0
    panel = world.fakes.wait_recorded("agent-panel", 1)[0]["env"]["REX_BLOCK"]
    assert_agent_layout(world, sid, claude, panel)


# ---- exact output: ls, the controller's branch warning, prompts (golden files) ----------------

def test_ls_exact_lines(world):
    r = world.session("ls")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")  # no worktrees dir yet
    new(world, "b2")
    new(world, "a1")
    git(world.wt("b2"), "checkout", "-q", "-b", "agent/b2-renamed-to-a-much-longer-branch-name")
    assert world.server.rex("kill", world.sid_of("proj-b2")).returncode == 0
    r = world.session("ls")
    assert (r.returncode, r.stderr) == (0, "")
    assert r.stdout == (ls_line("a1", "agent/a1", "open") + "\n"
                        + ls_line("b2", "agent/b2-renamed-to-a-much-longer-branch-name", "closed") + "\n")
    assert world.session("done", "a1").returncode == 0
    assert world.session("done", "b2", "--force").returncode == 0
    r = world.session("ls")
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")  # an empty worktrees dir


def test_controller_warns_when_main_checkout_is_off_base(world):
    git(world.repo, "checkout", "-q", "-b", "feat")
    r = controller(world)
    assert r.stderr == "warning: the main checkout is on 'feat', not trunk\n"
    controller_sid_from(r)


GOLDEN = Path(__file__).resolve().parent / "golden"


def assert_golden(name, text, subs):
    """Compare `text` with tests/golden/<name> (captured from the bash) after replacing each path in
    `subs` (longest first) by its {PLACEHOLDER}. The file holds the exact text, with no added newline."""
    for path, placeholder in sorted(subs.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(path, placeholder)
    assert text == (GOLDEN / name).read_text()


def test_golden_agent_prompt(world):
    new(world, "a1", "--prompt", "GOLDEN-TASK: do the thing.\nSecond line.")
    subs = {str(world.wt("a1")): "{WORKTREE}", str(world.repo): "{ROOT}"}
    assert_golden("agent-prompt.txt", claude_run(world)["argv"][-1], subs)


def test_golden_agent_prompt_with_rules(world):
    write_config(world, "agent-rules.md", "- RULE ONE: never touch the moon.\n- RULE TWO: or the sun.\n")
    new(world, "a1", "--prompt", "GOLDEN-TASK")
    subs = {str(world.wt("a1")): "{WORKTREE}", str(world.repo): "{ROOT}"}
    assert_golden("agent-prompt-with-rules.txt", claude_run(world)["argv"][-1], subs)


def test_golden_controller_prompt(world):
    controller(world)
    doc = str(BIN.parent / "agent_panel" / "assets" / "controller-practice.md")
    assert_golden("controller-prompt.txt", claude_run(world)["argv"][-1],
                  {str(world.repo): "{ROOT}", doc: "{PRACTICE_DOC}"})


def test_golden_controller_prompt_with_rules_and_extra(world):
    write_config(world, "controller-rules.md", "PROJECT RULE: never merge on Fridays.\n")
    controller(world, "and also", "check the CI")
    doc = str(BIN.parent / "agent_panel" / "assets" / "controller-practice.md")
    assert_golden("controller-prompt-with-rules-and-extra.txt", claude_run(world)["argv"][-1],
                  {str(world.repo): "{ROOT}", doc: "{PRACTICE_DOC}"})


# ---- peek -----------------------------------------------------------------------------------

def test_peek_default_line_count_and_unwrapped_lines(world):
    # A claude that prints 60 numbered lines, then one line far wider than the pane, then END.
    d = world.tmp / "wide-claude"
    d.mkdir()
    fake = d / "claude"
    fake.write_text("#!/bin/sh\nfor i in $(seq 1 60); do echo line-$i; done\n"
                    "printf 'W%.0s' $(seq 1 500); echo; echo END\nexec sleep 600\n")
    fake.chmod(0o755)
    env = {**world.env, "PATH": f"{d}:{world.env['PATH']}"}
    r = run([str(SESSION), "new", "a1"], world.repo, env)
    assert r.returncode == 0, r.stderr
    deadline = time.monotonic() + 30
    while "END" not in _agent_screen(world, "proj-a1") and time.monotonic() < deadline:
        time.sleep(0.2)
    raw = _agent_screen(world, "proj-a1")
    assert "END" in raw, "the wide claude never finished printing"
    assert "W" * 500 not in raw  # the server really wrapped it
    r = world.session("peek", "a1")
    assert (r.returncode, r.stderr) == (0, "")
    assert r.stdout == "".join(f"line-{i}\n" for i in range(23, 61)) + "W" * 500 + "\nEND\n"


# ---- inbox: which inbox, and when it can't run ------------------------------------------------

def drop_report(inbox, name, text):
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / name).write_text(text)


def test_inbox_uses_the_config_prefix(world):
    write_config(world, "config", "PREFIX=zz-\n")
    zz = world.state / "agent-session" / "zz" / "inbox"
    drop_report(zz, "a1-100", "from zz\n")
    drop_report(world.inbox, "b2-100", "from the default prefix\n")
    r = world.session("inbox")
    assert (r.returncode, r.stdout, r.stderr) == (0, "== a1-100\nfrom zz\n\n", "")
    assert (zz / "read" / "a1-100").exists()
    assert (world.inbox / "b2-100").exists()


def test_inbox_outside_a_repo(world):
    drop_report(world.inbox, "a1-100", "report\n")
    plain = world.tmp / "plain"
    plain.mkdir()
    for args in (("inbox",), ("inbox", "--count"), ("inbox", "--peek")):
        r = world.session(*args, cwd=plain)
        assert (r.returncode, r.stdout, r.stderr) == (1, "", "agent-session: not inside a git repository\n")
    assert (world.inbox / "a1-100").exists()


def test_inbox_with_invalid_config_refuses(world):
    write_config(world, "config", 'CONTROLLER_MODEL=a"b\n')
    drop_report(world.inbox, "a1-100", "report\n")
    for args in (("inbox",), ("inbox", "--count")):
        r = world.session(*args)
        assert (r.returncode, r.stdout, r.stderr) == (
            1, "", "agent-session: config: CONTROLLER_MODEL may only use a-z 0-9 . [ ] -: 'a\"b'\n")
    assert (world.inbox / "a1-100").exists() and not (world.inbox / "read").exists()


# ---- run from inside a Rex pane (REX_BLOCK/REX_SERVER set): the caller's session is untouched ---

def caller_pane(world):
    """A session standing in for the terminal the command is typed in; returns (sid, env, shape)."""
    r = world.server.rex("new", "caller", "--json", "--", "/bin/sh", "-c", "echo CALLER-SCREEN; exec sleep 600")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    sid, block = out["session_id"], out["initial_windows"][0]["block_ids"][0]
    env = {**world.env, "REX_BLOCK": block, "REX_SERVER": world.server.sock}
    return sid, env, window_blocks(world, sid)


def test_in_pane_new_peek_and_panel(world):
    caller, env, shape = caller_pane(world)
    r = run([str(SESSION), "new", "a1"], world.repo, env)
    assert r.returncode == 0, r.stderr
    sid = world.sid_of("proj-a1")
    assert sid and sid != caller
    assert set(window_blocks(world, sid)) == {"Agent", "Tests"}
    assert window_blocks(world, caller) == shape

    deadline = time.monotonic() + 30
    while "FAKE-AGENT-MARKER claude" not in _agent_screen(world, "proj-a1") and time.monotonic() < deadline:
        time.sleep(0.2)
    r = run([str(SESSION), "peek", "a1"], world.repo, env)
    assert r.returncode == 0, r.stderr
    assert "FAKE-AGENT-MARKER claude" in r.stdout and "CALLER-SCREEN" not in r.stdout

    r = run([str(SESSION), "panel", "a1"], world.repo, env)
    assert r.returncode == 0, r.stderr
    assert r.stdout == "Panel already open beside the Agent tab of 'proj-a1'; use --restart to replace it.\n"
    assert window_blocks(world, sid)["Agent"].count("Agents") == 1
    assert window_blocks(world, caller) == shape
    assert len(world.server.sessions()) == 2


def test_in_pane_controller_open_reopen_and_panel(world):
    caller, env, shape = caller_pane(world)
    r = run([str(SESSION), "controller"], world.repo, {**env, "AGENT_SESSION_PANEL": "0"})
    assert r.returncode == 0, r.stderr
    sid = controller_sid_from(r)
    assert sid != caller and set(window_blocks(world, sid)) == {"Agent", "Shell"}
    assert window_blocks(world, caller) == shape

    r = run([str(SESSION), "controller"], world.repo, env)
    assert (r.returncode, r.stdout) == (0, f"Controller already open in Rex session {sid}; switched to it.\n")
    r = run([str(SESSION), "panel"], world.repo, env)
    assert r.returncode == 0, r.stderr
    assert window_blocks(world, sid)["Agent"].count("Agents") == 1
    assert window_blocks(world, caller) == shape
    assert len(world.server.sessions()) == 2


# ---- inbox --follow reports blocked agents (Rex program status, OSC 7501) ---------------------

# A fake claude whose Rex status the test drives: each file <ctl>/<who>-<n> (who = the agent's name, or
# "controller") holds one OSC 7501 payload, written in order n = 0, 1, ...
STATUS_CLAUDE = '''#!{python}
import os, sys, time
who = os.environ.get("AGENT_SESSION_NAME") or "controller"
print("FAKE-AGENT-MARKER claude", flush=True)
step = 0
while True:
    trig = os.path.join({ctl!r}, f"{{who}}-{{step}}")
    if os.path.exists(trig):
        sys.stdout.write("\\033]7501;" + open(trig).read().strip() + "\\033\\\\")
        sys.stdout.flush()
        step += 1
    time.sleep(0.05)
'''


class Status:
    """Drives the STATUS_CLAUDE fakes' Rex status."""

    def __init__(self, world):
        self.world = world
        self.ctl = world.tmp / "status-ctl"
        self.ctl.mkdir()
        self.steps = {}
        fake = world.fakes.dir / "claude"
        fake.write_text(STATUS_CLAUDE.format(python=sys.executable, ctl=str(self.ctl)))
        fake.chmod(0o755)

    def set(self, who, state, kind=None, msg=None):
        payload = f"state={state}"
        if kind:
            payload += f":kind={kind}"
        payload += ":app=claude-code"
        if msg is not None:
            payload += ":msg=" + base64.b64encode(msg.encode()).decode()
        n = self.steps.get(who, 0)
        self.steps[who] = n + 1
        tmp = self.ctl / f".{who}-{n}"
        tmp.write_text(payload)
        tmp.rename(self.ctl / f"{who}-{n}")

    def ship(self, name):
        r = self.world.session("__ships", "--json")
        assert r.returncode == 0, r.stderr
        return next(s for s in json.loads(r.stdout)["ships"] if s["name"] == name)

    def wait(self, name, state, after=None, timeout=15):
        """The ship's status once it is `state` (with an updated_at other than `after`)."""
        deadline = time.monotonic() + timeout
        while True:
            st = self.ship(name)["status"] or {}
            if st.get("state") == state and st.get("updated_at") != after:
                return st
            assert time.monotonic() < deadline, f"{name} never became {state}: {st}"
            time.sleep(0.2)


@pytest.fixture
def status(world):
    return Status(world)


def follower(world, *extra, env=None):
    from tests.test_agent_session import Follower
    if env is not None:
        saved, world.env = world.env, env
        try:
            return Follower(world, *extra)
        finally:
            world.env = saved
    return Follower(world, *extra)


@pytest.fixture
def followers():
    started = []
    yield started
    for f in started:
        if f.proc.poll() is None:
            f.proc.kill()
            f.proc.wait()


def blocked_dedupe(world, name):
    return world.state / "agent-session" / "proj" / "blocked" / name


def inbox_files(world):
    """Every report file the inbox has, unread or read."""
    if not world.inbox.exists():
        return []
    return sorted(p.name for p in [*world.inbox.iterdir(), *(world.inbox / "read").glob("*")]
                  if p.is_file())


REPORT = re.compile(r"== (?P<file>(?P<name>[^\n]+)-\d+(\.\d+)?)\nagent: (?P=name)\n"
                    r"time:  \d{4}-\d\d-\d\d \d\d:\d\d:\d\d \S+\n\n(?P<body>.*)\n\n", re.S)


def read_report(f, lines=6):
    out = f.read(lines, timeout=15)
    m = REPORT.fullmatch(out)
    assert m, out
    return m


def test_follow_reports_blocked_agent_once(world, status, followers):
    controller(world)
    new(world, "a1")
    new(world, "a2")
    status.set("controller", "blocked", "permission", "May I run rm?")
    status.set("a1", "blocked", "question", "Which branch should I use?")
    status.wait("controller", "blocked")
    st = status.wait("a1", "blocked")
    f = follower(world)
    followers.append(f)
    m = read_report(f)
    assert (m["name"], m["body"]) == ("a1", "blocked (question): Which branch should I use?")
    assert f.quiet(1.5)  # not again, and never the controller
    assert blocked_dedupe(world, "a1").read_text().splitlines()[0] == st["updated_at"]
    assert not blocked_dedupe(world, "controller").exists()
    assert inbox_files(world) == [m["file"]]
    assert f.stop() == 0
    assert f.proc.stderr.read() == ""


def test_blocked_report_without_kind(world, status, followers):
    new(world, "a1")
    status.set("a1", "blocked", None, "Stuck")
    status.wait("a1", "blocked")
    f = follower(world)
    followers.append(f)
    assert read_report(f)["body"] == "blocked: Stuck"
    f.stop()


def test_blocked_reported_once_across_follower_restart(world, status, followers):
    new(world, "a1")
    status.set("a1", "blocked", "question", "Go?")
    status.wait("a1", "blocked")
    f = follower(world)
    followers.append(f)
    first = read_report(f)["file"]
    assert f.stop() == 0
    g = follower(world)
    followers.append(g)
    assert g.quiet(1.5)
    assert inbox_files(world) == [first]
    assert g.stop() == 0


def test_new_blocked_episode_reported_again(world, status, followers):
    new(world, "a1")
    status.set("a1", "blocked", "question", "First?")
    first = status.wait("a1", "blocked")
    f = follower(world)
    followers.append(f)
    assert read_report(f)["body"] == "blocked (question): First?"
    status.set("a1", "working")
    status.wait("a1", "working")
    assert f.quiet(0.6)
    status.set("a1", "blocked", "permission", "Second?")
    second = status.wait("a1", "blocked", after=first["updated_at"])
    assert read_report(f)["body"] == "blocked (permission): Second?"
    assert f.quiet(1)
    assert blocked_dedupe(world, "a1").read_text().splitlines()[0] == second["updated_at"]
    assert len(inbox_files(world)) == 2
    f.stop()


def test_same_updated_at_is_one_episode_and_a_new_one_with_same_question_is_reported(world, status, followers):
    """An episode is Rex's updated_at: the same value re-read (and a restarted follower) reports nothing; Claude
    reporting blocked again with the SAME kind and msg (updated_at moved) is a new report. A stale .key is removed."""
    new(world, "a1")
    status.set("a1", "blocked", "question", "Same?")
    first = status.wait("a1", "blocked")
    stale = blocked_dedupe(world, "a1").with_name("a1.key")
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text('["question", "Same?"]\n')
    f = follower(world)
    followers.append(f)
    assert read_report(f)["body"] == "blocked (question): Same?"
    assert f.quiet(1.5)  # the same updated_at read again: no second report
    assert len(inbox_files(world)) == 1
    assert not stale.exists()
    assert f.stop() == 0
    g = follower(world)
    followers.append(g)
    assert g.quiet(1.5)  # a restarted follower doesn't repeat it
    assert len(inbox_files(world)) == 1
    status.set("a1", "blocked", "question", "Same?")
    second = status.wait("a1", "blocked", after=first["updated_at"])  # updated_at really moved
    assert read_report(g)["body"] == "blocked (question): Same?"
    assert blocked_dedupe(world, "a1").read_text().splitlines()[0] == second["updated_at"]
    assert len(inbox_files(world)) == 2
    assert not stale.exists()
    assert g.stop() == 0
    assert g.proc.stderr.read() == ""


def test_blocked_reported_again_after_done_and_new(world, status, followers):
    """`done` ends an agent's episode: the same question from a re-made agent of that name is reported."""
    new(world, "a1")
    status.set("a1", "blocked", "question", "Again?")
    status.wait("a1", "blocked")
    f = follower(world)
    followers.append(f)
    assert read_report(f)["body"] == "blocked (question): Again?"
    r = world.session("done", "a1", "--force")
    assert r.returncode == 0, r.stderr
    wait_until(lambda: not blocked_dedupe(world, "a1").exists())
    status.steps["a1"] = 0
    for p in status.ctl.glob("a1-*"):
        p.unlink()
    new(world, "a1")
    status.set("a1", "blocked", "question", "Again?")
    assert read_report(f)["body"] == "blocked (question): Again?"
    assert f.stop() == 0


def test_agent_named_controller_reports_its_own_status(world, status, followers):
    """An agent may be called `controller`: its report holds its own status, not the controller ship's too."""
    new(world, "controller")
    status.set("controller", "blocked", "question", "Mine?")
    f = follower(world)
    followers.append(f)
    m = read_report(f)
    assert (m["name"], m["body"]) == ("controller", "blocked (question): Mine?")
    assert f.quiet(1)
    assert f.stop() == 0


def test_plain_inbox_sees_blocked_report_written_by_follow(world, status):
    """The follower's blocked report is an ordinary inbox file. A follower whose output has closed
    writes the report, can't print it, leaves it unread and exits; plain `inbox` then gets it."""
    new(world, "a1")
    status.set("a1", "blocked", "question", "Plain?")
    status.wait("a1", "blocked")
    proc = subprocess.Popen([str(SESSION), "inbox", "--follow", "--interval", "0.2"], cwd=world.repo,
                            env=world.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    proc.stdout.close()
    try:
        assert proc.wait(timeout=20) == 1
    finally:
        if proc.poll() is None:
            proc.kill()
    assert "output closed; left a1-" in proc.stderr.read()
    assert blocked_dedupe(world, "a1").exists()
    assert world.session("inbox", "--count").stdout == "1\n"
    r = world.session("inbox")
    assert r.returncode == 0, r.stderr
    m = REPORT.fullmatch(r.stdout)
    assert m and (m["name"], m["body"]) == ("a1", "blocked (question): Plain?"), r.stdout


def test_blocked_report_keeps_a_long_message_with_quotes(world, status, followers):
    # Rex discards a msg holding a control character (newline, tab: OSC 7501 msg is one line), so this
    # is the worst a follower can be given: shell and jq metacharacters, non-ASCII, at Rex's 2048-byte cap.
    msg = "-n \"double\" 'single' \\ $HOME `ticks` %s \\(x) caf\u00e9 " + "x" * 1990
    assert 2000 < len(msg.encode()) <= 2048
    new(world, "a1")
    status.set("a1", "blocked", "question", msg)
    assert status.wait("a1", "blocked")["msg"] == msg
    f = follower(world)
    followers.append(f)
    assert read_report(f)["body"] == "blocked (question): " + msg
    assert f.stop() == 0


def rex_wrapper(world):
    """A `rex` first on PATH that behaves like the private server's until a flag file says otherwise:
    "down": no server; a call that allows autostart then "starts" one (makes the `autostarted` file)
    and still fails. "slow": `rex do` never answers."""
    flags = world.tmp / "rexflags"
    flags.mkdir()
    wrap = world.tmp / "wrapbin"
    wrap.mkdir()
    (wrap / "rex").write_text(f"""#!/bin/sh
if [ -e "{flags}/down" ]; then
  case " $* " in
    *" --autostart=false "*) ;;
    *) touch "{flags}/autostarted" ;;
  esac
  echo "Error: no Rex server is running" >&2
  exit 4
fi
if [ -e "{flags}/slow" ]; then
  case " $* " in *" do "*) exec sleep 600 ;; esac
fi
exec "{world.server.bin / "rex"}" "$@"
""")
    (wrap / "rex").chmod(0o755)
    return flags, {**world.env, "PATH": f"{wrap}:{world.env['PATH']}"}


def broken_procps_bin(directory):
    """`pgrep` and `pkill` first on PATH, broken the way Homebrew's procps ones are on macOS while any zombie
    exists: `pgrep -P <pid>` lists every process, the zombie among them as its own child. These list just the
    pid asked about (enough to loop a caller that walks the tree with them) and signal nothing. Each call
    appends its argv to the returned file, so a test can check that none was made."""
    directory.mkdir()
    calls = directory / "calls"
    for tool in ("pgrep", "pkill"):
        (directory / tool).write_text(f"""#!/bin/sh
echo "{tool} $*" >> "{calls}"
while [ $# -gt 0 ]; do
  case "$1" in -P) [ "{tool}" = pgrep ] && echo "$2"; shift ;; esac
  shift
done
exit 0
""")
        (directory / tool).chmod(0o755)
    return calls


def started_follower(world, followers, env):
    """A follower (through `env`), returned once it is past the launcher and printing reports."""
    f = follower(world, env=env)
    followers.append(f)
    world.inbox.mkdir(parents=True, exist_ok=True)
    (world.inbox / "x-100").write_text("before\n")
    assert f.read(3, timeout=15) == "== x-100\nbefore\n\n"
    return f


def test_follow_survives_rex_being_unreachable_and_never_autostarts_it(world, status, followers):
    """While Rex is down, the follower skips its status check silently, never tries to start Rex,
    and keeps printing the Stop hook's reports."""
    new(world, "a1")
    flags, env = rex_wrapper(world)
    f = started_follower(world, followers, env)
    (flags / "down").touch()
    status.set("a1", "blocked", "question", "Anyone there?")
    status.wait("a1", "blocked")
    assert f.quiet(1.5)
    assert f.proc.poll() is None, f.proc.stderr.read()
    (world.inbox / "y-200").write_text("stop report\n")
    assert f.read(3) == "== y-200\nstop report\n\n"
    assert not (flags / "autostarted").exists()
    (flags / "down").unlink()
    assert read_report(f)["body"] == "blocked (question): Anyone there?"
    assert f.stop() == 0
    assert f.proc.stderr.read() == ""


@pytest.mark.load_sensitive
@pytest.mark.slow
def test_follow_skips_a_hung_status_check_and_still_stops_promptly(world, status, followers):
    """A __ships call that never answers is given up after 10 seconds (the interval here is 0.2), so
    hook reports keep printing; SIGTERM during a hung call still exits at once, with no report."""
    new(world, "a1")
    flags, env = rex_wrapper(world)
    f = started_follower(world, followers, env)
    (flags / "slow").touch()
    status.set("a1", "blocked", "question", "Hung?")
    status.wait("a1", "blocked")
    (world.inbox / "y-200").write_text("stop report\n")
    assert f.read(3, timeout=25) == "== y-200\nstop report\n\n"
    time.sleep(1)  # inside the next hung call
    t0 = time.monotonic()
    assert f.stop() == 0
    assert time.monotonic() - t0 < 3
    assert f.proc.stderr.read() == ""
    assert not blocked_dedupe(world, "a1").exists()
    assert sorted(inbox_files(world)) == ["x-100", "y-200"]


def test_follow_stopped_during_a_hung_status_check_claims_nothing(world, status, followers):
    """A report that lands while the status check hangs is left unread when SIGTERM ends the follower."""
    new(world, "a1")
    flags, env = rex_wrapper(world)
    f = started_follower(world, followers, env)
    (flags / "slow").touch()
    time.sleep(1)  # the next pass is inside a hung __ships call
    (world.inbox / "z-300").write_text("arrived while hung\n")
    assert f.stop() == 0
    assert f.quiet(0.3)
    assert (world.inbox / "z-300").exists()
    assert not (world.inbox / "read" / "z-300").exists()


@pytest.mark.load_sensitive
def test_follow_stops_a_hung_status_check_without_pgrep_or_pkill(world, status, followers):
    """Ending a hung __ships call never goes through pgrep/pkill (Homebrew's procps ones match every process
    while a zombie exists), and the follower still exits at once."""
    new(world, "a1")
    flags, env = rex_wrapper(world)
    calls = broken_procps_bin(world.tmp / "procpsbin")
    env["PATH"] = f"{calls.parent}:{env['PATH']}"
    f = started_follower(world, followers, env)
    (flags / "slow").touch()
    time.sleep(1)  # the next pass is inside a hung __ships call
    t0 = time.monotonic()
    assert f.stop() == 0
    assert time.monotonic() - t0 < 3
    assert not calls.exists(), calls.read_text()


def rival_writer_bin(directory, inbox):
    """`mv` and `ln` first on PATH that, the first time either publishes a report into `inbox` (not read/, not a
    dotfile), first drop another writer's report at that very name: the hook and the follower racing for one
    agent in one second. The real tool then runs."""
    directory.mkdir()
    done = directory / "rival-written"
    for tool in ("mv", "ln"):
        (directory / tool).write_text(f"""#!/bin/sh
for last; do :; done
case "$last" in
  "{inbox}"/read/*) ;;
  "{inbox}"/[!.]*)
    if [ ! -e "{done}" ] && [ ! -e "$last" ]; then printf 'rival\\n' >"$last"; : >"{done}"; fi ;;
esac
exec /bin/{tool} "$@"
""")
        (directory / tool).chmod(0o755)
    return done


def all_reports(inbox):
    """Each report file's text, unread or read."""
    return sorted(p.read_text() for p in [*inbox.glob("*"), *(inbox / "read").glob("*")] if p.is_file())


def test_follower_never_overwrites_another_writers_report(world, status, followers):
    """The Stop hook can publish a report at the follower's chosen name between its check and its rename."""
    new(world, "a1")
    status.set("a1", "blocked", "question", "Race?")
    status.wait("a1", "blocked")
    world.inbox.mkdir(parents=True, exist_ok=True)
    done = rival_writer_bin(world.tmp / "rivalbin", world.inbox)
    f = follower(world, env={**world.env, "PATH": f"{world.tmp / 'rivalbin'}:{world.env['PATH']}"})
    followers.append(f)
    Follower = type(f)
    wait_until(lambda: done.exists() and len(all_reports(world.inbox)) == 2)
    texts = all_reports(world.inbox)
    assert "rival\n" in texts
    assert any(t.endswith("blocked (question): Race?\n") for t in texts), texts
    wait_until(lambda: not [p for p in world.inbox.glob(".*") if p.is_file()])  # no temp file left
    time.sleep(1)
    assert len(all_reports(world.inbox)) == 2  # and the episode isn't reported again
    f.stop()


def test_practice_doc_explains_blocked_reports():
    """The controller learns what a follower's blocked report is and that it relays it, never answers it."""
    doc = (BIN.parent / "agent_panel" / "assets" / "controller-practice.md").read_text()
    assert "`blocked (<kind>): <msg>`" in doc
    para = " ".join(doc[doc.index("`blocked (<kind>): <msg>`"):][:700].split())
    assert "tell the user" in para and "never" in para
