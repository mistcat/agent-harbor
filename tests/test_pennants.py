"""Rank pennants (agent_panel/pennants.py): drawn last of everything in the harbor, whole or not at all, on blank cells
only (or, for the hull-peak look, on the boat's own hull ends), so they never cover a boat, label, wake, signal,
cloud or gull, never move a boat, and leave everything drawn before them as it was; each ranked boat's label in its
rank's colour."""
import dataclasses

import pytest
from rich.style import Style

from agent_panel import pennants as pn
from agent_panel.boats import SPRITES, mirror
from agent_panel.harbor import compose_harbor, compose_lifted, render_harbor
from agent_panel.lanes import BOB_PERIOD, LABEL_STYLE, labelled
from agent_panel.pennants import (EVERY_LOOK, HULL_ENDS, HULL_PEAK, LOOKS, RANK_STYLES, STERN, STERN_DECK,
                                  STERN_LOOKS, STERN_TRAIL, STERN_TRAIL_HIGH, Rank, pennant_cells, ranked)
from agent_panel.sailing import layout
from agent_panel.sky import WAKE
from agent_panel.weather import BLANK, CLOUD, Weather, cloud_at
from tests.test_gulls import drawn_whole, flying, on
from tests.test_tree import ag
from tests.test_weather import blocked_fleet, fleet

ALL = Weather(hour=12, fog=True, lit=frozenset({"w/main", "main"}))
SIZES = [(72, 15), (72, 24), (100, 24), (60, 12)]
FLOWN = [*STERN_LOOKS, *LOOKS]  # the looks that fly a pennant on blank cells
TRAILS = [STERN_TRAIL, STERN_TRAIL_HIGH]


@pytest.fixture(params=EVERY_LOOK)
def look(request, monkeypatch):
    monkeypatch.setattr(pn, "LOOK", request.param)
    return request.param


def all_ranked(agents, n=3):
    """The first `n` ships (the flagship included) ranked 1..n: more than the panel would rank, to test the most."""
    ids = [a.id for a in agents if a.parent_id is None]
    return {i: r for r, i in enumerate(ids[:n], 1)}


def fleets():
    return [fleet(), fleet(flagship_blocked=True), fleet(2, done=2), blocked_fleet(3), blocked_fleet(6), runners()]


def runners():
    """A flagship and four running ships of every tier: each has a wake astern, under a stern-trail pennant."""
    return [ag("main", None, 0, "main", "opus 5.5", burn=400_000)] + [
        ag(f"r{i}/main", None, 0, f"r{i}", burn=(1_000, 80_000, 400_000)[i % 3], ship=f"r{i}") for i in range(4)]


def shown(grid, cells, style):
    return all(grid[y][x] == (ch, style) for x, y, ch in cells)


def harbor(agents, w=72, h=24):
    """The boats laid out on a harbor 4 columns narrower, then moved 4 right: every stern has room on the grid."""
    boats, _ = layout(agents, w - 4, h, {})
    return {i: dataclasses.replace(b, x=b.x + 4) for i, b in boats.items()}


def test_no_ranks_by_default_and_an_empty_map_draws_nothing_new():
    for agents in fleets():
        for w, h in SIZES:
            boats, _ = layout(agents, w, h, {})
            for frame in (0, BOB_PERIOD):
                plain = compose_harbor(agents, boats, w, h, frame, weather=ALL)
                assert compose_harbor(agents, boats, w, h, frame, weather=ALL, ranks={}) == plain
                assert compose_harbor(agents, boats, w, h, frame, weather=ALL, ranks=None) == plain


