"""Rank pennants (agent_panel/pennants.py): two triangles trailing just behind each ranked ship's stern, a row above
its hull (above the wake), drawn last of everything in the harbor, whole or not at all, on blank cells only, so they
never cover a boat, label, wake, signal, cloud or gull, never move a boat, and leave everything drawn before them as
it was; each ranked boat's label in its rank's colour."""
import dataclasses

import pytest
from rich.style import Style

from agent_panel import pennants as pn
from agent_panel.boats import sprite_key
from agent_panel.harbor import compose_harbor, compose_lifted, render_harbor
from agent_panel.lanes import BOB_PERIOD, LABEL_STYLE, labelled
from agent_panel.pennants import PENNANT, PENNANT_UP, RANK_STYLES, Rank, pennant_cells, ranked
from agent_panel.sailing import layout
from agent_panel.sky import WAKE
from agent_panel.vessels import placed
from agent_panel.weather import BLANK, CLOUD, Weather, cloud_at
from tests.test_gulls import drawn_whole, flying, on
from tests.test_tree import ag
from tests.test_weather import blocked_fleet, fleet

ALL = Weather(hour=12, fog=True, lit=frozenset({"w/main", "main"}))
SIZES = [(72, 15), (72, 24), (100, 24), (60, 12)]


@pytest.fixture(autouse=True)
def still(monkeypatch):
    """The pennant's shape and place, without its flutter (the flutter's own tests turn it on)."""
    monkeypatch.setattr(pn, "FLUTTER", False)


def all_ranked(agents, n=3):
    """The first `n` ships (the flagship included) ranked 1..n: more than the panel would rank, to test the most."""
    ids = [a.id for a in agents if a.parent_id is None]
    return {i: Rank(r) for r, i in enumerate(ids[:n], 1)}


def runners():
    """A flagship and four running ships of every tier: each has a wake astern, under its pennant."""
    return [ag("main", None, 0, "main", "opus 5.5", burn=400_000)] + [
        ag(f"r{i}/main", None, 0, f"r{i}", burn=(1_000, 80_000, 400_000)[i % 3], ship=f"r{i}") for i in range(4)]


def fleets():
    return [fleet(), fleet(flagship_blocked=True), fleet(2, done=2), blocked_fleet(3), blocked_fleet(6), runners()]


def harbor(agents, w=72, h=24):
    """The boats laid out on a harbor 4 columns narrower, then moved 4 right: every stern has room on the grid."""
    boats, _ = layout(agents, w - 4, h, {})
    return {i: dataclasses.replace(b, x=b.x + 4) for i, b in boats.items()}


def hull_row(b, frame, h, lab):
    sprite, x0, top = placed(b, frame, h, lab)
    return x0, len(sprite[0]), top + len(sprite) - 1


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


def test_it_trails_just_behind_the_stern_a_row_above_the_hull_for_every_tier_and_heading():
    """Two cells, pointing astern, outside the boat's stern, one row above its hull: never on the wake's row."""
    agents = runners()
    w, h = 100, 24
    boats = harbor(agents, w, h)
    lab = labelled(agents, w, h)
    tiers = set()
    for b in boats.values():
        tiers.add(sprite_key(b.flagship, b.tier))
        for d in (1, -1):
            bd = dataclasses.replace(b, direction=d)
            x0, sw, hull = hull_row(bd, 0, h, lab)
            cells = pennant_cells(bd, 0, h, lab)
            assert [x for x, _, _ in cells] == ([x0 - 1, x0 - 2] if d > 0 else [x0 + sw, x0 + sw + 1])
            assert {y for _, y, _ in cells} == {hull - PENNANT_UP} and PENNANT_UP >= 1
            assert {ch for *_, ch in cells} == {PENNANT[0] if d > 0 else PENNANT[1]}
    assert {"rowboat", "sloop", "galleon", "main_galleon"} <= tiers


def test_every_rank_flies_the_same_pennant_in_the_same_place_only_its_colour_differs():
    agents = fleet()
    boats = harbor(agents)
    lab = labelled(agents, 72, 24)
    drawn = {}
    for r in (1, 2, 3):
        grid = compose_harbor(agents, boats, 72, 24, 0, ranks={"v/main": Rank(r)})
        cells = pennant_cells(boats["v/main"], 0, 24, lab)
        assert shown(grid, cells, RANK_STYLES[r])
        drawn[r] = [[c for c, _ in row] for row in grid]
    assert drawn[1] == drawn[2] == drawn[3]
    assert len(set(RANK_STYLES.values())) == 3


