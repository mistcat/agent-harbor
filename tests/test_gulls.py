"""Gulls (agent_panel/gulls.py): a check-in's gull flies from its ship's masthead to the flagship's, on blank cells
only, as pure per-frame state."""
import pytest

from agent_panel.effects import fire
from agent_panel.gulls import (CLIMB, GULL_W, MIN_FLIGHT, PERCHED, WINGS_DOWN, WINGS_UP, PERCH_DX, PERCH_FRAMES, Flock, Gull, span,
                               advance, launch, look, masthead, position)
from agent_panel.harbor import compose_harbor, render_harbor
from agent_panel.lanes import labelled
from agent_panel.sailing import Boat, flagship_boat, layout
from agent_panel.weather import BLANK, Weather
from tests.test_tree import ag
from tests.test_weather import fleet

W, H = 72, 15
ALL = Weather(hour=12, fog=True, lit=frozenset({"w/main"}))


def harbor(agents=None, width=W, height=H):
    agents = fleet() if agents is None else agents
    boats, _ = layout(agents, width, height, {})
    return agents, boats


def flying(agents, boats, ships=("v",), width=W, height=H, frame=0) -> Flock:
    flock = Flock()
    flock.launch(ships, agents, boats, width, height, frame)
    return flock


def drawn_whole(grid, g) -> bool:
    """The gull's cells show its look this frame, all of them."""
    left, row = span(g, len(grid))
    return 0 <= left and left + GULL_W <= len(grid[0]) and "".join(c for c, _ in grid[row][left:left + GULL_W]) == look(g)


def test_the_gull_is_gull_wide_with_no_blanks_and_flaps():
    assert all(len(x) == GULL_W and " " not in x for x in (WINGS_UP, WINGS_DOWN, PERCHED)) and WINGS_UP != WINGS_DOWN


# The flight: pure state, a frame at a time.

def test_a_gull_takes_off_from_its_masthead_and_lands_on_the_flagships():
    agents, boats = harbor()
    lab = labelled(agents, W, H)
    flock = flying(agents, boats)
    (g,) = flock.gulls
    assert (g.ship, g.age) == ("v", 0)
    assert position(g) == masthead(boats["v/main"], H, lab, 0)
    for f in range(1, g.flight + 1):
        flock.advance(agents, boats, W, H, f)
    assert g.perched and position(g) == masthead(boats["main"], H, lab, g.flight)


def test_it_perches_then_goes_and_the_flock_is_busy_until_then():
    agents, boats = harbor()
    flock = flying(agents, boats)
    g = flock.gulls[0]
    f = 0
    while flock.busy():
        f += 1
        flock.advance(agents, boats, W, H, f)
    assert f == g.flight + PERCH_FRAMES + 1
    assert flock.gulls == [] and not flock.busy()


def test_a_flight_takes_its_distance_over_the_speed_never_less_than_the_minimum():
    main = Boat("main", 10.0, 0, 1, "galleon", True)
    far, near = Boat("far", 60.0, 1, 1, "sloop"), Boat("near", 12.0, 1, 1, "sloop")
    assert launch("a", far, main, H, False, 0).flight > MIN_FLIGHT
    assert launch("b", near, main, H, False, 0).flight == MIN_FLIGHT


@pytest.mark.parametrize("y0,ty", [(5.0, 5.0), (11.0, 7.0), (4.0, 9.0)])
def test_it_climbs_off_its_mast_peaks_over_the_higher_end_and_drops_onto_its_perch(y0, ty):
    g = Gull("a", 0.0, y0, 40.0, ty, 20)
    path = []
    for _ in range(21):
        path.append(position(g))
        g.age += 1
    (xa, ya), (xb, yb) = path[0], path[-1]
    assert (xa, ya, xb, yb) == (0.0, y0, 40.0, ty)
    assert path[10][1] == pytest.approx(max(y0, ty) + CLIMB) and path[10][0] == 20.0
    # Never below the straight line between its ends (the old path), and above the higher masthead for the middle
    # half of the flight, where it crosses the boats between.
    assert all(y >= y0 + (ty - y0) * x / 40 - 1e-9 for x, y in path)
    assert all(y > max(y0, ty) for _, y in path[5:16])


def test_its_wings_beat_in_the_air_and_fold_on_the_perch():
    g = Gull("a", 0.0, 5.0, 40.0, 5.0, 20)
    seen = []
    for _ in range(g.flight):
        seen.append(look(g))
        g.age += 1
    assert set(seen) == {WINGS_UP, WINGS_DOWN} and look(g) == PERCHED


