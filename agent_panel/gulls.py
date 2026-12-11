"""Gulls: when a ship checks in, a gull takes off from beside its masthead, climbs over the boats between and drops
onto a perch by the flagship's mast, perches there a moment and goes. Pure state advanced one frame at a time, like
effects.Shot: nothing here reads the clock.

A gull is drawn last by the composer, after the weather, on blank cells only (weather.blank), so it never covers a
boat, flag, label, dock, shot, cloud, fog or the sun or moon: it passes behind them. It flies at any harbor height
the harbor shows (it carries news, so it isn't dropped with the weather). Positions are kept in cells above the
waterline, as a Shot's are, and the flagship's masthead is looked up again every frame, so a gull follows a sailing
flagship and survives a resize. A gull is GULL_W cells wide, centred on its position, and drawn whole or not at all:
where any of its cells is taken, it is hidden that frame.

Where a gull rests is chosen from the harbor as drawn (`settle`, by the composer before it draws them): its takeoff
beside its own mast, clear of its zzz, and its perch, an offset from the flagship's mast (over it, then PERCH_STEP
columns either side, the bow's side first) whose cells are blank and no other gull's. A gull keeps its perch while
those cells stay free. At most PERCHES gulls fly at once; a check-in past that waits for one to go."""
from dataclasses import dataclass

from agent_panel.model import Agent
from agent_panel.sailing import Boat, flagship_boat
from agent_panel.vessels import placed
from agent_panel.weather import blank

SPEED = 2.0  # cells per frame (the panel runs at 10 fps while a gull flies): a 60-cell crossing takes 3 s
MIN_FLIGHT = 10  # frames: a short hop still reads as a flight
CLIMB = 3.0  # rows the flight peaks above the higher of its two mastheads: over the boats between them
PERCH_FRAMES = 10  # frames it sits on its perch before it goes (1 s at 10 fps)
GULL_W = 3  # cells
PERCHES = 3  # the most gulls in the air or on a perch at once
PERCH_STEP = GULL_W + 1  # columns between perches: a cell apart
PERCH_REACH = 6  # perches either side of the mast a gull may try: room past the captain, a flag and an edge
WAIT_CAP = 3  # check-ins waiting for a gull to go; more are dropped
WAIT_MARGIN = 10  # frames a waiting check-in has past the longest life left in the flock: then it is dropped
FLAP_FRAMES = 2  # frames per wing beat
WINGS_UP = "\\,/"  # each GULL_W cells, with no blanks
WINGS_DOWN = "/'\\"
PERCHED = "','"
GULL_STYLE = "bold bright_white"


@dataclass
class Gull:
    """One gull. `ship`: the ship that checked in. (x0, y0): where it took off; (mx, my): the flagship's masthead, as
    last seen; both in cells, y above the waterline (0 = water). `flight`: frames in the air. `dx`: its perch, in
    columns from the flagship's mast. (sx, sy): its own ship's masthead, which its takeoff is chosen beside. `bow`:
    the flagship's heading (1 right, -1 left), for the order perches are tried in."""
    ship: str
    x0: float
    y0: float
    mx: float
    my: float
    flight: int
    dx: int = 0
    age: int = 0
    sx: int = 0
    sy: int = 0
    bow: int = 1

    @property
    def tx(self) -> float:
        return self.mx + self.dx

    @property
    def ty(self) -> float:
        return self.my

    @property
    def perched(self) -> bool:
        return self.age >= self.flight

    @property
    def done(self) -> bool:
        return self.age >= self.flight + PERCH_FRAMES

    @property
    def left(self) -> int:
        """Frames it has left, in the air and on its perch."""
        return self.flight + PERCH_FRAMES - self.age


def masthead(b: Boat, height: int, lab: bool, frame: int) -> tuple[int, int]:
    """(x, y above the waterline) of the cell just above boat `b`'s mast tip this frame (the sprite's topmost drawn
    cell); it bobs with the boat. The sprite leaves that row free, but the captain, a call-out, a zzz, a flag or a
    cloud may not: `settle` picks the gull's cells from the harbor as drawn."""
    sprite, x0, top = placed(b, frame, height, lab)
    r = next(i for i, line in enumerate(sprite) if line.strip())
    col = len(sprite[r]) - len(sprite[r].lstrip())
    return x0 + col, height - 1 - (top + r - 1)


def offsets(bow: int) -> list[int]:
    """The perches, in columns from the mast, in the order they are tried: over it, then out either side, bow first."""
    out = [0]
    for k in range(1, PERCH_REACH + 1):
        out += [k * PERCH_STEP * bow, -k * PERCH_STEP * bow]
    return out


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


def launch(ship: str, src: tuple[int, int], mast: tuple[int, int], dx: int = 0, bow: int = 1) -> Gull:
    """A gull for ship `ship`, from its masthead `src` to perch `dx` by the flagship's masthead `mast`."""
    x0, y0 = src
    mx, my = mast
    peak = _peak(y0, my)
    flight = max(MIN_FLIGHT, round((abs(mx + dx - x0) + (peak - y0) + (peak - my)) / SPEED))
    return Gull(ship, float(x0), float(y0), float(mx), float(my), flight, dx, 0, x0, y0, bow)


def age(gulls: list[Gull]) -> list[Gull]:
    """A frame on: each gull a frame older; those done perching are gone."""
    for g in gulls:
        g.age += 1
    return [g for g in gulls if not g.done]


