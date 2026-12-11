"""Gulls (agent_panel/gulls.py): a check-in's gull flies from its ship's masthead to the flagship's, on blank cells
only, as pure per-frame state."""
import pytest

from agent_panel.effects import fire
from agent_panel.gulls import (CLIMB, GULL_W, MIN_FLIGHT, PERCH_FRAMES, PERCH_STEP, PERCHED, PERCHES, WAIT_CAP,
                               WAIT_MARGIN, WINGS_DOWN, WINGS_UP, Flock, Gull, launch, look, masthead, position,
                               settle, span)
from agent_panel.harbor import compose_harbor, render_harbor
from agent_panel.lanes import WALL, labelled
from agent_panel.sailing import Boat, flagship_boat, layout
from agent_panel.vessels import placed
from agent_panel.weather import BLANK, Weather
from tests.test_tree import ag
from tests.test_weather import fleet

W, H = 72, 15
ALL = Weather(hour=12, fog=True, lit=frozenset({"w/main"}))


def harbor(agents=None, width=W, height=H):
    agents = fleet() if agents is None else agents
    boats, _ = layout(agents, width, height, {})
    return agents, boats


def flying(agents, boats, ships=("v",), width=W, height=H, frame=0, captain=True) -> Flock:
    """A flock with `ships` checked in, launched as the panel does: by the frame's repoint."""
    flock = Flock()
    flock.checkin(ships)
    flock.repoint(agents, boats, width, height, labelled(agents, width, height), frame, captain)
    return flock


def on(flock, agents, boats, frame, width=W, height=H, captain=True):
    """A frame on, as the panel does it: the tick ages, then the frame's repaint repoints."""
    flock.age()
    flock.repoint(agents, boats, width, height, labelled(agents, width, height), frame, captain)


def cells_of(grid, g):
    left, row = span(g, len(grid))
    return {(left + i, row) for i in range(GULL_W)}


def drawn_whole(grid, g) -> bool:
    """The gull's cells show its look this frame, all of them."""
    left, row = span(g, len(grid))
    cells = "".join(c for c, _ in grid[row][left:left + GULL_W])
    return 0 <= left and left + GULL_W <= len(grid[0]) and cells == look(g)


def test_the_gull_is_gull_wide_with_no_blanks_and_flaps():
    assert all(len(x) == GULL_W and " " not in x for x in (WINGS_UP, WINGS_DOWN, PERCHED)) and WINGS_UP != WINGS_DOWN


# The flight: pure state, a frame at a time.

def test_a_gull_takes_off_from_its_masthead_and_lands_on_the_flagships():
    agents, boats = harbor()
    lab = labelled(agents, W, H)
    flock = flying(agents, boats)
    (g,) = flock.gulls
    assert (g.ship, g.age) == ("v", 0)
    assert position(g) == masthead(boats["v/main"], H, lab, 0)  # until the frame is drawn: then clear of its zzz
    grid = compose_harbor(agents, boats, W, H, 0, gulls=flock.gulls)
    assert drawn_whole(grid, g) and abs(position(g)[0] - masthead(boats["v/main"], H, lab, 0)[0]) <= 1
    for f in range(1, g.flight + 1):
        on(flock, agents, boats, f)
    assert g.perched and position(g) == masthead(boats["main"], H, lab, g.flight)


def test_it_perches_then_goes_and_the_flock_is_busy_until_then():
    agents, boats = harbor()
    flock = flying(agents, boats)
    g = flock.gulls[0]
    f = 0
    perched = 0
    while flock.busy():
        perched += g.perched
        f += 1
        on(flock, agents, boats, f)
    assert f == g.flight + PERCH_FRAMES and perched == PERCH_FRAMES
    assert flock.gulls == [] and not flock.busy()


