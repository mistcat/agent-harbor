"""Rank pennants (agent_panel/pennants.py): drawn by the composer after the boats, whole or not at all, on blank cells
beside the mast tip in the sprite's own rows (or, for the hull-peak look, on the boat's own hull ends), so the
masthead row's flag, zzz, storm cloud, lift and gulls are as they were; each ranked boat's label in its rank's
colour."""
import dataclasses

import pytest
from rich.style import Style

from agent_panel import pennants as pn
from agent_panel.boats import SPRITES, mirror
from agent_panel.harbor import compose_harbor, compose_lifted, compose_ships, render_harbor
from agent_panel.lanes import BOB_PERIOD, LABEL_STYLE, labelled
from agent_panel.pennants import HULL_ENDS, HULL_PEAK, LOOKS, RANK_STYLES, Rank, pennant_cells, ranked
from agent_panel.sailing import layout
from agent_panel.weather import BLANK, CLOUD, Weather, cloud_at
from tests.test_gulls import drawn_whole, flying, on
from tests.test_weather import blocked_fleet, fleet

ALL = Weather(hour=12, fog=True, lit=frozenset({"w/main", "main"}))
SIZES = [(72, 15), (72, 24), (100, 24), (60, 12)]
TRIANGLES = list(LOOKS)
EVERY_LOOK = TRIANGLES + [HULL_PEAK]
CLOUD_BOTTOM = "▝▜█▛▘ϟ"


@pytest.fixture(params=EVERY_LOOK)
def look(request, monkeypatch):
    monkeypatch.setattr(pn, "LOOK", request.param)
    return request.param


def all_ranked(agents, n=3):
    """The first `n` ships (the flagship included) ranked 1..n: more than the panel would rank, to test the most."""
    ids = [a.id for a in agents if a.parent_id is None]
    return {i: r for r, i in enumerate(ids[:n], 1)}


def fleets():
    return [fleet(), fleet(flagship_blocked=True), fleet(2, done=2), blocked_fleet(3), blocked_fleet(6)]


def shown(grid, cells, style):
    return all(grid[y][x] == (ch, style) for x, y, ch in cells)


def test_no_ranks_by_default_and_an_empty_map_draws_nothing_new():
    for agents in fleets():
        for w, h in SIZES:
            boats, _ = layout(agents, w, h, {})
            for frame in (0, BOB_PERIOD):
                plain = compose_harbor(agents, boats, w, h, frame, weather=ALL)
                assert compose_harbor(agents, boats, w, h, frame, weather=ALL, ranks={}) == plain
                assert compose_harbor(agents, boats, w, h, frame, weather=ALL, ranks=None) == plain


@pytest.mark.parametrize("key", list(SPRITES))
@pytest.mark.parametrize("triangles", TRIANGLES)
def test_every_sprite_has_room_astern_of_its_tip_for_every_look(key, triangles):
    """A two-cell pennant fits every boat, either way it sails, inside its own sprite: it never widens a boat."""
    for d in (1, -1):
        sprite = SPRITES[key] if d > 0 or not key.startswith("main") else mirror(SPRITES[key])
        r = next(i for i, line in enumerate(sprite) if line.strip())
        tip = len(sprite[r]) - len(sprite[r].lstrip())
        for k, dy, _, _ in LOOKS[triangles]:
            x = tip - k * d
            assert 0 <= x < len(sprite[0]) and sprite[r + dy][x] == " ", (key, d, k, dy)


def test_each_ranked_boat_flies_its_two_cell_pennant(look):
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    lab = labelled(agents, 72, 24)
    ranks = {"w/main": 1, "v/main": 2, "main": 3}
    grid = compose_ships(agents, boats, 72, 24, 0, ranks=ranks)
    plain = compose_ships(agents, boats, 72, 24, 0)
    for i, r in ranks.items():
        cells = pennant_cells(boats[i], 0, 24, lab)
        assert len(cells) == 2 and shown(grid, cells, RANK_STYLES[r]), i
    for x, y, _ in pennant_cells(boats["main/a0"], 0, 24, lab):  # the unranked subagent shows nothing
        assert grid[y][x] == plain[y][x]


def test_a_boat_sailing_left_flies_it_on_the_other_side():
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    lab = labelled(agents, 72, 24)
    for name in TRIANGLES:
        right = pennant_cells(boats["v/main"], 0, 24, lab, name)
        left = pennant_cells(dataclasses.replace(boats["v/main"], direction=-1), 0, 24, lab, name)
        tip = right[0][0] + 1
        assert [(2 * tip - x, y) for x, y, _ in right] == [(x, y) for x, y, _ in left]
        assert [ch for *_, ch in left] == [c[3] for c in LOOKS[name]]


def test_the_flagship_flies_it_from_its_mast_not_its_captains_deck(look):
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    for d in (1, -1):
        boats["main"] = dataclasses.replace(boats["main"], direction=d)
        grid = compose_ships(agents, boats, 72, 24, 0, ranks={"main": 1})
        assert shown(grid, pennant_cells(boats["main"], 0, 24, labelled(agents, 72, 24)), RANK_STYLES[1])


