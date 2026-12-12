"""The lighthouse (agent_panel/lighthouse.py): on its own rock at the right end of lane 0's top rows, beyond the quay,
drawn last of everything in the harbor on blank cells only (the tower whole or not at all, the beam cell by cell), so
it never covers or moves anything; lit with a turning beam while the follower watches, dark with no beam when not,
and no lighthouse at all by default."""
import dataclasses

import pytest

from agent_panel import lighthouse as lh
from agent_panel.harbor import compose_harbor, render_harbor
from agent_panel.lanes import hull_row, labelled, lane_width
from agent_panel.lighthouse import (LOOK, STEP_S, TOWER_W, TURN, TURN_S, Light, beam_cells, step, tower_at,
                                   tower_cells)
from agent_panel.sailing import layout
from agent_panel.weather import BLANK, SKY_ROWS, Weather
from agent_panel.effects import Shot, advance, fire
from agent_panel.sailing import flagship_boat
from tests.test_gulls import flying, on
from tests.test_pennants import all_ranked, runners
from tests.test_tree import ag
from tests.test_weather import blocked_fleet, fleet

LIT = Light(True, "stream")
DARK = Light(False)
SIZES = [(40, 10), (45, 12), (60, 12), (72, 15), (72, 24), (100, 24), (130, 30)]
SKY = Weather(hour=12, fog=True, lit=frozenset({"w/main", "main"}))


def many(n):
    """A flagship and `n` ships of every tier and state: enough to fill the lanes and overflow into "+N more"."""
    return [ag("main", None, 0, "main", "opus 5.5", burn=400_000)] + [
        ag(f"x{i}/main", None, 0, f"x{i}", burn=(1_000, 80_000, 400_000)[i % 3], ship=f"x{i}",
           status=("running", "idle", "blocked")[i % 3], blocked_kind="question") for i in range(n)]


def fleets():
    return [fleet(), fleet(2, done=3), fleet(3, done=8, flagship_blocked=True), blocked_fleet(4), runners(), many(12),
            many(25)]


def L(light, k):
    """`light` at step `k` of its turn (k * STEP_S seconds turned)."""
    return dataclasses.replace(light, at=k * STEP_S)


def grid(agents, w, h, frame=0, light=None, **kw):
    """The harbor at `frame`, its lighthouse at step `frame` of the turn."""
    boats, _ = layout(agents, w, h, {})
    return compose_harbor(agents, boats, w, h, frame, lighthouse=L(light, frame) if light else None, **kw)


def test_the_broad_checks_do_throw_shots_and_fly_gulls():
    """The extras are what they say: some frame has a shot in flight and some has a gull on the grid."""
    agents = fleet(2, done=3)
    assert any(extras(agents, 72, 15, f)["shots"] for f in range(TURN))
    assert any(extras(agents, 72, 15, f)["gulls"] for f in range(TURN))


def volley(boats, age):
    """Three shots from the flagship, `age` frames out: they arc over the harbor towards the side it faces."""
    main = flagship_boat(boats)
    shots = [fire(main, i) for i in range(3)] if main else []
    for _ in range(age):
        shots = advance(shots)
    return shots


def extras(agents, w, h, frame):
    """The rest of the sky at once: weather with fog and lit clouds, gulls `frame` frames into their flight (TURN
    frames reach the perch), ranks, a full coal pile, the cannon's shots and the gunport flash."""
    boats, _ = layout(agents, w, h, {})
    ships = [a.ship for a in agents if a.parent_id is None and a.ship != "main"][:2]
    flock = flying(agents, boats, ships, w, h, 0)
    for f in range(1, 3 * frame + 1):  # three frames a step: a whole flight within the turn
        on(flock, agents, boats, f, w, h)
    return dict(weather=SKY, gulls=flock.gulls, ranks=all_ranked(agents), coal=9, shots=volley(boats, 2 * frame),
                flash=frame % 3 == 0)


