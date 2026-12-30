"""The lighthouse (agent_panel/lighthouse.py) and its strip (lighthouse.reserve_for): a 4-row tower at the right
wall, four clear rows above the tallest coal pile; the lanes whose drawing reaches it end short of the wall while it
stands, and in them a blocked ship keeps its whole flag and cloud clear too, so no boat, flag or cloud, placed or
sailing, goes under it, and a boat caught there moves out once and holds; every other lane, and every harbor without
a lighthouse, is laid out as before. Drawn last, cell by cell on blank cells only; lit with a 3 s turn stepped by the
panel's ticks, dark with no beam, none by default."""
import dataclasses
import time

import pytest

from agent_panel import lighthouse as lh
from agent_panel.effects import Shot, advance, fire
from agent_panel.gulls import GULL_W, span
from agent_panel.harbor import compose_harbor, render_harbor
from agent_panel.quay import COAL_MAX_ROWS
from agent_panel.lanes import SKY_ROWS, Reserve, hull_row, labelled, lane_count, lane_width
from agent_panel.lighthouse import (BEAM, DIM, FLASH, GAP, LANTERN, OUT, STEP_TENTHS, STRIP_W, TOWER,
                                    TOWER_ROWS, TOWER_W, TURN, TURN_S, TURN_STEPS, Beam, Light, beam_cells,
                                    lighthouse_at, reserve_for, step, tower_cells)
from agent_panel.sailing import Boat, _width, bounds, flagship_boat, layout
from agent_panel.sailing import step as sail
from agent_panel.weather import BLANK, Weather
from tests.test_gulls import flying, on
from tests.test_pennants import all_ranked, runners
from tests.test_tree import ag
from tests.test_weather import blocked_fleet, fleet

LIT = Light(True, "stream")
DARK = Light(False)
SIZES = [(40, 16), (45, 17), (60, 18), (72, 16), (72, 24), (100, 24), (130, 30)]
SKY = Weather(hour=12, fog=True, lit=frozenset({"w/main", "main"}))


def many(n, running=True):
    """A flagship and `n` ships of every tier and state: enough to fill the lanes and overflow into "+N more"."""
    states = ("running", "idle", "blocked") if running else ("idle", "idle", "blocked")
    return [ag("main", None, 0, "main", "opus 5.5", burn=400_000, status="running" if running else "idle")] + [
        ag(f"x{i}/main", None, 0, f"x{i}", burn=(1_000, 80_000, 400_000)[i % 3], ship=f"x{i}",
           status=states[i % 3], blocked_kind="question") for i in range(n)]


def fleets():
    return [fleet(), fleet(2, done=3), fleet(3, done=8, flagship_blocked=True), blocked_fleet(4), runners(), many(12),
            many(25)]


def L(light, k):
    """`light` at step `k` of its turn (k steps of STEP_TENTHS tenths of a second turned)."""
    return dataclasses.replace(light, turn=k * STEP_TENTHS)


def strip(agents, w, h):
    return reserve_for(agents, w, h, labelled(agents, w, h))


def boats_of(agents, w, h):
    """The boats as a panel showing the lighthouse lays them out: with its strip."""
    return layout(agents, w, h, {}, strip(agents, w, h))[0]


def grid(agents, w, h, frame=0, light=None, boats=None, **kw):
    """The harbor at `frame`, its lighthouse at step `frame` of the turn, its boats laid out with the strip."""
    boats = boats_of(agents, w, h) if boats is None else boats
    return compose_harbor(agents, boats, w, h, frame, lighthouse=L(light, frame) if light else None, **kw)


def volley(boats, age):
    """Three shots from the flagship, `age` frames out: they arc over the harbor towards the side it faces."""
    main = flagship_boat(boats)
    shots = [fire(main, i) for i in range(3)] if main else []
    for _ in range(age):
        shots = advance(shots)
    return shots


