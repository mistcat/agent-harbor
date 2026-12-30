"""Boats on the water: one per sailing agent, where each sits (`layout`), how it moves (`step`), and which agents
leave the harbor (`retire`) or moor at the dock (`docked`). Pure state, no drawing."""
from dataclasses import dataclass

from agent_panel.boats import sprite_key, sprite_width, tier
from agent_panel.labels import boat_label, ship_labels
from agent_panel.lanes import SLOT_W, WALL, Reserve, _lanes, labelled, lane_width
from agent_panel.model import Agent

SPEED = 6.0  # cells per second for a running boat
KEEP_DONE_S = 180  # a done subagent leaves the tree and the harbor this long after it finished


@dataclass
class Boat:
    agent_id: str
    x: float
    lane: int
    direction: int
    tier: str
    flagship: bool = False
    label: str = ""  # the owning ship's name, shown under the hull when there are several ships
    labelled: bool = False  # the harbor shows label rows (see `lanes.labelled`), so the hull sits a row higher


def footprint(flagship: bool, boat_tier: str, label: str = "") -> int:
    """Columns a boat takes: its sprite, or its label when that is wider."""
    return max(sprite_width(sprite_key(flagship, boat_tier)), len(label))


def _width(b: Boat) -> int:
    return footprint(b.flagship, b.tier, b.label)


def wall(flagship: bool) -> int:
    """The water a boat keeps from a wall its stern can face: WALL columns, room astern for a rank pennant
    (pennants), for every boat but the flagship, which is never ranked. Open water starts that far in from the left
    wall, and a boat turns that far short of the right one."""
    return 0 if flagship else WALL


def bounds(lane_w: int, w: int, flagship: bool) -> tuple[int, int]:
    """(the lowest x, the highest) a boat `w` wide sits at in a lane `lane_w` wide: wall() in from each wall, the one
    limit placement, kept boats and sailing all keep. In a lane too narrow for both margins, anywhere it fits, so a
    running boat there still shuttles (its pennant hides at the wall it faces)."""
    start = wall(flagship)
    if lane_w - w - start >= start:
        return start, lane_w - w - start
    return 0, lane_w - w


def limits(lane: int, width: int, w: int, flagship: bool, agent_id: str = "",
           reserve: Reserve | None = None) -> tuple[int, int]:
    """(the lowest x, the highest) for boat `agent_id`, `w` wide, in `lane` of a harbor `width` wide: bounds() over
    the lane's open water (lane_width), keeping, in a lane the lighthouse's strip covers, the boat's whole drawn width
    (Reserve.span: its flag too) clear of the strip. The one right limit placement, kept boats, followers and sailing
    use."""
    lane_w = lane_width(lane, width, reserve)
    return bounds(lane_w, reserve.span(lane, agent_id, w, lane_w) if reserve is not None else w, flagship)


def flagship_boat(boats: dict[str, Boat]) -> Boat | None:
    return next((b for b in boats.values() if b.flagship), None)


def active_ids(agents: list[Agent]) -> set[str]:
    """Agents that sail: running ones, and any ancestor of a running one (a parent leads its flotilla)."""
    by_id = {a.id: a for a in agents}
    active: set[str] = set()
    for a in agents:
        if a.status == "running":
            cur = a
            while cur is not None and cur.id not in active:
                active.add(cur.id)
                cur = by_id.get(cur.parent_id) if cur.parent_id else None
    return active


def retire(agents: list[Agent], now: float, keep_s: float = KEEP_DONE_S) -> tuple[list[Agent], int]:
    """Drop subagents that finished more than keep_s ago. Returns (kept agents, retired count).

    Ships (the flagship and the fleet's worktree ships) never retire, nor does a running agent or any
    ancestor of one; an agent with a kept descendant stays too, so no row loses its parent."""
    active = active_ids(agents)
    keep = {a.id for a in agents
            if a.parent_id is None or a.id in active or a.finished_at is None or now - a.finished_at < keep_s}
    by_id = {a.id: a for a in agents}
    for a in agents:
        if a.id in keep:
            cur = by_id.get(a.parent_id) if a.parent_id else None
            while cur is not None and cur.id not in keep:
                keep.add(cur.id)
                cur = by_id.get(cur.parent_id) if cur.parent_id else None
    kept = [a for a in agents if a.id in keep]
    return kept, len(agents) - len(kept)


def docked(agents: list[Agent]) -> list[Agent]:
    """Finished subagents that lead no running one: moored in the pile, oldest first, newest on top."""
    active = active_ids(agents)
    done = [a for a in agents if a.parent_id is not None and a.status == "done" and a.id not in active]
    return sorted(done, key=lambda a: a.finished_at if a.finished_at is not None else float("inf"))


def _apart(x: float, w: int, other: Boat) -> bool:
    """Whether a boat of width w at x clears `other` (its sprite and its label) by a blank cell, also after
    both positions are rounded to whole cells."""
    return x + w + 1 < other.x or other.x + _width(other) + 1 < x


