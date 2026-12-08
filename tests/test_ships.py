"""`agent-session __ships --json`: the one read-only snapshot phase 3's inbox follower and panel consume
(every ship's checkout, Rex session, Claude block and root program status), so neither re-implements the
saved-id, label-fallback or Claude-block rules. Private Rex server only.
"""
import base64
import json
import sys
import time
from pathlib import Path

import pytest

from tests.test_outcomes import controller, controller_sid_from, git, new

# A fake claude that reports itself blocked on a question (OSC 7501) when it is agent a2, then sleeps.
BLOCKED_CLAUDE = '''#!{python}
import json, os, sys
with open({log!r}, "a") as f:
    f.write(json.dumps({{"argv": sys.argv, "env": {{k: os.environ.get(k, "") for k in ("AGENT_SESSION_NAME", "REX_BLOCK")}},
                        "cwd": os.getcwd()}}) + "\\n")
if os.environ.get("AGENT_SESSION_NAME") == "a2":
    sys.stdout.write("\\033]7501;state=blocked:kind=question:app=claude-code:msg={msg}\\033\\\\")
print("FAKE-AGENT-MARKER claude", flush=True)
os.execv("/bin/sleep", ["sleep", "600"])
'''
QUESTION = "Which branch should I use?"

# The same, compiled, so that the process is really named `claude`: Rex records a report's owner by the
# foreground process's executable, and the panel ignores records another program owns (a script's owner is its
# interpreter, `Python` or `bash`). It stays the foreground process.
C_BLOCKED_CLAUDE = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
int main(void) {
    const char *who = getenv("AGENT_SESSION_NAME");
    if (who && strcmp(who, "a2") == 0) {
        printf("\033]7501;state=blocked:kind=question:app=claude-code:msg=%s\033\\", MSG);
    }
    printf("FAKE-AGENT-MARKER claude\n");
    fflush(stdout);
    for (;;) sleep(600);
}
"""


def compiled_claude(world, msg):
    """A fake `claude` binary built from C_BLOCKED_CLAUDE, or skip without a C compiler."""
    import shutil
    import subprocess
    cc = shutil.which("cc")
    if cc is None:
        pytest.skip("no C compiler for a fake named claude")
    src = world.tmp / "fake_claude.c"
    src.write_text(C_BLOCKED_CLAUDE)
    out = world.fakes.dir / "claude"
    out.unlink(missing_ok=True)
    subprocess.run([cc, f'-DMSG="{msg}"', "-o", str(out), str(src)], check=True, capture_output=True)


def ships(world):
    r = world.session("__ships", "--json")
    assert r.returncode == 0, r.stderr
    assert r.stderr == ""
    return json.loads(r.stdout)


def snapshot(world):
    """Sessions, and per session the block count and each window's focused block."""
    out = {}
    for s in world.server.sessions():
        view = world.server.view(s["session_id"])
        out[s["session_id"]] = sorted(
            (w["label"], w.get("focused_block_id"), sum(len(layer.get("blocks", [])) for layer in w.get("layers", [])))
            for w in view["windows"])
    return out


def wait_status(world, state, timeout=15):
    deadline = time.monotonic() + timeout
    while True:
        data = ships(world)
        a2 = next(s for s in data["ships"] if s["name"] == "a2")
        if (a2["status"] or {}).get("state") == state or time.monotonic() > deadline:
            return data
        time.sleep(0.3)


def test_ships_lists_controller_and_agents(world):
    fake = world.fakes.dir / "claude"
    fake.write_text(BLOCKED_CLAUDE.format(python=sys.executable, log=str(world.fakes.dir / "claude.log"),
                                          msg=base64.b64encode(QUESTION.encode()).decode()))
    csid = controller_sid_from(controller(world))
    new(world, "a1")
    new(world, "a2")
    new(world, "a3")
    assert world.server.rex("kill", world.sid_of("proj-a3")).returncode == 0

    data = wait_status(world, "blocked")
    assert data["state"] == str(world.state / "agent-session" / "proj")
    assert data["inbox"] == str(world.inbox)
    assert data["worktrees"] == str(world.worktrees)
    assert data["prefix"] == "proj-"
    by_name = {s["name"]: s for s in data["ships"]}
    assert [s["name"] for s in data["ships"]] == ["controller", "a1", "a2", "a3"]
    c = by_name["controller"]
    assert (c["role"], c["path"], c["session_id"], c["open"]) == ("controller", str(world.repo), csid, True)
    for name in ("a1", "a2"):
        s = by_name[name]
        assert (s["role"], s["path"], s["open"]) == ("agent", str(world.wt(name)), True)
        assert s["session_id"] == world.sid_of(f"proj-{name}")
    a3 = by_name["a3"]
    assert (a3["role"], a3["open"], a3["session_id"], a3["claude_block"], a3["status"]) == \
        ("agent", False, None, None, None)

    # claude_block is the block the fake claude ran in.
    blocks = {rec["env"]["AGENT_SESSION_NAME"]: rec["env"]["REX_BLOCK"]
              for rec in world.fakes.wait_recorded("claude", 4)}
    assert by_name["a1"]["claude_block"] == blocks["a1"]
    assert by_name["a2"]["claude_block"] == blocks["a2"]
    assert c["claude_block"]

    status = by_name["a2"]["status"]
    assert list(status) == ["state", "kind", "msg", "updated_at", "app", "effective_app", "title", "progress", "owner"]
    assert (status["app"], status["effective_app"]) == ("claude-code", "claude-code")
    assert by_name["a2"]["records"][0] == {"id": None, **status}
    assert (status["state"], status["kind"]) == ("blocked", "question")
    assert status["msg"] == QUESTION
    assert status["updated_at"]
    assert by_name["a1"]["status"] is None or by_name["a1"]["status"]["state"] != "blocked"