def extras(agents, w, h, frame):
    """The rest of the sky at once: weather with fog and lit clouds, gulls well into their flight, ranks, a full coal
    pile, the cannon's shots and the gunport flash."""
    boats = boats_of(agents, w, h)
    ships = [a.ship for a in agents if a.parent_id is None and a.ship != "main"][:2]
    flock = flying(agents, boats, ships, w, h, 0)
    for f in range(1, 4 * frame + 1):
        on(flock, agents, boats, f, w, h)
    return dict(weather=SKY, gulls=flock.gulls, ranks=all_ranked(agents), coal=9, shots=volley(boats, 2 * frame),
                flash=frame % 3 == 0)


def shot_cells(shots, h):
    """The grid cells the shots and their splashes may take (effects.overlay), generously."""
    out = set()
    for s in shots:
        x = int(round(s.x))
        out |= {(x + dx, h - 2) for dx in (-1, 0, 1)} if s.splash else {(x, h - 1 - int(round(s.y)))}
    return out


def gull_cells(gulls, h):
    return {(span(g, h)[0] + i, span(g, h)[1]) for g in gulls for i in range(GULL_W)}


def at(agents, w, h):
    return lighthouse_at(w, h, labelled(agents, w, h))


def in_strip(b, w, r):
    """Whether boat `b` sits past the right limit its lane has with the strip."""
    return b.lane in r.lanes and b.x > bounds(lane_width(b.lane, w, r), _width(b), b.flagship)[1]


# Where it stands ------------------------------------------------------------------------------------------------------

def test_no_lighthouse_by_default_and_none_draws_nothing():
    agents = fleet(2, done=3)
    boats, _ = layout(agents, 72, 20, {})
    plain = compose_harbor(agents, boats, 72, 20, 3, coal=4)
    assert compose_harbor(agents, boats, 72, 20, 3, coal=4, lighthouse=None) == plain
    assert render_harbor(agents, boats, 72, 20, 3, coal=4).plain == render_harbor(
        agents, boats, 72, 20, 3, coal=4, lighthouse=None).plain


@pytest.mark.parametrize("lab", [False, True])
def test_it_stands_at_the_right_wall_with_clear_rows_over_the_tallest_coal(lab):
    """Its rock GAP rows above the top of the tallest pile (which stands on lane 0's planks), measured
    from that pile so the gap holds however long the queue; its top row clear of the fog's rows."""
    for w in (40, 72, 160):
        for h in range(8, 61):
            spot = lighthouse_at(w, h, lab)
            if spot is None:
                continue
            x0, top = spot
            rock = top + TOWER_ROWS - 1
            pile_top = hull_row(h, 0, lab) - COAL_MAX_ROWS
            assert x0 == w - TOWER_W and top >= SKY_ROWS
            assert pile_top - rock - 1 == GAP == 4


def test_the_rows_between_the_rock_and_the_tallest_pile_stay_clear():
    """Drawn with the tallest pile and a full fleet: the GAP rows under the rock, in its columns, are
    blank."""
    for w, h in SIZES:
        agents = many(30)
        x0, top = at(agents, w, h)
        g = grid(agents, w, h, 0, LIT, coal=9)
        rock = top + TOWER_ROWS - 1
        assert all(g[y][x] == BLANK for y in range(rock + 1, rock + 1 + GAP) for x in range(x0, w))


@pytest.mark.parametrize("w,h,lab,shown", [(72, 14, False, False), (72, 15, False, True), (72, 15, True, False),
                                           (72, 16, True, True), (39, 30, False, False), (40, 30, False, True)])
def test_the_height_and_width_it_needs(w, h, lab, shown):
    """15 rows (16 with labels) and 40 columns; every taller or wider harbor too."""
    assert (lighthouse_at(w, h, lab) is not None) == shown
    if shown:
        assert all(lighthouse_at(w + dw, h + dh, lab) for dw in range(0, 80, 7) for dh in range(0, 40))


