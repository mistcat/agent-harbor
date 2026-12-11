"""Gulls: when a ship checks in, a gull takes off from its masthead, flies an arc to the flagship's, perches there a
moment and goes. Pure state advanced one frame at a time, like effects.Shot: nothing here reads the clock.

A gull is drawn last by the composer, after the weather, on blank cells only (weather._blank), so it never covers a
boat, flag, label, dock, shot, cloud, fog or the sun or moon: it passes behind them. It flies at any harbor height
the harbor shows (it carries news, so it isn't dropped with the weather). Positions are kept in cells above the
waterline, as a Shot's are, and the flagship's masthead is looked up again every frame, so a gull follows a sailing
flagship and survives a resize. A gull is GULL_W cells wide, centred on its position, and drawn whole or not at all:
where any of its cells is taken, it is hidden that frame. Several check-ins at once launch several gulls, each
perching on its own place by the flagship's mast (PERCH_DX), up to len(PERCH_DX) at a time."""
from dataclasses import dataclass

from agent_panel.lanes import labelled
from agent_panel.model import Agent
from agent_panel.sailing import Boat, flagship_boat
from agent_panel.vessels import _placed
from agent_panel.weather import _blank

SPEED = 2.0  # cells per frame (the panel runs at 10 fps while a gull flies): a 60-cell crossing takes 3 s
MIN_FLIGHT = 10  # frames: a short hop still reads as a flight
ARC = 3.0  # rows the flight rises above the straight line at its middle, at most
PERCH_FRAMES = 10  # frames it sits on the flagship's masthead before it goes (1 s at 10 fps)
GULL_W = 3  # cells
PERCH_DX = (0, -GULL_W - 1, GULL_W + 1)  # perches over and beside the flagship's mast, a cell apart: the most gulls
FLAP_FRAMES = 2  # frames per wing beat
# The looks Nate is choosing from: (wings up, wings down, perched), each GULL_W cells with no blanks. One stays.
LOOKS = {
    "v.v": ("v.v", "^.^", ".v."),
    "\\,/": ("\\,/", "/'\\", "','"),
    "\\v/": ("\\v/", "/^\\", "-v-"),
    "~v~": ("~v~", "-v-", "_v_"),
    "\\_/": ("\\_/", "/-\\", ".v."),
    "`v'": ("`v'", ",v,", "'v'"),
}
LOOK = "\\v/"  # the look drawn (the preview switches it)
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
        return self.age > self.flight + PERCH_FRAMES


def masthead(b: Boat, height: int, lab: bool, frame: int) -> tuple[int, int]:
    """(x, y above the waterline) of the cell just above boat `b`'s mast tip this frame: where a gull takes off and
    perches. It bobs with the boat. The mast tip is the sprite's topmost drawn cell (a main ship's stern deck is
    blank above, so the captain and his call-out are never under it)."""
    sprite, x0, top = _placed(b, frame, height, lab)
    r = next(i for i, line in enumerate(sprite) if line.strip())
    col = len(sprite[r]) - len(sprite[r].lstrip())
    return x0 + col, height - 1 - (top + r - 1)


def position(g: Gull) -> tuple[float, float]:
    """(x, y above the waterline) of the gull this frame: along the straight line from its take-off to its perch,
    lifted into an arc that peaks halfway, then on the perch."""
    t = min(g.age / g.flight, 1.0)
    dist = abs(g.tx - g.x0) + abs(g.ty - g.y0)
    lift = min(ARC, dist / 6) * 4 * t * (1 - t)
    return g.x0 + (g.tx - g.x0) * t, g.y0 + (g.ty - g.y0) * t + lift


def look(g: Gull) -> str:
    """Its GULL_W cells this frame: wings beating in the air, folded on the perch."""
    up, down, perched = LOOKS[LOOK]
    if g.perched:
        return perched
    return up if (g.age // FLAP_FRAMES) % 2 == 0 else down


def launch(ship: str, src: Boat, main: Boat, height: int, lab: bool, frame: int, slot: int = 0) -> Gull:
    """A gull leaving ship `ship`'s boat `src` for flagship boat `main`'s masthead (perch `slot`)."""
    x0, y0 = masthead(src, height, lab, frame)
    tx, ty = masthead(main, height, lab, frame)
    tx += PERCH_DX[slot]
    flight = max(MIN_FLIGHT, round((abs(tx - x0) + abs(ty - y0)) / SPEED))
    return Gull(ship, float(x0), float(y0), float(tx), float(ty), flight, slot)


def advance(gulls: list[Gull], boats: dict[str, Boat], height: int, lab: bool, frame: int) -> list[Gull]:
    """A frame on: each gull a frame older and its perch moved to where the flagship's masthead is now (kept as last
    seen when the flagship has no boat); those done perching are gone."""
    main = flagship_boat(boats)
    out = []
    for g in gulls:
        g.age += 1
        if g.done:
            continue
        if main is not None:
            tx, ty = masthead(main, height, lab, frame)
            g.tx, g.ty = float(tx + PERCH_DX[g.slot]), float(ty)
        out.append(g)
    return out


def span(g: Gull, height: int) -> tuple[int, int]:
    """(left column, row) of the gull's cells on a grid `height` rows tall, centred on its position; a gull above the
    grid is on its top row."""
    x, y = position(g)
    return int(round(x)) - GULL_W // 2, max(height - 1 - int(round(y)), 0)


def draw_gulls(grid, gulls) -> None:
    """Each gull onto its cells, whole, when every one of them is blank (weather._blank); else not at all. Read-only
    on the gulls: the composer may draw a frame more than once."""
    for g in gulls:
        left, row = span(g, len(grid))
        if all(_blank(grid, left + i, row) for i in range(GULL_W)):
            for i, ch in enumerate(look(g)):
                grid[row][left + i] = (ch, GULL_STYLE)


class Flock:
    """The gulls in the air on one panel. `launch` sends one per ship that checked in; `advance` moves them a frame
    on; `busy` keeps the panel at full speed while any flies or perches. A check-in sends no gull when its ship or
    the flagship has no boat on the water (the "+N more" overflow, a harbor too short for a lane), when the ship is
    the flagship's own, or when every perch is taken."""

    def __init__(self):
        self.gulls: list[Gull] = []

    def launch(self, ships, agents: list[Agent], boats: dict[str, Boat], width: int, height: int,
               frame: int) -> list[Gull]:
        """A gull for each ship key in `ships`; returns the ones that took off."""
        main = flagship_boat(boats)
        if main is None:
            return []
        lab = labelled(agents, width, height)
        roots = {a.ship: a.id for a in agents if a.parent_id is None}
        out = []
        for key in ships:
            src = boats.get(roots.get(key, ""))
            free = [i for i in range(len(PERCH_DX)) if all(g.slot != i for g in self.gulls)]
            if src is None or src.flagship or not free:
                continue
            g = launch(key, src, main, height, lab, frame, free[0])
            self.gulls.append(g)
            out.append(g)
        return out

    def advance(self, agents: list[Agent], boats: dict[str, Boat], width: int, height: int, frame: int) -> None:
        self.gulls = advance(self.gulls, boats, height, labelled(agents, width, height), frame)

    def busy(self) -> bool:
        return bool(self.gulls)

