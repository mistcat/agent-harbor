"""Controller resume (spec §4.3): an open controller session whose Claude has exited gets
`claude --resume <id>` back in it; `--fresh` starts a new conversation instead. The conversation id
lives in <state>/controller-claude-id: written at launch from `--session-id`, then by the Stop hook."""
import json
import re
import time

from tests.test_outcomes import claude_run, controller, controller_sid_from, window_blocks

UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def conversation_file(world):
    return world.state / "agent-session" / "proj" / "controller-claude-id"


def claude_block(world, sid):
    """The block labelled Claude in the session's Agent window, or None."""
    for w in world.server.view(sid).get("windows", []):
        if w.get("label") == "Agent":
            for layer in w.get("layers", []):
                for b in layer.get("blocks", []):
                    if b.get("label") == "Claude":
                        return b["block_id"]
    return None


def close_claude(world, sid):
    """Claude exits: close only the controller's Claude block, and wait until the view shows it gone."""
    claude_run(world)  # it ran (and recorded) before it exits
    bid = claude_block(world, sid)
    assert bid, world.server.view(sid)
    r = world.server.rex("do", "-s", sid, "-e",
                         f'assert(rex.call("block.close", {{ session_id = "{sid}", block_id = "{bid}" }}))')
    assert r.returncode == 0, r.stderr
    deadline = time.monotonic() + 5
    while claude_block(world, sid) is not None:
        assert time.monotonic() < deadline, "the Claude block never closed"
        time.sleep(0.1)


def test_controller_fresh_writes_conversation_id(world):
    controller(world)
    c = claude_run(world)
    argv = c["argv"]
    i = argv.index("--session-id")
    uuid = argv[i + 1]
    assert UUID.match(uuid), uuid
    assert "--resume" not in argv
    assert conversation_file(world).read_text() == uuid + "\n"
    assert c["env"]["AGENT_SESSION_ROLE"] == "controller"
    assert c["env"]["AGENT_SESSION_CONTROLLER_ID_FILE"] == str(conversation_file(world))


def test_controller_resumes_into_same_label(world):
    """Claude exited but the session still carries the controller's label: resume in place."""
    sid = controller_sid_from(controller(world))
    uuid = conversation_file(world).read_text().strip()
    close_claude(world, sid)
    assert window_blocks(world, sid)["Agent"] == ["Agents"]  # the panel kept the Agent window open

    r = controller(world, "carry", "on")
    assert r.stdout == f"Controller wasn't running; resumed conversation {uuid}.\n"
    assert len(world.server.sessions()) == 1 and world.sid_of("proj-controller") == sid
    c = claude_run(world, 2)
    argv = c["argv"]
    assert argv[1:5] == ["--model", "sonnet", "--settings", '{"advisorModel":"fable"}']
    assert argv[5:] == ["--resume", uuid, "carry on"]
    assert c["env"]["AGENT_SESSION_ROLE"] == "controller"
    assert c["env"]["AGENT_SESSION_CONTROLLER_ID_FILE"] == str(conversation_file(world))
    # Back beside the panel, labelled Claude, and so seen as open by the next run.
    assert window_blocks(world, sid)["Agent"] == ["Claude", "Agents"]
    assert len(world.fakes.recorded("agent-panel")) == 1
    r = controller(world)
    assert r.stdout == f"Controller already open in Rex session {sid}; switched to it.\n"
    assert len(world.fakes.recorded("claude")) == 2


def test_controller_resumes_in_new_agent_window_when_it_closed(world):
    off = {"AGENT_SESSION_PANEL": "0"}
    sid = controller_sid_from(controller(world, extra_env=off))
    uuid = conversation_file(world).read_text().strip()
    close_claude(world, sid)
    assert "Agent" not in window_blocks(world, sid)  # its only block closed, so the window did too

    r = controller(world)
    assert r.stdout == f"Controller wasn't running; resumed conversation {uuid}.\n"
    assert len(world.server.sessions()) == 1
    assert claude_run(world, 2)["argv"][5:] == ["--resume", uuid]
    blocks = window_blocks(world, sid)
    assert blocks["Agent"] == ["Claude", "Agents"]  # the new Agent window gets the panel back
    assert "Shell" in blocks
    assert world.fakes.wait_recorded("agent-panel", 1)