def test_the_look_is_four_rows_lantern_on_top_rock_below():
    from agent_panel.lighthouse import DARK_STYLES, STYLES
    assert len(TOWER) == TOWER_ROWS == 4 and all(len(r) == TOWER_W for r in TOWER)
    assert len(STYLES) == len(DARK_STYLES) == len(TOWER)
    assert all(isinstance(s, str) or len(s) == TOWER_W for s in STYLES + DARK_STYLES)
    assert LANTERN[0] == 0 and TOWER[0][LANTERN[1]] != " "


# The strip ------------------------------------------------------------------------------------------------------------

KINDS = ("question", "permission", "a-very-long-free-text-kind")  # Rex's kinds are free text


def lone_ship(n, burn, kind, w, h, right=True, direction=1):
    """(agents, boats, lab, reserve): a flagship (off the water's right end) and one blocked ship of `burn`'s tier
    alone in lane `n`, as far right as its lane lets it (sailing.limits, with the lighthouse's strip, its whole drawn
    width, when `right`; else the lane as it is without the strip), facing `direction`. `lab` is the harbor's, as the
    composer works it out from these agents."""
    from agent_panel.boats import tier
    from agent_panel.sailing import footprint, limits
    agents = [ag("main", None, 0, "main", "opus 5.5", burn=400_000, status="idle"),
              ag("s/main", None, 0, "s", burn=burn, ship="s", status="blocked", blocked_kind=kind)]
    lab = labelled(agents, w, h)
    r = reserve_for(agents, w, h, lab)
    label = "s" if lab else ""
    hi = limits(n, w, footprint(False, tier(burn), label), False, "s/main", r if right else None)[1]
    return agents, {"s/main": Boat("s/main", float(hi), n, direction, tier(burn), False, label, lab)}, lab, r


def tower_intact(g, light, spot):
    return all(g[y][x] == (ch, st) for x, y, ch, st in tower_cells(light, *spot))


def drawn_intact(agents, boats, w, h, lab):
    spot = lighthouse_at(w, h, lab)
    return all(tower_intact(compose_harbor(agents, boats, w, h, f, weather=Weather(), lighthouse=LIT), LIT, spot)
               for f in (0, 4))


WIDTHS = (40, 45, 72, 130)  # under 50 columns no labels, from 50 labels (two ships)


def test_no_lane_left_out_of_the_strip_draws_on_the_tower():
    """Every lane the strip leaves at full width: a blocked ship of every tier, flag lifted or not under its storm
    cloud, at both bobs, as far right as the lane goes and facing either way, never draws on a tower cell."""
    for w in WIDTHS:
        for h in range(15, 41):
            for burn in (1_000, 80_000, 400_000):
                for kind in KINDS:
                    for d in (1, -1):
                        _, _, lab, r = lone_ship(1, burn, kind, w, h)
                        if r is None:
                            continue
                        for n in range(1, lane_count(w, h, lab)):
                            if n in r.lanes:
                                continue
                            agents, boats, lab, _ = lone_ship(n, burn, kind, w, h, right=False, direction=d)
                            assert drawn_intact(agents, boats, w, h, lab), (w, h, n, burn, kind, d)


def test_a_blocked_ships_flag_and_cloud_at_the_right_end_of_a_covered_lane_stay_off_the_tower():
    """The review's second reproduction: a small blocked ship at the right end of a covered lane flies a flag wider
    than its sprite; its right limit keeps the whole flag (and its cloud) clear of the strip, at every tier, for the
    usual kinds and a long one, both ways, both bobs, lifted or not."""
    seen = 0
    for w in WIDTHS:
        for h in range(15, 41):
            for burn in (1_000, 80_000, 400_000):
                for kind in KINDS:
                    for d in (1, -1):
                        _, _, lab, r = lone_ship(1, burn, kind, w, h)
                        if r is None:
                            continue
                        for n in r.lanes - {0}:
                            agents, boats, lab, _ = lone_ship(n, burn, kind, w, h, direction=d)
                            assert drawn_intact(agents, boats, w, h, lab), (w, h, n, burn, kind, d)
                            seen += 1
    assert seen > 100