def at(agents, w, h):
    return tower_at(w, h, labelled(agents, w, h))


def test_no_lighthouse_by_default_and_none_draws_nothing():
    agents = fleet(2, done=3)
    boats, _ = layout(agents, 72, 15, {})
    plain = compose_harbor(agents, boats, 72, 15, 3, coal=4)
    assert grid(agents, 72, 15, 3, None, coal=4) == plain
    assert render_harbor(agents, boats, 72, 15, 3, coal=4).plain == render_harbor(
        agents, boats, 72, 15, 3, coal=4, lighthouse=None).plain


@pytest.mark.parametrize("w,h", SIZES)
@pytest.mark.parametrize("light", [LIT, DARK, Light(True, "poll")])
def test_it_only_ever_takes_blank_cells(w, h, light):
    """Whatever else the harbor shows, the lighthouse changes only cells that were blank without it."""
    for agents in fleets():
        for frame in range(TURN):
            for kw in ({}, {"captain": False}, extras(agents, w, h, frame)):
                base = grid(agents, w, h, frame, None, **kw)
                kw = extras(agents, w, h, frame) if "gulls" in kw else kw  # a fresh flock: drawing settles the gulls
                lit = grid(agents, w, h, frame, light, **kw)
                assert all(lit[y][x] == base[y][x] or base[y][x] == BLANK
                           for y in range(h) for x in range(w)), (w, h, frame)


@pytest.mark.parametrize("w,h", SIZES)
def test_the_tower_stands_whole_on_every_harbor_it_fits(w, h):
    """Its cells are never used by anything else, so wherever it stands it is drawn, whole, every frame."""
    for agents in fleets():
        spot = at(agents, w, h)
        assert spot is not None
        for frame in range(TURN):
            kw = extras(agents, w, h, frame)
            g = grid(agents, w, h, frame, LIT, **kw)
            shot = {(x, y) for x, y in shot_cells(kw["shots"], h)}
            assert all(g[y][x] == (ch, style) for x, y, ch, style in tower_cells(L(LIT, frame), *spot)
                       if (x) not in shot)


def test_it_stands_beyond_lane_zeros_water_above_the_coal_and_below_the_fog():
    for w, h in SIZES:
        for agents in fleets():
            lab = labelled(agents, w, h)
            x0, top = at(agents, w, h)
            assert x0 == w - TOWER_W and x0 >= lane_width(0, w)  # past the dock's start: no boat of lane 0 sails here
            assert top >= SKY_ROWS
            assert top + len(LOOK.tower) - 1 <= hull_row(h, 0, lab) - 4  # the tallest coal pile is 3 rows


@pytest.mark.parametrize("w,h,lab", [(72, 9, False), (72, 10, True), (39, 24, False), (20, 15, False)])
def test_it_drops_on_a_short_or_narrow_harbor(w, h, lab):
    """Under 10 rows (11 with labels) its top would reach the fog rows; under 40 columns there is no dock."""
    assert tower_at(w, h, lab) is None


def test_the_shortest_harbors_it_stands_on():
    assert tower_at(72, 10, False) is not None and tower_at(72, 11, True) is not None


def test_dark_has_no_beam_and_an_unlit_lantern_in_grey():
    agents = fleet(2, done=3)
    x0, top = at(agents, 72, 15)
    lr, lc = LOOK.lantern
    for frame in range(TURN):
        assert beam_cells(L(DARK, frame), x0, top, 72) == []
        g = grid(agents, 72, 15, frame, DARK, coal=4)
        assert g[top + lr][x0 + lc] == LOOK.out
        row = top + lr
        assert all(g[row][x] == grid(agents, 72, 15, frame, None, coal=4)[row][x] for x in range(x0))
        assert all("yellow" not in s for _, _, _, s in tower_cells(L(DARK, frame), x0, top))


