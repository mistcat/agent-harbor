"""Rank pennants (agent_panel/pennants.py): drawn by the composer after the boats, on blank cells only, at the mast
tip in the sprite's own top row, so the masthead row's flag, zzz, storm cloud, lift and gulls are as they were."""
import dataclasses

import pytest
from rich.style import Style

from agent_panel import pennants as pn
from agent_panel.harbor import compose_harbor, compose_lifted, compose_ships, render_harbor
from agent_panel.lanes import BOB_PERIOD, LABEL_STYLE, labelled
from agent_panel.pennants import (LABEL_LOOKS, LOOKS, RANK_STYLES, glyph, label_mark, pennant_at, ranked,
                                  ranked_label)
from agent_panel.sailing import layout
from agent_panel.weather import BLANK, CLOUD, Weather, cloud_at
from tests.test_gulls import drawn_whole, flying, on
from tests.test_weather import blocked_fleet, fleet

ALL = Weather(hour=12, fog=True, lit=frozenset({"w/main", "main"}))
SIZES = [(72, 15), (72, 24), (100, 24), (60, 12)]


def all_ranked(agents, n=3):
    """The first `n` ships (the flagship included) ranked 1..n: more than the panel would rank, to test the most."""
    ids = [a.id for a in agents if a.parent_id is None]
    return {i: r for r, i in enumerate(ids[:n], 1)}


def fleets():
    return [fleet(), fleet(flagship_blocked=True), fleet(2, done=2), blocked_fleet(3), blocked_fleet(6)]


def test_no_pennants_by_default_and_an_empty_map_draws_nothing_new():
    for agents in fleets():
        for w, h in SIZES:
            boats, _ = layout(agents, w, h, {})
            for frame in (0, BOB_PERIOD):
                plain = compose_harbor(agents, boats, w, h, frame, weather=ALL)
                assert compose_harbor(agents, boats, w, h, frame, weather=ALL, pennants={}) == plain
                assert compose_harbor(agents, boats, w, h, frame, weather=ALL, pennants=None) == plain


def test_each_ranked_boat_flies_its_rank_coloured_pennant_astern_of_its_mast_tip():
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    ranks = {"w/main": 1, "v/main": 2, "main": 3}
    grid = compose_ships(agents, boats, 72, 24, 0, pennants=ranks)
    lab = labelled(agents, 72, 24)
    for i, r in ranks.items():
        x, y = pennant_at(boats[i], 0, 24, lab)
        assert grid[y][x] == (glyph(r, boats[i].direction), RANK_STYLES[r])
        assert grid[y][x + boats[i].direction][0] in "▲"  # just ahead of it: the mast tip
    plain = compose_ships(agents, boats, 72, 24, 0)
    x, y = pennant_at(boats["main/a0"], 0, 24, lab)
    assert grid[y][x] == plain[y][x]


def test_a_boat_sailing_left_flies_it_on_the_other_side():
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    lab = labelled(agents, 72, 24)
    right = pennant_at(boats["v/main"], 0, 24, lab)
    boats["v/main"] = dataclasses.replace(boats["v/main"], direction=-1)
    left = pennant_at(boats["v/main"], 0, 24, lab)
    assert left == (right[0] + 2, right[1])
    grid = compose_ships(agents, boats, 72, 24, 0, pennants={"v/main": 1})
    assert grid[left[1]][left[0]] == (glyph(1, -1), RANK_STYLES[1])
    assert grid[left[1]][left[0] - 1][0] == "▲"


def test_the_flagship_flies_it_from_its_mast_not_its_captains_deck():
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    for d in (1, -1):
        boats["main"] = dataclasses.replace(boats["main"], direction=d)
        grid = compose_ships(agents, boats, 72, 24, 0, pennants={"main": 1})
        x, y = pennant_at(boats["main"], 0, 24, labelled(agents, 72, 24))
        assert grid[y][x] == (glyph(1, d), RANK_STYLES[1])
        assert grid[y][x + d][0] == "▲"


def test_pennants_only_take_blank_cells_and_bob_with_their_boat():
    """Every cell that isn't blank without pennants is the same char with them (a label's rank colour aside), with
    the weather and the gulls on, at both bobs, every size."""
    for agents in fleets():
        for w, h in SIZES:
            boats, _ = layout(agents, w, h, {})
            ranks = all_ranked(agents)
            for frame in (0, BOB_PERIOD):
                plain = compose_harbor(agents, boats, w, h, frame, weather=ALL)
                with_p = compose_harbor(agents, boats, w, h, frame, weather=ALL, pennants=ranks)
                # Only an unraised cloud's bottom row, which fills the blank cells around a mast tip, yields its cell.
                tips = {pennant_at(boats[i], frame, h, labelled(agents, w, h)) for i in ranks if i in boats}
                for y, row in enumerate(plain):
                    for x, cell in enumerate(row):
                        if cell != BLANK and not ((x, y) in tips and cell[0] in "▝▜█▛▘ϟ"):
                            assert with_p[y][x][0] == cell[0], (agents[1].id, w, h, frame, x, y)
                            if with_p[y][x][1] != cell[1]:  # only a label takes a rank colour
                                assert cell[1] == LABEL_STYLE and with_p[y][x][1] in RANK_STYLES.values()