def test_the_reviews_cloud_from_the_lane_below_stays_off_the_rock():
    """The review's first reproduction (40x22 unlabelled; 24 rows labelled): a blocked big ship's lifted cloud from
    the lane under the tower reaches up to its rows, so that lane is covered and the ship's limit keeps it clear."""
    for w, h in ((40, 22), (40, 24), (72, 22), (72, 24), (72, 30)):
        _, _, lab, r = lone_ship(1, 400_000, "question", w, h)
        for n in range(1, lane_count(w, h, lab)):
            for d in (1, -1):
                agents, boats, lab, _ = lone_ship(n, 400_000, "question", w, h, right=n in r.lanes, direction=d)
                assert drawn_intact(agents, boats, w, h, lab), (w, h, n, d)


def test_a_kind_too_long_for_its_lane_still_seats_the_ship():
    """A flag longer than the lane can hold: the ship keeps a place (the tower yields the cells it can't clear)."""
    w, h = 40, 18
    agents = [ag("main", None, 0, "main", "opus 5.5", burn=400_000, status="idle"),
              ag("s/main", None, 0, "s", burn=1_000, ship="s", status="blocked", blocked_kind="k" * 80)]
    boats, over = layout(agents, w, h, {}, strip(agents, w, h))
    assert "s/main" in boats and over == 0


def test_only_the_lane_beside_the_tower_gives_up_the_strip_on_a_tall_harbor():
    """Lane 1, whose rows the tower stands in (and lane 0, whose clouds reach its rock but which the dock holds left
    of it anyway); every lane above keeps the full width."""
    for lab in (False, True):
        r = reserve_for([], 100, 40, lab)
        assert 1 in r.lanes and r.lanes <= {0, 1}
        assert all(lane_width(n, 100, r) == lane_width(n, 100) for n in range(lane_count(100, 40, lab)) if n != 1)
        assert r.cols == STRIP_W


def test_no_lighthouse_no_strip():
    assert reserve_for(many(8), 72, 14, False) is None and reserve_for(many(8), 39, 30, False) is None


@pytest.mark.parametrize("w,h", SIZES + [(72, 14), (160, 40)])
def test_a_panel_without_the_lighthouse_lays_out_as_before(w, h):
    """No reserve (an agent's panel, no inbox mark, or a harbor it doesn't fit): placement and sailing are
    cell-for-cell what they were, and so is a reserve that covers no lane."""
    for agents in fleets():
        base = layout(agents, w, h, {})
        assert layout(agents, w, h, {}, None) == base
        assert layout(agents, w, h, {}, Reserve(STRIP_W, frozenset())) == base
        a, b = layout(agents, w, h, {})[0], layout(agents, w, h, {})[0]
        for _ in range(40):
            sail(a, agents, 0.1, w)
            sail(b, agents, 0.1, w, None)
        assert a == b
        assert compose_harbor(agents, base[0], w, h, 3) == compose_harbor(agents, base[0], w, h, 3, lighthouse=None)


@pytest.mark.parametrize("w,h", SIZES)
def test_no_boat_is_placed_or_sails_into_the_strip(w, h):
    """Laid out and sailed as the panel does it (layout from the last frame's boats, then a step), for 30 s of
    running ships at 10 fps: no boat in a covered lane ever reaches past the strip's edge."""
    for agents in (many(8), many(12), many(30), runners(), fleet(3, done=2)):
        r = strip(agents, w, h)
        boats = {}
        for _ in range(300):
            boats, _ = layout(agents, w, h, boats, r)
            sail(boats, agents, 0.1, w, r)
            assert not any(in_strip(b, w, r) for b in boats.values()), (w, h)