def test_each_ranked_boat_flies_its_pennant_and_an_unranked_one_none():
    agents = fleet()
    boats = harbor(agents)
    lab = labelled(agents, 72, 24)
    ranks = {"w/main": Rank(1), "v/main": Rank(2)}
    grid = compose_harbor(agents, boats, 72, 24, 0, ranks=ranks)
    plain = compose_harbor(agents, boats, 72, 24, 0)
    for i, r in ranks.items():
        assert shown(grid, pennant_cells(boats[i], 0, 24, lab), RANK_STYLES[r.n]), i
    for x, y, _ in pennant_cells(boats["main/a0"], 0, 24, lab):
        assert grid[y][x] == plain[y][x]


def test_a_running_ranked_boats_wake_still_draws_under_its_pennant():
    agents = runners()
    w, h = 100, 24
    boats = harbor(agents, w, h)
    lab = labelled(agents, w, h)
    ranks = {"r0/main": Rank(1), "r1/main": Rank(2), "r2/main": Rank(3)}
    grid = compose_harbor(agents, boats, w, h, 0, ranks=ranks)
    plain = compose_harbor(agents, boats, w, h, 0)
    for i in ranks:
        x0, _, hull = hull_row(boats[i], 0, h, lab)
        wake = [plain[hull][x0 - 1 - k][0] for k in range(len(WAKE))]
        assert "".join(wake) == WAKE
        assert [grid[hull][x0 - 1 - k][0] for k in range(len(WAKE))] == wake
        assert shown(grid, pennant_cells(boats[i], 0, h, lab), RANK_STYLES[ranks[i].n])


def test_pennants_only_take_blank_cells_and_bob_with_their_boat():
    """Every cell that isn't blank without ranks is the same char with them (a label's rank colour aside), with the
    weather and the gulls on, at both bobs, every size: a pennant covers no boat, label, wake, signal, cloud, fog,
    sun or gull."""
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


@pytest.mark.parametrize("make", [fleet, lambda: fleet(flagship_blocked=True), lambda: blocked_fleet(3),
                                  lambda: blocked_fleet(6)])
def test_a_ranked_ship_that_blocks_keeps_its_cloud_and_its_lift(make):
    """Pennants are drawn after the weather, so a blocked ranked ship's flag, lift and cloud are exactly as without a
    rank; its pennant shows wherever the cells it needs are on the harbor and still blank."""
    agents = make()
    for w, h in [(72, 15), (72, 24), (100, 24), (100, 30)]:
        boats, _ = layout(agents, w, h, {})
        lab = labelled(agents, w, h)
        ranks = {a.id: Rank(r) for r, a in enumerate([a for a in agents if a.status == "blocked"][:3], 1)}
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
                if all(0 <= cx < w and 0 <= cy < h - 1 and plain[cy][cx] == BLANK for cx, cy, _ in cells):
                    assert shown(grid, cells, RANK_STYLES[ranks[i].n]), (i, w, h, frame)


def test_a_gull_takes_off_beside_a_ranked_ship_and_lands_beside_a_ranked_flagship():
    agents = fleet()
    w, h = 72, 15
    boats, _ = layout(agents, w, h, {})
    ranks = {"v/main": Rank(1), "main": Rank(2), "w/main": Rank(3)}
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


def test_ranks_never_move_a_boat():
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    before = {i: dataclasses.astuple(b) for i, b in boats.items()}
    render_harbor(agents, boats, 72, 24, 0, weather=ALL, ranks=all_ranked(agents))
    assert {i: dataclasses.astuple(b) for i, b in boats.items()} == before
    assert all(len(ch) == 1 for ch in PENNANT)


def test_a_ranked_ship_with_no_boat_and_ranks_past_three_show_nothing():
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    plain = compose_harbor(agents, boats, 72, 24, 0)
    assert compose_harbor(agents, boats, 72, 24, 0, ranks={"gone": Rank(1), "v/main": Rank(4), "w/main": Rank(0),
                                                           "main": Rank(9)}) == plain
    assert ranked({"a": Rank(1), "b": Rank(3), "c": Rank(4), "d": Rank(0), "e": 1, "f": "1", "g": Rank(2, False)}) == {
        "a": Rank(1), "b": Rank(3), "g": Rank(2, False)}  # a bare number is not a rank