def test_lit_the_beam_turns_out_left_and_back_flashes_and_glints_right():
    x0, top = 67, 5
    lengths = [len([c for c in beam_cells(L(LIT, f), x0, top, 72) if c[0] < x0]) for f in range(TURN)]
    rights = [len([c for c in beam_cells(L(LIT, f), x0, top, 72) if c[0] >= x0]) for f in range(TURN)]
    assert max(lengths) >= 10 and 0 in lengths and lengths != sorted(lengths)
    assert max(rights) == 1
    flashes = [f for f in range(TURN) if (LOOK.flash[0], LOOK.flash[1]) in [(c, s) for *_, c, s in
                                                                            tower_cells(L(LIT, f), x0, top)]]
    assert len(flashes) == 1
    assert all(y == top + LOOK.lantern[0] for f in range(TURN) for _, y, _, _ in beam_cells(L(LIT, f), x0, top, 72))
    assert lengths == [len([c for c in beam_cells(L(LIT, f + TURN), x0, top, 72) if c[0] < x0]) for f in range(TURN)]


def test_the_beam_starts_next_to_the_lantern_and_reaches_out_contiguously():
    x0, top = 67, 5
    for f in range(TURN):
        xs = sorted(x for x, *_ in beam_cells(L(LIT, f), x0, top, 72) if x < x0 + 1)
        if xs:
            assert xs == list(range(xs[0], xs[-1] + 1)) and xs[-1] == x0  # the cell left of the housing


def test_the_beam_passes_behind_whatever_is_on_its_row():
    """A cell of its row that something else holds keeps it; the beam takes the blank ones around it."""
    agents = fleet(2, done=3)
    x0, top = at(agents, 72, 15)
    f = max(range(TURN), key=lambda k: len(beam_cells(L(LIT, k), x0, top, 72)))
    boats, _ = layout(agents, 72, 15, {})
    g = compose_harbor(agents, boats, 72, 15, f, coal=4)
    held = x0 - 4
    g[top][held] = ("X", "red")
    lh.draw_lighthouse(g, L(LIT, f), labelled(agents, 72, 15))
    assert g[top][held] == ("X", "red")
    assert g[top][held - 1][0] in {ch for ch, _ in LOOK.beam} and g[top][held + 1][0] in {ch for ch, _ in LOOK.beam}


def test_a_taken_tower_cell_hides_the_whole_lighthouse_beam_and_all():
    agents = fleet(2, done=3)
    x0, top = at(agents, 72, 15)
    boats, _ = layout(agents, 72, 15, {})
    g = compose_harbor(agents, boats, 72, 15, 3, coal=4)
    g[top + 1][x0 + 2] = ("X", "red")
    before = [row[:] for row in g]
    lh.draw_lighthouse(g, L(LIT, 3), labelled(agents, 72, 15))
    assert g == before


@pytest.mark.parametrize("detector", ["poll", "once", "bash"])
def test_a_fallback_detector_dims_the_beam_and_the_lamp_and_never_flashes(detector):
    x0, top = 67, 5
    light = Light(True, detector)
    assert light.fallback
    beam_styles = {s for _, s in LOOK.beam}
    for f in range(TURN):
        assert {s for *_, s in beam_cells(L(light, f), x0, top, 72)}.isdisjoint(beam_styles - {s for _, s in LOOK.dim})
        assert LOOK.flash not in [(c, s) for *_, c, s in tower_cells(L(light, f), x0, top)]
        xs = [x for x, *_ in beam_cells(L(light, f), x0, top, 72)]
        assert xs == [x for x, *_ in beam_cells(L(LIT, f), x0, top, 72)]


@pytest.mark.parametrize("detector", ["stream", "waiting", None, "something-new"])
def test_stream_waiting_and_unnamed_detectors_show_the_full_beam(detector):
    x0, top = 67, 5
    light = Light(True, detector)
    assert not light.fallback
    for f in range(TURN):
        assert beam_cells(L(light, f), x0, top, 72) == beam_cells(L(LIT, f), x0, top, 72)
        assert tower_cells(L(light, f), x0, top) == tower_cells(L(LIT, f), x0, top)


