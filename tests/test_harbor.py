import asyncio
import re
from pathlib import Path

from agent_panel.app import AgentPanelApp
from agent_panel.boats import SPRITES, TIER_GALLEON, TIER_SLOOP, tier
from agent_panel.harbor import render_harbor
from agent_panel.sailing import Boat, footprint, layout, step
from agent_panel.session import Watcher
from tests.helpers import agent_call, polled
from tests.test_session import add_sub, make_session
from tests.test_tree import ag


def agents(n, burn=1000):
    return [ag("main", None, 0, "main", "opus 5.5", burn=burn)] + [ag(f"a{i}", "main", 1, f"t{i}", burn=burn) for i in range(1, n)]


def test_tier_thresholds():
    assert tier(0) == "rowboat"
    assert tier(TIER_SLOOP) == "sloop" == tier(50_000)
    assert tier(TIER_GALLEON) == "galleon" == tier(300_000)
    assert tier(TIER_SLOOP - 1) == "rowboat"


def test_sprites_are_rectangles_of_3_to_6_lines():
    assert set(SPRITES) == {"rowboat", "sloop", "galleon"} | {"main_rowboat", "main_sloop", "main_galleon"}
    for lines in SPRITES.values():
        assert 3 <= len(lines) <= 6 and len({len(l) for l in lines}) == 1


def test_galleon_is_one_tall_sail_no_wider_than_before():
    g = SPRITES["galleon"]
    assert len(g[0]) <= 9 and len(g) > len(SPRITES["sloop"]) and len(g[0]) >= len(SPRITES["sloop"][0])


def test_skull_is_one_cell_wide():
    from rich.cells import cell_len
    assert cell_len("☠") == 1
    from agent_panel.vessels import SKULL
    assert SKULL == "☠"


def test_main_stern_deck_is_clear_for_the_captain():
    from agent_panel.boats import STERN_W
    for t in ("rowboat", "sloop", "galleon"):
        lines = SPRITES["main_" + t]
        assert all(l[:STERN_W + 1].strip() == "" for l in lines[:-1])  # nothing above the stern hull
        assert len(lines[0]) == len(SPRITES[t][0]) + STERN_W + 1


def test_layout_gives_every_agent_a_boat_when_room():
    boats, over = layout(agents(3), 60, 10, {})
    assert set(boats) == {"main", "a1", "a2"} and over == 0
    assert len({(b.lane, round(b.x)) for b in boats.values()}) == 3


def test_upgrade_keeps_position():
    prev = {"a1": Boat("a1", 17.0, 0, 1, "rowboat")}
    boats, _ = layout([ag("main", None, 0, "main"), ag("a1", "main", 1, "t", burn=60_000)], 50, 10, prev)
    b = boats["a1"]
    assert (b.x, b.lane, b.tier) == (17.0, 0, "sloop")


def test_overflow_marker():
    ags = agents(25)
    boats, over = layout(ags, 50, 10, {})
    assert over > 0 and len(boats) + over == 25
    text = render_harbor(ags, boats, 50, 10, 0).plain
    assert re.search(r"\+\d+", text)


def test_render_fits_box():
    for w, h in [(50, 10), (30, 8), (80, 20), (12, 8)]:
        ags = agents(6, burn=600_000)
        boats, _ = layout(ags, w, h, {})
        lines = render_harbor(ags, boats, w, h, 3).plain.split("\n")
        assert len(lines) == h and all(len(l) <= w for l in lines)


def test_render_shows_each_tier_sprite():
    ags = [ag("main", None, 0, "main", burn=1), ag("a1", "main", 1, "t", burn=60_000), ag("a2", "main", 1, "t", burn=900_000)]
    boats, _ = layout(ags, 60, 10, {})
    plain = render_harbor(ags, boats, 60, 10, 0).plain
    assert "▲" in plain and "~" in plain


def test_harbor_hidden_under_8_rows(tmp_path):
    make_session(tmp_path, "s1")

    async def go(height):
        app = AgentPanelApp(Watcher(tmp_path), Path("/p/demo"))
        async with app.run_test(size=(50, height)) as pilot:
            await polled(pilot)
            return app.query_one("#harbor").display

    assert asyncio.run(go(24)) is True
    assert asyncio.run(go(8)) is False


def test_harbor_fills_its_box_exactly(tmp_path):
    # Regression: tree line count was off by one, so the harbor's waterline row was clipped.
    make_session(tmp_path, "s1", main_blocks=[agent_call("t1", "x")])
    add_sub(tmp_path, "s1", "a1", "t1")

    async def go():
        app = AgentPanelApp(Watcher(tmp_path), Path("/p/demo"))
        async with app.run_test(size=(50, 30)) as pilot:
            await polled(pilot)
            h = app.query_one("#harbor")
            return len(str(h.content).split("\n")), h.region.height

    lines, region = asyncio.run(go())
    assert lines == region


def test_first_boats_sit_on_the_waterline_lane():
    ags = agents(2)
    boats, _ = layout(ags, 50, 30, {})
    assert boats["main"].lane == 0 and boats["a1"].lane <= 1  # a child may sail one lane above its parent
    lines = render_harbor(ags, boats, 50, 30, 0).plain.split("\n")
    assert any("\\" in l for l in lines[-3:-1]) and set(lines[-1]) <= {"~", "║"}  # hull rests on the water (bob moves it a row); the pier's posts


# ---- Task 6: motion, wake, anchored zzz, frame rate ----
from agent_panel.app import fps_for
from agent_panel.sailing import step


def sailing(n_done=0):
    ags = [ag("main", None, 0, "main", "opus 5.5", burn=1, status="running")]
    ags += [ag(f"d{i}", "main", 1, "fin", burn=1, status="done") for i in range(n_done)]
    return ags


def test_running_boat_moves_done_boat_docks():
    ags = sailing(1)
    boats, _ = layout(ags, 60, 10, {})
    before = boats["main"].x
    step(boats, ags, 1.0, 60)
    assert boats["main"].x != before and "d0" not in boats


def test_boat_turns_at_edge():
    ags = sailing()
    boats, _ = layout(ags, 40, 10, {})
    w = len(SPRITES["main_rowboat"][0])
    boats["main"].x, boats["main"].direction = 36.0, 1
    step(boats, ags, 1.0, 40)
    assert boats["main"].direction == -1 and boats["main"].x <= 40 - w
    boats["main"].x = 0.5
    step(boats, ags, 1.0, 40)
    assert boats["main"].direction == 1 and boats["main"].x >= 0


def hull_line(boats, ags, frame=0, width=60):
    lines = render_harbor(ags, boats, width, 10, frame).plain.split("\n")
    return next(l for l in lines if "\\_" in l)


def test_wake_behind_moving_boat():
    ags = sailing()
    w = len(SPRITES["main_rowboat"][0])
    for direction in (1, -1):
        boats, _ = layout(ags, 60, 10, {})
        boats["main"].x, boats["main"].direction = 30.0, direction
        line = hull_line(boats, ags)
        x = line.index("\\_")
        behind = line[x - 3:x] if direction == 1 else line[x + w:x + w + 3]
        ahead = line[x + w:x + w + 3] if direction == 1 else line[x - 3:x]
        assert behind.strip() and not ahead.strip()


def test_no_wake_for_anchored_boat():
    done = [ag("d", None, 0, "x", burn=1, status="done", ship="other")]  # a plain boat, not the flagship
    boats, _ = layout(done, 60, 10, {})
    boats["d"].x = 30.0
    line = hull_line(boats, done)
    x = line.index("\\_")
    assert not line[x - 3:x].strip() and not line[x + 5:x + 8].strip()