def test_the_label_takes_its_rank_colour_and_a_subagent_boat_only_that():
    agents = fleet()
    boats = harbor(agents)
    lab = labelled(agents, 72, 24)
    plain = compose_harbor(agents, boats, 72, 24, 0)
    grid = compose_harbor(agents, boats, 72, 24, 0, ranks={"v/main": Rank(2), "main/a0": Rank(2, pennant=False)})
    for i in ("v/main", "main/a0"):
        b = boats[i]
        x0, _, hull = hull_row(b, 0, 24, lab)
        assert grid[hull + 1][x0:x0 + len(b.label)] == [(ch, RANK_STYLES[2]) for ch in b.label], i
    for x, y, _ in pennant_cells(boats["main/a0"], 0, 24, lab):  # the subagent flies no pennant
        assert grid[y][x] == plain[y][x]


def test_a_pennant_is_drawn_whole_or_not_at_all_and_hides_at_the_harbors_edge():
    """A cell already taken (a neighbour close astern, a passing gull) hides the whole pennant that frame; so does a
    stern against the harbor's edge: it never moves inside the boat."""
    agents = fleet()
    boats = harbor(agents)
    lab = labelled(agents, 72, 24)
    for taken in range(2):
        grid = compose_harbor(agents, boats, 72, 24, 0)
        cells = pennant_cells(boats["v/main"], 0, 24, lab)
        x, y, _ = cells[taken]
        grid[y][x] = ("|", "grey70")
        pn.draw_pennants(grid, boats, {"v/main": Rank(1)}, 0, lab)
        assert grid[y][x] == ("|", "grey70")
        ox, oy, _ = cells[1 - taken]
        assert grid[oy][ox] == BLANK
    for d, x in ((1, 0.0), (1, 1.0), (-1, 72.0 - 5), (-1, 72.0 - 6)):  # a rowboat's stern at, or a cell off, a wall
        edge = dataclasses.replace(boats["v/main"], x=x, direction=d)
        moved = {**boats, "v/main": edge}
        plain = compose_harbor(agents, moved, 72, 24, 0)
        grid = compose_harbor(agents, moved, 72, 24, 0, ranks={"v/main": Rank(1)})
        assert [[c for c, _ in row] for row in grid] == [[c for c, _ in row] for row in plain], (d, x)


def test_the_rank_colours_are_styles_rich_draws():
    for style in RANK_STYLES.values():
        assert Style.parse(style).color is not None


def test_a_glyph_the_terminal_draws_wide_falls_back():
    assert pn._one("◂", "<") == "◂"
    assert pn._one("全", "<") == "<"


# ---- the rank source (slice 2): Up next's own numbering ----

def queue_fleet():
    from tests.upnexthelp import flagship, ship
    return [flagship(), ship("api", "idle"), ship("ui", "running"), ship("db", "idle"), ship("docs", "idle"),
            ag("ui/main/r", "ui/main", 1, "Opus review of the diff", ship="ui", worktree="ui")]


def test_ranks_are_up_next_numbers_for_the_ships_on_its_top_three_items():
    from tests.upnexthelp import item, view
    agents = queue_fleet()
    v = view(items=(item("f-1", agent="ui"), item("f-2", agent="api"), item("f-3"), item("f-4", agent="db")))
    assert pn.ranks_from(v, agents) == {"ui/main": Rank(1), "api/main": Rank(2),
                                        "ui/main/r": Rank(1, pennant=False)}  # f-3 has no ship; db is 4th
    v = view(items=(item("f-4", agent="db"), item("f-2", agent="api"), item("f-1", agent="ui")))
    assert pn.ranks_from(v, agents) == {"db/main": Rank(1), "api/main": Rank(2), "ui/main": Rank(3),
                                        "ui/main/r": Rank(3, pennant=False)}


def test_ranks_skip_finished_items_as_up_next_does_and_a_ship_on_two_keeps_the_better():
    from tests.upnexthelp import item, view
    agents = queue_fleet()
    v = view(items=(item("f-0", agent="docs", state="merged"), item("f-1", agent="api", hidden=True),
                    item("f-2", agent="db"), item("f-3", agent="db"), item("f-4", agent="docs"),
                    item("f-5", matches=["api", "ui"])))
    assert pn.ranks_from(v, agents) == {"db/main": Rank(1), "docs/main": Rank(3)}