def test_not_watching_is_dark_whatever_the_detector():
    assert not Light(False, "poll").fallback
    assert beam_cells(L(Light(False, "stream"), 3), 67, 5, 72) == []


def test_the_look_is_well_formed():
    assert all(len(r) == TOWER_W for r in LOOK.tower) and len(LOOK.tower) == lh.TOWER_ROWS
    assert len(LOOK.styles) == len(LOOK.dark) == len(LOOK.tower)
    assert all(isinstance(s, str) or len(s) == TOWER_W for s in LOOK.styles + LOOK.dark)
    assert LOOK.tower[LOOK.lantern[0]][LOOK.lantern[1]] != " "


def shot_cells(shots, h):
    """The grid cells the shots and their splashes may take (effects.overlay), generously."""
    out = set()
    for s in shots:
        x = int(round(s.x))
        out |= {(x + dx, h - 1 - 1) for dx in (-1, 0, 1)} if s.splash else {(x, h - 1 - int(round(s.y)))}
    return out


@pytest.mark.parametrize("weather", [None, SKY])
def test_a_shot_through_the_tower_takes_one_cell_for_a_frame_not_the_lighthouse(weather):
    """Shots can arc through its cells: it is decided on the harbor without them (as storm clouds are), so a shot
    passing takes its one cell and the rest of the tower and the beam stay."""
    agents = fleet(2, done=3)
    w, h = 72, 15
    x0, top = at(agents, w, h)
    f = max(range(TURN), key=lambda k: len(beam_cells(L(LIT, k), x0, top, w)))
    boats, _ = layout(agents, w, h, {})
    hit = (x0 + 2, top + 1)
    shot = Shot(x=hit[0], y=h - 1 - hit[1], vx=1.0)
    g = compose_harbor(agents, boats, w, h, f, [shot], coal=4, weather=weather, lighthouse=L(LIT, f))
    assert g[hit[1]][hit[0]] == ("*", "bold bright_yellow")
    cells = tower_cells(L(LIT, f), x0, top) + beam_cells(L(LIT, f), x0, top, w)
    assert all(g[y][x] == (ch, st) for x, y, ch, st in cells if (x, y) != hit)


def test_without_shots_a_taken_cell_still_hides_it_whole():
    """`shown` given by the composer only when shots fly; otherwise the grid decides, whole or not at all."""
    agents = fleet(2, done=3)
    boats, _ = layout(agents, 72, 15, {})
    g = compose_harbor(agents, boats, 72, 15, 3, coal=4)
    before = [row[:] for row in g]
    lh.draw_lighthouse(g, L(LIT, 3), labelled(agents, 72, 15), shown=False)
    assert g == before


def test_a_turn_takes_three_seconds_at_any_frame_rate():
    """By time, not frames: sampled at the panel's 2 fps (0.5 s) every step shows once a turn, flash and glint
    included; at 10 fps (0.1 s) the same steps in the same order, each five frames long."""
    assert TURN_S == 3.0
    idle = [step(Light(True, at=n * 0.5)) for n in range(6)]
    busy = [step(Light(True, at=n * 0.1 + 1e-9)) for n in range(30)]
    assert idle == list(LOOK.turn)
    assert busy == [s for s in LOOK.turn for _ in range(5)]
    assert any(f for *_, f in idle) and any(r for _, r, _ in idle)
    assert step(Light(True, at=4.0)) == step(Light(True, at=1.0))  # only its place in the turn matters


def test_the_beam_never_reads_the_clock(monkeypatch):
    """Drawing is pure: the same Light draws the same cells whatever the time is."""
    import time
    a = beam_cells(L(LIT, 1), 67, 5, 72)
    monkeypatch.setattr(time, "time", lambda: 1e12)
    monkeypatch.setattr(time, "monotonic", lambda: 1e12)
    assert beam_cells(L(LIT, 1), 67, 5, 72) == a
