"""The band between the table and the harbor, and its Your turn box: what waits on the user, on a controller's
panel only. Pure renderers, then the app with a fixed snapshot (no Rex, no transcripts)."""
import asyncio
from datetime import datetime, timezone
from pathlib import Path

from agent_panel.app import MIN_HARBOR_ROWS, AgentPanelApp
from agent_panel.band import (MORE_HINT, YOUR_TURN_CAP, band_rows, render_your_turn, your_turn_items,
                              your_turn_min_rows, your_turn_rows)
from agent_panel.session import Snapshot
from tests.test_app import OneSnapshot
from tests.helpers import polled
from tests.test_tree import ag

NOW = 1_796_668_800.0  # 2026-12-07T18:40:00Z


def iso(seconds_ago: float) -> str:
    return datetime.fromtimestamp(NOW - seconds_ago, timezone.utc).isoformat().replace("+00:00", "Z")


def ask(n: int, line: str, seconds_ago: float | None) -> dict:
    return {"id": f"t{n}", "line": line, "added_at": None if seconds_ago is None else iso(seconds_ago)}


def blocked(name: str, msg: str | None, seconds_ago: float, kind="question", **kw):
    kw.setdefault("ship", name)
    return ag(f"{name}/main", None, 0, name, status="blocked", blocked_kind=kind, blocked_msg=msg,
              blocked_at=iso(seconds_ago), **kw)


def snap(agents=(), todo=(), controller=True):
    return Snapshot("abcdef12", list(agents), 0, None, controller=controller, todo=tuple(todo) if todo is not None
                    else None)


# ---- the items ----

def test_items_merge_blocked_ships_and_asks_oldest_first():
    s = snap([ag("main", None, 0, "main"), blocked("a2", "Which branch?", 300),
              ag("a1/main", None, 0, "a1", ship="a1", status="idle")],
             [ask(1, "approve merge: a1", 600), ask(2, "answer: which port?", 60)])
    items = your_turn_items(s, NOW)
    assert [(i.mark, i.text) for i in items] == [("▸", "approve merge: a1"), ("⚑", "answer a2: Which branch?"),
                                                 ("▸", "answer: which port?")]
    assert [round(i.age) for i in items] == [600, 300, 60]


def test_the_controllers_own_block_and_subagents_are_not_items():
    s = snap([blocked("main", "own question", 10, ship=""),  # the flagship: its pane is beside the panel
              blocked("ctl", "also own", 10, controller=True),
              ag("a1/x", "a1/main", 1, "sub", ship="a1", status="blocked")])
    assert your_turn_items(s, NOW) == []


def test_a_blocked_ship_without_a_question_says_its_kind_and_an_unknown_age_goes_last():
    s = snap([blocked("a3", None, 30, kind="permission")], [ask(1, "undated", None)])
    items = your_turn_items(s, NOW)
    assert [(i.text, i.age) for i in items] == [("answer a3: permission", 30.0), ("undated", None)]


def test_no_list_still_shows_blocked_ships():
    s = snap([blocked("a2", "q", 5)], todo=None)
    assert [i.text for i in your_turn_items(s, NOW)] == ["answer a2: q"]


# ---- the box ----

def test_rows_title_items_and_right_aligned_ages():
    items = your_turn_items(snap(todo=[ask(1, "approve merge: x", 4 * 60), ask(2, "answer: y", 2 * 3600)]), NOW)
    out = render_your_turn(items, 40, 3).plain.split("\n")
    assert out[0].startswith(" ⚑ YOUR TURN · 2 waiting") and len(out[0]) == 40  # the banner: something waits
    assert out[1] == "▸ answer: y" + " " * (40 - len("▸ answer: y") - 2) + "2h"
    assert out[2].startswith("▸ approve merge: x") and out[2].endswith(" 4m") and len(out[2]) == 40


def test_a_long_line_is_cut_and_keeps_its_age():
    items = your_turn_items(snap(todo=[ask(1, "x" * 80, 90)]), NOW)
    row = render_your_turn(items, 30, 2).plain.split("\n")[1]
    assert len(row) == 30 and row.endswith("… 1m")


def test_empty():
    out = render_your_turn([], 40, 2)
    assert out.plain.split("\n")[1] == "nothing waits on you"
    assert any(str(s.style) == "dim" and out.plain[s.start:s.end] == "nothing waits on you" for s in out.spans)