@pytest.mark.parametrize("w,h", SIZES)
def test_nothing_ever_stands_under_the_tower(w, h):
    """Drawn over 20 s of sailing at 10 fps, with every ship state: the tower shows whole every frame, so no boat,
    label, wake, flag or pennant took one of its cells."""
    for agents in (many(8), many(30), runners(), blocked_fleet(6)):
        r = strip(agents, w, h)
        spot = at(agents, w, h)
        boats = {}
        for f in range(200):
            boats, _ = layout(agents, w, h, boats, r)
            sail(boats, agents, 0.1, w, r)
            g = compose_harbor(agents, boats, w, h, f, coal=9, ranks=all_ranked(agents), lighthouse=L(LIT, f))
            assert all(g[y][x] == (ch, s) for x, y, ch, s in tower_cells(L(LIT, f), *spot)), (w, h, f)


def test_a_boat_in_the_strip_moves_out_once_and_then_holds():
    """Ships moored right up to the wall before the lighthouse appears: the first frame with the strip moves the ones
    in it out of it; every later frame leaves every boat where it is."""
    w, h = 72, 20
    agents = many(12, running=False)
    before, _ = layout(agents, w, h, {})
    r = strip(agents, w, h)
    caught = {i for i, b in before.items() if in_strip(b, w, r)}
    assert caught  # the test needs a boat there to begin with
    first, _ = layout(agents, w, h, before, r)
    assert not any(in_strip(b, w, r) for b in first.values())
    assert all(first.get(i) != before[i] for i in caught)
    held = first
    for _ in range(50):
        held, _ = layout(agents, w, h, held, r)
        sail(held, agents, 0.1, w, r)
    assert held == first


def test_a_running_boat_caught_in_the_strip_moves_out_and_never_goes_back():
    w, h = 72, 20
    agents = many(12)
    boats, _ = layout(agents, w, h, {})
    for _ in range(30):  # sailing without the strip first, so some are up at the wall
        boats, _ = layout(agents, w, h, boats)
        sail(boats, agents, 0.1, w)
    r = strip(agents, w, h)
    for _ in range(300):
        boats, _ = layout(agents, w, h, boats, r)
        assert not any(in_strip(b, w, r) for b in boats.values())
        sail(boats, agents, 0.1, w, r)
        assert not any(in_strip(b, w, r) for b in boats.values())


def test_the_strip_going_away_moves_nobody_back():
    """With the lighthouse gone (the inbox mark hidden, the harbor too short), the boats stay where the strip left
    them: nothing jumps back towards the wall (a ship that had no room may now find some, in the water freed)."""
    w, h = 72, 20
    agents = many(12, running=False)
    r = strip(agents, w, h)
    with_strip, _ = layout(agents, w, h, layout(agents, w, h, {})[0], r)
    without, _ = layout(agents, w, h, with_strip, None)
    assert {i: without[i] for i in with_strip} == with_strip


@pytest.mark.parametrize("n,w,h,most", [(8, 72, 15, 1), (12, 72, 15, 1), (30, 72, 15, 1), (30, 100, 24, 1),
                                        (30, 120, 30, 0), (8, 60, 15, 0), (30, 160, 40, 0)])
def test_the_strip_costs_at_most_one_ship_into_the_overflow(n, w, h, most):
    agents = many(n)
    _, base = layout(agents, w, h, {})
    _, over = layout(agents, w, h, {}, strip(agents, w, h))
    assert 0 <= over - base <= most


# Drawing -------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("w,h", SIZES)
@pytest.mark.parametrize("light", [LIT, DARK, Light(True, "poll")])
def test_it_only_ever_takes_blank_cells(w, h, light):
    """Whatever else the harbor shows, the lighthouse changes only cells that were blank without it."""
    for agents in fleets():
        boats = boats_of(agents, w, h)
        for frame in range(TURN):
            for kw in ({}, {"captain": False}, extras(agents, w, h, frame)):
                base = grid(agents, w, h, frame, None, boats, **kw)
                kw = extras(agents, w, h, frame) if "gulls" in kw else kw  # a fresh flock: drawing settles the gulls
                lit = grid(agents, w, h, frame, light, boats, **kw)
                assert all(lit[y][x] == base[y][x] or base[y][x] == BLANK
                           for y in range(h) for x in range(w)), (w, h, frame)