def test_a_flight_takes_its_distance_over_the_speed_never_less_than_the_minimum():
    main = Boat("main", 10.0, 0, 1, "galleon", True)
    far, near = Boat("far", 60.0, 1, 1, "sloop"), Boat("near", 12.0, 1, 1, "sloop")
    mast = masthead(main, H, False, 0)
    assert launch("a", masthead(far, H, False, 0), mast).flight > MIN_FLIGHT
    assert launch("b", masthead(near, H, False, 0), mast).flight == MIN_FLIGHT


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
    on(flock, agents, boats, 1)
    assert (g.tx, g.ty) == masthead(boats["main"], H, lab, 1)
    last = (g.tx, g.ty)
    rest = {k: b for k, b in boats.items() if not b.flagship}
    on(flock, agents, rest, 2)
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
        on(flock, agents, boats, f)
        compose_harbor(agents, boats, W, H, f, gulls=flock.gulls, weather=ALL)


# Who gets a gull.

def test_several_check_ins_at_once_send_several_gulls_each_to_its_own_perch():
    agents, boats = harbor()
    flock = flying(agents, boats, ("v", "w"))
    assert [g.ship for g in flock.gulls] == ["v", "w"]
    main = boats["main"]
    assert [g.dx for g in flock.gulls] == [0, PERCH_STEP * main.direction]  # over the mast, then the bow's side
    assert flock.gulls[0].tx == masthead(main, H, labelled(agents, W, H), 0)[0]


def crowd_harbor(n=7, width=120, height=30):
    agents = [ag("main", None, 0, "main", burn=400_000)] + [
        ag(f"s{i}/main", None, 0, f"s{i}", status="idle", ship=f"s{i}") for i in range(n)]
    boats, _ = layout(agents, width, height, {})
    return agents, boats, [f"s{i}" for i in range(n) if f"s{i}/main" in boats]


def test_check_ins_past_perches_wait_for_a_gull_to_go_then_fly():
    agents, boats, ships = crowd_harbor()
    assert len(ships) >= PERCHES + WAIT_CAP + 1
    flock = flying(agents, boats, ships[:PERCHES + WAIT_CAP + 1], 120, 30)
    assert [g.ship for g in flock.gulls] == ships[:PERCHES]
    assert [w[0] for w in flock.waiting] == ships[PERCHES:PERCHES + WAIT_CAP]  # the one past the cap is dropped
    first = flock.gulls[0]
    f = 0
    while first in flock.gulls:
        f += 1
        on(flock, agents, boats, f, 120, 30)
    nxt = next(g for g in flock.gulls if g.ship == ships[PERCHES])  # the oldest waiting goes first
    assert nxt.age == 0 and len({g.dx for g in flock.gulls}) == len(flock.gulls)  # each its own perch


@pytest.mark.parametrize("width", [200, 260, 400])
def test_a_check_in_waits_out_three_gulls_from_the_far_side_of_any_harbor(width):
    """The longest a gull lives: three from ships at the far end of a wide harbor. A fourth check-in still flies when
    the first goes, however wide the pane: its wait is the longest life left in the flock, plus a margin."""
    agents, boats, ships = crowd_harbor(12, width, 30)
    for s in ships:
        boats[f"{s}/main"].x = float(width - 8)
    flock = flying(agents, boats, ships[:PERCHES + 1], width, 30)
    assert len(flock.gulls) == PERCHES and len(flock.waiting) == 1
    f = 0
    while flock.waiting:
        f += 1
        on(flock, agents, boats, f, width, 30)
    assert [g.ship for g in flock.gulls][-1] == ships[PERCHES]


def test_a_check_in_waits_no_longer_than_the_longest_life_left_and_a_margin():
    agents, boats, ships = crowd_harbor()
    flock = flying(agents, boats, ships[:PERCHES + 1], 120, 30)
    life = max(g.left for g in flock.gulls)
    for g in flock.gulls:
        g.flight += 1000  # they stay up past what the waiting one was promised
    for f in range(1, life + WAIT_MARGIN + 2):
        on(flock, agents, boats, f, 120, 30)
        assert bool(flock.waiting) == (f <= life + WAIT_MARGIN)
    assert [g.ship for g in flock.gulls] == ships[:PERCHES]