def test_ships_is_read_only_on_rex(world):
    controller(world)
    new(world, "a1")
    time.sleep(1)  # let the panes settle
    before = snapshot(world)
    ships(world)
    ships(world)
    assert snapshot(world) == before


def test_ships_with_nothing_open(world):
    odd = world.tmp / 'st "q" \\ tab\there'  # JSON escaping: quote, backslash, tab, space
    world.env["XDG_STATE_HOME"] = str(odd)
    data = ships(world)
    assert data["state"] == str(odd / "agent-session" / "proj")
    assert data["ships"] == [{"name": "controller", "role": "controller", "path": str(world.repo),
                              "session_id": None, "open": False, "claude_block": None, "status": None,
                              "records": []}]


def test_ships_needs_json_and_is_not_in_usage(world):
    r = world.session("__ships")
    assert r.returncode == 1 and "__ships" not in r.stdout
    r = world.session("bogus")
    assert "__ships" not in r.stdout


def test_controller_saves_its_id_in_the_main_git_dir(world):
    sid = controller_sid_from(controller(world))
    gitdir = Path(git(world.repo, "rev-parse", "--absolute-git-dir"))
    assert (gitdir / "agent-session-rex-id").read_text() == sid + "\n"
    assert git(world.repo, "status", "--porcelain") == ""


def test_controller_git_dir_id_failure_only_warns(world):
    gitdir = Path(git(world.repo, "rev-parse", "--absolute-git-dir"))
    gitdir.chmod(0o555)
    try:
        r = world.session("controller")
    finally:
        gitdir.chmod(0o755)
    assert r.returncode == 0, r.stderr
    assert "Controller ready in Rex session" in r.stdout
    assert "agent-session: warning: couldn't save the Rex session ID in " in r.stderr
    assert not (gitdir / "agent-session-rex-id").exists()


def test_switching_to_the_controller_heals_its_git_dir_id(world):
    sid = controller_sid_from(controller(world))
    id_file = Path(git(world.repo, "rev-parse", "--absolute-git-dir")) / "agent-session-rex-id"
    id_file.unlink()  # as for a controller opened before the git-dir copy existed
    r = controller(world)
    assert r.stdout == f"Controller already open in Rex session {sid}; switched to it.\n"
    assert r.stderr == ""
    assert id_file.read_text() == sid + "\n"


def test_agent_panel_reads_blocked_through_the_real_launcher(world):
    """The seam phase 3's panel stands on: RexStatus runs the real `agent-session __ships --json` (private
    server, no autostart) and Fleet marks the agent whose Claude is blocked, matched by path."""
    from agent_panel.fleet import Fleet
    from agent_panel.rexstatus import RexStatus
    from agent_panel.session import slug_dir
    from tests.test_outcomes import SESSION
    from tests.test_session import make_session

    compiled_claude(world, base64.b64encode(QUESTION.encode()).decode())
    controller(world)
    new(world, "a1")
    new(world, "a2")
    data = wait_status(world, "blocked")
    a2 = next(s for s in data["ships"] if s["name"] == "a2")
    assert a2["status"]["owner"]["name"] == "claude"  # the fake reports as a real Claude does
    cfg = world.tmp / "panel-cfg"
    for p in (world.repo, world.wt("a1"), world.wt("a2")):
        make_session(slug_dir(p.resolve(), cfg), "s-" + p.name)
    rex = RexStatus(exe=str(SESSION), env=world.env, background=False)
    roots = {a.label: a for a in Fleet(world.repo, cfg, rex=rex).poll().agents if a.parent_id is None}
    assert (roots["a2"].status, roots["a2"].blocked_kind, roots["a2"].blocked_msg) == ("blocked", "question", QUESTION)
    assert roots["a1"].status != "blocked" and roots["main"].status != "blocked"


def test_ships_leaves_no_client_attached(world):
    """__ships reads every session through one session.attach_all, which Rex doesn't list as a client (Task 2's
    spike), so a snapshot leaves no client on any session. The check itself uses attach_all, for the same reason."""
    new(world, "a1")
    time.sleep(1)  # let the panes settle
    sid = world.sid_of("proj-a1")
    ships(world)
    r = world.server.rex("do", "-e", 'rex.call("session.attach_all", { event_scope = "session" }) '
                         f'return rex.call("session.list_clients", {{ session_id = "{sid}" }})')
    assert r.returncode == 0, r.stderr
    assert not json.loads(r.stdout).get("clients")  # Rex encodes an empty list as {}