@pytest.mark.parametrize("w,h", SIZES)
def test_the_tower_stands_whole_but_for_a_passing_shot_or_gull(w, h):
    for agents in fleets():
        spot = at(agents, w, h)
        for frame in range(TURN):
            kw = extras(agents, w, h, frame)
            passing = shot_cells(kw["shots"], h) | gull_cells(kw["gulls"], h)
            g = grid(agents, w, h, frame, LIT, **kw)
            assert all(g[y][x] == (ch, s) for x, y, ch, s in tower_cells(L(LIT, frame), *spot)
                       if (x, y) not in passing)


def test_a_taken_cell_yields_only_that_cell():
    """A shot (or a gull, or a long flag) on one of its cells keeps it; the rest of the tower and the beam draw."""
    agents = fleet(2, done=3)
    w, h = 72, 20
    x0, top = at(agents, w, h)
    k = max(range(TURN), key=lambda i: len(beam_cells(L(LIT, i), x0, top, w)))
    boats = boats_of(agents, w, h)
    hit = (x0 + 2, top + 1)
    for weather in (None, SKY):
        shot = Shot(x=hit[0], y=h - 1 - hit[1], vx=1.0)
        g = compose_harbor(agents, boats, w, h, k, [shot], coal=4, weather=weather, lighthouse=L(LIT, k))
        assert g[hit[1]][hit[0]] == ("*", "bold bright_yellow")
        cells = tower_cells(L(LIT, k), x0, top) + beam_cells(L(LIT, k), x0, top, w)
        assert all(g[y][x] == (ch, st) for x, y, ch, st in cells if (x, y) != hit)


def test_the_beam_passes_behind_whatever_is_on_its_row():
    agents = fleet(2, done=3)
    x0, top = at(agents, 72, 20)
    k = max(range(TURN), key=lambda i: len(beam_cells(L(LIT, i), x0, top, 72)))
    g = compose_harbor(agents, boats_of(agents, 72, 20), 72, 20, 0, coal=4)
    held = x0 - 4
    g[top][held] = ("X", "red")
    lh.draw_lighthouse(g, L(LIT, k), labelled(agents, 72, 20))
    assert g[top][held] == ("X", "red")
    assert g[top][held - 1][0] in {ch for ch, _ in BEAM} and g[top][held + 1][0] in {ch for ch, _ in BEAM}


def test_dark_has_no_beam_and_an_unlit_lantern_in_grey():
    agents = fleet(2, done=3)
    x0, top = at(agents, 72, 20)
    lr, lc = LANTERN
    for k in range(TURN):
        assert beam_cells(L(DARK, k), x0, top, 72) == []
        g = grid(agents, 72, 20, k, DARK, coal=4)
        assert g[top + lr][x0 + lc] == OUT
        assert all(g[top + lr][x] == grid(agents, 72, 20, k, None, coal=4)[top + lr][x] for x in range(x0))
        assert all("yellow" not in s for _, _, _, s in tower_cells(L(DARK, k), x0, top))


# The turn ------------------------------------------------------------------------------------------------------------

def test_lit_the_beam_turns_out_left_and_back_flashes_and_glints_right():
    x0, top = 67, 2
    lengths = [len([c for c in beam_cells(L(LIT, k), x0, top, 72) if c[0] < x0]) for k in range(TURN)]
    rights = [len([c for c in beam_cells(L(LIT, k), x0, top, 72) if c[0] >= x0]) for k in range(TURN)]
    assert max(lengths) >= 10 and 0 in lengths and lengths != sorted(lengths)
    assert max(rights) == 1
    flashes = [k for k in range(TURN) if FLASH in [(c, s) for *_, c, s in tower_cells(L(LIT, k), x0, top)]]
    assert len(flashes) == 1
    assert all(y == top + LANTERN[0] for k in range(TURN) for _, y, _, _ in beam_cells(L(LIT, k), x0, top, 72))


