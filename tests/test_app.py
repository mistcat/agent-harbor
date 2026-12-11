import json
import asyncio
from pathlib import Path

from agent_panel.app import AgentPanelApp
from agent_panel.session import Watcher
from tests.helpers import agent_call, assistant, polled, write_jsonl
from tests.test_session import add_sub, make_session


def run(coro):
    return asyncio.run(coro)


def test_app_waiting_message():
    async def go():
        app = AgentPanelApp(None, Path("/some/dir"))
        async with app.run_test(size=(50, 20)) as pilot:
            await pilot.pause()
            assert "waiting for a Claude session in /some/dir" in str(app.query_one("#tree").content)
    run(go())


def test_app_renders_fixture_session(tmp_path):
    make_session(tmp_path, "abcdef123456", main_blocks=[agent_call("toolu_1", "audit TUIs")])
    add_sub(tmp_path, "abcdef123456", "a1", "toolu_1", desc="audit TUIs")

    async def go():
        app = AgentPanelApp(Watcher(tmp_path), Path("/proj/demo"))
        async with app.run_test(size=(60, 20)) as pilot:
            await pilot.pause(0.7)
            text = str(app.query_one("#tree").content)
            assert "audit TUIs" in text and "opus 5.5" in text
            assert str(app.query_one("#header").content) == "agent-panel · abcdef12 · demo"
    run(go())


def test_app_survives_resize(tmp_path):
    make_session(tmp_path, "s1")
    add_sub(tmp_path, "s1", "a1", desc="x" * 100)

    async def go():
        app = AgentPanelApp(Watcher(tmp_path), Path("/proj/demo"))
        async with app.run_test(size=(80, 30)) as pilot:
            await pilot.pause(0.6)
            await pilot.resize_terminal(30, 6)
            await pilot.pause(0.6)
            assert app.is_running
    run(go())


def test_app_picks_up_session_appearing_later(tmp_path):
    w = Watcher(tmp_path)

    async def go():
        app = AgentPanelApp(w, Path("/proj/demo"))
        async with app.run_test(size=(60, 20)) as pilot:
            await pilot.pause(0.6)
            assert "waiting for a Claude session" in str(app.query_one("#tree").content)
            make_session(tmp_path, "late")
            await pilot.pause(1.2)
            assert "opus 5.5" in str(app.query_one("#tree").content)
    run(go())


def test_app_survives_odd_shaped_entries(tmp_path):
    """Valid JSON in shapes the reader doesn't expect must not kill the poll timer."""
    make_session(tmp_path, "s1", main_blocks=[agent_call("toolu_1", "audit TUIs")])
    add_sub(tmp_path, "s1", "a1", "toolu_1", desc="audit TUIs")
    main = tmp_path / "s1.jsonl"
    sub_dir = tmp_path / "s1" / "subagents"

    async def go():
        app = AgentPanelApp(Watcher(tmp_path), Path("/proj/demo"))
        async with app.run_test(size=(60, 20)) as pilot:
            await pilot.pause(0.7)
            odd = [
                {"type": "assistant", "message": "not an object"},
                {"type": "assistant", "message": {"id": "x", "usage": None, "content": "text"}},
                {"type": "assistant", "message": {"id": "y", "usage": {"input_tokens": "lots"}, "content": [None, 3]}},
                [1, 2, 3],
                "just a string",
            ]
            with open(main, "a") as f:
                for e in odd:
                    f.write(json.dumps(e) + "\n")
            (sub_dir / "agent-a1.meta.json").write_text(json.dumps([1, 2]))
            await pilot.pause(1.2)
            assert app.is_running
            text = str(app.query_one("#tree").content)
            # Main keeps its burn; the subagent with garbage meta stays listed, falling back to its id.
            assert "main" in text and "a1" in text
    run(go())


def test_app_says_a_pinned_session_was_not_found(tmp_path):
    make_session(tmp_path, "other")

    async def go():
        app = AgentPanelApp(Watcher(tmp_path, pinned="nope1234"), Path("/proj/demo"), pinned="nope1234")
        async with app.run_test(size=(80, 20)) as pilot:
            await pilot.pause(0.6)
            text = str(app.query_one("#tree").content)
            assert "nope1234" in text and "waiting for a Claude session" not in text
    run(go())