@pytest.mark.parametrize("key", list(SPRITES))
def test_the_stern_looks_start_at_the_stern_tip_above_the_hull_never_on_the_wakes_row(key):
    """Every sprite, both headings: stern-deck's two cells are inside the sprite and blank in it (on the flagship's,
    the captain may stand there); the stern-trail cells are just outside its stern, a row (or two) above the hull,
    never on the hull row the wake runs along."""
    for d in (1, -1):
        sprite = SPRITES[key] if d > 0 or not key.startswith("main") else mirror(SPRITES[key])
        w, hull = len(sprite[0]), len(sprite) - 1
        b = dataclasses.replace(next(iter(harbor(fleet()).values())), direction=d)
        for name in STERN_LOOKS:
            ks, up = STERN_LOOKS[name]
            stern = 0 if d > 0 else w - 1
            for k in ks:
                x = stern - k * d
                if name == STERN_DECK:
                    assert 0 <= x < w and sprite[hull - up][x] == " ", (key, d, k)
                else:
                    assert (x < 0 if d > 0 else x >= w) and up >= 1, (key, d, k)
        assert b  # the cells as pennant_cells draws them are checked against the boats below


@pytest.mark.parametrize("key", list(SPRITES))
def test_every_sprite_has_room_astern_of_its_tip_for_the_mast_look(key):
    for d in (1, -1):
        sprite = SPRITES[key] if d > 0 or not key.startswith("main") else mirror(SPRITES[key])
        r = next(i for i, line in enumerate(sprite) if line.strip())
        tip = len(sprite[r]) - len(sprite[r].lstrip())
        for name in LOOKS:
            for k, dy, _, _ in LOOKS[name]:
                x = tip - k * d
                assert 0 <= x < len(sprite[0]) and sprite[r + dy][x] == " ", (key, d, k, dy)


def test_each_ranked_boat_flies_its_two_cell_pennant(look):
    agents = fleet()
    boats = harbor(agents)
    lab = labelled(agents, 72, 24)
    ranks = {"w/main": 1, "v/main": 2}
    grid = compose_harbor(agents, boats, 72, 24, 0, ranks=ranks)
    plain = compose_harbor(agents, boats, 72, 24, 0)
    for i, r in ranks.items():
        cells = pennant_cells(boats[i], 0, 24, lab)
        assert len(cells) == 2 and shown(grid, cells, RANK_STYLES[r]), i
    for x, y, _ in pennant_cells(boats["main/a0"], 0, 24, lab):  # the unranked subagent shows nothing
        assert grid[y][x] == plain[y][x]


def test_stern_trail_sits_astern_just_outside_the_hull_and_above_the_wake():
    agents = runners()
    w, h = 100, 24
    boats = harbor(agents, w, h)
    lab = labelled(agents, w, h)
    for name in TRAILS:
        for i, b in boats.items():
            for d in (1, -1):
                bd = dataclasses.replace(b, direction=d)
                cells = pennant_cells(bd, 0, h, lab, name)
                sprite_w = len(SPRITES["main_galleon" if b.flagship else b.tier][0])
                x0 = int(round(b.x))
                hull = pennant_cells(bd, 0, h, lab, HULL_PEAK)[0][1]
                xs = [x for x, _, _ in cells]
                assert xs == ([x0 - 1, x0 - 2] if d > 0 else [x0 + sprite_w, x0 + sprite_w + 1])
                assert {y for _, y, _ in cells} == {hull - STERN_LOOKS[name][1]}
                assert {ch for *_, ch in cells} == {STERN[0] if d > 0 else STERN[1]}


def test_a_running_ranked_boats_wake_still_draws_under_its_stern_trail():
    agents = runners()
    w, h = 100, 24
    boats = harbor(agents, w, h)
    lab = labelled(agents, w, h)
    ranks = {"r0/main": 1, "r1/main": 2, "r2/main": 3}
    for name in TRAILS:
        pn.LOOK, old = name, pn.LOOK
        try:
            grid = compose_harbor(agents, boats, w, h, 0, ranks=ranks)
        finally:
            pn.LOOK = old
        plain = compose_harbor(agents, boats, w, h, 0)
        for i in ranks:
            x, y, _ = pennant_cells(boats[i], 0, h, lab, HULL_PEAK)[0]  # the hull row, at its left end
            wake = [plain[y][x - 1 - k][0] for k in range(len(WAKE))]
            assert "".join(wake) == WAKE  # a wake astern, untouched by the pennant above it
            assert [grid[y][x - 1 - k][0] for k in range(len(WAKE))] == wake
            assert shown(grid, pennant_cells(boats[i], 0, h, lab, name), RANK_STYLES[ranks[i]])


