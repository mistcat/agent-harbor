"""Gulls: when a ship checks in, a gull takes off from just above its masthead (clear of its own zzz), climbs over
the boats between and drops onto a perch by the flagship's mast, perches there a moment and goes. Pure state
advanced one frame at a time, like effects.Shot: nothing here reads the clock.

A gull is drawn last by the composer, after the weather, on blank cells only (weather.blank), so it never covers a
boat, flag, label, dock, shot, cloud, fog or the sun or moon: it passes behind them. It flies at any harbor height
the harbor shows (it carries news, so it isn't dropped with the weather). Positions are kept in cells above the
waterline, as a Shot's are, and the perches are looked up again every frame, so a gull follows a sailing flagship
and survives a resize. A gull is GULL_W cells wide, centred on its position, and drawn whole or not at all: where
any of its cells is taken, it is hidden that frame. Several check-ins at once launch several gulls, each to its own
perch (`perches`: over the mast, then beside it, each clear of the captain and the ship's signal), up to PERCHES at
a time; a check-in with no perch free waits for one (WAIT_CAP of them, for at most WAIT_FRAMES frames)."""
from dataclasses import dataclass

from agent_panel.model import Agent
from agent_panel.sailing import Boat, active_ids, flagship_boat
from agent_panel.vessels import CALL_OUT, CAPTAIN_ROWS, placed, ship_signal
from agent_panel.weather import blank

SPEED = 2.0  # cells per frame (the panel runs at 10 fps while a gull flies): a 60-cell crossing takes 3 s
MIN_FLIGHT = 10  # frames: a short hop still reads as a flight
CLIMB = 3.0  # rows the flight peaks above the higher of its two mastheads: over the boats between them
PERCH_FRAMES = 10  # frames it sits on its perch before it goes (1 s at 10 fps)
GULL_W = 3  # cells
PERCHES = 3  # the most gulls by the flagship's mast at once
PERCH_STEP = GULL_W + 1  # columns between perches: a cell apart
WAIT_CAP = 3  # check-ins waiting for a free perch; more are dropped
WAIT_FRAMES = 120  # frames a check-in waits for one (12 s at 10 fps; a gull from 200 columns off holds its perch
#                    about 110) before it is dropped: never a gull long after its news
FLAP_FRAMES = 2  # frames per wing beat
WINGS_UP = "\\,/"  # each GULL_W cells, with no blanks
WINGS_DOWN = "/'\\"
PERCHED = "','"
GULL_STYLE = "bold bright_white"


@dataclass
class Gull:
    """One gull. `ship`: the ship that checked in. (x0, y0): where it took off; (tx, ty): its perch at the
    flagship, as last seen; both in cells, y above the waterline (0 = water). `flight`: frames in the air."""
    ship: str
    x0: float
    y0: float
    tx: float
    ty: float
    flight: int
    slot: int = 0
    age: int = 0

    @property
    def perched(self) -> bool:
        return self.age >= self.flight

    @property
    def done(self) -> bool:
        return self.age >= self.flight + PERCH_FRAMES


def masthead(b: Boat, height: int, lab: bool, frame: int) -> tuple[int, int]:
    """(x, y above the waterline) of the cell just above boat `b`'s mast tip this frame (the sprite's topmost drawn
    cell); it bobs with the boat. The row is free of the sprite, but not always of the captain (a rowboat-tier
    flagship's hat brim is on it) or of a signal (an unseated ship's zzz or flag): `perches` and `launch` keep the
    gull clear of those."""
    sprite, x0, top = placed(b, frame, height, lab)
    r = next(i for i, line in enumerate(sprite) if line.strip())
    col = len(sprite[r]) - len(sprite[r].lstrip())
    return x0 + col, height - 1 - (top + r - 1)