def test_app_header_updates_only_when_it_changes(tmp_path):
    make_session(tmp_path, "abcdef123456")

    async def go():
        app = AgentPanelApp(Watcher(tmp_path), Path("/proj/demo"))
        async with app.run_test(size=(60, 20)) as pilot:
            await pilot.pause(0.6)
            header = app.query_one("#header")
            calls = []
            orig = header.update
            header.update = lambda *a, **k: (calls.append(a), orig(*a, **k))
            await pilot.pause(1.2)
            assert calls == []
    run(go())


class OneSnapshot:
    """A watcher that always returns the same snapshot."""
    def __init__(self, snap):
        self.snap = snap

    def poll(self, now=None):
        return self.snap


def test_header_without_a_session_id_leaves_that_segment_out():
    """A flagship Rex lists before its Claude wrote a transcript has no session id yet (Task 4)."""
    from agent_panel.session import Snapshot
    from tests.test_tree import ag
    snap = Snapshot("", [ag("main", None, 0, "main", model="?", status="blocked", has_transcript=False,
                            blocked_kind="permission")], 0, None)

    async def go():
        app = AgentPanelApp(OneSnapshot(snap), Path("/proj/demo"))
        async with app.run_test(size=(60, 20)) as pilot:
            await pilot.pause(0.7)
            assert str(app.query_one("#header").content) == "agent-panel · demo"
    run(go())


def test_header_marks_stale_and_missing_rex():
    from agent_panel.session import Snapshot
    from tests.test_tree import ag

    def snap(age, expected):
        return Snapshot("abcdef123456", [ag("main", None, 0, "main")], 0, None, rex_age=age, rex_expected=expected)

    async def header(s):
        app = AgentPanelApp(OneSnapshot(s), Path("/proj/demo"))
        async with app.run_test(size=(60, 20)) as pilot:
            await pilot.pause(0.7)
            return str(app.query_one("#header").content)

    base = "agent-panel · abcdef12 · demo"
    assert run(header(snap(40.0, True))) == base + " · rex stale 40s"
    assert run(header(snap(None, True))) == base + " · no rex"
    assert run(header(snap(61.0, True))) == base + " · no rex"
    assert run(header(snap(3.0, True))) == base
    assert run(header(snap(15.0, True))) == base
    assert run(header(snap(None, False))) == base
    assert run(header(snap(40.0, False))) == base + " · rex stale 40s"

    from agent_panel.app import rex_mark
    from agent_panel.session import Snapshot as S
    assert rex_mark(S("x", [], 0, None, rex_age=20.0, rex_expected=True, rex_fresh_s=24.0)) == ""
    assert rex_mark(S("x", [], 0, None, rex_age=25.0, rex_expected=True, rex_fresh_s=24.0)) == " · rex stale 25s"


def test_tree_line_budget_is_unlimited_before_layout():
    """Before layout the app's size is 0: that is "unknown", not "no room" (second lines would all be dropped)."""
    from agent_panel.app import TREE_MAX_FRAC, tree_max_lines
    assert tree_max_lines(0) is None
    assert tree_max_lines(30) == int(30 * TREE_MAX_FRAC)


# ---- Up next (fleet queue Phase B, Task 15): a full-width row above the band, on a controller's panel ----

def read_panel(app):
    q = app.query_one
    return {"upnext": q("#upnext").display, "upnext_h": q("#upnext").size.height,
            "upnext_y": q("#upnext").region.y, "band": q("#band").display, "band_h": q("#band").size.height,
            "band_y": q("#band").region.y, "text": str(q("#upnext").content), "tree": str(q("#tree").content),
            "tree_h": q("#tree").size.height, "turn": str(q("#yourturn").content),
            "harbor": q("#harbor").display, "harbor_h": q("#harbor").size.height}


def run_panel(snap, size):
    """read_panel once the app has polled its snapshot."""
    from agent_panel.queuedata import UpNextView  # noqa: F401  (the snapshot carries one)

    async def go():
        app = AgentPanelApp(OneSnapshot(snap), Path("/proj/demo"))
        async with app.run_test(size=size) as pilot:
            await polled(pilot)
            return read_panel(app)
    return run(go())


def sweep_panel(snap, width, heights, read=read_panel):
    """`read` at each height in turn: one app, resized to each and polled again there (as a fresh app at that size
    would paint on its first poll)."""
    async def go():
        app = AgentPanelApp(OneSnapshot(snap), Path("/proj/demo"))
        async with app.run_test(size=(width, heights[0])) as pilot:
            out = []
            for h in heights:
                await pilot.resize_terminal(width, h)
                await polled(pilot)
                out.append(read(app))
            return out
    return run(go())