def test_a_boat_sailing_left_flies_it_on_the_other_side():
    agents = fleet()
    boats = harbor(agents)
    lab = labelled(agents, 72, 24)
    b = boats["v/main"]
    w = 5  # a rowboat
    for name in FLOWN:
        right = pennant_cells(b, 0, 24, lab, name)
        left = pennant_cells(dataclasses.replace(b, direction=-1), 0, 24, lab, name)
        mid = 2 * int(round(b.x)) + w - 1  # x + x' for cells mirrored about the sprite's middle
        assert sorted((mid - x, y) for x, y, _ in right) == sorted((x, y) for x, y, _ in left)
        want = [STERN[1]] * 2 if name in STERN_LOOKS else [c[3] for c in LOOKS[name]]
        assert [ch for *_, ch in left] == want


@pytest.mark.parametrize("flown", FLOWN)
def test_pennants_only_take_blank_cells_and_bob_with_their_boat(flown, monkeypatch):
    """Every cell that isn't blank without ranks is the same char with them (a label's rank colour aside), with the
    weather and the gulls on, at both bobs, every size: a pennant covers no boat, label, wake, signal, cloud, fog,
    sun or gull."""
    monkeypatch.setattr(pn, "LOOK", flown)
    for agents in fleets():
        for w, h in SIZES:
            boats, _ = layout(agents, w, h, {})
            flock = flying(agents, boats, width=w, height=h)
            ranks = all_ranked(agents)
            for frame in (0, BOB_PERIOD):
                plain = compose_harbor(agents, boats, w, h, frame, weather=ALL, gulls=flock.gulls)
                with_r = compose_harbor(agents, boats, w, h, frame, weather=ALL, gulls=flock.gulls, ranks=ranks)
                for y, row in enumerate(plain):
                    for x, cell in enumerate(row):
                        if cell != BLANK:
                            assert with_r[y][x][0] == cell[0], (agents[1].id, w, h, frame, x, y)
                            if with_r[y][x][1] != cell[1]:  # only a label takes a rank colour
                                assert cell[1] == LABEL_STYLE and with_r[y][x][1] in RANK_STYLES.values()


def test_hull_peak_recolours_only_its_hull_ends_and_keeps_its_label_and_wake(monkeypatch):
    """The hull's \\ and / become ◥ and ◤ in the rank's colour; every other cell is as it was (a label's colour
    aside): the label, the wake of a running ship, the sprite, the signals."""
    monkeypatch.setattr(pn, "LOOK", HULL_PEAK)
    for agents in fleets():
        for w, h in SIZES:
            boats, _ = layout(agents, w, h, {})
            lab = labelled(agents, w, h)
            ranks = all_ranked(agents)
            plain = compose_harbor(agents, boats, w, h, 0, weather=ALL)
            with_r = compose_harbor(agents, boats, w, h, 0, weather=ALL, ranks=ranks)
            ends = set()
            for i, r in ranks.items():
                if i in boats:
                    cells = pennant_cells(boats[i], 0, h, lab)
                    if all(plain[y][x][0] == hull for (x, y, _), (_, hull, _) in zip(cells, HULL_ENDS)):
                        assert shown(with_r, cells, RANK_STYLES[r]), (i, w, h)
                    ends |= {(x, y) for x, y, _ in cells}
            for y, row in enumerate(plain):
                for x, cell in enumerate(row):
                    if (x, y) not in ends:
                        assert with_r[y][x][0] == cell[0]
                        assert with_r[y][x][1] == cell[1] or cell[1] == LABEL_STYLE