def test_anchored_boat_shows_zzz():
    done = [ag("d", None, 0, "x", burn=1, status="done", ship="other")]  # a plain boat, not the flagship
    boats, _ = layout(done, 60, 10, {})
    assert "zzz" in render_harbor(done, boats, 60, 10, 0).plain
    run = sailing()
    boats, _ = layout(run, 60, 10, {})
    assert "zzz" not in render_harbor(run, boats, 60, 10, 0).plain


def test_anchored_boat_bobs():
    done = [ag("d", None, 0, "x", burn=1, status="done", ship="other")]  # a plain boat, not the flagship
    boats, _ = layout(done, 60, 10, {})
    assert render_harbor(done, boats, 60, 10, 0).plain != render_harbor(done, boats, 60, 10, 4).plain


def test_boats_stay_on_the_water_when_pane_grows():
    ags = agents(2)
    boats, _ = layout(ags, 50, 12, {})
    boats, _ = layout(ags, 50, 30, boats)
    lines = render_harbor(ags, boats, 50, 30, 0).plain.split("\n")
    assert any("\\" in l for l in lines[-3:-1])


def test_fps_for():
    assert fps_for(sailing()) == 10
    assert fps_for([ag("d", None, 0, "x", status="done"), ag("i", None, 0, "x", status="idle")]) == 2


# ---- Task 8: flotillas ----
from agent_panel.lanes import SLOT_W, WALL


def fleet(child_status="running", parent_status="running"):
    return [ag("main", None, 0, "main", "opus 5.5", burn=1, status=parent_status),
            ag("a1", "main", 1, "kid", burn=1, status=child_status)]


def sail(ags, boats, seconds, width=80, dt=0.1):
    for _ in range(int(seconds / dt)):
        step(boats, ags, dt, width)


def test_children_sail_behind_parent():
    ags = fleet()
    for direction in (1, -1):
        boats, _ = layout(ags, 110, 20, {})
        boats["main"].x, boats["main"].direction = 40.0, direction
        sail(ags, boats, 4.0, width=110)  # 24 cells either way: clear of the edge and the dock
        p, c = boats["main"], boats["a1"]
        assert abs(p.lane - c.lane) <= 1
        trail = (p.x - c.x) * direction  # positive = child is on the side opposite the parent's heading
        assert 0 < trail <= 2 * SLOT_W
        assert c.direction == p.direction


def test_second_child_trails_further_behind():
    ags = fleet() + [ag("a2", "main", 1, "kid2", burn=1)]
    boats, _ = layout(ags, 130, 20, {})
    boats["main"].x, boats["main"].direction = 60.0, 1
    sail(ags, boats, 4.0, width=130)  # 24 cells to the right: clear of the dock
    kids = sorted((boats["a1"].x, boats["a2"].x), reverse=True)  # ranked by position, not by name
    assert boats["main"].x > kids[0] > kids[1] and kids[0] - kids[1] >= SLOT_W - 1


def test_parent_sails_while_a_child_runs_even_if_main_is_idle():
    ags = fleet(child_status="running", parent_status="idle")
    boats, _ = layout(ags, 80, 20, {})
    x0 = boats["main"].x
    sail(ags, boats, 1.0)
    assert boats["main"].x != x0
    assert "zzz" not in render_harbor(ags, boats, 80, 10, 0).plain


def test_done_child_docks_when_parent_sails():
    ags = fleet(child_status="done")
    boats, _ = layout(ags, 80, 20, {})
    sail(ags, boats, 2.0)
    assert "a1" not in boats


def overlapping_pairs(boats):
    from agent_panel.boats import sprite_key, sprite_width
    wid = {k: sprite_width(sprite_key(b.flagship, b.tier)) for k, b in boats.items()}
    ids = sorted(boats)
    return [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]
            if boats[a].lane == boats[b].lane
            and boats[a].x < boats[b].x + wid[b] and boats[b].x < boats[a].x + wid[a]]


def test_flotilla_does_not_pile_up_at_the_edges():
    ags = [ag("main", None, 0, "main", burn=1)] + [ag(f"a{i}", "main", 1, "k", burn=1) for i in (1, 2)]
    boats, _ = layout(ags, 50, 20, {})
    bad = 0
    frames = 0
    for n in range(600):  # 60 s: several turns at each edge
        step(boats, ags, 0.1, 50)
        if n > 100:  # let the fleet settle into formation first
            frames += 1
            bad += bool(overlapping_pairs(boats))
    assert bad / frames < 0.05, f"{bad}/{frames} frames had same-lane boats overlapping"


# ---- Pirate captain ----
from agent_panel.vessels import captain_pose, CAPTAIN_COLOR
from agent_panel.colors import model_color
from agent_panel.cli import parse_args