def test_no_ranks_without_a_good_fresh_queue_read_and_never_for_the_flagship():
    from agent_panel.queuedata import UNREAD
    from tests.upnexthelp import ROADMAP, item, view
    agents = queue_fleet()
    items = (item("f-1", agent="ui"),)
    assert pn.ranks_from(None, agents) == {}
    assert pn.ranks_from(UNREAD, agents) == {}
    assert pn.ranks_from(view(items=items, source={**ROADMAP, "cached": False}), agents) == {}
    assert pn.ranks_from(view(items=items, source={**ROADMAP, "stale": True, "age": 900}), agents) == {}
    assert pn.ranks_from(view(items=items, source=ROADMAP), agents) == {"ui/main": Rank(1),
                                                                         "ui/main/r": Rank(1, pennant=False)}
    assert pn.ranks_from(view(items=(item("f-1", agent=""), item("f-2", agent="main"))), agents) == {}



# ---- room at the left wall (follow-up 5): open water starts lanes.WALL columns in, but the flagship's ----

def test_the_leftmost_anchored_ship_flies_its_pennant():
    """A lane's first ship sits at the left wall facing right; WALL columns of water astern keep its pennant on the
    harbor, so an idle ship there flies it too."""
    from agent_panel.lanes import WALL
    from tests.upnexthelp import flagship, ship
    for n in (3, 5, 8):
        agents = [flagship()] + [ship(f"s{i}", "idle") for i in range(n)]
        for w in (60, 90, 120):
            boats, _ = layout(agents, w, 30, {})
            lab = labelled(agents, w, 30)
            first = [b for b in boats.values() if not b.flagship and b.direction > 0 and b.x <= WALL]
            assert first, (n, w)
            ranks = {b.agent_id: Rank(k) for k, b in enumerate(first[:3], 1)}
            grid = compose_harbor(agents, boats, w, 30, 0, ranks=ranks)
            for b in first[:3]:
                assert b.x == WALL
                assert shown(grid, pennant_cells(b, 0, 30, lab), RANK_STYLES[ranks[b.agent_id].n]), (n, w)


def test_open_water_starts_at_the_wall_margin_for_every_boat_but_the_flagship():
    from agent_panel.lanes import WALL
    from agent_panel.sailing import step
    agents = runners() + [ag("r0/main/s", "r0/main", 1, "Opus review", ship="r0")]
    for w in (50, 72, 100):
        boats, _ = layout(agents, w, 24, {})
        assert boats["main"].x == 0  # the flagship, never ranked, still at the wall
        lowest = float("inf")
        for _ in range(400):  # long enough for every runner to reach the left wall and turn
            step(boats, agents, 0.1, w)
            lowest = min(lowest, *(b.x for b in boats.values() if not b.flagship))
            assert lowest >= WALL, w
        assert lowest == WALL  # some boat got there, and turned there


def test_a_boat_from_before_the_margin_moves_in_once():
    from agent_panel.lanes import WALL
    agents = fleet()
    boats, _ = layout(agents, 72, 24, {})
    old = {i: dataclasses.replace(b, x=0.0) if b.x == WALL else b for i, b in boats.items()}
    again, _ = layout(agents, 72, 24, old)
    assert all(b.x >= WALL for b in again.values() if not b.flagship)
    assert layout(agents, 72, 24, again)[0] == again


# ---- the right wall (review round 1): a boat turns WALL columns short of it, its stern then facing it ----

def test_a_ship_that_turns_at_the_right_wall_and_stops_there_still_flies_its_pennant():
    from agent_panel.lanes import WALL, lane_width
    from agent_panel.sailing import footprint, step
    agents = runners()[:1] + [ag("r1/main", None, 0, "r1", burn=80_000, ship="r1")]  # r1 alone in its lane
    w, h = 80, 24
    boats, _ = layout(agents, w, h, {})
    lab = labelled(agents, w, h)
    b = boats["r1/main"]
    assert all(o.lane != b.lane for o in boats.values() if o is not b)
    right = lane_width(b.lane, w) - footprint(b.flagship, b.tier, b.label) - WALL
    for _ in range(600):  # sail until it turns at the right wall
        step(boats, agents, 0.1, w)
        if b.direction < 0 and b.x >= right - 1:
            break
    assert b.direction < 0 and b.x == right
    parked = [dataclasses.replace(a, status="idle") if a.id == "r1/main" else a for a in agents]
    grid = compose_harbor(parked, boats, w, h, 0, ranks={"r1/main": Rank(1)})
    cells = pennant_cells(b, 0, h, lab)
    assert all(x < w for x, _, _ in cells) and shown(grid, cells, RANK_STYLES[1])