def test_it_follows_a_sailing_flagship_and_keeps_its_last_perch_when_the_flagship_is_gone():
    agents, boats = harbor()
    lab = labelled(agents, W, H)
    flock = flying(agents, boats)
    g = flock.gulls[0]
    boats["main"].x += 5  # the flagship sails on
    flock.advance(agents, boats, W, H, 1)
    assert (g.tx, g.ty) == masthead(boats["main"], H, lab, 1)
    last = (g.tx, g.ty)
    rest = {k: b for k, b in boats.items() if not b.flagship}
    advance(flock.gulls, rest, H, lab, 2)
    assert (g.tx, g.ty) == last and g.age == 2


def test_advancing_reads_no_clock(monkeypatch):
    import time

    def boom(*_):
        raise AssertionError("the clock was read")
    monkeypatch.setattr(time, "time", boom)
    monkeypatch.setattr(time, "monotonic", boom)
    agents, boats = harbor()
    flock = flying(agents, boats)
    for f in range(40):
        flock.advance(agents, boats, W, H, f)
        compose_harbor(agents, boats, W, H, f, gulls=flock.gulls, weather=ALL)


# Who gets a gull.

def test_several_check_ins_at_once_send_several_gulls_each_to_its_own_perch():
    agents, boats = harbor()
    flock = flying(agents, boats, ("v", "w"))
    assert [g.ship for g in flock.gulls] == ["v", "w"]
    assert [g.slot for g in flock.gulls] == [0, 1]
    assert flock.gulls[1].tx - flock.gulls[0].tx == PERCH_DX[1]


def test_a_perch_frees_up_when_its_gull_goes_and_no_more_gulls_than_perches_fly():
    agents = [ag("main", None, 0, "main", burn=400_000)] + [
        ag(f"s{i}/main", None, 0, f"s{i}", status="idle", ship=f"s{i}") for i in range(7)]
    boats, _ = layout(agents, 120, 30, {})
    ships = [f"s{i}" for i in range(7) if f"s{i}/main" in boats]
    assert len(ships) > len(PERCH_DX)
    flock = Flock()
    assert len(flock.launch(ships, agents, boats, 120, 30, 0)) == len(PERCH_DX)
    first = flock.gulls[0]
    flock.gulls = flock.gulls[1:]  # gone
    (g,) = flock.launch(ships[:1], agents, boats, 120, 30, 1)
    assert g.slot == first.slot


@pytest.mark.parametrize("ships,drop", [(("nope",), None), (("v",), "v/main"), (("v",), "main"), (("",), None)])
def test_no_gull_without_both_boats_or_for_the_flagship_itself(ships, drop):
    agents, boats = harbor()
    boats.pop(drop, None)  # the ship's or the flagship's boat isn't on the water ("+N more")
    assert flying(agents, boats, ships).gulls == []


# Drawing: on blank cells only, after everything else.

def scenes():
    """(name, agents, width, height, weather, shots, flash): weather on and off, shots and the gunport flash, a
    storm cloud with fog and the sun, the dock, "+N more", labels, a short harbor."""
    crowd = [ag("main", None, 0, "main", burn=400_000)] + [
        ag(f"s{i}/main", None, 0, f"s{i}", status="idle", ship=f"s{i}") for i in range(12)] + [
        ag("v/main", None, 0, "def-41", status="idle", ship="v")]
    return [("plain", fleet(), W, H, None, False, False),
            ("weather", fleet(), W, H, ALL, False, False),
            ("night, no storm", fleet(), W, H, Weather(hour=23), False, False),
            ("shots", fleet(), W, H, ALL, True, True),
            ("docked", fleet(1, done=4), 90, 18, ALL, False, False),
            ("crowd", crowd, 60, 16, ALL, False, False),
            ("flagship blocked", fleet(1, flagship_blocked=True), W, H, ALL, False, False),
            ("short", fleet(), W, 8, ALL, False, False)]


def run(agents, width, height, weather, shots, flash, frames=60, ships=("v", "w")):
    """Every frame of a flight, composed with and without the gulls."""
    boats, _ = layout(agents, width, height, {})
    flock = Flock()
    flock.launch(ships, agents, boats, width, height, 0)
    main = flagship_boat(boats)
    sh = [fire(main, i) for i in range(2)] if shots and main else []
    for f in range(frames):
        args = (agents, boats, width, height, f, sh, flash)
        yield f, flock, compose_harbor(*args, weather=weather), compose_harbor(*args, weather=weather,
                                                                              gulls=flock.gulls)
        flock.advance(agents, boats, width, height, f + 1)