def captain_positions(t, w):
    """Columns/rows (y, x) of cells whose style is the captain color."""
    pos = []
    for span in t.spans:
        if str(span.style) == f"bold {CAPTAIN_COLOR}":
            for i in range(span.start, span.end):
                pos.append((i // (w + 1), i % (w + 1)))
    return pos


def test_captain_color_is_distinct_from_model_colors():
    assert CAPTAIN_COLOR not in {model_color(m) for m in ("opus 5", "sonnet 5", "haiku 5", "zzz")}


def test_pose_idle_commanding_firing():
    idle = [ag("main", None, 0, "main", status="idle"), ag("a1", "main", 1, "t", status="done")]
    assert captain_pose(idle, False) == "idle"
    solo = [ag("main", None, 0, "main", status="running")]
    assert captain_pose(solo, False) == "idle"
    cmd = [ag("main", None, 0, "main", status="running"), ag("a1", "main", 1, "t", status="running")]
    assert captain_pose(cmd, False) == "commanding"
    assert captain_pose(cmd, True) == "firing"
    assert captain_pose(idle, True) == "firing"


def test_captain_only_above_the_main_boat():
    ags = agents(3)
    boats, _ = layout(ags, 70, 20, {})
    t = render_harbor(ags, boats, 70, 20, 0)
    pos = captain_positions(t, 70)
    assert pos
    m = boats["main"]
    w = len(SPRITES["main_rowboat"][0])
    assert all(m.x <= x < m.x + w for _, x in pos)
    t2 = render_harbor(ags, boats, 70, 20, 0, captain=False)
    assert not captain_positions(t2, 70)


def test_captain_works_at_every_tier_and_moves_with_the_boat():
    for burn in (1, 60_000, 900_000):
        ags = [ag("main", None, 0, "main", burn=burn, status="running")]
        boats, _ = layout(ags, 60, 14, {})
        boats["main"].x = 5.0
        a = captain_positions(render_harbor(ags, boats, 60, 14, 0), 60)
        boats["main"].x = 25.0
        b = captain_positions(render_harbor(ags, boats, 60, 14, 0), 60)
        assert a and sorted((y, x + 20) for y, x in a) == sorted(b)


def test_captain_stays_in_the_water_box_and_leaves_subagents_alone():
    ags = agents(5, burn=900_000)
    for w, h in [(50, 10), (30, 8), (80, 20), (12, 8), (5, 8)]:
        boats, _ = layout(ags, w, h, {})
        t = render_harbor(ags, boats, w, h, 3, flash=True)
        assert all(0 <= y < h - 1 and 0 <= x < w for y, x in captain_positions(t, w))


def test_firing_shows_call_out_and_commanding_differs_from_idle():
    ags = [ag("main", None, 0, "main", status="running"), ag("a1", "main", 1, "t", status="running")]
    boats, _ = layout(ags, 60, 14, {})
    boats["a1"].x = 30.0
    plain = lambda **kw: render_harbor(ags, boats, 60, 14, 0, **kw).plain
    assert "Fire!" in plain(flash=True) and "Fire!" not in plain()
    idle_ags = [ag("main", None, 0, "main", status="running")]
    iboats, _ = layout(idle_ags, 60, 14, {})
    assert render_harbor(idle_ags, iboats, 60, 14, 0).plain != plain()


def test_anchored_main_gets_zzz_beside_the_captain():
    ags = [ag("main", None, 0, "main", status="idle")]
    boats, _ = layout(ags, 60, 14, {})
    assert "zzz" in render_harbor(ags, boats, 60, 14, 0).plain
    assert "zzz" in render_harbor(ags, boats, 60, 14, 0, captain=False).plain


def test_narrow_and_tiny_harbors_do_not_raise():
    ags = agents(4, burn=900_000)
    for w, h in [(50, 8), (50, 9), (1, 1), (3, 8), (10, 2)]:
        boats, _ = layout(ags, w, h, {})
        for flash in (False, True):
            render_harbor(ags, boats, w, h, 0, flash=flash)


def test_no_captain_flag():
    assert parse_args([]).no_captain is False
    assert parse_args(["--no-captain"]).no_captain is True


def test_captain_never_overlaps_sail_or_hull_art():
    for burn in (1, 60_000, 900_000):
        for d in (1, -1):
            for flash in (False, True):
                ags = [ag("main", None, 0, "main", burn=burn, status="running")]
                boats, _ = layout(ags, 60, 14, {})
                boats["main"].x, boats["main"].direction = 20.0, d
                bare = render_harbor(ags, boats, 60, 14, 0, captain=False).plain.split("\n")
                full = render_harbor(ags, boats, 60, 14, 0, flash=flash).plain.split("\n")
                for yb, yf in zip(bare, full):
                    for cb, cf in zip(yb, yf):
                        if cb != cf:
                            assert cb == " "  # the captain (and call-out) only ever fill blank cells


def cells_with_style(t, w, style):
    return {(i // (w + 1), i % (w + 1)): t.plain[i] for sp in t.spans if str(sp.style) == style for i in range(sp.start, sp.end)}


def test_hat_is_white_and_the_skull_is_yellow():
    from agent_panel.vessels import HAT_STYLE, SKULL
    ags = [ag("main", None, 0, "main", status="running")]
    boats, _ = layout(ags, 60, 14, {})
    t = render_harbor(ags, boats, 60, 14, 0)
    assert "▄▄▄" in t.plain and "▀▀" + SKULL + "▀▀" in t.plain
    hat = cells_with_style(t, 60, HAT_STYLE)
    assert {"▄", "▀"} <= set(hat.values()) and SKULL not in hat.values()
    assert list(cells_with_style(t, 60, f"bold {CAPTAIN_COLOR}").values()) == [SKULL]
    assert CAPTAIN_COLOR == "yellow" and CAPTAIN_COLOR not in {model_color(m) for m in ("opus", "sonnet", "haiku", "x")}


def test_jolly_roger_on_main_sail_only():
    from agent_panel.boats import CROSSBONES, SAIL_SKULL
    assert cell_len_ok(CROSSBONES) and cell_len_ok(SAIL_SKULL)
    for burn, skull in ((900_000, True), (60_000, False), (1, False)):
        ags = [ag("main", None, 0, "main", burn=burn, status="running"), ag("a1", "main", 1, "t", burn=burn, status="running")]
        boats, _ = layout(ags, 70, 20, {})
        boats["main"].x, boats["a1"].x = 0.0, 40.0
        t = render_harbor(ags, boats, 70, 20, 0)
        emblem = cells_with_style(t, 70, "bold bright_white")
        main_x = range(0, len(SPRITES["main_" + tier(burn)][0]))
        assert CROSSBONES in emblem.values() and all(x in main_x for _, x in emblem)  # none on the subagent
        assert t.plain.count(SAIL_SKULL) == 1 + skull  # the hat's skull, plus one in a sail wide enough
        assert t.plain.count(CROSSBONES) == 1
        assert CROSSBONES not in "".join(SPRITES[tier(burn)])


def cell_len_ok(ch):
    from rich.cells import cell_len
    return cell_len(ch) == 1


def ships_meeting():
    ags = [ag("main", None, 0, "main", "opus 5.5", burn=1, status="running"),
           ag("x/main", None, 0, "x", burn=1, status="running", ship="x")]
    boats = {"main": Boat("main", 2.0, 0, 1, "rowboat", True), "x/main": Boat("x/main", 36.0, 0, -1, "rowboat")}
    return ags, boats


def test_ships_in_a_lane_turn_around_instead_of_crossing():
    ags, boats = ships_meeting()
    for _ in range(100):  # 10s at 50 columns: they meet several times
        step(boats, ags, 0.1, 50)
        assert not overlapping_pairs(boats)
    assert boats["main"].x < boats["x/main"].x


def test_ships_already_overlapping_separate():
    ags, boats = ships_meeting()
    boats["x/main"].x, boats["x/main"].direction = 6.0, 1
    for _ in range(20):
        step(boats, ags, 0.1, 50)
    assert not overlapping_pairs(boats)


def test_flagship_and_captain_drawn_over_a_crossing_ship():
    ags, boats = ships_meeting()
    flag = boats["main"]
    flag.x = 10.0
    # 49 columns: no ship labels, so one ship and two ships share the same rows.
    solo = render_harbor(ags[:1], {"main": flag}, 49, 12, 0).plain.split("\n")
    boats["x/main"].x = 14.0  # its sails sit on the flagship's deck
    both = render_harbor(ags, boats, 49, 12, 0).plain.split("\n")
    w = len(SPRITES["main_rowboat"][0])
    cells = [(y, x) for y in range(11) for x in range(10, 10 + w) if solo[y][x] != " "]
    assert cells and all(both[y][x] == solo[y][x] for y, x in cells)


def test_retire_drops_old_done_keeps_fresh_done():
    from agent_panel.sailing import retire
    fleet = [ag("main", None, 0, status="idle"),
             ag("old", "main", 1, status="done", finished_at=1000.0),
             ag("fresh", "main", 1, status="done", finished_at=1000.0 + 200)]
    kept, retired = retire(fleet, now=1000.0 + 250, keep_s=180)
    assert [a.id for a in kept] == ["main", "fresh"] and retired == 1


def test_retire_keeps_ships_and_ancestors_of_running_agents():
    from agent_panel.sailing import retire
    fleet = [ag("main", None, 0, status="idle"),
             ag("lead", "main", 1, status="done", finished_at=0.0),
             ag("kid", "lead", 2, status="running"),
             ag("w/main", None, 0, status="idle", ship="w"),  # a fleet ship never retires
             ag("w/a1", "w/main", 1, status="done", finished_at=0.0, ship="w")]
    kept, retired = retire(fleet, now=10_000.0)
    assert [a.id for a in kept] == ["main", "lead", "kid", "w/main"] and retired == 1


def test_retire_keeps_the_parent_of_a_fresh_done_child():
    from agent_panel.sailing import retire
    fleet = [ag("main", None, 0, status="idle"),
             ag("lead", "main", 1, status="done", finished_at=0.0),
             ag("kid", "lead", 2, status="done", finished_at=990.0)]
    kept, retired = retire(fleet, now=1000.0)
    assert [a.id for a in kept] == ["main", "lead", "kid"] and retired == 0


def test_retire_keeps_done_agents_without_a_finish_time():
    from agent_panel.sailing import retire
    fleet = [ag("main", None, 0), ag("a1", "main", 1, status="done")]
    assert retire(fleet, now=10**9) == (fleet, 0)


def test_running_agent_is_drawn_despite_finished_siblings_when_capacity_is_tiny():
    # One lane, room for the flagship (two slots wide) plus one more boat.
    fleet = [ag("main", None, 0, "main", "opus 5.5", status="idle")] + \
            [ag(f"d{i}", "main", 1, status="done") for i in range(5)] + [ag("run", "main", 1)]
    boats, over = layout(fleet, 30, 8, {})
    assert set(boats) == {"main", "run"} and over == 0  # the finished ones are docked, not overflow


def test_running_grandchild_and_its_leader_beat_older_finished_boats():
    fleet = [ag("main", None, 0, "main", "opus 5.5", status="idle")] + \
            [ag(f"d{i}", "main", 1, status="done") for i in range(5)] + \
            [ag("lead", "main", 1, status="done"), ag("kid", "lead", 2)]
    boats, over = layout(fleet, 60, 8, {})  # one lane: the flagship plus two boats before the dock
    assert set(boats) == {"main", "lead", "kid"} and over == 0


def test_app_header_counts_retired_subagents(tmp_path):
    make_session(tmp_path, "abcdef123456", main_blocks=[agent_call(f"toolu_{i}", f"review {i}") for i in range(3)])
    for i in range(3):  # finished 2026-11-13: long past the keep window
        add_sub(tmp_path, "abcdef123456", f"a{i}", f"toolu_{i}", finished=True, desc=f"review {i}")

    async def go():
        app = AgentPanelApp(Watcher(tmp_path), Path("/proj/demo"))
        async with app.run_test(size=(50, 30)) as pilot:
            await polled(pilot)
            assert str(app.query_one("#header").content) == "agent-panel · abcdef12 · demo · 3 done"
            assert "review" not in str(app.query_one("#tree").content)
            assert set(app.boats) == {"main"}
    asyncio.run(go())


def test_app_keeps_fresh_done_subagents_on_screen(tmp_path):
    make_session(tmp_path, "abcdef123456", main_blocks=[agent_call("toolu_1", "review 1")])
    add_sub(tmp_path, "abcdef123456", "a1", "toolu_1", finished=True, desc="review 1")

    async def go():
        app = AgentPanelApp(Watcher(tmp_path), Path("/proj/demo"), keep_done=10**10)
        async with app.run_test(size=(50, 30)) as pilot:
            await polled(pilot)
            assert str(app.query_one("#header").content) == "agent-panel · abcdef12 · demo"
            assert "review 1" in str(app.query_one("#tree").content)
            assert "a1" not in app.boats  # moored in the pile, not sailing
            pier = next(l for l in str(app.query_one("#harbor").content).split("\n") if "╤" in l)
            assert "\\___/" in pier
    asyncio.run(go())


def test_a_finished_boat_leaves_open_water_for_the_dock():
    fleet = [ag("main", None, 0, "main", "opus 5.5", status="idle"),
             ag("d0", "main", 1, status="done"), ag("run", "main", 1)]
    prev = {"main": Boat("main", 0.0, 0, 1, tier(1000), True), "d0": Boat("d0", 20.0, 1, 1, tier(1000))}
    boats, over = layout(fleet, 60, 20, prev)
    assert set(boats) == {"main", "run"} and over == 0


# ---- Collisions and the dock ----
import random

import pytest

from agent_panel.boats import sprite_key, sprite_width
from agent_panel.sailing import docked
from agent_panel.lanes import LANE_H, _bob, dock_size, dock_x


def crowd(n_subs, ships=3, seed=1):
    """A flagship, `ships` fleet ships and n_subs subagents, a third running, the rest finished."""
    r = random.Random(seed)
    out = [ag("main", None, 0, "main", "opus 5.5", burn=400_000)]
    roots = ["main"]
    for s in range(ships):
        out.append(ag(f"w{s}/main", None, 0, f"w{s}", status=r.choice(["running", "idle"]), burn=200_000, ship=f"w{s}"))
        roots.append(f"w{s}/main")
    for i in range(n_subs):
        p = r.choice(roots)
        out.append(ag(f"{p}-a{i}", p, 1, f"t{i}", status=r.choice(["running", "done", "done"]),
                      burn=r.choice([5_000, 80_000, 400_000]), ship="" if p == "main" else p.split("/")[0],
                      finished_at=float(i)))
    return out


def rect(b, height, frame):
    """(x0, y0, x1, y1) of the cells a boat covers in a rendered frame: its sprite, and its label row under
    the hull when the harbor shows label rows."""
    from agent_panel.sailing import footprint
    from agent_panel.lanes import hull_row
    sprite = SPRITES[sprite_key(b.flagship, b.tier)]
    lab = b.labelled
    bob = _bob(b.agent_id, frame, sprite)
    hull = hull_row(height, b.lane, lab) - bob
    x = int(round(b.x))
    return x, hull - len(sprite) + 1, x + footprint(b.flagship, b.tier, b.label) - 1, hull + lab


def hits(a, b):
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


@pytest.mark.parametrize("width,height", [(100, 17), (100, 30), (50, 17), (50, 8)])
@pytest.mark.parametrize("n", [10, 20, 30])
def test_sailing_boats_never_overlap_each_other_or_the_captain(width, height, n):
    ags = crowd(n)
    moored = {a.id for a in docked(ags)}
    boats = {}
    for frame in range(200):
        boats, over = layout(ags, width, height, boats)
        step(boats, ags, 0.1, width)
        rects = {k: rect(b, height, frame) for k, b in boats.items()}
        ids = sorted(rects)
        bad = [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:] if hits(rects[a], rects[b])]
        assert not bad, f"frame {frame}: {bad}"
        assert all(r[1] >= 0 and r[3] < height - 1 for r in rects.values())  # inside the harbor, above the water
        assert not moored & set(boats)  # finished boats are in the pile, not in open water
        assert over == len(ags) - len(moored) - len(boats)
        for b in boats.values():
            if b.lane == 0:  # lane 0's open water ends at the dock
                assert b.x + sprite_width(sprite_key(b.flagship, b.tier)) <= dock_x(width)
            if height >= 1 + 2 * LANE_H:  # with two lanes or more, lane 0 is the flagship's alone
                assert b.lane > 0 or b.flagship


@pytest.mark.parametrize("width", [100, 50])
@pytest.mark.parametrize("n", [1, 3, 30])
def test_the_pile_stays_on_its_dock_and_is_bounded(width, n):
    ags = [ag("main", None, 0, "main", status="idle")] + \
          [ag(f"d{i}", "main", 1, status="done", finished_at=float(i)) for i in range(n)]
    lines = render_harbor(ags, {}, width, 17, 0).plain.split("\n")  # no sailing boats: only the dock is drawn
    cards, _ = dock_size(width)
    assert all(not l[:dock_x(width)].strip() for l in lines[1:-1])  # row 0 holds "+1 more" (the flagship), the last is water
    hull = lines[-2][dock_x(width):]
    assert hull.count("\\") == min(n, cards)
    label = f"+{n - cards}"
    assert (label in lines[-3]) == (n > cards)


def test_a_narrow_harbor_shows_docked_boats_as_a_count():
    ags = [ag("main", None, 0, "main", status="idle")] + [ag(f"d{i}", "main", 1, status="done") for i in range(4)]
    lines = render_harbor(ags, {}, 38, 8, 0).plain.split("\n")
    assert lines[0].startswith("+4 docked") and len(lines) == 8 and all(len(l) == 38 for l in lines)


def test_lanes_keep_a_row_of_clear_water_between_them():
    for key, sprite in SPRITES.items():
        assert len(sprite) + max(_bob(i, f, sprite) for i in ("a", "b") for f in range(8)) <= LANE_H - 1, key


def test_a_new_running_boat_displaces_an_idle_ship_from_an_earlier_frame():
    # One lane, 30 columns: room for the flagship and one more boat.
    fleet = [ag("main", None, 0, "main", "opus 5.5", status="idle"),
             ag("w0/main", None, 0, "w0", status="idle", ship="w0"), ag("run", "main", 1)]
    prev = {"main": Boat("main", 0.0, 0, 1, tier(1000), True), "w0/main": Boat("w0/main", 20.0, 0, 1, tier(1000))}
    boats, over = layout(fleet, 30, 8, prev)
    assert set(boats) == {"main", "run"} and over == 1


def test_idle_boats_keep_their_place_when_there_is_room():
    fleet = [ag("main", None, 0, "main", "opus 5.5", status="idle"),
             ag("w0/main", None, 0, "w0", status="idle", ship="w0"), ag("run", "main", 1)]
    prev = {"main": Boat("main", 0.0, 0, 1, tier(1000), True), "w0/main": Boat("w0/main", 20.0, 0, 1, tier(1000))}
    boats, over = layout(fleet, 60, 8, prev)
    assert boats["w0/main"].x == 20.0 and "run" in boats and over == 0


def test_the_flagship_survives_a_shrink_that_strands_it_behind_idle_boats():
    fleet = [ag("main", None, 0, "main", "opus 5.5", status="idle")] + \
            [ag(f"w{i}/main", None, 0, f"w{i}", status="idle", ship=f"w{i}") for i in range(3)]
    prev = {"main": Boat("main", 30.0, 0, 1, tier(1000), True)}
    prev |= {f"w{i}/main": Boat(f"w{i}/main", 10.0 * i, 0, 1, tier(1000)) for i in range(3)}
    boats, over = layout(fleet, 50, 8, prev)  # was 60 columns: the flagship's x=30 is now past the dock
    assert "main" in boats and over == len(fleet) - len(boats)


@pytest.mark.parametrize("width", [30, 50, 100])
def test_the_flagship_never_overflows_while_another_boat_holds_water(width):
    r = random.Random(width)
    for trial in range(50):
        fleet = [ag("main", None, 0, "main", "opus 5.5", status=r.choice(["idle", "running"]), burn=r.choice([1, 400_000]))]
        fleet += [ag(f"w{i}/main", None, 0, f"w{i}", status=r.choice(["idle", "running"]), ship=f"w{i}") for i in range(6)]
        prev = {a.id: Boat(a.id, float(r.randrange(0, width)), 0, 1, tier(a.burn), a.flagship) for a in fleet}
        boats, _ = layout(fleet, width, 8, prev)
        assert "main" in boats or not boats, (trial, prev)


def test_the_docked_and_overflow_counts_never_overwrite_each_other():
    ags = [ag("main", None, 0, "main", status="idle")] + \
          [ag(f"w{i}/main", None, 0, f"w{i}", status="running", ship=f"w{i}") for i in range(4)] + \
          [ag(f"d{i}", "main", 1, status="done") for i in range(10)]
    for width in (12, 15, 18, 24):
        boats, over = layout(ags, width, 8, {})
        top = render_harbor(ags, boats, width, 8, 0).plain.split("\n")[0]
        assert top.endswith(f"+{over} more"), (width, top)
        left = top[: width - len(f"+{over} more")]
        assert left.rstrip() in ("", "+10", "+10 docked") and (not left or left.endswith(" ")), (width, top)


# ---- Ship labels ----
from agent_panel.labels import FLAGSHIP_LABEL, ship_labels
from agent_panel.lanes import labelled
from agent_panel.labels import CLASH_LABEL_MAX, TICKET


def ships(*names):
    out = [ag("main", None, 0, "main", status="running"), ag("a1", "main", 1)]
    for n in names:
        out += [ag(f"{n}/main", None, 0, n, status="running", ship=n), ag(f"{n}/a1", f"{n}/main", 1, ship=n)]
    return out


def test_ship_labels_use_the_ticket_id_or_the_first_word():
    assert ship_labels(ships("def-127-grading", "feat-255-wizard", "monitoring-queries", "harbor-ahoy")) == {
        "": FLAGSHIP_LABEL, "def-127-grading": "def-127", "feat-255-wizard": "feat-255",
        "monitoring-queries": "agent", "harbor-ahoy": "harbor"}  # a first word past 8 letters: a fixed label, no "…"
    assert ship_labels(ships("feat-077-x", "def-9"))["feat-077-x"] == "feat-077"  # the digits as written
    assert ship_labels(ships("def-9"))["def-9"] == "def-9"
    assert ship_labels(ships("agent-harbor:def-127-grading"))["agent-harbor:def-127-grading"] == "def-127"  # an --also-repo ship
    assert ship_labels(ships("agent-harbor:harbor-prune"))["agent-harbor:harbor-prune"] == "harbor"
    assert ship_labels(ships("feat-25519-x"))["feat-25519-x"] == "feat-25519"  # a ticket id stays whole
    assert ship_labels(ships("default-ui", "def-x"))["default-ui"] == "default"  # not a ticket id
    assert ship_labels(ships("default-ui", "def-x"))["def-x"] == "def"


def test_ticket_ids_ignore_case():
    assert ship_labels(ships("DEF-127-Grading", "Feat-255-wizard")) == {
        "": FLAGSHIP_LABEL, "DEF-127-Grading": "DEF-127", "Feat-255-wizard": "Feat-255"}
    labels = ship_labels(ships("def-127-a", "DEF-127-b"))
    assert len({v.lower() for v in labels.values()}) == 3, labels


def test_ships_with_the_same_label_are_numbered():
    # Only ships that can't be told apart by their names' words (see test_labels.py). The number goes after the
    # label without cutting it, so a numbered label may run past the cap ("integration-1", "def-127-a-1").
    assert ship_labels(ships("def-127-a", "a:def-127-a")) == {"": "Captain", "def-127-a": "def-127-a-1",
                                                             "a:def-127-a": "def-127-a-2"}
    assert ship_labels(ships("feat-255-a", "a:feat-255-a"))["a:feat-255-a"] == "feat-255-a-2"
    assert ship_labels(ships("integration-a", "integration-b"))["integration-a"] == "integration-1"  # no room for "a"
    assert ship_labels(ships("harbor-prune", "a:harbor-prune")) == {"": "Captain", "harbor-prune": "harbor-prun-1",
                                                                   "a:harbor-prune": "harbor-prun-2"}


def test_captain_crew_and_the_roles_are_reserved():
    for name in ("crew-x", "crew", "captain-x", "CREW-y", "review-fixes", "plan-b"):
        label = ship_labels(ships(name))[name]
        assert label.lower() not in ("crew", "captain", "review", "plan"), (name, label)


def test_long_labels_take_a_fixed_label_not_an_ellipsis():
    label = ship_labels(ships("supercalifragilistic"))["supercalifragilistic"]
    assert label == "agent"
    assert ship_labels(ships("supercalifragilistic", "antidisestablishment")) == {
        "": "Captain", "supercalifragilistic": "agent-1", "antidisestablishment": "agent-2"}


def test_one_ship_has_no_labels_and_the_same_picture():
    ags = ships()
    assert not labelled(ags, 100, 17)
    boats, _ = layout(ags, 100, 17, {})
    assert not any(b.label for b in boats.values())
    lines = render_harbor(ags, boats, 100, 17, 0).plain.split("\n")
    assert "Captain" not in "\n".join(lines)
    hull = rect(boats["main"], 17, 0)[3]  # no label row: the hull's bottom is the boat's bottom
    assert hull >= 15 - 1 and "\\_" in lines[hull]  # on the water (bob may lift it a row)


def test_each_boat_carries_its_ships_label_under_the_hull():
    ags = ships("harbor-prune")
    boats, _ = layout(ags, 100, 17, {})
    assert {k: b.label for k, b in boats.items()} == {"main": "Captain", "a1": "crew",
                                                     "harbor-prune/main": "harbor", "harbor-prune/a1": "crew"}
    lines = render_harbor(ags, boats, 100, 17, 0).plain.split("\n")
    for b in boats.values():
        x0, _, _, label_row = rect(b, 17, 0)
        assert lines[label_row][x0:x0 + len(b.label)] == b.label
        assert "\\" in lines[label_row - 1][x0:x0 + 13]  # the hull is right above it


def test_subagents_with_no_role_are_crew_and_a_crew_worktree_is_not():
    ags = ships("crew-x") + [ag("a2", "main", 1, status="running")]
    boats, _ = layout(ags, 100, 30, {})
    assert boats["main"].label == "Captain" and boats["a1"].label == boats["a2"].label == boats["crew-x/a1"].label == "crew"
    assert boats["crew-x/main"].label not in ("crew", "Captain")
    assert all(b.label for b in boats.values())


def test_the_captains_docked_subagents_are_named_crew():
    ags = ships("harbor-prune") + [ag(f"d{i}", "main", 1, status="done") for i in range(2)]
    lines = render_harbor(ags, {}, 100, 17, 0).plain.split("\n")
    assert lines[-2][dock_x(100):].split("║")[0].strip() == "crew"


def test_narrow_or_short_harbors_drop_the_labels_first():
    ags = ships("harbor-prune")
    assert labelled(ags, 50, 17) and not labelled(ags, 49, 17)
    assert not labelled(ags, 100, 15)  # labels would cost the second lane
    assert labelled(ags, 100, 30)
    boats, _ = layout(ags, 49, 17, {})
    assert "Captain" not in render_harbor(ags, boats, 49, 17, 0).plain


def test_the_pile_is_named_once_when_the_names_fit():
    ags = ships("harbor-prune") + [ag(f"d{i}", "harbor-prune/main", 1, "Review the diff", status="done", ship="harbor-prune")
                                   for i in range(2)]
    lines = render_harbor(ags, {}, 100, 17, 0).plain.split("\n")
    assert lines[-2][dock_x(100):].split("║")[0].strip() == "review"


@pytest.mark.parametrize("names", [
    ("agent-harbor:harbor-prune", "campaignmonitor-rails:harbor-prune"),
    ("agent-harbor:harbor-prune", "harbor-prune"),
    ("harbor-prune", "harbor-labels", "prune-docs"),
    ("integration-tests", "integrations-ui"),
    ("monitoring-queries", "monitorings-x"),
    ("captain", "Captain-x"),
    ("feat-25519-x", "a:feat-25519-x"),
    ("feat-1234567890-x", "def-1-a"),
])
def test_every_ship_gets_a_label_of_its_own(names):
    labels = ship_labels(ships(*names))
    assert len({v.lower() for v in labels.values()}) == len(labels), labels
    assert labels[""] == FLAGSHIP_LABEL and all(labels.values())
    # Within the clash cap, except a whole ticket id and a number added to a label that can't be told apart.
    srcs = {v: k.rsplit(":", 1)[-1] for k, v in labels.items()}
    for v, name in srcs.items():
        base = re.sub(r"-\d+$", "", v) if v not in name else v
        assert len(base) <= CLASH_LABEL_MAX or TICKET.fullmatch(base), (v, labels)


@pytest.mark.parametrize("names", [("harbor-", "harbor"), ("fix--a", "fix-b"), ("repo:",)])
def test_a_label_is_never_empty(names):
    assert all(ship_labels(ships(*names)).values()), ship_labels(ships(*names))


def test_hull_height_follows_the_harbors_label_rows_not_the_boats_label_text():
    from agent_panel.effects import gunport
    from agent_panel.lanes import hull_row
    ags = ships("harbor-prune")
    boats, _ = layout(ags, 100, 17, {})
    main = boats["main"]
    assert main.labelled and gunport(main)[1] == (17 - 1) - hull_row(17, 0, True)  # rows above the water
    bare = Boat("main", 0.0, 0, 1, "rowboat", True, label="", labelled=True)  # however its text came out
    assert gunport(bare)[1] == gunport(main)[1] and rect(bare, 17, 0)[3] == rect(main, 17, 0)[3]


@pytest.mark.parametrize("height", [3, LANE_H])
def test_no_labels_without_a_lane_so_the_dock_stays_on_the_water(height):
    ags = ships("harbor-prune") + [ag("d0", "main", 1, status="done")]
    assert not labelled(ags, 100, height)
    lines = render_harbor(ags, {}, 100, height, 0).plain.split("\n")
    assert "\\_" in lines[-2][dock_x(100):]  # the pile's hull sits right on the water row


@pytest.mark.parametrize("width", [100, 50])
@pytest.mark.parametrize("burns", [[10], [60_000], [400_000], [10, 400_000, 60_000, 400_000, 10], [400_000, 10]])
def test_every_card_in_the_pile_shows_its_own_hull(width, burns):
    cards, _ = dock_size(width)
    ags = [ag("main", None, 0, "main", status="idle")] + \
          [ag(f"d{i}", "main", 1, status="done", burn=burns[i % len(burns)], finished_at=float(i)) for i in range(cards)]
    hull = render_harbor(ags, {}, width, 17, 0).plain.split("\n")[-2][dock_x(width):].split("╤")[0].strip()
    # A whole little hull per card, side by side, never one long one or a jumble.
    assert hull == "\\_/" * (cards - 1) + SPRITES[tier(burns[(cards - 1) % len(burns)])][-1].strip()


def test_a_tier_upgrade_at_the_right_edge_keeps_the_boat_there():
    ags = agents(2, burn=10)
    boats, _ = layout(ags, 100, 17, {})
    sub = boats["a1"]
    room = 100 - footprint(False, "rowboat")
    sub.x = float(room)  # parked against the right edge as a rowboat
    grown = [ags[0], ag("a1", "main", 1, "t1", burn=TIER_GALLEON)]
    after, _ = layout(grown, 100, 17, boats)
    assert after["a1"].tier == "galleon"
    assert after["a1"].lane == sub.lane
    # Nudged left just enough, to its right limit (WALL short of the wall: sailing.bounds), not re-slotted to x=0.
    assert after["a1"].x == 100 - footprint(False, "galleon") - WALL


# ---- Role labels: the controller is the Captain, a subagent shows what it does ----
from agent_panel.labels import role


@pytest.mark.parametrize("desc,agent_type,want", [
    ("Review DEF-197 diff", "general-purpose", "review"),
    ("Opus review of polish-b diff", "general-purpose", "review"),
    ("Scoped re-review of wave 2", "general-purpose", "review"),
    ("Final whole-branch code review", "general-purpose", "review"),
    ("Write FEAT-013 slice 2 plan", "general-purpose", "plan"),
    ("PR351 fix wave 2", "general-purpose", "fix"),
    ("Find pathway verdict consumers", "general-purpose", "explore"),
    ("Investigate pathway verdict rules", "general-purpose", "explore"),
    ("Implement the importer", "general-purpose", "build"),
    ("Run the full suite", "general-purpose", "test"),
    ("Run the migration", "general-purpose", "crew"),
    ("Docs write-up for the release", "general-purpose", "docs"),
    ("Look at things", "Explore", "explore"),
    ("Check things", "code-refactoring:code-refactoring-code-reviewer", "review"),
    ("Something unusual", "general-purpose", "crew"),
    ("", "", "crew"),
    ("a1b2c3d4e5f6", "", "crew"),  # the agent id, when there's no description
])
def test_a_subagents_role_comes_from_its_description_or_type(desc, agent_type, want):
    assert role(ag("a1", "main", 1, desc, agent_type=agent_type)) == want


def test_an_agent_and_its_reviewer_carry_different_labels():
    ags = ships("def-197-kit-grading") + [ag("def-197-kit-grading/rev", "def-197-kit-grading/main", 1, "Review DEF-197 diff",
                                             ship="def-197-kit-grading")]
    boats, _ = layout(ags, 100, 30, {})
    assert boats["def-197-kit-grading/main"].label == "def-197"
    assert boats["def-197-kit-grading/rev"].label == "review"


def test_the_controller_ship_is_the_captain_and_an_agent_flagship_keeps_its_ticket():
    # The panel beside an agent: its flagship is that agent, the main checkout's session is the controller.
    ags = [ag("main", None, 0, "main", worktree="def-197-kit-grading"), ag("a1", "main", 1, "Review the diff"),
           ag("ctl/main", None, 0, "campaignmonitor-rails", ship="campaignmonitor-rails", controller=True),
           ag("n1/main", None, 0, "n1-forms-brand", ship="n1-forms-brand")]
    assert ship_labels(ags) == {"": "def-197", "campaignmonitor-rails": "Captain", "n1-forms-brand": "n1"}
    boats, _ = layout(ags, 100, 30, {})
    assert boats["a1"].label == "review"


def test_a_flagship_in_the_main_checkout_or_outside_git_is_the_captain():
    for extra in ({"controller": True, "worktree": "proj"}, {}):
        ags = [ag("main", None, 0, "main", **extra), ag("w/main", None, 0, "w", ship="def-1-x")]
        assert ship_labels(ags)[""] == "Captain", extra


@pytest.mark.parametrize("names", [("", "-", "---"), ("x" * 40, "y" * 40), (":", "a:"), ("crew", "captain", "review")])
def test_labels_are_never_empty_or_cut(names):
    ags = ships(*names) + [ag(f"{n}/s", f"{n}/main", 1, d, ship=n) for n, d in zip(names, ("", "zzzzzzzzzzzzzzzzzzzz", "a1b2"))]
    boats, _ = layout(ags, 200, 60, {})
    assert boats and all(b.label and "…" not in b.label for b in boats.values()), {k: b.label for k, b in boats.items()}
    assert all("…" not in v and v for v in ship_labels(ags).values())


def test_a_blocked_ship_flies_a_flag_with_its_kind_instead_of_zzz():
    from agent_panel.vessels import FLAG
    ags = [ag("main", None, 0, "main", status="idle"),
           ag("w/main", None, 0, "alpha", burn=1, status="blocked", blocked_kind="question", ship="w")]
    boats, _ = layout(ags, 60, 14, {})
    text = render_harbor(ags, boats, 60, 14, 0).plain
    assert f"{FLAG}question" in text and text.count("zzz") == 1  # the idle flagship still sleeps
    for w, h in ((20, 8), (9, 8)):
        b, _ = layout(ags, w, h, {})
        render_harbor(ags, b, w, h, 0)


def test_a_blocked_flagship_captain_calls_the_kind():
    from agent_panel.vessels import FLAG
    ags = [ag("main", None, 0, "main", status="blocked", blocked_kind="permission")]
    boats, _ = layout(ags, 60, 14, {})
    assert f"{FLAG}permission" in render_harbor(ags, boats, 60, 14, 0).plain
    assert f"{FLAG}permission" in render_harbor(ags, boats, 60, 14, 0, captain=False).plain
    assert "zzz" not in render_harbor(ags, boats, 60, 14, 0).plain


def test_a_blocked_flagship_keeps_its_flag_when_the_kind_does_not_fit():
    from agent_panel.vessels import FLAG
    ags = [ag("main", None, 0, "main", status="blocked", blocked_kind="permission")]
    boats, _ = layout(ags, 14, 10, {})
    boats["main"].x, boats["main"].direction = 14 - footprint(True, boats["main"].tier), -1  # captain at the stern, right
    text = render_harbor(ags, boats, 14, 10, 0).plain
    assert FLAG in text and "permission" not in text


def galleon_call_out_frame(kind, direction, frame=0, weather=None):
    """A blocked flagship galleon alone in a 60x14 harbor, captain at its stern: (harbor rows, its boat)."""
    from agent_panel.harbor import compose_harbor
    ags = [ag("main", None, 0, "main", burn=900_000, status="blocked", blocked_kind=kind)]
    boats, _ = layout(ags, 60, 14, {})
    boats["main"].x, boats["main"].direction = 20.0, direction
    grid = compose_harbor(ags, boats, 60, 14, frame, flash=False, captain=True, weather=weather)
    return ["".join(c[0] for c in row) for row in grid], boats["main"]


def test_a_blocked_flagship_galleon_always_shows_its_flag():
    """def-15: the call-out above the captain's hat sits in the galleon's top row, where its mast top is. Sailing
    right, the kind runs into the mast: the call-out is cut to the flag alone rather than dropped, with no weather
    to lift it. Sailing left, it runs away from the mast and shows whole."""
    from agent_panel.vessels import FLAG
    for kind in ("permission", "question", "blocked"):
        for frame in (0, 4):
            right, _ = galleon_call_out_frame(kind, 1, frame)
            assert sum(line.count(FLAG) for line in right) == 1, (kind, frame, right)
            assert "▲" in "".join(right)  # the mast top is still drawn
            left, _ = galleon_call_out_frame(kind, -1, frame)
            assert sum(line.count(f"{FLAG}{kind}") for line in left) == 1, (kind, frame, left)


def test_a_blocked_flagship_galleon_call_out_is_whole_when_it_clears_the_mast():
    """A kind short enough to stop before the mast keeps its words."""
    from agent_panel.vessels import FLAG
    right, _ = galleon_call_out_frame("ask", 1)
    assert sum(line.count(f"{FLAG}ask") for line in right) == 1


def test_a_blocked_flagship_flies_its_flag_alone_where_another_boat_takes_the_call_out_row():
    """Anything in the way of the whole call-out (here another ship's mast tip, mid-bob, in the row above the
    captain's hat) leaves the flag alone on its blank cell, instead of nothing."""
    from agent_panel.harbor import compose_harbor
    from agent_panel.vessels import FLAG, placed, signal_at
    ags = [ag("main", None, 0, "main", burn=1, status="blocked", blocked_kind="permission"),
           ag("w/main", None, 0, "alpha", burn=900_000, status="running", ship="w")]
    boats, _ = layout(ags, 60, 14, {})
    main, other = boats["main"], boats["w/main"]
    main.x, main.direction = 30.0, -1  # sailing left: the call-out runs from the stern over open water
    other.lane, other.direction = main.lane, 1
    frame = 4  # the other ship's bob takes its mast tip up into the call-out's row
    sig = signal_at(main, ags[0], 14, 60, True, frame)
    sprite, _, top = placed(other, frame, 14, True)
    row = sprite[sig.y - top]  # the other ship's sprite row in the call-out's row
    col = next(i for i, ch in enumerate(row) if ch != " ")
    other.x = float(sig.x + 4 - col)  # its first drawn cell lands under the call-out's 5th cell
    rows = ["".join(c[0] for c in r) for r in compose_harbor(ags, boats, 60, 14, frame)]
    assert rows[sig.y][sig.x] == FLAG and rows[sig.y][sig.x + 4] == row[col]
    assert "permission" not in "".join(rows)


def test_a_blocked_ship_keeps_its_flag_while_a_subagent_of_its_runs():
    from agent_panel.vessels import FLAG
    for flagship in (True, False):
        ship = "" if flagship else "w"
        root = f"{ship}/main" if ship else "main"
        ags = ([] if flagship else [ag("main", None, 0, "main", status="idle")]) + [
            ag(root, None, 0, "main", burn=1, status="blocked", blocked_kind="question", ship=ship),
            ag(f"{root}/a1", root, 1, "explore", burn=1, status="running", ship=ship)]
        boats, _ = layout(ags, 80, 20, {})
        text = render_harbor(ags, boats, 80, 20, 0).plain
        assert f"{FLAG}question" in text, flagship
        assert f"{FLAG}question" in render_harbor(ags, boats, 80, 20, 0, captain=False).plain


def test_a_ship_without_transcript_draws_a_boat():
    """A ship Rex lists before it has a transcript is a bare root (Task 4): no model, no burn."""
    agents = [ag("main", None, 0, "main"),
              ag("beta/main", None, 0, "beta", model="?", burn=0, effort=None, status="blocked", ship="beta",
                 blocked_kind="question", has_transcript=False, state_from="rex")]
    boats, _ = layout(agents, 60, 12, {})
    assert "beta/main" in boats
    render_harbor(agents, boats, 60, 12, 0)


# ---- the coal pile (fleet queue Phase B, Task 18): its size follows the unstarted items ----

def test_no_coal_argument_draws_today_s_harbor():
    from agent_panel.harbor import render_harbor as rh
    ags = agents(4)
    boats, _ = layout(ags, 60, 10, {})
    assert rh(ags, boats, 60, 10, 0, coal=None) == rh(ags, boats, 60, 10, 0)
    assert rh(ags, boats, 60, 10, 0, coal=0) == rh(ags, boats, 60, 10, 0)


def test_the_pile_grows_with_the_queue():
    from agent_panel.quay import coal_pile
    sizes = [sum(len(r.strip()) for r in coal_pile(n)) for n in (0, 1, 3, 6, 20)]
    assert sizes[0] == 0 and sizes == sorted(sizes) and sizes[1] < sizes[2] < sizes[3] == sizes[4]
    assert coal_pile(2) == coal_pile(1) and coal_pile(5) == coal_pile(3)
    assert all(len(r) <= 7 for n in (1, 3, 6) for r in coal_pile(n)) and len(coal_pile(20)) <= 3


def grid_of(text):
    return [list(line) for line in text.plain.split("\n")]


def test_the_pile_sits_on_the_quay_and_never_covers_a_boat():
    for width, height, n in ((60, 10, 4), (80, 12, 7), (100, 9, 12)):
        ags = agents(n, burn=300_000)
        ags += [ag(f"d{i}", "main", 1, "review", status="done", finished_at=1.0) for i in range(3)]  # moored at the pier
        boats, _ = layout(ags, width, height, {})
        bare = grid_of(render_harbor(ags, boats, width, height, 0, coal=None))
        coal = grid_of(render_harbor(ags, boats, width, height, 0, coal=6))
        changed = [(y, x) for y in range(height) for x in range(width) if bare[y][x] != coal[y][x]]
        assert changed, (width, height)  # the pile shows
        for y, x in changed:
            assert x >= width - 7 and y < height - 1, (width, y, x)  # the rightmost 7 columns, above the water
            assert bare[y][x] == " ", (width, y, x)  # only on empty cells: every boat, card and plank is unchanged


def test_no_pile_below_the_label_width():
    from agent_panel.lanes import LABEL_MIN_W
    ags = agents(2)
    boats, _ = layout(ags, LABEL_MIN_W - 1, 10, {})
    assert render_harbor(ags, boats, LABEL_MIN_W - 1, 10, 0, coal=6) == render_harbor(ags, boats, LABEL_MIN_W - 1, 10, 0)


def test_the_app_draws_the_pile_on_a_controller_with_a_queue():
    from agent_panel.session import Snapshot
    from tests.upnexthelp import item, view

    def harbor(queue):
        s = Snapshot("abcdef12", [ag("main", None, 0, "main", status="idle")], 0, None, controller=True, todo=(),
                     queue=queue)

        async def go():
            app = AgentPanelApp(OneSnapshotHarbor(s), Path("/proj/demo"))
            async with app.run_test(size=(100, 30)) as pilot:
                await polled(pilot)
                return str(app.query_one("#harbor").content)
        return asyncio.run(go())
    piled = harbor(view(items=tuple(item(f"feat-{n}") for n in range(6))))
    assert "█" in piled and "█" not in harbor(None)


class OneSnapshotHarbor:
    def __init__(self, snap):
        self.snap = snap

    def poll(self, now=None):
        return self.snap


# ---- the coal pile in shades of grey (feat-14): lumps, not one flat colour ----

_OLD_COAL = {6: ["  ▄▆▄  ", " ▅███▅ ", "▆█████▆"], 3: [" ▄▆▄ ", "▅███▅"], 1: ["▄▆▄"]}  # the shapes before the shades


def coal_cells(n, frame=0, width=60, height=10):
    """The pile's cells for `n` items on a harbor with one idle ship: {(y, x): (char, style)}."""
    ags = [ag("main", None, 0, "main", status="idle")]
    boats, _ = layout(ags, width, height, {})
    bare = render_harbor(ags, boats, width, height, frame).plain.split("\n")
    piled = render_harbor(ags, boats, width, height, frame, coal=n)
    lines = piled.plain.split("\n")
    styles = {(i // (width + 1), i % (width + 1)): str(sp.style) for sp in piled.spans for i in range(sp.start, sp.end)}
    return {(y, x): (lines[y][x], styles.get((y, x), "")) for y in range(height) for x in range(width)
            if lines[y][x] != bare[y][x]}


def test_each_pile_size_mixes_at_least_three_greys():
    from agent_panel.quay import COAL_SHADES
    for n in (1, 3, 6):
        styles = {style for _, style in coal_cells(n).values()}
        assert len(styles) >= 3, (n, styles)
        assert styles <= set(COAL_SHADES), (n, styles)


def test_the_pile_s_pattern_is_fixed_from_frame_to_frame():
    for n in (1, 3, 6):
        assert coal_cells(n, frame=0) == coal_cells(n, frame=0) == coal_cells(n, frame=7) == coal_cells(n, frame=123)


def test_the_pile_stays_inside_its_old_footprint():
    width, height = 60, 10
    for n, old in _OLD_COAL.items():
        cells = coal_cells(n, width=width, height=height)
        base = max(y for y, _ in cells)
        allowed = {(base - i, width - 7 + dx) for i, row in enumerate(reversed(old))
                   for dx, ch in enumerate(row.center(7)) if ch != " "}
        assert cells and set(cells) <= allowed, (n, sorted(set(cells) - allowed))


def test_coal_shades_line_up_with_the_pile_s_cells():
    from agent_panel.quay import _COAL, COAL_SHADES
    for _, rows, shades in _COAL:
        assert len(rows) == len(shades)
        for row, shade in zip(rows, shades):
            assert len(row) == len(shade)
            for ch, s in zip(row, shade):
                assert (ch == " ") == (s == " ") and (s == " " or 0 <= int(s) < len(COAL_SHADES)), (row, shade)