def test_more_items_than_rows_shows_the_oldest_and_a_more_line():
    items = your_turn_items(snap(todo=[ask(i, f"item {i}", 1000 - i) for i in range(1, 9)]), NOW)
    out = render_your_turn(items, 50, 4).plain.split("\n")
    assert len(out) == 4
    assert out[1].startswith("▸ item 1") and out[2].startswith("▸ item 2")
    assert out[3] == f"+6 more{MORE_HINT}"


def test_the_flag_is_red():
    out = render_your_turn(your_turn_items(snap([blocked("a2", "q", 5)]), NOW), 30, 2)
    assert any(out.plain[s.start:s.end] == "⚑" and "red" in str(s.style) for s in out.spans)


def test_row_counts():
    assert your_turn_rows(0) == 2 and your_turn_min_rows(0) == 2  # title and the empty line
    assert your_turn_rows(1) == 2 and your_turn_min_rows(1) == 2
    assert your_turn_rows(4) == 5 and your_turn_min_rows(4) == 3  # title and 2 items
    assert your_turn_rows(50) == 1 + YOUR_TURN_CAP


def test_the_budget():
    # 40 rows, header 1, table 10: 29 left, the harbor keeps 8, so up to 21 for the band.
    assert band_rows(40, 10, want=5, minimum=3) == 5
    assert band_rows(40, 10, want=30, minimum=3) == 21
    assert band_rows(1 + 10 + MIN_HARBOR_ROWS + 3, 10, want=5, minimum=3) == 3
    assert band_rows(1 + 10 + 2, 10, want=5, minimum=3) == 0  # below its minimum: hidden
    assert band_rows(0, 0, want=5, minimum=3) == 0  # before layout


# ---- the app ----

def read_app(app):
    band, turn, harbor, tree = (app.query_one(q) for q in ("#band", "#yourturn", "#harbor", "#tree"))
    return {"band": band.display, "band_h": band.size.height, "turn": str(turn.content),
            "harbor": harbor.display, "harbor_h": harbor.size.height, "tree": str(tree.content),
            "upnext": app.query_one("#upnext").display, "log": app.query_one("#log").display,
            "turn_w": turn.size.width, "width": app.size.width}


def run_app(s, size):
    return sweep_app(s, size[0], [size[1]])[0]


def sweep_app(s, width, heights):
    """read_app at each height in turn: one app, resized to each and polled again there."""
    async def go():
        app = AgentPanelApp(OneSnapshot(s), Path("/proj/demo"))
        async with app.run_test(size=(width, heights[0])) as pilot:
            out = []
            for h in heights:
                await pilot.resize_terminal(width, h)
                await polled(pilot)
                out.append(read_app(app))
            return out
    return asyncio.run(go())


def test_a_controller_with_an_empty_fleet_shows_your_turn():
    out = run_app(snap([ag("main", None, 0, "main", status="idle")], [ask(1, "approve merge: x", 60)]), (80, 24))
    assert out["band"] and out["turn"].split("\n")[1].startswith("▸ approve merge: x")
    assert out["turn_w"] == out["width"]  # no log yet: Your turn takes the full width
    assert not out["log"] and not out["upnext"]
    assert out["band_h"] == 2
    assert out["harbor"] and out["harbor_h"] == 24 - 1 - 1 - 2  # header, the table's one row, the band


def test_an_agents_panel_has_no_band():
    out = run_app(snap([ag("main", None, 0, "main")], todo=None, controller=False), (80, 24))
    assert not out["band"] and out["harbor_h"] == 24 - 1 - 1


def test_a_pane_too_short_for_both_gives_the_band_its_rows_and_hides_the_harbor():
    out = run_app(snap([ag("main", None, 0, "main")], [ask(1, "x", 5), ask(2, "y", 4)]), (80, 1 + 1 + MIN_HARBOR_ROWS + 2))
    assert out["band"] and out["band_h"] == 3 and not out["harbor"]


def test_second_lines_give_way_before_the_band_hides():
    ships = [blocked(f"s{i}", "a question", 60) for i in range(3)]  # each with a second line
    agents = [ag("main", None, 0, "main", status="idle"), *ships]
    # 4 rows and 3 second lines; the band wants 4 (title and 3 items) and needs 3.
    height = 1 + 4 + MIN_HARBOR_ROWS + 3
    out = run_app(snap(agents, []), (80, height))
    assert out["band"] and out["band_h"] == 3
    assert "↳" not in out["tree"]
    assert out["harbor_h"] == MIN_HARBOR_ROWS
    roomy = run_app(snap(agents, []), (80, height + 3 + 1))
    assert roomy["tree"].count("↳") == 3 and roomy["band_h"] == 4