def test_no_boat_but_the_flagship_comes_within_the_margin_of_either_wall_facing_it():
    from agent_panel.lanes import WALL, lane_width
    from agent_panel.sailing import footprint, step
    agents = runners() + [ag(f"r0/main/s{k}", "r0/main", 1, "Opus review", ship="r0") for k in range(2)]
    for w in (50, 80, 110):
        boats, _ = layout(agents, w, 24, {})
        step(boats, agents, 0.1, w)
        for _ in range(400):
            step(boats, agents, 0.1, w)
            for b in boats.values():
                if b.flagship:
                    continue
                assert b.x >= WALL, w
                if b.direction < 0:
                    assert b.x + footprint(b.flagship, b.tier, b.label) + WALL <= lane_width(b.lane, w), w


# ---- flutter and hoist ----

def test_flutter_ripples_the_pair_in_place_faster_under_sail(monkeypatch):
    monkeypatch.setattr(pn, "FLUTTER", True)
    agents = runners()
    w, h = 100, 24
    boats = harbor(agents, w, h)
    lab = labelled(agents, w, h)
    b = boats["r0/main"]
    looks = {}
    for sailing in (True, False):
        seen = []
        for f in range(36):
            grid = [[BLANK] * w for _ in range(h)]
            pn.draw_pennants(grid, {"r0/main": b}, {"r0/main": Rank(1)}, f, lab, {"r0/main"} if sailing else ())
            cells = pennant_cells(b, f, h, lab)
            assert [(x, y) for x, y, _ in cells] == [(x, y) for x, y, _ in pennant_cells(b, f, h, lab)]
            seen.append("".join(grid[y][x][0] for x, y, _ in cells))
        changes = sum(1 for a, c in zip(seen, seen[1:]) if a != c)
        looks[sailing] = (set(seen), changes)
    ripple = {"".join((pn.LIGHT if o else pn.PENNANT)[0] for o in step) for step in pn.RIPPLE}
    assert looks[True][0] == looks[False][0] == ripple
    assert looks[True][1] > looks[False][1] > 0  # sailing ripples faster


def test_flutter_and_hoist_take_only_blank_cells(monkeypatch):
    monkeypatch.setattr(pn, "FLUTTER", True)
    for agents in (fleet(), runners()):
        w, h = 100, 24
        boats = harbor(agents, w, h)
        ranks = all_ranked(agents)
        hoists = pn.Hoists()
        hoists.update(ranks, 0)
        for f in range(pn.HOIST_FRAMES + 12):
            plain = compose_harbor(agents, boats, w, h, f, weather=ALL)
            with_r = compose_harbor(agents, boats, w, h, f, weather=ALL, ranks=ranks, hoists=hoists)
            for y, row in enumerate(plain):
                for x, cell in enumerate(row):
                    if cell != BLANK:
                        assert with_r[y][x][0] == cell[0], (f, x, y)


def test_a_hoist_runs_the_pennant_out_in_its_own_row_and_a_sailing_ship_shows_every_stage():
    """A running ship, its wake astern on the hull row: one triangle by the stern, then the pair, at the pennant's
    own row, every frame of the hoist, the wake drawn under it all along."""
    agents = runners()
    w, h = 100, 24
    boats = harbor(agents, w, h)
    lab = labelled(agents, w, h)
    b = boats["r1/main"]
    hoists = pn.Hoists()
    hoists.update({"r1/main": Rank(2)}, 10)
    counts = []
    for f in range(10, 10 + pn.HOIST_FRAMES + 2):
        grid = compose_harbor(agents, boats, w, h, f, ranks={"r1/main": Rank(2)}, hoists=hoists)
        full = pennant_cells(b, f, h, lab)
        counts.append(sum(grid[y][x] == (ch, RANK_STYLES[2]) for x, y, ch in full))
        assert all(grid[y][x] == BLANK for x, y, _ in full[counts[-1]:])  # nothing past the cells shown
        x0, _, hull = hull_row(b, f, h, lab)
        assert "".join(grid[hull][x0 - 1 - k][0] for k in range(len(WAKE))) == WAKE  # its wake, under it
    assert counts == [1] * pn.HOIST_STEP + [2] * pn.HOIST_STEP + [2, 2]  # every stage shows; then hoisted
    assert hoists.busy(10) and not hoists.busy(10 + pn.HOIST_FRAMES)
    hoists.update({"r1/main": Rank(2)}, 30)  # the same rank: no new hoist
    assert hoists.stage("r1/main", 30) is None
    hoists.update({"r1/main": Rank(1)}, 31)  # a new rank: hoisted again
    assert hoists.stage("r1/main", 31) == 0
    hoists.update({"r1/main": Rank(1, pennant=False)}, 32)  # a label-only rank never hoists
    assert hoists.stage("r1/main", 32) is None


