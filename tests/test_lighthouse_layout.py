"""The lighthouse's strip and boat placement (sailing.layout and sailing.step with a lighthouse.reserve_for): the
review's three reproductions, and a seeded random-fleet check across harbor sizes. A blocked ship whose hull fits is
never dropped for its flag; a ship leaving the strip never pushes an anchored neighbour, whatever the agents' order;
a blocked ship that still sails (it leads running subagents) never turns in place; and no anchored boat moves because
another changed."""
import dataclasses
import random

import pytest

from agent_panel.lanes import SLOT_W, labelled, lane_width
from agent_panel.lighthouse import reserve_for
from agent_panel.sailing import SPEED, Boat, _blocked, _width, active_ids, footprint, layout, limits
from agent_panel.sailing import step as sail
from tests.test_tree import ag

MAIN = ag("main", None, 0, "main", "opus 5.5", burn=400_000, status="idle")
BURNS = {"rowboat": 1_000, "sloop": 80_000, "galleon": 400_000}


def ship(name, t="rowboat", status="idle", kind=None):
    return ag(f"{name}/main", None, 0, name, burn=BURNS[t], ship=name, status=status, blocked_kind=kind)


def boat(agents, name, x, lane, t="rowboat", w=45, h=17, d=1):
    lab = labelled(agents, w, h)
    return Boat(f"{name}/main", float(x), lane, d, t, False, name if lab else "", lab)


def strip(agents, w, h):
    return reserve_for(agents, w, h, labelled(agents, w, h))


def test_a_blocked_newcomer_whose_hull_fits_is_seated_not_dropped():
    """Review 2, finding 1 (45x17): three sloops at 2, 12 and 22 in lane 1 and a new rowboat ship. Idle it is placed;
    blocked ('permission', a flag wider than the water left with the strip) it must be placed too, by its hull."""
    sloops = [ship(n, "sloop") for n in ("a", "b", "c")]
    for new in (ship("d"), ship("d", status="blocked", kind="permission")):
        agents = [MAIN] + sloops + [new]
        prev = {f"{n}/main": boat(agents, n, x, 1, "sloop") for n, x in (("a", 2), ("b", 12), ("c", 22))}
        r = strip(agents, 45, 17)
        assert 1 in r.lanes
        boats, over = layout(agents, 45, 17, prev, r)
        assert over == 0 and "d/main" in boats, new.status
        assert all(boats[i] == b for i, b in prev.items())


@pytest.mark.parametrize("order", ["B first", "A first"])
def test_a_ship_leaving_the_strip_never_pushes_an_anchored_neighbour(order):
    """Review 2, finding 2 (60x17): B at 51 by the wall, A at 43. When the strip appears, A, which needn't move, stays
    at 43 and B, which must, goes elsewhere in the lane; the same whichever comes first in the agents' order."""
    a, b = ship("A"), ship("B")
    agents = [MAIN] + ([b, a] if order == "B first" else [a, b])
    prev = {"A/main": boat(agents, "A", 43, 1, w=60), "B/main": boat(agents, "B", 51, 1, w=60)}
    r = strip(agents, 60, 17)
    assert 1 in r.lanes
    boats, over = layout(agents, 60, 17, prev, r)
    assert over == 0 and boats["A/main"] == prev["A/main"]
    assert boats["B/main"].x <= limits(1, 60, 5, False, "B/main", r)[1]
    held, _ = layout(agents, 60, 17, boats, r)
    assert held == boats


def flips(directions):
    """The most consecutive ticks a boat changed direction on."""
    best = run = 0
    for x, y in zip(directions, directions[1:]):
        run = run + 1 if x != y else 0
        best = max(best, run)
    return best


def test_a_blocked_ship_still_sailing_never_turns_in_place():
    """Review 2, finding 3 (45x17): a blocked rowboat ('permission') with a running child, kept at 32 by a neighbour
    at 22 (no room for its flag): sailing and keeping agree on its limit, so it doesn't turn round every tick."""
    s4 = ship("s4", status="blocked", kind="permission")
    child = ag("s4/a1", "s4/main", 1, "a1", burn=1_000, ship="s4", status="running")
    n = ship("n", "sloop")
    agents = [MAIN, n, s4, child]
    r = strip(agents, 45, 17)
    boats = {"n/main": boat(agents, "n", 22, 1, "sloop"), "s4/main": boat(agents, "s4", 32, 1)}
    dirs = []
    for _ in range(40):
        boats, _ = layout(agents, 45, 17, boats, r)
        sail(boats, agents, 0.1, 45, r)
        dirs.append(boats["s4/main"].direction)
    assert flips(dirs) <= 1, dirs


# A seeded random-fleet check ------------------------------------------------------------------------------------------