def test_hull_peak_never_takes_another_boats_cell():
    agents = fleet()
    boats = harbor(agents)
    lab = labelled(agents, 72, 24)
    grid = compose_harbor(agents, boats, 72, 24, 0)
    (x, y, _), _ = pennant_cells(boats["v/main"], 0, 24, lab, HULL_PEAK)
    grid[y][x] = ("_", "grey70")  # another boat's hull over this one's end
    before = list(grid[y])
    pn.draw_pennants(grid, boats, {"v/main": 1}, 0, lab, HULL_PEAK)
    assert grid[y] == before


@pytest.mark.parametrize("make", [fleet, lambda: fleet(flagship_blocked=True), lambda: blocked_fleet(3),
                                  lambda: blocked_fleet(6)])
def test_a_ranked_ship_that_blocks_keeps_its_cloud_and_its_lift(make, look):
    """Pennants are drawn after the weather, so a blocked ranked ship's flag, lift and cloud are exactly as without
    a rank; its pennant shows wherever the cells it needs are still blank."""
    agents = make()
    for w, h in [(72, 15), (72, 24), (100, 24), (100, 30)]:
        boats, _ = layout(agents, w, h, {})
        lab = labelled(agents, w, h)
        ranks = {a.id: r for r, a in enumerate([a for a in agents if a.status == "blocked"][:3], 1)}
        for frame in (0, BOB_PERIOD):
            _, lift, seen = compose_lifted(agents, boats, w, h, frame, lab=lab)
            plain = compose_harbor(agents, boats, w, h, frame, weather=ALL)
            grid = compose_harbor(agents, boats, w, h, frame, weather=ALL, ranks=ranks)
            for i in seen & set(ranks):
                a = next(a for a in agents if a.id == i)
                x, y = cloud_at(boats[i], a, h, w, lab, frame, True, i in lift)
                for k in range(len(CLOUD)):
                    assert grid[y][x + k] == plain[y][x + k] != BLANK
            for i in ranks:
                cells = pennant_cells(boats[i], frame, h, lab)
                if look == HULL_PEAK or all(plain[cy][cx] == BLANK for cx, cy, _ in cells if 0 <= cx < w):
                    if all(0 <= cx < w and 0 <= cy < h - 1 for cx, cy, _ in cells) and look != HULL_PEAK:
                        assert shown(grid, cells, RANK_STYLES[ranks[i]]), (i, w, h, frame)


def test_a_gull_takes_off_beside_a_ranked_ship_and_lands_beside_a_ranked_flagship(look):
    agents = fleet()
    w, h = 72, 15
    boats, _ = layout(agents, w, h, {})
    ranks = {"v/main": 1, "main": 2, "w/main": 3}
    plain, ranked_flock = flying(agents, boats), flying(agents, boats)
    seen = set()
    for frame in range(60):
        base = compose_harbor(agents, boats, w, h, frame, weather=ALL, gulls=plain.gulls)
        grid = compose_harbor(agents, boats, w, h, frame, weather=ALL, gulls=ranked_flock.gulls, ranks=ranks)
        assert [(g.x0, g.y0, g.dx) for g in ranked_flock.gulls] == [(g.x0, g.y0, g.dx) for g in plain.gulls]
        for g, p in zip(ranked_flock.gulls, plain.gulls):
            assert drawn_whole(base, p) == drawn_whole(grid, g), frame  # never hidden by a pennant
            if g.age == 0 or g.perched:
                assert drawn_whole(grid, g), frame
                seen.add("perched" if g.perched else "takeoff")
        if not ranked_flock.gulls:
            break
        on(plain, agents, boats, frame + 1)
        on(ranked_flock, agents, boats, frame + 1)
    assert seen == {"takeoff", "perched"}


