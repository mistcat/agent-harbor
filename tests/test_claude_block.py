"""Which block is Claude: the block labelled `Claude` in the window labelled `Agent`, else (sessions made
before the label) the first block in that window not labelled `Agents`. `peek` and `panel` both use that
rule (rexids.agent_block), so neither follows the window's focus. Private Rex server only.
"""
import time
from pathlib import Path

from tests.test_controller_resume import close_claude
from tests.test_outcomes import claude_run, controller, controller_sid_from, git, new, window_blocks
from tests.test_ships import ships


def focus(world, sid, block):
    code = f'return rex.call("session.focus_block", {{session_id = "{sid}", block_id = "{block}"}})'
    r = world.server.rex("do", "-s", sid, "-e", code)
    assert r.returncode == 0, r.stderr


def agent_window(world, sid):
    return next(w for w in world.server.view(sid)["windows"] if w["label"] == "Agent")


def labels_by_id(window):
    return {b["block_id"]: b.get("label") for layer in window.get("layers", []) for b in layer.get("blocks", [])}


def split_pairs(node, out):
    """(before block, after block) for every split whose two sides are single blocks."""
    split = (node or {}).get("split")
    if split:
        before, after = split.get("before") or {}, split.get("after") or {}
        if before.get("block_id") and after.get("block_id"):
            out.append((before["block_id"], after["block_id"]))
        split_pairs(before, out)
        split_pairs(after, out)
    return out


def test_new_labels_the_claude_block(world):
    new(world, "a1")
    sid = world.sid_of("proj-a1")
    assert sorted(window_blocks(world, sid)["Agent"]) == ["Agents", "Claude"]


def test_controller_and_solo_label_the_claude_block(world):
    sid = controller_sid_from(controller(world))
    assert sorted(window_blocks(world, sid)["Agent"]) == ["Agents", "Claude"]
    assert world.rexclaude("--solo").returncode == 0
    assert sorted(window_blocks(world, world.sid_of("proj-solo"))["Agent"]) == ["Agents", "Claude"]


def wait_marker(world, sid):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        r = world.server.rex("capture", "-s", sid, "-w", "Agent")
        if "FAKE-AGENT-MARKER claude" in r.stdout:
            return
        time.sleep(0.2)
    raise AssertionError("marker never reached the screen")


def test_peek_and_panel_ignore_focus_on_the_panel(world):
    new(world, "a1")
    sid = world.sid_of("proj-a1")
    claude = claude_run(world)["env"]["REX_BLOCK"]
    panel = world.fakes.wait_recorded("agent-panel", 1)[0]["env"]["REX_BLOCK"]
    wait_marker(world, sid)
    focus(world, sid, panel)  # the user clicks into the panel
    assert agent_window(world, sid)["focused_block_id"] == panel

    r = world.session("peek", "a1")
    assert r.returncode == 0, r.stderr
    assert "FAKE-AGENT-MARKER claude" in r.stdout and "agent-panel" not in r.stdout

    r = world.session("panel", "a1", "--restart")  # a plain `panel` would focus the open one (def-9)
    assert r.returncode == 0, r.stderr
    window = agent_window(world, sid)
    new_panel = next(b for b, label in labels_by_id(window).items() if label == "Agents" and b != panel)
    pairs = split_pairs(window["layers"][0].get("layout"), [])
    assert (claude, new_panel) in pairs, window


# --- the saved block ID (Task 9): <git dir>/agent-session-claude-block, written by new and controller ---

def block_file(checkout):
    return Path(git(checkout, "rev-parse", "--absolute-git-dir")) / "agent-session-claude-block"


def test_new_saves_the_claude_block_id(world):
    new(world, "a1")
    assert block_file(world.wt("a1")).read_text() == claude_run(world)["env"]["REX_BLOCK"] + "\n"


def test_controller_saves_the_claude_block_id(world):
    controller(world)
    assert block_file(world.repo).read_text() == claude_run(world)["env"]["REX_BLOCK"] + "\n"


def test_ships_finds_claude_after_its_block_is_renamed(world):
    """The user renamed Claude's block and split a pane in before it: the label rule alone would take that pane
    (its legacy fallback), the saved ID still finds Claude."""
    new(world, "a1")
    sid = world.sid_of("proj-a1")
    claude = claude_run(world)["env"]["REX_BLOCK"]
    world.fakes.wait_recorded("agent-panel", 1)
    code = (f'assert(rex.call("session.set_block_label", {{ session_id = "{sid}", block_id = "{claude}", label = "x" }})) '
            f'assert(rex.call("session.new_split", {{ session_id = "{sid}", anchor_id = "{claude}", '
            'direction = "horizontal", side = "before", focus = false, layout = { block = { '
            'flavor = "com.superlogical.terminal.shell", label = "notes", '
            'options = { command = { "/bin/sleep", "600" } } } } }))')
    r = world.server.rex("do", "-s", sid, "-e", code)
    assert r.returncode == 0, r.stderr
    assert sorted(window_blocks(world, sid)["Agent"]) == ["Agents", "notes", "x"]
    a1 = next(s for s in ships(world)["ships"] if s["name"] == "a1")
    assert a1["claude_block"] == claude
    block_file(world.wt("a1")).unlink()  # without it, the label rule's fallback is the new pane
    a1 = next(s for s in ships(world)["ships"] if s["name"] == "a1")
    assert a1["claude_block"] != claude


def test_controller_resume_saves_the_new_block(world):
    sid = controller_sid_from(controller(world))
    first = claude_run(world)["env"]["REX_BLOCK"]
    close_claude(world, sid)
    r = controller(world)
    assert r.returncode == 0, r.stderr
    second = claude_run(world, 2)["env"]["REX_BLOCK"]
    assert second != first
    assert block_file(world.repo).read_text() == second + "\n"


def test_solo_saves_no_block(world):
    assert world.rexclaude("--solo").returncode == 0
    assert not block_file(world.repo).exists()


def test_a_failed_block_save_only_warns(world):
    gitdir = block_file(world.repo).parent
    gitdir.chmod(0o555)
    try:
        r = world.session("controller")
    finally:
        gitdir.chmod(0o755)
    assert r.returncode == 0, r.stderr
    assert "couldn't save the Claude block ID" in r.stderr