def test_a_question_over_several_lines_keeps_to_one_row():
    items = your_turn_items(snap([blocked("a2", "Which branch?\nmain or\tdev", 5)]), NOW)
    assert items[0].text == "answer a2: Which branch? main or dev"
    assert len(render_your_turn(items, 40, 2).plain.split("\n")) == 2


def test_up_next_has_its_place_directly_above_the_band():
    async def go():
        app = AgentPanelApp(OneSnapshot(snap([ag("main", None, 0, "main")])), Path("/proj/demo"))
        async with app.run_test(size=(80, 24)) as pilot:
            await polled(pilot)
            ids = [w.id for w in app.screen.children]
            return ids, app.query_one("#upnext").display, str(app.query_one("#upnext").content)
    ids, shown, text = asyncio.run(go())
    assert ids == ["header", "tree", "upnext", "band", "harbor"]
    assert not shown and text == ""  # no placeholder until the queue build fills it


# ---- review round 1 ----

def test_a_very_long_question_renders_fast_and_cuts_by_cells():
    import time as t
    from agent_panel.tree import cut
    items = your_turn_items(snap([blocked("a2", "x" * 100_000, 5)]), NOW)
    start = t.perf_counter()
    for _ in range(10):
        row = render_your_turn(items, 80, 2).plain.split("\n")[1]
    assert t.perf_counter() - start < 0.2
    assert len(row) == 80 and row.endswith("… 5s")
    assert cut("港口港口", 5) == "港口…"  # wide characters: 4 cells, then the ellipsis
    assert cut("港口港口", 4).endswith("…") and len(cut("港口港口", 4)) <= 3
    assert cut("short", 10) == "short"


def test_a_list_never_read_is_not_empty():
    out = render_your_turn(your_turn_items(snap(todo=None), NOW), 40, 2, read=False)
    assert out.plain.split("\n")[1] == "todo list not read"
    assert render_your_turn([], 40, 2).plain.split("\n")[1] == "nothing waits on you"
    shown = render_your_turn(your_turn_items(snap([blocked("a2", "q", 5)], todo=None), NOW), 60, 2, read=False)
    assert shown.plain.split("\n")[0].startswith(" ⚑ YOUR TURN · 1 waiting · todo list not read")
    assert shown.plain.split("\n")[1].startswith("⚑ answer a2: q")


def test_the_app_says_when_the_list_was_never_read():
    out = run_app(snap([ag("main", None, 0, "main")], todo=None), (80, 24))
    assert out["band"] and out["turn"].split("\n")[1] == "todo list not read"


def test_when_the_harbor_cant_have_its_rows_the_band_gets_what_is_left():
    assert band_rows(1 + 2 + 5, 2, want=4, minimum=3) == 4  # 5 rows: no harbor anyway
    assert band_rows(1 + 2 + 2, 2, want=4, minimum=3) == 0  # below the band's minimum too
    assert band_rows(1 + 2 + MIN_HARBOR_ROWS + 1, 2, want=4, minimum=3) == 4  # no room for both: the band, no harbor
    assert band_rows(1 + 2 + MIN_HARBOR_ROWS + 3, 2, want=4, minimum=3) == 3  # both: the harbor keeps its 8
    out = run_app(snap([ag("main", None, 0, "main")], [ask(1, "x", 5), ask(2, "y", 4)]), (80, 1 + 1 + 5))
    assert out["band"] and out["band_h"] == 3 and not out["harbor"]


def test_an_empty_your_turn_never_costs_the_table_its_second_lines(monkeypatch):
    import agent_panel.app as app_mod
    caps = []
    real = app_mod.render_tree
    monkeypatch.setattr(app_mod, "render_tree", lambda *a, **k: caps.append(k.get("max_lines")) or real(*a, **k))
    ships = [blocked(f"s{i}", "a question", 60, controller=True) for i in range(3)]  # not items: controller rows
    height = 12
    run_app(snap([ag("main", None, 0, "main", status="idle"), *ships], []), (80, height))
    assert caps and set(caps) == {app_mod.tree_max_lines(height)}