def _row(y: float, height: int) -> int:
    """The grid row of height `y` above the waterline; above the grid is its top row."""
    return max(height - 1 - int(round(y)), 0)


def span(g: Gull, height: int) -> tuple[int, int]:
    """(left column, row) of the gull's cells on a grid `height` rows tall, centred on its position."""
    x, y = position(g)
    return int(round(x)) - GULL_W // 2, _row(y, height)


def _cells(x: float, row: int) -> set[tuple[int, int]]:
    left = int(round(x)) - GULL_W // 2
    return {(left + i, row) for i in range(GULL_W)}


def _free(grid, cells, claimed) -> bool:
    return claimed.isdisjoint(cells) and all(blank(grid, x, y) for x, y in cells)


def settle(grid, gulls) -> None:
    """Where each gull rests this frame, from `grid`, the harbor as drawn without them. On its first frame, its takeoff:
    its masthead, else a column aft, a column forward or a row up, whichever is blank (a ship that just checked in is
    idle, its zzz just past its mast). Then, oldest first, its perch: the one it has while those cells are blank and
    no older gull's, else the first such of `offsets`; kept when none is. Two gulls never take the same cells. Called
    again on the same grid it changes nothing."""
    height = len(grid)
    claimed: set[tuple[int, int]] = set()
    for g in gulls:
        if g.age == 0:
            spots = ((g.sx, g.sy), (g.sx - 1, g.sy), (g.sx + 1, g.sy), (g.sx, g.sy + 1))
            g.x0, g.y0 = map(float, next((s for s in spots if _free(grid, _cells(s[0], _row(s[1], height)), set())),
                                         spots[0]))
        row = _row(g.my, height)
        g.dx = next((dx for dx in [g.dx] + offsets(g.bow) if _free(grid, _cells(g.mx + dx, row), claimed)), g.dx)
        claimed |= _cells(g.mx + g.dx, row)


def draw_gulls(grid, gulls) -> None:
    """Each gull onto its cells, whole, when every one of them is blank (weather.blank); else not at all. It settles
    them first (their takeoff and perches), so it changes their spots, never their age."""
    settle(grid, gulls)
    for g in gulls:
        left, row = span(g, len(grid))
        if all(blank(grid, left + i, row) for i in range(GULL_W)):
            for i, ch in enumerate(look(g)):
                grid[row][left + i] = (ch, GULL_STYLE)


class Flock:
    """The gulls on one panel. `checkin` takes the ships that checked in; `repoint`, once a frame after the boats
    move, launches the waiting ones while fewer than PERCHES fly and moves every gull's perch with the flagship's
    mast; `age`, once a frame on the panel's tick, moves them a frame on; `busy` keeps the panel at full speed while
    one is drawn. A check-in sends no gull when its ship or the flagship has no boat on the water (the "+N more"
    overflow, a harbor too short for a lane) or when the ship is the flagship's own. One past PERCHES waits, at most
    WAIT_CAP of them, each until WAIT_MARGIN frames after the longest life left in the flock when it began to wait."""

    def __init__(self):
        self.gulls: list[Gull] = []
        self.waiting: list[list] = []  # [ship key, frames left to wait (None: not yet waiting)], oldest first

    def checkin(self, ships) -> None:
        self.waiting += [[key, None] for key in ships]

    def clear(self) -> None:
        """No harbor on screen: its gulls and check-ins go, so none shows up long after its news."""
        self.gulls, self.waiting = [], []

    def age(self) -> None:
        """A frame on (the panel's tick only, never a repaint)."""
        self.gulls = age(self.gulls)
        for w in self.waiting:
            if w[1] is not None:
                w[1] -= 1
        self.waiting = [w for w in self.waiting if w[1] is None or w[1] >= 0]

    def repoint(self, agents: list[Agent], boats: dict[str, Boat], width: int, height: int, lab: bool, frame: int,
                captain: bool = True) -> list[Gull]:
        """The waiting check-ins launched while fewer than PERCHES fly, and each gull's perch moved with the flagship's
        masthead as it is this frame (kept as last seen when the flagship has no boat). `lab`: the frame's
        lanes.labelled. It ages nothing, so a frame drawn twice can repoint twice. Returns the gulls launched."""
        main = flagship_boat(boats)
        out = []
        if main is not None and (self.gulls or self.waiting):
            mast = masthead(main, height, lab, frame)
            roots = {a.ship: a.id for a in agents if a.parent_id is None}
            keep = []
            for w in self.waiting:
                src = boats.get(roots.get(w[0], ""))
                if src is None or src.flagship:
                    continue
                if len(self.gulls) >= PERCHES:
                    keep.append(w)
                    continue
                used = {g.dx for g in self.gulls}
                dx = next(d for d in offsets(main.direction) if d not in used)
                g = launch(w[0], masthead(src, height, lab, frame), mast, dx, main.direction)
                self.gulls.append(g)
                out.append(g)
            self.waiting = keep
            for g in self.gulls:
                g.mx, g.my, g.bow = float(mast[0]), float(mast[1]), main.direction
        life = max((g.left for g in self.gulls), default=0)
        for w in self.waiting:
            if w[1] is None:
                w[1] = life + WAIT_MARGIN
        self.waiting = self.waiting[:WAIT_CAP]
        return out

    def busy(self) -> bool:
        """A gull is drawn, in the air or on its perch (a waiting check-in alone moves nothing on screen)."""
        return bool(self.gulls)