@pytest.mark.parametrize("scene", scenes(), ids=lambda s: s[0])
def test_a_gull_changes_only_blank_cells_and_is_drawn_whole_or_not_at_all(scene):
    _, agents, width, height, weather, shots, flash = scene
    for f, flock, bare, drawn in run(agents, width, height, weather, shots, flash):
        changed = {(x, y) for y in range(height) for x in range(width) if bare[y][x] != drawn[y][x]}
        assert all(bare[y][x] == BLANK for x, y in changed), f
        # Every changed cell belongs to a gull drawn whole: no half-gull where a cell was taken.
        whole = set()
        for g in flock.gulls:
            left, row = span(g, height)
            if drawn_whole(drawn, g) and all(bare[row][left + i] == BLANK for i in range(GULL_W)):
                whole |= {(left + i, row) for i in range(GULL_W)}
        assert changed == whole, f


@pytest.mark.parametrize("scene", scenes(), ids=lambda s: s[0])
def test_no_gulls_draws_the_same_harbor(scene):
    _, agents, width, height, weather, shots, flash = scene
    boats, _ = layout(agents, width, height, {})
    for f in range(8):
        args = (agents, boats, width, height, f, [], flash)
        assert compose_harbor(*args, weather=weather) == compose_harbor(*args, weather=weather, gulls=())
    assert render_harbor(agents, boats, width, height, 0) == render_harbor(agents, boats, width, height, 0, gulls=[])