def test_a_waiting_check_in_alone_holds_no_full_speed_and_the_queue_stays_capped():
    """With no flagship boat, nothing launches: the check-ins wait WAIT_MARGIN frames, WAIT_CAP of them, and with no
    gull drawn the flock isn't busy."""
    agents, boats, ships = crowd_harbor()
    rest = {k: b for k, b in boats.items() if not b.flagship}
    flock = flying(agents, rest, ships, 120, 30)
    assert flock.gulls == [] and len(flock.waiting) == WAIT_CAP and not flock.busy()
    for f in range(1, WAIT_MARGIN + 2):
        on(flock, agents, rest, f, 120, 30)
    assert flock.waiting == []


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
    flock = flying(agents, boats, ships, width, height)
    main = flagship_boat(boats)
    sh = [fire(main, i) for i in range(2)] if shots and main else []
    for f in range(frames):
        args = (agents, boats, width, height, f, sh, flash)
        yield f, flock, compose_harbor(*args, weather=weather), compose_harbor(*args, weather=weather,
                                                                              gulls=flock.gulls)
        on(flock, agents, boats, f + 1, width, height)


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
    for b in boats.values():  # the ships where this was tuned, at the wall (before lanes.WALL): v's flight over them
        b.x = b.x if b.flagship else b.x - WALL
    boats["main"].direction = facing
    flock = flying(agents, boats, captain=captain)  # v is idle: zzz over its sail
    (g,) = flock.gulls
    seen = perched = aloft = 0
    for f in range(g.flight + PERCH_FRAMES):
        grid = compose_harbor(agents, boats, W, H, f, captain=captain, weather=weather, gulls=flock.gulls)
        if drawn_whole(grid, g):
            seen += 1
            aloft += not g.perched
            if g.perched:
                perched += 1
                left, row = span(g, H)
                assert grid[row + 1][left + GULL_W // 2] != BLANK  # sitting on the mast tip
        on(flock, agents, boats, f + 1, captain=captain)
    # It passes behind what it crosses, so not every frame, but it flies over the lane above's boats and flag
    # rather than through them (a straight line through them showed it whole in 4 of 10 frames aloft). In fog it
    # flies in the fog rows, so it is hidden more there.
    assert seen >= 0.6 * (g.flight + PERCH_FRAMES) and perched == PERCH_FRAMES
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
        on(flock, agents, boats, f + 1, height=8)
    assert shown >= 15


def test_drawing_a_frame_again_draws_it_the_same_and_ages_nothing():
    agents, boats = harbor()
    flock = flying(agents, boats, ("v", "w"))
    first = compose_harbor(agents, boats, W, H, 0, weather=ALL, gulls=flock.gulls)
    before = [(g.age, g.x0, g.y0, g.tx, g.ty) for g in flock.gulls]
    for _ in range(3):
        assert compose_harbor(agents, boats, W, H, 0, weather=ALL, gulls=flock.gulls) == first
    assert [(g.age, g.x0, g.y0, g.tx, g.ty) for g in flock.gulls] == before


TIERS = {"rowboat": 1000, "sloop": 80_000, "galleon": 400_000}


def perch_fleet(tier, flag_status="idle"):
    """A flagship of `tier` (idle: zzz, on the captain's call-out or over its sail when he isn't aboard) and an idle
    ship."""
    return [ag("main", None, 0, "main", status=flag_status, burn=TIERS[tier]),
            ag("v/main", None, 0, "def-41", burn=1000, status="idle", ship="v")]


def perched_flock(agents, boats, n=PERCHES, width=W, height=H, captain=True, weather=None):
    """`n` gulls sent at once, each frame drawn, until all are on their perches; their last frame's grid."""
    flock = flying(agents, boats, ("v",) * n, width, height, captain=captain)
    f = 0
    while True:
        grid = compose_harbor(agents, boats, width, height, f, captain=captain, weather=weather, gulls=flock.gulls)
        if all(g.perched for g in flock.gulls):
            return flock, f, grid
        f += 1
        on(flock, agents, boats, f, width, height, captain)


@pytest.mark.parametrize("tier", TIERS)
@pytest.mark.parametrize("facing", [1, -1])
@pytest.mark.parametrize("where", ["left edge", "middle", "right edge"])
@pytest.mark.parametrize("captain", [True, False])
@pytest.mark.parametrize("flag_status", ["idle", "blocked"])
@pytest.mark.parametrize("weather", [None, ALL], ids=["calm", "weather"])
def test_every_perched_gull_shows_whatever_the_flagship(tier, facing, where, captain, flag_status, weather):
    """Three gulls on their perches, all drawn whole on cells of their own: never on the captain's hat or his
    call-out (lifted under a storm cloud or not), the ship's signal or the cloud, nor off the grid."""
    agents = perch_fleet(tier, flag_status)
    if flag_status == "blocked":
        agents[0].blocked_kind = "permission"
    boats, _ = layout(agents, W, H, {})
    main = boats["main"]
    main.direction = facing
    w = len(placed(main, 0, H, labelled(agents, W, H))[0][0])
    main.x = {"left edge": 0.0, "middle": float(W // 2), "right edge": float(W - w)}[where]
    flock, f, grid = perched_flock(agents, boats, captain=captain, weather=None if weather is None else Weather(
        hour=12, lit=frozenset()))  # a cloud and the sun, no fog: fog dots hide a gull by design
    assert all(drawn_whole(grid, g) for g in flock.gulls), [(g.dx, g.tx, g.ty) for g in flock.gulls]
    assert len(set().union(*(cells_of(grid, g) for g in flock.gulls))) == GULL_W * PERCHES


def test_a_blocked_flagship_s_lifted_call_out_takes_the_mast_perch_and_the_gull_sits_beside_it():
    """Review round 2: a galleon flagship, blocked, under its storm cloud: the captain's ⚑permission is lifted onto
    the masthead row, over the mast. The gull perches clear of it and of the cloud."""
    agents = fleet(1, flagship_blocked=True)
    boats, _ = layout(agents, W, H, {})
    boats["main"].x, boats["main"].direction = 32.0, 1  # mid-harbor, facing right: the call-out ends over the mast
    sky = Weather(hour=12, lit=frozenset())
    flock, f, grid = perched_flock(agents, boats, n=1, weather=sky)
    (g,) = flock.gulls
    row = span(g, H)[1]
    lab = labelled(agents, W, H)
    mx = masthead(boats["main"], H, lab, f)[0]
    bare = compose_harbor(agents, boats, W, H, f, weather=sky)
    assert any(bare[row][mx - 1 + i] != BLANK for i in range(GULL_W))  # the mast perch is taken
    assert g.dx != 0 and drawn_whole(grid, g)
    # The flagship is answered: the mast perch is free again, but the gull stays where it sits (its cells are free).
    agents[0].status, agents[0].blocked_kind = "running", None
    dx = g.dx
    grid = compose_harbor(agents, boats, W, H, f, weather=sky, gulls=flock.gulls)
    assert all(grid[row][mx - 1 + i] == BLANK for i in range(GULL_W)) and g.dx == dx and drawn_whole(grid, g)


def test_gulls_on_perches_that_go_move_to_free_ones_never_onto_each_other(monkeypatch):
    """Gulls sit on their perches; then the flagship blocks (its call-out takes the mast perch) and sails to the
    edge (the bow's perches leave the grid). Each moves only when its own cells are taken, to cells no other gull
    has, and every one stays drawn."""
    agents = perch_fleet("galleon")
    boats, _ = layout(agents, W, H, {})
    main = boats["main"]
    flock, f, grid = perched_flock(agents, boats)
    monkeypatch.setattr("agent_panel.gulls.PERCH_FRAMES", 1000)  # they stay on their perches
    main.x = float(W - len(placed(main, 0, H, labelled(agents, W, H))[0][0]))  # to the right edge
    agents[0].status, agents[0].blocked_kind = "blocked", "permission"
    moved = 0
    for k in range(1, 4):
        on(flock, agents, boats, f + k)
        before = [g.dx for g in flock.gulls]
        bare = compose_harbor(agents, boats, W, H, f + k)
        grid = compose_harbor(agents, boats, W, H, f + k, gulls=flock.gulls)
        assert all(drawn_whole(grid, g) for g in flock.gulls)
        assert len(set().union(*(cells_of(grid, g) for g in flock.gulls))) == GULL_W * PERCHES
        older: set = set()
        for g, dx in zip(flock.gulls, before):
            if dx != g.dx:  # it moved only because its own cells were taken: off the grid, drawn on, or an older gull's
                moved += 1
                left, row = span(g, H)[0] - (g.dx - dx), span(g, H)[1]
                own = {(left + i, row) for i in range(GULL_W)}
                assert not (0 <= left and left + GULL_W <= W) or own & older or any(
                    bare[row][x] != BLANK for x, _ in own)
            older |= cells_of(grid, g)
    assert moved


@pytest.mark.parametrize("tier", TIERS)
def test_a_rowboat_flagship_s_side_perches_keep_off_the_captain_s_hat(tier):
    """The case found in review: facing right, a perch one step astern of the mast landed on the brim."""
    agents = perch_fleet(tier)
    boats, _ = layout(agents, W, H, {})
    for facing in (1, -1):
        boats["main"].direction = facing
        flock = flying(agents, boats, ("v",) * PERCHES)
        for f in range(1, 60):
            on(flock, agents, boats, f)
            grid = compose_harbor(agents, boats, W, H, f, gulls=flock.gulls)
            assert all(drawn_whole(grid, g) for g in flock.gulls if g.perched), f


@pytest.mark.parametrize("tier", TIERS)
@pytest.mark.parametrize("captain", [True, False])
def test_an_idle_ship_s_gull_shows_as_it_takes_off(tier, captain):
    """The ship that just checked in is idle, its zzz on its masthead's row: the gull starts beside it."""
    agents = [ag("main", None, 0, "main", burn=400_000),
              ag("v/main", None, 0, "def-41", burn=TIERS[tier], status="idle", ship="v")]
    boats, _ = layout(agents, W, H, {})
    flock = flying(agents, boats, captain=captain)
    grid = compose_harbor(agents, boats, W, H, 0, captain=captain, gulls=flock.gulls)
    assert "zzz" in "".join(c for row in grid for c, _ in row) and drawn_whole(grid, flock.gulls[0])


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
        real = app.flock.repoint
        app.flock.repoint = lambda *a, **k: launched[-1].extend(g.ship for g in real(*a, **k)) if launched else real(
            *a, **k)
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


def test_a_hidden_harbor_s_gull_doesn_t_hold_the_panel_at_full_speed():
    run, end = checkin_fleet(False), checkin_fleet(True)

    async def hide(app, pilot):
        flying = app.flock.busy()
        await pilot.resize_terminal(80, 6)
        await pilot.pause()
        app.poll()
        return flying, app.query_one("#harbor").display, app.flock.busy(), app._fps
    _, seen = panel([run, end, end], then=hide)
    assert seen == (True, False, False, 2)  # no one could see it: it goes, and holds no full speed


def test_a_panel_that_loses_its_session_drops_its_gulls():
    """The `snap is None` path (no session): the harbor goes, and so do its gulls and check-ins."""
    run, end = checkin_fleet(False), checkin_fleet(True)

    async def lose(app, pilot):
        flying = app.flock.busy()
        app.watcher = None  # the next poll has no snapshot
        app.poll()
        return flying, app.flock.gulls, app.flock.waiting
    _, seen = panel([run, end], then=lose)
    assert seen == (True, [], [])