def test_the_table_is_drawn_once_per_paint_and_items_are_worked_out_per_poll(monkeypatch):
    import agent_panel.app as app_mod
    import agent_panel.tree as tree_mod
    renders, works, polls = [], [], []
    real_render, real_items = app_mod.render_tree, app_mod.your_turn_items
    monkeypatch.setattr(app_mod, "render_tree", lambda *a, **k: renders.append(1) or real_render(*a, **k))
    monkeypatch.setattr(app_mod, "your_turn_items", lambda *a, **k: works.append(1) or real_items(*a, **k))
    paints = []
    real_paint = app_mod.AgentPanelApp.paint
    monkeypatch.setattr(app_mod.AgentPanelApp, "paint", lambda self: paints.append(1) or real_paint(self))
    ships = [blocked(f"s{i}", "a question", 60) for i in range(3)]  # items, each with a second line
    s = snap([ag("main", None, 0, "main", status="idle"), *ships], [])

    class Counting(OneSnapshot):
        def poll(self, now=None):
            polls.append(1)
            return super().poll(now)

    async def go():
        app = AgentPanelApp(Counting(s), Path("/proj/demo"))
        async with app.run_test(size=(80, 1 + 4 + MIN_HARBOR_ROWS + 3)) as pilot:  # second lines must go
            await pilot.pause(1.2)
            return str(app.query_one("#tree").content), app.query_one("#band").display
    tree, band = asyncio.run(go())
    assert band and "↳" not in tree
    assert len(renders) == len(paints)  # one table render per paint
    assert 0 < len(works) <= len(polls) < len(paints)  # items per poll, not per frame


def test_no_height_shows_the_band_and_the_next_one_up_hides_it():
    for minimum, want in ((2, 2), (3, 3), (3, 7)):
        shown = [band_rows(h, 2, want, minimum) > 0 for h in range(0, 40)]
        first = shown.index(True)
        assert all(shown[first:]), (minimum, want, shown)
    heights = range(1 + 1 + 2, 1 + 1 + MIN_HARBOR_ROWS + 6)
    states = sweep_app(snap([ag("main", None, 0, "main")], [ask(1, "x", 5), ask(2, "y", 4)]), 80, heights)
    seen = [o["band"] for o in states]
    assert all(seen[seen.index(True):]), seen
    for o in states:  # the harbor shows only with its 8 rows, beside a band that has its minimum
        assert not o["harbor"] or o["harbor_h"] >= MIN_HARBOR_ROWS


def test_the_more_line_drops_the_command_for_another_repos_ship():
    local = [ask(i, f"item {i}", 1000 - i) for i in range(1, 9)]
    items = your_turn_items(snap(todo=local), NOW)
    assert render_your_turn(items, 50, 3).plain.split("\n")[2] == f"+7 more{MORE_HINT}"
    other = your_turn_items(snap([blocked("other:wt1", "q", 1, other_repo=True)], todo=local), NOW)
    assert render_your_turn(other, 50, 3).plain.split("\n")[2] == "+8 more"
    colon = your_turn_items(snap([blocked("odd:name", "q", 1)], todo=local), NOW)  # a `:` alone means nothing
    assert render_your_turn(colon, 50, 3).plain.split("\n")[2] == f"+8 more{MORE_HINT}"
    shown_other = your_turn_items(snap([blocked("other:wt1", "q", 5000, other_repo=True)], todo=local), NOW)
    assert render_your_turn(shown_other, 50, 3).plain.split("\n")[2] == f"+8 more{MORE_HINT}"


def test_table_rows_counts_what_render_tree_keeps_without_second_lines():
    from agent_panel.tree import render_tree, table_rows
    sets = [[ag("main", None, 0, "main")],
            [ag("main", None, 0, "main", advisor_calls=2), blocked("a1", "q", 5), ag("a1/x", "a1/main", 1, "sub", ship="a1")],
            [blocked("a1", "q", 5)]]
    for agents in sets:
        assert table_rows(agents) == len(render_tree(agents, 80, 0, None, now=NOW, max_lines=0).plain.split("\n"))


# ---- final round: Nate's band rule (2026-12-07) ----

def test_an_empty_box_never_hides_the_harbor():
    H = MIN_HARBOR_ROWS
    # Rows left below the table: under H the harbor can't show, so an empty box takes them (up to its want).
    assert band_rows(1 + 2 + H - 1, 2, want=2, minimum=2, empty=True) == 2
    # From H up to H + its minimum - 1: the harbor keeps its 8 and the empty box hides.
    for left in range(H, H + 2):
        assert band_rows(1 + 2 + left, 2, want=2, minimum=2, empty=True) == 0, left
    # Room for both: both show.
    assert band_rows(1 + 2 + H + 2, 2, want=2, minimum=2, empty=True) == 2
    # With items the band wins over the harbor in the same range.
    for left in range(H, H + 3):
        assert band_rows(1 + 2 + left, 2, want=3, minimum=3) == 3, left