@pytest.mark.parametrize("captain", [True, False])
@pytest.mark.parametrize("facing", [1, -1])
@pytest.mark.parametrize("weather", [None, ALL], ids=["calm", "weather"])
def test_a_gull_is_seen_for_most_of_its_flight_and_on_its_perch(captain, facing, weather):
    agents = fleet()
    boats, _ = layout(agents, W, H, {})
    boats["main"].direction = facing
    flock = Flock()
    (g,) = flock.launch(("v",), agents, boats, W, H, 0)  # v is idle: zzz over its sail
    seen = perched = aloft = 0
    for f in range(g.flight + PERCH_FRAMES + 1):
        grid = compose_harbor(agents, boats, W, H, f, captain=captain, weather=weather, gulls=flock.gulls)
        if drawn_whole(grid, g):
            seen += 1
            aloft += not g.perched
            if g.perched:
                perched += 1
                left, row = span(g, H)
                assert grid[row + 1][left + GULL_W // 2] != BLANK  # sitting on the mast tip
        flock.advance(agents, boats, W, H, f + 1)
    # It passes behind what it crosses, so not every frame, but it flies over the lane above's boats and flag
    # rather than through them (a straight line through them showed it whole in 4 of 10 frames aloft). In fog it
    # flies in the fog rows, so it is hidden more there.
    assert seen >= 0.6 * (g.flight + PERCH_FRAMES + 1) and perched >= PERCH_FRAMES
    if weather is None:
        assert aloft >= 0.6 * g.flight


def test_a_gull_flies_in_a_short_harbor_without_weather():
    agents, boats = harbor(height=8)
    flock = flying(agents, boats, height=8)
    assert flock.gulls
    shown = 0
    for f in range(30):
        grid = compose_harbor(agents, boats, W, 8, f, weather=ALL, gulls=flock.gulls)
        shown += drawn_whole(grid, flock.gulls[0]) if flock.gulls else 0
        flock.advance(agents, boats, W, 8, f + 1)
    assert shown >= 15


def test_drawing_leaves_the_gulls_as_they_were():
    agents, boats = harbor()
    flock = flying(agents, boats, ("v", "w"))
    before = [(g.age, g.tx, g.ty) for g in flock.gulls]
    for _ in range(3):
        compose_harbor(agents, boats, W, H, 0, weather=ALL, gulls=flock.gulls)
    assert [(g.age, g.tx, g.ty) for g in flock.gulls] == before


# ---- live wiring (app.py): a gull from each check-in the ship's log sees, on a controller's panel ----

def checkin_fleet(a_ended: bool, controller: bool = True, rex_age=0.0, a_here: bool = True):
    """The flagship, ship a (running, or its turn ended) and ship b (idle, its turn ended from the start)."""
    from tests.test_fleet_sounds import fleet_snap
    ships = {"b": ("idle", True)}
    if a_here:
        ships["a"] = ("idle", True) if a_ended else ("running", False)
    return fleet_snap(controller=controller, rex_age=rex_age, **ships)


def panel(snaps, size=(80, 30), then=None):
    """Polls an AgentPanelApp (silent, its timer left alone) through `snaps` (None: a failed poll); on_mount reads the
    first. Returns the ships each poll launched a gull for, and `then(app)`'s result, run inside the app."""
    import asyncio
    from pathlib import Path
    from agent_panel.app import AgentPanelApp
    from agent_panel.sound import Boomer
    from tests.test_weather import Scripted
    launched, out = [], {}

    async def go():
        app = AgentPanelApp(Scripted(*snaps), Path("/proj/demo"), boomer=Boomer(False))
        real = app.flock.launch
        app.flock.launch = lambda *a, **k: launched[-1].extend(g.ship for g in real(*a, **k))
        async with app.run_test(size=size) as pilot:
            for _ in snaps[1:]:
                launched.append([])
                app.poll()
            if then:
                out["then"] = await then(app, pilot)
    asyncio.run(go())
    return launched, out.get("then")


def test_a_live_check_in_sends_one_gull_at_full_speed_until_it_goes():
    run, end = checkin_fleet(False), checkin_fleet(True)

    async def fps(app, pilot):
        seen = [app._fps, [g.ship for g in app.flock.gulls]]
        g = app.flock.gulls[0]
        for _ in range(g.flight + PERCH_FRAMES + 1):
            app.tick()
        app.poll()
        return seen + [app._fps, app.flock.gulls]
    launched, seen = panel([run, run, end, end], then=fps)
    assert launched == [[], ["a"], []]
    assert seen == [10, ["a"], 2, []]  # the fleet is idle (2 fps) once the gull has gone


def test_no_gull_for_a_turn_already_over_at_the_first_rex_read():
    end = checkin_fleet(True)
    assert panel([checkin_fleet(True, rex_age=None), end, end, end])[0] == [[], [], []]
    assert panel([end, end, end])[0] == [[], []]


def test_no_second_gull_from_a_failed_poll_or_a_failed_rex_read():
    run, end = checkin_fleet(False), checkin_fleet(True)
    assert panel([run, end, None, end, checkin_fleet(True, rex_age=None), end])[0] == [["a"], [], [], [], []]


def test_no_second_gull_from_a_ship_missing_from_one_snapshot():
    run, end = checkin_fleet(False), checkin_fleet(True)
    assert panel([run, end, checkin_fleet(True, a_here=False), end])[0] == [["a"], [], []]


def test_a_new_turn_s_check_in_sends_another_gull():
    run, end = checkin_fleet(False), checkin_fleet(True)
    assert panel([run, end, run, end])[0] == [["a"], [], ["a"]]


def test_no_gull_on_an_agent_s_panel():
    assert panel([checkin_fleet(False, controller=False), checkin_fleet(True, controller=False)])[0] == [[]]


def test_a_check_in_with_the_harbor_hidden_sends_no_late_gull():
    run, end = checkin_fleet(False), checkin_fleet(True)

    async def show(app, pilot):
        hidden = app.query_one("#harbor").display
        await pilot.resize_terminal(80, 30)
        await pilot.pause()
        app.paint()
        return hidden, app.query_one("#harbor").display, app.flock.gulls
    launched, (hidden, shown, gulls) = panel([run, end], size=(80, 6), then=show)
    assert (hidden, shown, gulls) == (False, True, [])


def test_gulls_age_on_the_tick_only_and_perch_on_the_mast_in_the_frame_drawn():
    import agent_panel.app as app_mod
    run, end = checkin_fleet(False), checkin_fleet(True)
    drawn = []
    real = app_mod.render_harbor

    def spy(*a, gulls=(), **k):
        drawn.append([(g.age, g.tx, g.ty) for g in gulls])
        return real(*a, gulls=gulls, **k)

    async def sail(app, pilot):
        app_mod.render_harbor = spy
        try:
            g = app.flock.gulls[0]
            age, tx, ty = g.age, g.tx, g.ty
            app.paint()
            app.paint()
            painted = g.age
            app.tick()
            ticked = g.age
            app.boats["main"].x += 5  # the flagship sails 5 cells on
            app.paint()
            return age, painted, ticked, tx, ty
        finally:
            app_mod.render_harbor = real
    _, (age, painted, ticked, tx, ty) = panel([run, end], then=sail)
    assert painted == age and ticked == age + 1
    assert drawn[-1] == [(age + 1, tx + 5, ty)]  # the perch moved with the mast before that frame was drawn