def test_ranks_never_move_a_boat(look):
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    before = {i: dataclasses.astuple(b) for i, b in boats.items()}
    render_harbor(agents, boats, 72, 24, 0, weather=ALL, ranks=all_ranked(agents))
    assert {i: dataclasses.astuple(b) for i, b in boats.items()} == before
    assert layout(agents, 72, 24, {})[0] == layout(agents, 72, 24, {})[0]  # the layout never sees a rank
    for cells in LOOKS.values():
        assert all(len(right) == 1 and len(left) == 1 for _, _, right, left in cells)
    assert all(len(ch) == 1 for ch in STERN)
    assert all(len(hull) == 1 and len(peak) == 1 for _, hull, peak in HULL_ENDS)


def test_a_ranked_ship_with_no_boat_and_ranks_past_three_show_nothing():
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    plain = compose_harbor(agents, boats, 72, 24, 0)
    assert compose_harbor(agents, boats, 72, 24, 0, ranks={"gone": 1, "v/main": 4, "w/main": 0,
                                                           "main": Rank(9)}) == plain
    assert ranked({"a": 1, "b": 3, "c": 4, "d": 0, "e": "1", "f": True, "g": Rank(2, False)}) == {
        "a": Rank(1), "b": Rank(3), "g": Rank(2, False)}


def test_the_label_takes_its_rank_colour_and_a_subagent_boat_only_that(look):
    agents = fleet()
    boats = harbor(agents)
    lab = labelled(agents, 72, 24)
    plain = compose_harbor(agents, boats, 72, 24, 0)
    grid = compose_harbor(agents, boats, 72, 24, 0, ranks={"v/main": 2, "main/a0": Rank(2, pennant=False)})
    for i in ("v/main", "main/a0"):
        b = boats[i]
        x0 = int(round(b.x))
        y = max(y for _, y, _ in pennant_cells(b, 0, 24, lab, HULL_PEAK)) + 1  # under the hull
        assert grid[y][x0:x0 + len(b.label)] == [(ch, RANK_STYLES[2]) for ch in b.label], i
    for name in EVERY_LOOK:  # the subagent flies no pennant, in any look
        for x, y, _ in pennant_cells(boats["main/a0"], 0, 24, lab, name):
            if 0 <= x < 72:
                assert grid[y][x] == plain[y][x]


def test_a_pennant_is_drawn_whole_or_not_at_all():
    """A cell already taken (a neighbour close astern, a passing gull) hides the whole pennant that frame; so does a
    cell off the harbor's edge."""
    agents = fleet()
    boats = harbor(agents)
    lab = labelled(agents, 72, 24)
    for name in FLOWN:
        for taken in range(2):
            grid = compose_harbor(agents, boats, 72, 24, 0)
            cells = pennant_cells(boats["v/main"], 0, 24, lab, name)
            x, y, _ = cells[taken]
            grid[y][x] = ("|", "grey70")
            pn.draw_pennants(grid, boats, {"v/main": 1}, 0, lab, name)
            assert grid[y][x] == ("|", "grey70")
            ox, oy, _ = cells[1 - taken]
            assert grid[oy][ox] == BLANK
    edge = dataclasses.replace(boats["v/main"], x=0.0)  # its stern at the left edge: no room astern
    grid = compose_harbor(agents, {**boats, "v/main": edge}, 72, 24, 0)
    before = [row[:] for row in grid]
    pn.draw_pennants(grid, {"v/main": edge}, {"v/main": 1}, 0, lab, STERN_TRAIL)
    assert [[c[0] for c in row] for row in grid] == [[c[0] for c in row] for row in before]


def test_the_rank_colours_are_styles_rich_draws():
    for style in RANK_STYLES.values():
        assert Style.parse(style).color is not None


def test_a_glyph_the_terminal_draws_wide_falls_back():
    assert pn._one("◂", "<") == "◂"
    assert pn._one("全", "<") == "<"