def _taken(b: Boat, a: Agent | None, active: set[str], height: int, width: int, lab: bool, frame: int,
           captain: bool, row: int) -> set[int]:
    """Columns of grid row `row` that boat `b`'s signal (zzz, a flag), or on the flagship its captain and his
    call-out, take this frame."""
    if a is None:
        return set()
    sig = ship_signal(b, a, active, height, width, lab, frame, captain)
    cols: set[int] = set()
    if sig.text and sig.y == row:
        cols |= set(range(sig.x, sig.x + len(sig.text)))
    if sig.seated and sig.y <= row <= sig.y + CAPTAIN_ROWS:  # the call-out's row (Fire! while it flashes), his figure
        cols |= set(range(sig.over_x, sig.over_x + max(sig.over_w, len(CALL_OUT))))
    return cols


def perches(main: Boat, a: Agent | None, active: set[str], height: int, width: int, lab: bool, frame: int,
            captain: bool = True) -> list[tuple[int, int]]:
    """Up to PERCHES (x, y above the waterline) spots for gulls by flagship `main`'s mast this frame (`a`: its agent;
    `active`: sailing.active_ids): over the mast, then PERCH_STEP columns apart either side of it, the bow's side
    first. Each is whole on the grid and clear of the captain, his call-out and the ship's signal
    (vessels.ship_signal), so a perched gull shows. Fewer at an edge or beside the captain."""
    x, y = masthead(main, height, lab, frame)
    shown = min(y, height - 1)  # a perch above the grid is drawn on its top row
    taken = _taken(main, a, active, height, width, lab, frame, captain, height - 1 - shown)
    bow = 1 if main.direction > 0 else -1
    out = []
    for k in range(2 * PERCHES + 1):
        px = x + (k + 1) // 2 * PERCH_STEP * (bow if k % 2 else -bow)
        if _fits(px, shown, height, width, taken):
            out.append((px, y))
            if len(out) == PERCHES:
                break
    return out


def _fits(x: int, y: int, height: int, width: int, taken: set[int]) -> bool:
    left = x - GULL_W // 2
    cols = range(left, left + GULL_W)
    return 1 <= y <= height - 1 and 0 <= left and cols.stop <= width and taken.isdisjoint(cols)


def takeoff(src: Boat, a: Agent | None, active: set[str], height: int, width: int, lab: bool,
            frame: int) -> tuple[int, int]:
    """(x, y above the waterline) a gull leaves ship `a`'s boat `src` from: over its masthead, clear of its own
    signal. The ship has just checked in, so it is usually idle, its zzz on the masthead's row starting a column
    past the mast: then a column the other way (still over the mast tip), else a row higher."""
    x, y = masthead(src, height, lab, frame)
    for cx, cy in ((x, y), (x - 1, y), (x + 1, y), (x, y + 1)):
        if _fits(cx, cy, height, width, _taken(src, a, active, height, width, lab, frame, False, height - 1 - cy)):
            return cx, cy
    return x, y


def _peak(y0: float, ty: float) -> float:
    return max(y0, ty) + CLIMB


def position(g: Gull) -> tuple[float, float]:
    """(x, y above the waterline) of the gull this frame, then on the perch. The flight is a cubic Bézier whose two
    inner control points sit straight above its ends: it climbs steeply off its masthead, crosses at its peak
    (_peak: CLIMB rows over the higher masthead, so above the boats between) and drops steeply onto the perch,
    rather than cutting through the lanes between."""
    t = min(g.age / g.flight, 1.0)
    c = (_peak(g.y0, g.ty) - (g.y0 + g.ty) / 8) / 0.75  # the control height that puts the curve's middle at the peak
    u = 1 - t
    y = g.y0 * u ** 3 + 3 * c * t * u * (u + t) + g.ty * t ** 3
    return g.x0 + (g.tx - g.x0) * t * t * (3 - 2 * t), y