@pytest.mark.parametrize("make", [fleet, lambda: fleet(flagship_blocked=True), lambda: blocked_fleet(3),
                                  lambda: blocked_fleet(6)])
def test_a_ranked_ship_that_blocks_keeps_its_cloud_and_its_lift(make):
    agents = make()
    for w, h in [(72, 15), (72, 24), (100, 24), (100, 30)]:
        boats, _ = layout(agents, w, h, {})
        lab = labelled(agents, w, h)
        ranks = {a.id: r for r, a in enumerate([a for a in agents if a.status == "blocked"][:3], 1)}
        for frame in (0, BOB_PERIOD):
            _, lift, shown = compose_lifted(agents, boats, w, h, frame, lab=lab)
            _, lift_p, shown_p = compose_lifted(agents, boats, w, h, frame, lab=lab, pennants=ranks)
            assert (lift_p, shown_p) == (lift, shown)
            grid = compose_harbor(agents, boats, w, h, frame, weather=ALL, pennants=ranks)
            for i in shown & set(ranks):
                a = next(a for a in agents if a.id == i)
                x, y = cloud_at(boats[i], a, h, w, lab, frame, True, i in lift)
                assert all(grid[y][x + k][0] != " " for k in range(len(CLOUD)))
                px, py = pennant_at(boats[i], frame, h, lab)
                assert grid[py][px][1] == RANK_STYLES[ranks[i]]


def test_a_gull_takes_off_beside_a_ranked_ship_and_lands_beside_a_ranked_flagship():
    agents = fleet()
    w, h = 72, 15
    boats, _ = layout(agents, w, h, {})
    ranks = {"v/main": 1, "main": 2, "w/main": 3}
    plain, ranked_flock = flying(agents, boats), flying(agents, boats)
    seen = set()
    for frame in range(60):
        base = compose_harbor(agents, boats, w, h, frame, weather=ALL, gulls=plain.gulls)
        grid = compose_harbor(agents, boats, w, h, frame, weather=ALL, gulls=ranked_flock.gulls, pennants=ranks)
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


def test_pennants_never_move_a_boat():
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    before = {i: dataclasses.astuple(b) for i, b in boats.items()}
    render_harbor(agents, boats, 72, 24, 0, weather=ALL, pennants=all_ranked(agents))
    assert {i: dataclasses.astuple(b) for i, b in boats.items()} == before
    for look in LOOKS:
        for r in (1, 2, 3):
            assert all(len(g) == 1 for g in LOOKS[look][r])


def test_a_ranked_ship_with_no_boat_and_ranks_past_three_fly_nothing():
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    plain = compose_ships(agents, boats, 72, 24, 0)
    assert compose_ships(agents, boats, 72, 24, 0, pennants={"gone": 1, "v/main": 4, "w/main": 0}) == plain
    assert ranked({"a": 1, "b": 3, "c": 4, "d": 0, "e": "1"}) == {"a": 1, "b": 3}


def test_the_label_takes_its_rank_colour():
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    lab = labelled(agents, 72, 24)
    b = boats["v/main"]
    sprite_h = 3  # a rowboat
    for look in LABEL_LOOKS:
        boats["v/main"] = dataclasses.replace(b, label=ranked_label(2, "def-41", look))
        pn.LABEL_LOOK, old = look, pn.LABEL_LOOK
        try:
            grid = compose_ships(agents, boats, 72, 24, 0, pennants={"v/main": 2})
        finally:
            pn.LABEL_LOOK = old
        x0, y = pennant_at(boats["v/main"], 0, 24, lab)
        y += sprite_h
        x0 = int(round(boats["v/main"].x))
        text = boats["v/main"].label
        row = grid[y][x0:x0 + len(text)]
        assert "".join(c for c, _ in row) == text
        n = len(label_mark(2, look)) or len(text)
        assert [s for _, s in row[:n]] == [RANK_STYLES[2]] * n
        assert all(s == LABEL_STYLE for _, s in row[n:])


def test_the_label_marks_never_read_as_the_clash_number():
    for look in LABEL_LOOKS:
        assert not ranked_label(1, "harbor-prun", look).endswith("-1")
        assert ranked_label(3, "", look) == ""
        assert len(label_mark(3, look)) == LABEL_LOOKS[look][1]


def test_a_glyph_the_terminal_draws_wide_falls_back():
    assert pn._one("◂", "<") == "◂"
    assert pn._one("全", "<") == "<"


def test_a_taken_cell_keeps_what_is_there():
    """Something already on the pennant's cell (a crossing boat, say) keeps it: the pennant is hidden that frame."""
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    lab = labelled(agents, 72, 24)
    grid = compose_ships(agents, boats, 72, 24, 0)
    x, y = pennant_at(boats["v/main"], 0, 24, lab)
    grid[y][x] = ("|", "grey70")
    pn.draw_pennants(grid, boats, {"v/main": 1}, 0, lab)
    assert grid[y][x] == ("|", "grey70")


def test_the_rank_colours_are_styles_rich_draws():
    for style in RANK_STYLES.values():
        assert Style.parse(style).color is not None