def test_controller_fresh_flag_starts_new_conversation(world):
    sid = controller_sid_from(controller(world))
    old = conversation_file(world).read_text().strip()
    close_claude(world, sid)

    r = controller(world, "--fresh")
    argv = claude_run(world, 2)["argv"]
    assert "--resume" not in argv
    new = argv[argv.index("--session-id") + 1]
    assert r.stdout == f"Controller wasn't running; started a new conversation {new}.\n"
    assert UUID.match(new) and new != old
    assert argv[-1].startswith("You are the controller for parallel agent sessions on this repo.")
    assert conversation_file(world).read_text() == new + "\n"
    assert len(world.server.sessions()) == 1


def test_controller_fresh_flag_ignored_when_open(world):
    sid = controller_sid_from(controller(world))
    r = controller(world, "--fresh")
    assert r.stdout == f"Controller already open in Rex session {sid}; switched to it.\n"
    assert r.stderr == "warning: controller is already open; ignored: --fresh\n"
    # The first Claude records itself a moment after it starts: wait for it, then give a second one (which
    # --fresh must not start) as long to show up.
    assert len(world.fakes.wait_recorded("claude", 1)) == 1
    assert len(world.fakes.wait_recorded("claude", 2, timeout=1.5)) == 1


def test_controller_refuses_invalid_saved_conversation_id(world):
    sid = controller_sid_from(controller(world))
    close_claude(world, sid)
    conversation_file(world).write_text("../x\n")
    r = world.session("controller")
    assert (r.returncode, r.stdout, r.stderr) == (
        1, "", "agent-session: saved controller conversation id is invalid; use --fresh\n")
    assert len(world.fakes.recorded("claude")) == 1


def test_controller_does_not_resume_into_renamed_session(world):
    """A Claude-less session found by the recorded ID but renamed since (reused for other work) is
    left untouched: a new controller session opens, with a new conversation."""
    sid = controller_sid_from(controller(world))
    close_claude(world, sid)
    r = world.server.rex("do", "-s", sid, "-e", 'rex.session.set_label{label="other-work"}')
    assert r.returncode == 0, r.stderr
    before = json.dumps(world.server.view(sid), sort_keys=True)

    r = controller(world)
    new_sid = controller_sid_from(r)
    assert new_sid != sid
    assert world.sid_of("proj-controller") == new_sid
    assert world.sid_of("other-work") == sid
    assert json.dumps(world.server.view(sid), sort_keys=True) == before  # gained no block
    argv = claude_run(world, 2)["argv"]
    assert "--session-id" in argv and "--resume" not in argv
    assert (world.state / "agent-session" / "proj" / "controller-rex-id").read_text() == new_sid + "\n"


def test_controller_resumes_when_the_user_added_a_pane(world):
    """Ruling B: only a block labelled Claude counts as a live controller Claude. An extra pane the user
    split into the Agent window doesn't, so with Claude gone `controller` resumes."""
    sid = controller_sid_from(controller(world))
    uuid = conversation_file(world).read_text().strip()
    bid = claude_block(world, sid)
    code = ('assert(rex.call("session.new_split", { session_id = "%s", anchor_id = "%s", direction = "vertical", '
            'side = "after", focus = false, layout = { block = { flavor = "com.superlogical.terminal.shell", '
            'options = { command = { "/bin/sleep", "600" } } } } }))' % (sid, bid))
    r = world.server.rex("do", "-s", sid, "-e", code)
    assert r.returncode == 0, r.stderr
    close_claude(world, sid)
    assert sorted(window_blocks(world, sid)["Agent"]) == ["Agents", "shell"]  # the user's pane stays

    r = controller(world)
    assert r.stdout == f"Controller wasn't running; resumed conversation {uuid}.\n"
    assert claude_run(world, 2)["argv"][5:] == ["--resume", uuid]
    assert "Claude" in window_blocks(world, sid)["Agent"]


def test_controller_without_saved_conversation_starts_one_in_the_open_session(world):
    sid = controller_sid_from(controller(world))
    close_claude(world, sid)
    conversation_file(world).unlink()

    r = controller(world)
    argv = claude_run(world, 2)["argv"]
    assert "--resume" not in argv
    new = argv[argv.index("--session-id") + 1]
    assert r.stdout == f"Controller wasn't running; started a new conversation {new}.\n"
    assert conversation_file(world).read_text() == new + "\n"
    assert len(world.server.sessions()) == 1