def test_the_edges_in_the_app_with_and_without_items():
    H = MIN_HARBOR_ROWS
    lefts = range(1, H + 5)
    empties = sweep_app(snap([ag("main", None, 0, "main")], []), 80, [1 + 1 + left for left in lefts])
    fulls = sweep_app(snap([ag("main", None, 0, "main")], [ask(1, "x", 5), ask(2, "y", 4)]), 80,
                      [1 + 1 + left for left in lefts])
    for left, empty, full in zip(lefts, empties, fulls):
        if H <= left < H + 2:  # the harbor fits alone: an empty box hides, a full one takes the rows
            assert not empty["band"] and empty["harbor_h"] == left, left
            assert full["band"] and not full["harbor"], left
        if left < H and left >= 2:  # no harbor anyway: both show their box
            assert empty["band"] and full["band"] == (left >= 3), left
        if left >= H + 3:  # room for everything
            assert empty["band"] and full["band"] and empty["harbor"] and full["harbor"], left


def test_a_stale_list_says_so_in_the_title():
    items = your_turn_items(snap(todo=[ask(1, "x", 5)]), NOW)
    title = render_your_turn(items, 50, 2, stale=True).plain.split("\n")[0]
    assert title.startswith(" ⚑ YOUR TURN · 1 waiting · stale")
    assert render_your_turn([], 50, 2, stale=True).plain.split("\n")[0].startswith("─ Your turn · stale ")
    assert render_your_turn(items, 50, 2).plain.split("\n")[0].startswith(" ⚑ YOUR TURN · 1 waiting ")


def test_the_app_marks_a_stale_list():
    s = Snapshot("abcdef12", [ag("main", None, 0, "main")], 0, None, controller=True,
                 todo=(ask(1, "x", 5),), todo_stale=True)
    out = run_app(s, (80, 24))
    assert out["turn"].split("\n")[0].startswith(" ⚑ YOUR TURN · 1 waiting · stale")


# ---- louder (Nate, 2026-12-07) ----

def styles_at(text, line_no):
    """[(substring, style)] of one line of a rendered Text."""
    lines = text.plain.split("\n")
    start = sum(len(l) + 1 for l in lines[:line_no])
    end = start + len(lines[line_no])
    return [(text.plain[max(s.start, start):min(s.end, end)], str(s.style)) for s in text.spans
            if s.start < end and s.end > start]


def test_a_banner_title_when_something_waits():
    from agent_panel.band import BANNER_STYLE
    items = your_turn_items(snap([blocked("a2", "q", 5)], [ask(1, "x", 60)]), NOW)
    out = render_your_turn(items, 40, 3)
    first = out.plain.split("\n")[0]
    assert first.startswith(" ⚑ YOUR TURN · 2 waiting") and len(first) == 40
    spans = styles_at(out, 0)
    assert spans and all(style == BANNER_STYLE for _, style in spans)
    assert "".join(s for s, _ in spans) == first  # the whole row is the bar
    assert "bold" in BANNER_STYLE and " on " in BANNER_STYLE


def test_the_banner_keeps_its_notes_and_counts_hidden_items_too():
    items = your_turn_items(snap(todo=[ask(i, f"i{i}", 100 - i) for i in range(1, 6)]), NOW)
    first = render_your_turn(items, 50, 3, stale=True).plain.split("\n")[0]
    assert first.startswith(" ⚑ YOUR TURN · 5 waiting · stale")
    one = your_turn_items(snap([blocked("a2", "q", 5)], todo=None), NOW)
    assert render_your_turn(one, 60, 2, read=False).plain.split("\n")[0].startswith(
        " ⚑ YOUR TURN · 1 waiting · todo list not read")


def test_an_empty_or_unread_box_keeps_the_calm_rule():
    for out in (render_your_turn([], 40, 2), render_your_turn([], 40, 2, read=False),
                render_your_turn([], 40, 2, stale=True)):
        first = out.plain.split("\n")[0]
        assert first.startswith("─ Your turn")
        assert not any(" on " in style for _, style in styles_at(out, 0))
    assert render_your_turn([], 40, 2, stale=True).plain.startswith("─ Your turn · stale ")