def lane_clear(x: float, w: int, lane: int, boats, skip: Boat | None = None) -> bool:
    """Whether a boat `w` wide at x in `lane` clears every boat there (but `skip`), by a blank cell."""
    return all(b is skip or b.lane != lane or _apart(x, w, b) for b in boats)


def _blocked(b: Boat, x: float, w: int, boats) -> bool:
    """Whether moving b to x would run it into another boat in its lane. Boats that already overlap
    (after a resize or a tier upgrade) may still move apart."""
    heading = x - b.x
    return any(o is not b and o.lane == b.lane and not _apart(x, w, o) and (_apart(b.x, w, o) or (o.x - b.x) * heading > 0)
               for o in boats)


def layout(agents: list[Agent], width: int, height: int, prev: dict[str, Boat],
           reserve: Reserve | None = None) -> tuple[dict[str, Boat], int]:
    """Place one boat per sailing agent, keeping earlier positions. Finished subagents dock instead (see
    `docked`). Lane 0 is the flagship's (and the dock's) unless it is the only lane. No two boats in a lane
    ever overlap: an agent with no room left joins the overflow count. A boat's open water starts at `wall` (WALL
    columns in, but the flagship's at the wall), so a ship facing right there still has room astern for its rank
    pennant; one kept facing left stays that far from the right end. `reserve`: the lighthouse's strip
    (lighthouse.reserve_for), which the lanes it covers end short of (lanes.lane_width), and in which a blocked ship
    keeps its flag clear of it too where it has room (limits). With it, the kept boats that stay where they were are
    seated before the ones it moves, so a boat leaving the strip never takes an anchored neighbour's water, whatever
    the agents' order; a boat it moves goes just far enough, once, and holds. A ship with no room for its flag keeps
    its hull's limit (its flag may then cover tower cells) rather than being re-seated or dropped. The same `reserve`
    goes to `step`. Returns (boats, overflow count)."""
    lab = labelled(agents, width, height)
    names = ship_labels(agents) if lab else {}
    lanes, _ = _lanes(width, height, lab)
    moored = {a.id for a in docked(agents)}
    active = active_ids(agents)
    # The flagship first (the cannon fires from it), then running agents and their leaders, so idle boats
    # can't crowd a running one out. The sort is stable: parents stay before their children.
    def rank(a: Agent) -> int:
        return 0 if a.flagship else 1 if a.id in active else 2

    sailors = sorted((a for a in agents if a.id not in moored), key=rank)

    def allowed(a: Agent) -> list[int]:
        return list(range(lanes)) if a.flagship or lanes == 1 else list(range(1, lanes))

    def kept(a: Agent) -> list[Boat]:
        """The agent's boat from the last frame, if that position is still legal on its own, as the positions to try:
        moved left just enough to keep its drawn width clear of the lighthouse's strip, then just enough for its
        footprint (its hull's limit), so a ship that blocks there with a neighbour in the way keeps its place."""
        old = prev.get(a.id)
        t = tier(a.burn)
        label = boat_label(a, names)
        w = footprint(a.flagship, t, label)
        if old and old.lane in allowed(a) and 0 <= old.x and lane_width(old.lane, width, reserve) - w >= 0:
            # A boat that grew (a tier upgrade, a longer label) at the right end moves left just enough.
            out = []
            for span_of in (a.id, ""):  # its drawn width, then its footprint alone
                lo, hi = limits(old.lane, width, w, a.flagship, span_of, reserve)
                x = max(min(old.x, float(hi)), float(lo))
                b = Boat(a.id, x, old.lane, old.direction, t, a.flagship, label, lab)
                if b not in out:
                    out.append(b)
            return out
        return []

    # Tier by tier, each tier keeps its old positions and then places its newcomers before the next tier
    # is seated, so a boat from an earlier frame can't hold water a higher tier needs. A newcomer prefers a
    # slot that leaves lower tiers' old positions free and takes one only when there is no other room.
    tiers = [[a for a in sailors if rank(a) == r] for r in range(3)]
    olds = {a.id: bs for a in sailors if (bs := kept(a))}
    boats: dict[str, Boat] = {}
    siblings: dict[str, int] = {}
    def moved(a: Agent) -> bool:
        """Whether keeping it moves it (the strip, or a boat that grew at the right end)."""
        return a.id in olds and olds[a.id][0].x != prev[a.id].x

    for n, group in enumerate(tiers):
        # With a strip, the boats that stay put are seated first (stable: the agents' order otherwise), so one the
        # strip moves can only take water nobody kept. Without one, the agents' order, as it always was.
        for a in sorted(group, key=moved) if reserve is not None else group:
            b = next((b for b in olds.get(a.id, []) if lane_clear(b.x, _width(b), b.lane, boats.values())), None)
            if b:
                boats[a.id] = b
        later = [olds[a.id][0] for g in tiers[n + 1:] for a in g if a.id in olds]
        for a in group:
            if a.id in boats:
                continue
            t = tier(a.burn)
            order = allowed(a)  # lowest lane first
            parent = boats.get(a.parent_id) if a.parent_id else None
            if parent:  # siblings fan out over the lanes above their parent, so they never share a lane while one is free
                above = lanes - 1 - parent.lane
                pref = parent.lane + 1 + siblings.get(a.parent_id, 0) % above if above else parent.lane
                siblings[a.parent_id] = siblings.get(a.parent_id, 0) + 1
                order = [pref] + [l for l in order if l != pref] if pref in order else order
            label = boat_label(a, names)
            w = footprint(a.flagship, t, label)
            spot = None
            # Its drawn width first (a blocked ship's flag clear of the strip), then its hull's alone: a ship whose
            # hull fits is never dropped for its flag. The same, in one pass, without a strip.
            for span_of in (a.id, "") if reserve is not None else (a.id,):
                for others in ([*boats.values(), *later], list(boats.values())):
                    spot = next(((lane, float(lo + s * SLOT_W)) for lane in order
                                 if lane_width(lane, width, reserve) >= w
                                 for lo, hi in [limits(lane, width, w, a.flagship, span_of, reserve)]
                                 for s in range(lane_width(lane, width, reserve) // SLOT_W + 1)
                                 if lo + s * SLOT_W <= hi
                                 and lane_clear(lo + s * SLOT_W, w, lane, others)), None)
                    if spot is not None:
                        break
                if spot is not None:
                    break
            if spot is not None:
                boats[a.id] = Boat(a.id, spot[1], spot[0], 1, t, a.flagship, label, lab)
    return boats, len(sailors) - len(boats)


def step(boats: dict[str, Boat], agents: list[Agent], dt: float, width: int, reserve: Reserve | None = None) -> None:
    """Move sailing boats; running children follow their parent. Idle boats stay put. `reserve`: the lighthouse's
    strip, as `layout` was given it: no boat sails into it.

    No move ever makes two boats in a lane overlap. A lead boat (a ship, a boat whose parent is anchored,
    or a child sharing its parent's lane) turns around when it meets another boat or the end of its open
    water; a follower that is blocked holds its place. Followers rank by how far astern they are, so after
    the leader turns they never have to sail through each other."""
    active = active_ids(agents)
    by_parent: dict[str, list[Boat]] = {}
    for a in agents:  # parents come before their children
        b = boats.get(a.id)
        if b is None or a.id not in active:
            continue
        parent = boats.get(a.parent_id) if a.parent_id else None
        if not parent or a.parent_id not in active or parent.lane == b.lane:
            _sail(b, dt, _room(b, width, reserve), boats.values())
        else:
            by_parent.setdefault(a.parent_id, []).append(b)
    for pid, kids in by_parent.items():
        parent = boats[pid]
        lead = max(_width(parent) - SLOT_W, 0)  # a long flagship
        for k, b in enumerate(sorted(kids, key=lambda b: -b.x * parent.direction), start=1):
            w = _width(b)
            b.direction = parent.direction
            target = parent.x - parent.direction * SLOT_W * k + (lead if parent.direction < 0 else 0)
            lo, hi = _room(b, width, reserve)
            if not lo <= target <= hi:  # out of range (leader at an edge): hold, don't pile up
                continue
            x = min(max(b.x + (target - b.x) * min(1.0, 4 * dt), float(lo)), float(hi))
            if not _blocked(b, x, w, boats.values()):
                b.x = x


def _room(b: Boat, width: int, reserve: Reserve | None) -> tuple[int, int]:
    """(the lowest x, the highest) a sailing boat keeps, as layout's kept() decides it: limits() with its drawn width
    while it sits within them, its hull's limit while layout holds it past them (a ship with no room for its flag,
    a neighbour on its left). So sailing and keeping agree: such a ship sails its hull's range, turning only at its
    ends, and back within its flag's limit layout moves it there and it keeps to that."""
    lo, hi = limits(b.lane, width, _width(b), b.flagship, b.agent_id, reserve)
    return (lo, hi) if b.x <= hi else limits(b.lane, width, _width(b), b.flagship, "", reserve)


def _sail(b: Boat, dt: float, room: tuple[float, float], others) -> None:
    w = _width(b)
    x = b.x + b.direction * SPEED * dt
    lo, hi = room  # limits(): it turns wall() short of either wall, its stern then facing it
    if x > hi:
        x, turn = float(max(hi, lo)), True
    elif x < lo:
        x, turn = float(lo), True
    else:
        turn = False
    if _blocked(b, x, w, others):  # another boat ahead: turn around, as at an edge
        b.direction = -b.direction
        return
    b.x = x
    if turn:
        b.direction = -1 if x > lo else 1