SIZES = [(40, 16), (45, 15), (45, 17), (45, 23), (50, 16), (60, 17), (72, 16), (72, 22), (100, 24)]
KINDS = ("question", "permission", "auth")


def seatable(a, agents, boats, w, h, r):
    """Whether agent `a` has a free slot for its hull (layout's slots: lo + k * SLOT_W, its hull's limit)."""
    lab = labelled(agents, w, h)
    from agent_panel.boats import tier
    from agent_panel.labels import boat_label, ship_labels
    from agent_panel.lanes import _lanes
    from agent_panel.sailing import lane_clear
    lanes = _lanes(w, h, lab)[0]
    wd = footprint(a.flagship, tier(a.burn), boat_label(a, ship_labels(agents) if lab else {}))
    for lane in (range(lanes) if a.flagship or lanes == 1 else range(1, lanes)):
        if lane_width(lane, w, r) < wd:
            continue
        lo, hi = limits(lane, w, wd, a.flagship, "", r)
        if any(lane_clear(lo + k * SLOT_W, wd, lane, boats.values())
               for k in range(lane_width(lane, w, r) // SLOT_W + 1) if lo + k * SLOT_W <= hi):
            return True
    return False


def run_fleet(seed, w, h, frames=80):
    """A random fleet changing one ship's state now and then, laid out and sailed with the strip each frame.
    Returns the problems found."""
    rnd = random.Random(seed)
    ships = [ship(f"s{i}", rnd.choice(list(BURNS))) for i in range(rnd.randint(3, 12))]
    kids = []
    problems = []
    boats, flipped = {}, {}
    for f in range(frames):
        changed = set()
        if f and rnd.random() < 0.3:  # one ship changes state
            i = rnd.randrange(len(ships))
            st = rnd.choice(["idle", "running", "blocked"])
            ships[i] = dataclasses.replace(ships[i], status=st, blocked_kind=rnd.choice(KINDS) if st == "blocked"
                                           else None)
            changed.add(ships[i].id)
            if st == "blocked" and rnd.random() < 0.5:  # it leads a running subagent
                kids = [k for k in kids if k.parent_id != ships[i].id]
                kids.append(ag(f"{ships[i].ship}/k", ships[i].id, 1, "k", burn=1_000, ship=ships[i].ship,
                               status="running"))
                changed.add(kids[-1].id)
        agents = [MAIN] + ships + kids
        r = strip(agents, w, h)
        before = dict(boats)
        active = active_ids(agents)
        boats, over = layout(agents, w, h, boats, r)
        for a in agents:
            if a.id not in boats and a.id in {x.id for x in ships} and seatable(a, agents, boats, w, h, r):
                problems.append(("dropped though its hull fits", seed, w, h, f, a.id))
        # Anchored and unchanged: it doesn't move because another boat changed. Two moves are meant: a ship that just
        # came in (a running one outranks idle boats and may take one's water when its lane has no other room, with
        # or without a strip), and a blocked ship held past its flag's limit (no room then) moving in to it, once,
        # when its neighbour leaves.
        seated_new = any(i not in before for i in boats)
        for i, b in before.items():
            if i in boats and i not in active and i not in changed and boats[i] != b and not seated_new:
                into_flag = boats[i].lane == b.lane and boats[i].x == limits(b.lane, w, _width(b), b.flagship, i, r)[1]
                if not into_flag:
                    problems.append(("anchored boat moved", seed, w, h, f, i, b.x, boats[i].x))
        was = {i: dataclasses.replace(b) for i, b in boats.items()}  # the boats as this tick starts
        sail(boats, agents, 0.1, w, r)
        for i, b in boats.items():  # turned in place twice running while kept past its flag's limit
            old = was[i]
            past = r is not None and old.x > limits(old.lane, w, _width(old), old.flagship, i, r)[1]
            # Boxed in (pre-existing, with or without a strip): at its hull's limit, and a neighbour, where it was or
            # where it sailed to this tick, in the way of a step back.
            boxed = old.x >= limits(old.lane, w, _width(old), old.flagship, "", r)[1] and any(
                _blocked(old, old.x - SPEED * 0.1, _width(old), others.values()) for others in (was, boats))
            turned = past and not boxed and b.direction != old.direction and b.x == old.x
            if turned and flipped.get(i) == f - 1:
                problems.append(("turns in place", seed, w, h, f, i, old.x))
            if turned:
                flipped[i] = f
    return problems


@pytest.mark.parametrize("w,h", SIZES)
def test_random_fleets_drop_nobody_who_fits_never_turn_in_place_and_never_shuffle_the_anchored(w, h):
    problems = [p for seed in range(12) for p in run_fleet(seed, w, h)]
    assert not problems, problems[:5]