def test_items_are_bold_with_their_age_in_color():
    items = your_turn_items(snap([blocked("a2", "Which branch?", 2 * 3600)], [ask(1, "approve merge: x", 4 * 60)]), NOW)
    out = render_your_turn(items, 50, 3)
    old, new = styles_at(out, 1), styles_at(out, 2)
    assert ("⚑", "bold red") in old and ("▸", "bold yellow") in new
    assert any(s.strip() == "answer a2: Which branch?" and "bold" in st and "dim" not in st for s, st in old)
    assert any(s.strip() == "approve merge: x" and "bold" in st for s, st in new)
    assert ("2h", "bold red") in old  # past an hour: red
    assert ("4m", "yellow") in new


# ---- stale off-list worktrees (fleet queue Phase B, Task 17) ----

def test_a_stale_off_list_worktree_is_a_your_turn_item():
    from agent_panel.queuedata import UNREAD
    from agent_panel.upnext import stale_off_list
    from tests.upnexthelp import NOW as Q_NOW, flagship, ship, view
    old = datetime.fromtimestamp(Q_NOW - 6 * 86400, timezone.utc).isoformat()
    agents = [flagship(), ship("deps-gems", "idle", last_entry_at=old)]
    s = Snapshot("1a2b3c4d5e", agents, 0, None, controller=True, queue=view(items=()), todo=())
    stale = stale_off_list(s.queue, s.agents, Q_NOW)
    assert stale == [("deps-gems", 6 * 86400.0)]
    items = your_turn_items(s, Q_NOW, stale)
    assert [i.text for i in items][-1] == "review & delete: deps-gems (idle 6d)"
    assert items[-1].mark == "▸" and items[-1].age is None  # no age column: "6d" is in the text
    assert stale_off_list(None, agents, Q_NOW) == [] and stale_off_list(UNREAD, agents, Q_NOW) == []


def test_a_stale_item_sorts_after_the_dated_ones():
    s = snap([blocked("a1", "q?", 60)], [ask(1, "approve merge: x", 30)])
    items = your_turn_items(s, NOW, [("deps-gems", 7 * 86400.0)])
    assert [i.text for i in items] == ["answer a1: q?", "approve merge: x", "review & delete: deps-gems (idle 7d)"]


def test_the_app_puts_stale_worktrees_in_your_turn():
    from tests.upnexthelp import flagship, ship, view
    import time as t
    old = datetime.fromtimestamp(t.time() - 6 * 86400, timezone.utc).isoformat()
    s = Snapshot("abcdef12", [flagship(), ship("deps-gems", "idle", last_entry_at=old)], 0, None, controller=True,
                 todo=(), queue=view(items=()))
    out = run_app(s, (100, 40))
    assert "review & delete: deps-gems (idle 6d)" in out["turn"]


def test_wide_second_lines_never_cost_the_harbor_its_rows():
    """Tabs and setup values give every ship a second line (__ships --wide). With Your turn empty, they are the
    table's to lose: at every height where the rows fit beside the harbor, the harbor keeps its MIN_HARBOR_ROWS and
    an empty box shows only in rows the harbor doesn't need; second lines show only where there is room left."""
    tabs = {"tests": {"running": True, "exit": None}, "server": {"exit": None, "ports": [3001]}}
    ships = [ag(f"s{i}/main", None, 0, f"s{i}", ship=f"s{i}", status="idle", tabs=tabs, values=(("port", "3001"),))
             for i in range(5)]
    agents = [ag("main", None, 0, "main", status="idle"), *ships]
    rows = len(agents)
    heights = range(1 + rows + MIN_HARBOR_ROWS, 1 + rows + MIN_HARBOR_ROWS + 7)
    for height, out in zip(heights, sweep_app(snap(agents, []), 80, heights)):
        assert out["harbor"] and out["harbor_h"] >= MIN_HARBOR_ROWS, (height, out["harbor_h"])
        assert out["tree"].count("\n") + 1 + out["harbor_h"] + out["band_h"] * out["band"] + 1 <= height
    assert "↳" in out["tree"]  # at the tallest, the second lines have room


def test_second_lines_never_cost_an_agents_panel_its_harbor():
    """An agent's panel has no band: its harbor keeps its rows ahead of the table's second lines too."""
    ships = [blocked(f"s{i}", "a question", 60) for i in range(5)]
    agents = [ag("main", None, 0, "main", status="idle"), *ships]
    for height in (15, 17, 19):
        out = run_app(snap(agents, None, controller=False), (80, height))
        assert out["harbor"] and out["harbor_h"] >= MIN_HARBOR_ROWS, (height, out["harbor_h"])