def controller_snap(queue, todo=(), agents=None):
    from agent_panel.session import Snapshot
    from tests.test_tree import ag
    agents = agents if agents is not None else [ag("main", None, 0, "main", status="idle")]
    return Snapshot("abcdef12", agents, 0, None, controller=True, todo=tuple(todo), queue=queue)


def test_up_next_sits_above_the_band_on_a_controller():
    from tests.upnexthelp import item, view
    out = run_panel(controller_snap(view(items=(item("a-1", "A"),))), (100, 40))
    assert out["upnext"] and out["band"] and out["upnext_y"] + out["upnext_h"] == out["band_y"]
    rows = out["text"].split("\n")
    assert rows[0].startswith("─ Up next") and rows[1] == "1 a-1: A" and out["upnext_h"] == 2
    assert out["harbor_h"] == 40 - 1 - out["tree_h"] - out["band_h"] - out["upnext_h"]


def test_no_up_next_on_an_agent_panel_or_before_a_queue_read():
    from tests.upnexthelp import item, view
    s = controller_snap(view(items=(item("a-1", "A"),)))
    s.controller = False
    assert not run_panel(s, (100, 40))["upnext"]
    assert not run_panel(controller_snap(None), (100, 40))["upnext"]


def test_an_unread_queue_shows_up_next_with_every_ship_off_list():
    from agent_panel.queuedata import UNREAD
    from tests.upnexthelp import flagship, ship
    out = run_panel(controller_snap(UNREAD, agents=[flagship(), ship("api", "running"), ship("ui", "idle")]),
                    (100, 40))
    rows = out["text"].split("\n")
    assert out["upnext"] and rows[0].startswith("─ Up next · queue not read") and rows[-1].startswith("off-list: api")


def test_up_next_never_costs_the_harbor_the_table_or_the_band():
    """The band rule holds with Up next: it takes rows only from what Your turn's budget leaves, after Your turn's
    and the log's minimums; the table's lines, the harbor's display and the band's display are what they were."""
    from tests.test_tree import ag
    from tests.upnexthelp import item, view
    asks = [{"id": f"t{i}", "line": f"ask {i}", "added_at": None} for i in range(2)]
    ships = [ag(f"s{i}/main", None, 0, f"s{i}", status="idle", ship=f"s{i}", worktree=f"s{i}") for i in range(2)]
    agents = [ag("main", None, 0, "main", status="idle"), *ships]
    queue = view(items=tuple(item(f"feat-{n}", "T") for n in range(5)))
    heights = range(6, 30)
    for width in (80, 120):
        for todo in ((), asks):
            bares = sweep_panel(controller_snap(None, todo, agents), width, heights)
            with_qs = sweep_panel(controller_snap(queue, todo, agents), width, heights)
            for height, bare, with_q in zip(heights, bares, with_qs):
                key = (width, bool(todo), height)
                assert with_q["tree"] == bare["tree"], key
                assert with_q["harbor"] == bare["harbor"], key
                assert not with_q["harbor"] or with_q["harbor_h"] >= 8, key
                assert with_q["band"] == bare["band"], key
                assert not with_q["upnext"] or with_q["band"], key
                assert not with_q["upnext"] or with_q["upnext_h"] >= 2, key
                if bare["band"]:
                    assert with_q["turn"].count("\n") >= min(bare["turn"].count("\n"), 2), key


def test_cues_show_only_while_up_next_is_hidden():
    """Task 16: the header carries `coal: empty` only when Up next got no rows; with Up next shown its nudge says it."""
    from tests.upnexthelp import flagship, ship, view
    agents = [flagship(), ship("a1", "idle")]

    def header(app):
        q = app.query_one
        return str(q("#header").content), q("#upnext").display, q("#band").display, str(q("#upnext").content)
    snap = controller_snap(view(items=()), agents=agents)
    text, shown, _, body = sweep_panel(snap, 100, [40], header)[0]
    assert shown and "Up next is empty while 1 agent is idle" in body and "coal" not in text
    for text, shown, band, _ in sweep_panel(snap, 100, range(39, 5, -1), header):
        if not shown:
            break
    assert band and text.endswith(" · coal: empty")  # the band still shows: Up next alone gave way