def look(g: Gull) -> str:
    """Its GULL_W cells this frame: wings beating in the air, folded on the perch."""
    if g.perched:
        return PERCHED
    return WINGS_UP if (g.age // FLAP_FRAMES) % 2 == 0 else WINGS_DOWN


def launch(ship: str, start: tuple[int, int], perch: tuple[int, int], slot: int = 0) -> Gull:
    """A gull for ship `ship`, leaving `start` (takeoff) for `perch` (number `slot` of `perches`)."""
    x0, y0 = start
    tx, ty = perch
    peak = _peak(y0, ty)
    flight = max(MIN_FLIGHT, round((abs(tx - x0) + (peak - y0) + (peak - ty)) / SPEED))
    return Gull(ship, float(x0), float(y0), float(tx), float(ty), flight, slot)


def age(gulls: list[Gull]) -> list[Gull]:
    """A frame on: each gull a frame older; those done perching are gone."""
    for g in gulls:
        g.age += 1
    return [g for g in gulls if not g.done]


def span(g: Gull, height: int) -> tuple[int, int]:
    """(left column, row) of the gull's cells on a grid `height` rows tall, centred on its position; a gull above the
    grid is on its top row."""
    x, y = position(g)
    return int(round(x)) - GULL_W // 2, max(height - 1 - int(round(y)), 0)


def draw_gulls(grid, gulls) -> None:
    """Each gull onto its cells, whole, when every one of them is blank (weather.blank); else not at all. Read-only
    on the gulls: the composer may draw a frame more than once."""
    for g in gulls:
        left, row = span(g, len(grid))
        if all(blank(grid, left + i, row) for i in range(GULL_W)):
            for i, ch in enumerate(look(g)):
                grid[row][left + i] = (ch, GULL_STYLE)


class Flock:
    """The gulls on one panel. `checkin` takes the ships that checked in; `repoint`, once a frame after the boats
    move, launches each waiting one that has a perch free and moves every perch to where the flagship's mast is now;
    `age`, once a frame on the panel's tick, moves them a frame on; `busy` keeps the panel at full speed meanwhile.
    A check-in sends no gull when its ship or the flagship has no boat on the water (the "+N more" overflow, a harbor
    too short for a lane) or when the ship is the flagship's own. One with no perch free waits: at most WAIT_CAP
    wait, each for at most WAIT_FRAMES frames."""

    def __init__(self):
        self.gulls: list[Gull] = []
        self.waiting: list[list] = []  # [ship key, frames waited], oldest first

    def checkin(self, ships) -> None:
        self.waiting += [[key, 0] for key in ships]

    def forget_waiting(self) -> None:
        """No harbor on screen: its check-ins send no gull, now or later."""
        self.waiting = []

    def age(self) -> None:
        """A frame on (the panel's tick only, never a repaint)."""
        self.gulls = age(self.gulls)
        for w in self.waiting:
            w[1] += 1
        self.waiting = [w for w in self.waiting if w[1] <= WAIT_FRAMES]

    def repoint(self, agents: list[Agent], boats: dict[str, Boat], width: int, height: int, lab: bool, frame: int,
                captain: bool = True) -> list[Gull]:
        """The waiting check-ins launched where a perch is free, and each gull's perch moved to where it is this frame
        (kept as last seen when the flagship has no boat, or its perch is gone at an edge). `lab`: the frame's
        lanes.labelled. It ages nothing, so a frame drawn twice can repoint twice. Returns the gulls launched."""
        main = flagship_boat(boats)
        if not self.busy() or main is None:
            return []
        flag = next((a for a in agents if a.id == main.agent_id), None)
        active = active_ids(agents)
        spots = perches(main, flag, active, height, width, lab, frame, captain)
        roots = {a.ship: a for a in agents if a.parent_id is None}
        out, keep = [], []
        for w in self.waiting:
            ship = roots.get(w[0])
            src = boats.get(ship.id) if ship else None
            if src is None or src.flagship:
                continue
            free = [i for i in range(len(spots)) if all(g.slot != i for g in self.gulls)]
            if not free:
                keep.append(w)
                continue
            start = takeoff(src, ship, active, height, width, lab, frame)
            g = launch(w[0], start, spots[free[0]], free[0])
            self.gulls.append(g)
            out.append(g)
        self.waiting = keep[:WAIT_CAP]
        for g in self.gulls:
            if g.slot < len(spots):
                g.tx, g.ty = map(float, spots[g.slot])
        return out

    def busy(self) -> bool:
        return bool(self.gulls or self.waiting)