def test_the_beam_starts_next_to_the_lantern_and_reaches_out_contiguously():
    x0, top = 67, 2
    for k in range(TURN):
        xs = sorted(x for x, *_ in beam_cells(L(LIT, k), x0, top, 72) if x <= x0)
        if xs:
            assert xs == list(range(xs[0], xs[-1] + 1)) and xs[-1] == x0  # the cell left of the housing


def steps_of(fps_per_tick):
    """The beam's step after each tick, as the panel's Beam counts them at these frame rates."""
    beam, out = Beam(), []
    for fps in fps_per_tick:
        beam.tick(fps)
        out.append(step(Light(True, turn=beam.tenths)))
    return out


def test_at_2_fps_every_step_shows_once_a_turn_flash_included():
    """One step a tick at the idle 2 fps: every step of the turn, the flash and the glint too, exactly once in
    each six ticks (3 s), for many turns, never repeated and never skipped."""
    seen = steps_of([2] * TURN * 40)
    turns = [seen[k:k + TURN] for k in range(0, len(seen), TURN)]
    assert all(sorted(t, key=TURN_STEPS.index) == list(TURN_STEPS) for t in turns)
    assert all(seen[k] != seen[k + 1] for k in range(len(seen) - 1))
    assert TURN_S == 3.0


def test_at_10_fps_each_step_holds_five_ticks_the_same_turn():
    """At 10 fps the same turn: each step five ticks long, in the same order."""
    seen = steps_of([10] * TURN * 5 * 4)
    runs = []
    for s_ in seen:
        if runs and runs[-1][0] == s_:
            runs[-1][1] += 1
        else:
            runs.append([s_, 1])
    assert all(n == 5 for _, n in runs[1:-1])
    assert [r[0] for r in runs[1:TURN + 1]] == [TURN_STEPS[(TURN_STEPS.index(runs[1][0]) + k) % TURN]
                                                for k in range(TURN)]


def test_switching_fps_mid_turn_never_skips_a_step_or_shows_one_twice_at_2_fps():
    """The panel goes to 10 fps while a ship runs and back: whatever the switch left the count at, each 2 fps tick
    moves exactly one step on."""
    for busy in range(1, 12):
        seen = steps_of([2] * 3 + [10] * busy + [2] * (TURN * 3))
        idle = seen[3 + busy - 1:]
        assert all(TURN_STEPS.index(b) == (TURN_STEPS.index(a) + 1) % TURN for a, b in zip(idle, idle[1:]))


def test_only_ticks_move_the_beam():
    beam = Beam()
    beam.tick(2)
    tenths = beam.tenths
    assert Beam().tenths == 0 and tenths == 5 and beam.tenths == tenths  # reading it (a paint) moves nothing


def test_drawing_never_reads_the_clock(monkeypatch):
    a = beam_cells(L(LIT, 1), 67, 2, 72)
    monkeypatch.setattr(time, "time", lambda: 1e12)
    monkeypatch.setattr(time, "monotonic", lambda: 1e12)
    assert beam_cells(L(LIT, 1), 67, 2, 72) == a


# Detectors -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("detector", ["poll", "once", "bash"])
def test_a_fallback_detector_dims_the_beam_and_the_lamp_and_never_flashes(detector):
    x0, top = 67, 2
    light = Light(True, detector)
    assert light.fallback
    bright = {s for _, s in BEAM} - {s for _, s in DIM}
    for k in range(TURN):
        assert {s for *_, s in beam_cells(L(light, k), x0, top, 72)}.isdisjoint(bright)
        assert FLASH not in [(c, s) for *_, c, s in tower_cells(L(light, k), x0, top)]
        xs = [x for x, *_ in beam_cells(L(light, k), x0, top, 72)]
        assert xs == [x for x, *_ in beam_cells(L(LIT, k), x0, top, 72)]


@pytest.mark.parametrize("detector", ["stream", "waiting", None, "something-new"])
def test_stream_waiting_and_unnamed_detectors_show_the_full_beam(detector):
    light = Light(True, detector)
    assert not light.fallback
    for k in range(TURN):
        assert beam_cells(L(light, k), 67, 2, 72) == beam_cells(L(LIT, k), 67, 2, 72)
        assert tower_cells(L(light, k), 67, 2) == tower_cells(L(LIT, k), 67, 2)