@pytest.mark.parametrize("triangles", TRIANGLES)
def test_triangles_only_take_blank_cells_and_bob_with_their_boat(triangles, monkeypatch):
    """Every cell that isn't blank without ranks is the same char with them (a label's rank colour aside), with the
    weather and the gulls on, at both bobs, every size. Only an unraised cloud's bottom row, which fills the blank
    cells around a mast tip, yields its cells to a pennant."""
    monkeypatch.setattr(pn, "LOOK", triangles)
    for agents in fleets():
        for w, h in SIZES:
            boats, _ = layout(agents, w, h, {})
            lab = labelled(agents, w, h)
            ranks = all_ranked(agents)
            for frame in (0, BOB_PERIOD):
                plain = compose_harbor(agents, boats, w, h, frame, weather=ALL)
                with_r = compose_harbor(agents, boats, w, h, frame, weather=ALL, ranks=ranks)
                flown = {(x, y) for i in ranks if i in boats for x, y, _ in pennant_cells(boats[i], frame, h, lab)}
                for y, row in enumerate(plain):
                    for x, cell in enumerate(row):
                        if cell != BLANK and not ((x, y) in flown and cell[0] in CLOUD_BOTTOM):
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
    boats, _ = layout(agents, 72, 24, {})
    lab = labelled(agents, 72, 24)
    grid = compose_ships(agents, boats, 72, 24, 0)
    (x, y, _), _ = pennant_cells(boats["v/main"], 0, 24, lab, HULL_PEAK)
    grid[y][x] = ("_", "grey70")  # another boat's hull over this one's end
    before = list(grid[y])
    pn.draw_pennants(grid, boats, {"v/main": 1}, 0, lab, HULL_PEAK)
    assert grid[y] == before


@pytest.mark.parametrize("make", [fleet, lambda: fleet(flagship_blocked=True), lambda: blocked_fleet(3),
                                  lambda: blocked_fleet(6)])
def test_a_ranked_ship_that_blocks_keeps_its_cloud_and_its_lift(make, look):
    agents = make()
    for w, h in [(72, 15), (72, 24), (100, 24), (100, 30)]:
        boats, _ = layout(agents, w, h, {})
        lab = labelled(agents, w, h)
        ranks = {a.id: r for r, a in enumerate([a for a in agents if a.status == "blocked"][:3], 1)}
        for frame in (0, BOB_PERIOD):
            _, lift, seen = compose_lifted(agents, boats, w, h, frame, lab=lab)
            _, lift_r, seen_r = compose_lifted(agents, boats, w, h, frame, lab=lab, ranks=ranks)
            assert (lift_r, seen_r) == (lift, seen)
            grid = compose_harbor(agents, boats, w, h, frame, weather=ALL, ranks=ranks)
            for i in seen & set(ranks):
                a = next(a for a in agents if a.id == i)
                x, y = cloud_at(boats[i], a, h, w, lab, frame, True, i in lift)
                assert all(grid[y][x + k][0] != " " for k in range(len(CLOUD)))
                cells = pennant_cells(boats[i], frame, h, lab)
                assert any(grid[cy][cx][1] == RANK_STYLES[ranks[i]] for cx, cy, _ in cells)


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
            if g.age == 0 or g.perched:
                assert drawn_whole(base, p) and drawn_whole(grid, g), frame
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
    for cells in LOOKS.values():
        assert all(len(right) == 1 and len(left) == 1 for _, _, right, left in cells)
    assert all(len(hull) == 1 and len(peak) == 1 for _, hull, peak in HULL_ENDS)


def test_a_ranked_ship_with_no_boat_and_ranks_past_three_show_nothing():
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    plain = compose_ships(agents, boats, 72, 24, 0)
    assert compose_ships(agents, boats, 72, 24, 0, ranks={"gone": 1, "v/main": 4, "w/main": 0,
                                                          "main": Rank(9)}) == plain
    assert ranked({"a": 1, "b": 3, "c": 4, "d": 0, "e": "1", "f": True, "g": Rank(2, False)}) == {
        "a": Rank(1), "b": Rank(3), "g": Rank(2, False)}


def test_the_label_takes_its_rank_colour_and_a_subagent_boat_only_that(look):
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    lab = labelled(agents, 72, 24)
    plain = compose_ships(agents, boats, 72, 24, 0)
    grid = compose_ships(agents, boats, 72, 24, 0, ranks={"v/main": 2, "main/a0": Rank(2, pennant=False)})
    for i in ("v/main", "main/a0"):
        b = boats[i]
        x0 = int(round(b.x))
        y = max(y for _, y, _ in pennant_cells(b, 0, 24, lab, HULL_PEAK)) + 1  # under the hull
        assert grid[y][x0:x0 + len(b.label)] == [(ch, RANK_STYLES[2]) for ch in b.label], i
    for name in EVERY_LOOK:  # the subagent flies no pennant, in any look
        for x, y, _ in pennant_cells(boats["main/a0"], 0, 24, lab, name):
            assert grid[y][x] == plain[y][x]


def test_a_pennant_is_drawn_whole_or_not_at_all():
    """A cell already taken (a crossing boat, the flagship's call-out) hides the whole pennant that frame."""
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    lab = labelled(agents, 72, 24)
    for name in TRIANGLES:
        for taken in range(2):
            grid = compose_ships(agents, boats, 72, 24, 0)
            cells = pennant_cells(boats["v/main"], 0, 24, lab, name)
            x, y, _ = cells[taken]
            grid[y][x] = ("|", "grey70")
            pn.draw_pennants(grid, boats, {"v/main": 1}, 0, lab, name)
            assert grid[y][x] == ("|", "grey70")
            ox, oy, _ = cells[1 - taken]
            assert grid[oy][ox] == BLANK


def test_the_rank_colours_are_styles_rich_draws():
    for style in RANK_STYLES.values():
        assert Style.parse(style).color is not None


def test_a_glyph_the_terminal_draws_wide_falls_back():
    assert pn._one("◂", "<") == "◂"
    assert pn._one("全", "<") == "<"