def test_a_bad_read_between_two_good_ones_hoists_nothing():
    """A stale or unread queue shows no ranks for a poll; when the next good read brings the same ranks back, no
    pennant runs up again. Only a real change of rank does."""
    hoists = pn.Hoists()
    ranks = {"a/main": Rank(1), "b/main": Rank(2)}
    hoists.update(ranks, 0)
    later = pn.HOIST_FRAMES + 5
    hoists.update({}, later, good=False)  # stale: the pennants hide, the hoists remember
    hoists.update(ranks, later + 1)
    assert hoists.stage("a/main", later + 1) is None and hoists.stage("b/main", later + 1) is None
    hoists.update({"a/main": Rank(2), "b/main": Rank(1)}, later + 2)  # a real swap
    assert hoists.stage("a/main", later + 2) == hoists.stage("b/main", later + 2) == 0
    from agent_panel.queuedata import UNREAD
    from tests.upnexthelp import ROADMAP, item, view
    assert not pn.trusted(None) and not pn.trusted(UNREAD)
    assert not pn.trusted(view(source={**ROADMAP, "stale": True})) and pn.trusted(view(items=(item("f-1"),)))


def test_the_hoist_switch_turns_it_off(monkeypatch):
    monkeypatch.setattr(pn, "HOIST", False)
    hoists = pn.Hoists()
    hoists.update({"v/main": Rank(1)}, 0)
    assert hoists.stage("v/main", 0) is None and not hoists.busy(0)


def test_a_subagent_takes_its_ships_rank_by_ship():
    from tests.upnexthelp import item, view
    agents = queue_fleet() + [ag("ui/main/r/x", "ui/main/r", 2, "Find the callers", ship="ui", worktree="ui")]
    ranks = pn.ranks_from(view(items=(item("f-1", agent="ui"),)), agents)
    assert ranks["ui/main/r/x"] == ranks["ui/main/r"] == Rank(1, pennant=False)


def test_a_boat_in_its_lanes_last_slot_sails_into_its_turn_without_jumping():
    """Placement, kept boats and sailing share one limit (sailing.bounds), so an idle boat seated in a lane's last
    slot that starts running moves forward to the limit, or turns where it is: never 2 cells back."""
    from agent_panel.sailing import SPEED, bounds, footprint, step
    from tests.upnexthelp import flagship, ship
    for width in range(48, 131, 7):
        idle = [flagship()] + [ship(f"s{i}", "idle") for i in range(12)]
        boats, _ = layout(idle, width, 30, {})
        last = max((b for b in boats.values() if not b.flagship), key=lambda b: (b.lane, b.x))
        lo, hi = bounds(width, footprint(last.flagship, last.tier, last.label), last.flagship)
        assert lo <= last.x <= hi, width
        running = [dataclasses.replace(a, status="running") if a.id == last.agent_id else a for a in idle]
        for _ in range(10):
            x, d = last.x, last.direction
            step(boats, running, 0.1, width)
            moved = last.x - x
            assert abs(moved) <= SPEED * 0.1 + 1e-9, width
            assert moved * d >= 0, (width, x, last.x)  # forward, or still as it turns


def test_a_running_boat_in_a_lane_too_narrow_for_both_margins_shuttles():
    from agent_panel.sailing import bounds, step
    agents = [ag("main", None, 0, "main", status="idle"), ag("r/main", None, 0, "r", status="running", ship="r",
                                                             burn=1_000)]
    width = 8  # a rowboat (5) and 3 columns: less than its two margins
    assert bounds(width, 5, False) == (0, 3)
    boats, _ = layout(agents, width, 20, {})
    b = boats["r/main"]
    seen, turns = set(), 0
    for _ in range(40):
        d = b.direction
        step(boats, agents, 0.1, width)
        seen.add(round(b.x))
        turns += b.direction != d
    assert {0, 3} <= seen and turns >= 2  # across what's there and back