def test_not_watching_is_dark_whatever_the_detector():
    assert not Light(False, "poll").fallback
    assert beam_cells(L(Light(False, "stream"), 3), 67, 2, 72) == []


# A ship that blocks by the strip -------------------------------------------------------------------------------------

def blocking(kind="permission", neighbour=False, w=72, h=22):
    """A small ship idle at the right end of a covered lane (and, with `neighbour`, another just left of it), then
    the same ship blocked: (agents idle, agents blocked, prev boats, reserve when blocked, the lane)."""
    from agent_panel.sailing import footprint, limits
    main = ag("main", None, 0, "main", "opus 5.5", burn=400_000, status="idle")
    ship = ag("s/main", None, 0, "s", burn=1_000, ship="s", status="idle")
    others = [ag("t/main", None, 0, "t", burn=1_000, ship="t", status="idle")] if neighbour else []
    idle = [main, ship] + others
    lab = labelled(idle, w, h)
    r = reserve_for(idle, w, h, lab)
    n = min(r.lanes - {0})
    wd = footprint(False, "rowboat", "s")
    hi = limits(n, w, wd, False, "s/main", r)[1]
    prev = {"s/main": Boat("s/main", float(hi), n, 1, "rowboat", False, "s", lab)}
    if neighbour:
        prev["t/main"] = Boat("t/main", float(hi - wd - 2), n, 1, "rowboat", False, "t", lab)
    blocked = [main, dataclasses.replace(ship, status="blocked", blocked_kind=kind)] + others
    return idle, blocked, prev, reserve_for(blocked, w, h, lab), n


def test_a_ship_that_blocks_by_the_strip_moves_left_once_stays_in_its_lane_and_never_moves_back():
    idle, blocked, prev, r, n = blocking()
    first, over = layout(blocked, 72, 22, prev, r)
    s = first["s/main"]
    assert over == 0 and s.lane == n and s.x < prev["s/main"].x  # left just enough for its flag
    held = first
    for _ in range(20):
        held, _ = layout(blocked, 72, 22, held, r)
    assert held == first
    unblocked, _ = layout(idle, 72, 22, held, reserve_for(idle, 72, 22, True))
    assert unblocked["s/main"] == s  # unblocking moves nothing back


def test_a_ship_that_blocks_with_a_neighbour_in_the_way_keeps_its_place():
    """Its flag's room would run into the ship beside it: it stays where it is (the tower yields the cells its flag
    can't clear) rather than being re-seated, or dropped into "+N more", the moment it blocks."""
    idle, blocked, prev, r, n = blocking(neighbour=True)
    first, over = layout(blocked, 72, 22, prev, r)
    assert over == 0 and first["s/main"] == prev["s/main"] and first["t/main"] == prev["t/main"]


def test_a_blocked_ship_leading_running_subagents_sails_inside_its_flags_limit():
    """A blocked ship whose subagent runs still sails (it leads its flotilla): sailing keeps its flag's limit too."""
    from agent_panel.sailing import footprint, limits
    main = ag("main", None, 0, "main", "opus 5.5", burn=400_000, status="idle")
    ship = ag("s/main", None, 0, "s", burn=1_000, ship="s", status="blocked", blocked_kind="permission")
    sub = ag("s/a1", "s/main", 1, "a1", burn=1_000, ship="s", status="running")
    agents = [main, ship, sub]
    w, h = 72, 22
    r = reserve_for(agents, w, h, labelled(agents, w, h))
    boats = {}
    for _ in range(300):
        boats, _ = layout(agents, w, h, boats, r)
        sail(boats, agents, 0.1, w, r)
        b = boats["s/main"]
        assert b.x <= limits(b.lane, w, footprint(False, b.tier, b.label), False, b.agent_id, r)[1]
