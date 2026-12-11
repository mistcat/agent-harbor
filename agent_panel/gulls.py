"""Gulls: when a ship checks in, a gull takes off from its masthead, climbs over the boats between and drops onto the
flagship's masthead, perches there a moment and goes. Pure state advanced one frame at a time, like effects.Shot: nothing here reads the clock.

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
CLIMB = 3.0  # rows the flight peaks above the higher of its two mastheads: over the boats between them
PERCH_FRAMES = 10  # frames it sits on the flagship's masthead before it goes (1 s at 10 fps)
GULL_W = 3  # cells
PERCH_DX = (0, -GULL_W - 1, GULL_W + 1)  # perches over and beside the flagship's mast, a cell apart: the most gulls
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
        return self.age > self.flight + PERCH_FRAMES


def masthead(b: Boat, height: int, lab: bool, frame: int) -> tuple[int, int]:
    """(x, y above the waterline) of the cell just above boat `b`'s mast tip this frame: where a gull takes off and
    perches. It bobs with the boat. The mast tip is the sprite's topmost drawn cell (a main ship's stern deck is
    blank above, so the captain and his call-out are never under it)."""
    sprite, x0, top = _placed(b, frame, height, lab)
    r = next(i for i, line in enumerate(sprite) if line.strip())
    col = len(sprite[r]) - len(sprite[r].lstrip())
    return x0 + col, height - 1 - (top + r - 1)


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


def launch(ship: str, src: Boat, main: Boat, height: int, lab: bool, frame: int, slot: int = 0) -> Gull:
    """A gull leaving ship `ship`'s boat `src` for flagship boat `main`'s masthead (perch `slot`)."""
    x0, y0 = masthead(src, height, lab, frame)
    tx, ty = masthead(main, height, lab, frame)
    tx += PERCH_DX[slot]
    peak = _peak(y0, ty)
    flight = max(MIN_FLIGHT, round((abs(tx - x0) + (peak - y0) + (peak - ty)) / SPEED))
    return Gull(ship, float(x0), float(y0), float(tx), float(ty), flight, slot)


def age(gulls: list[Gull]) -> list[Gull]:
    """A frame on: each gull a frame older; those done perching are gone."""
    for g in gulls:
        g.age += 1
    return [g for g in gulls if not g.done]


def repoint(gulls: list[Gull], boats: dict[str, Boat], height: int, lab: bool, frame: int) -> None:
    """Each gull's perch moved to where the flagship's masthead is this frame (kept as last seen when the flagship
    has no boat). It ages nothing, so a frame drawn twice can repoint twice: the panel calls it after the boats
    move, so a gull lands on a sailing flagship's mast in the frame it is drawn in."""
    main = flagship_boat(boats)
    if main is None:
        return
    tx, ty = masthead(main, height, lab, frame)
    for g in gulls:
        g.tx, g.ty = float(tx + PERCH_DX[g.slot]), float(ty)


def advance(gulls: list[Gull], boats: dict[str, Boat], height: int, lab: bool, frame: int) -> list[Gull]:
    """A frame on: age, then repoint."""
    out = age(gulls)
    repoint(out, boats, height, lab, frame)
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
    """The gulls in the air on one panel. `launch` sends one per ship that checked in; `age` moves them a frame on
    and `repoint` follows the flagship's mast (`advance` does both); `busy` keeps the panel at full speed while any
    flies or perches. A check-in sends no gull when its ship or the flagship has no boat on the water (the "+N more"
    overflow, a harbor too short for a lane), when the ship is the flagship's own, or when every perch is taken."""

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

    def age(self) -> None:
        """A frame on (the panel's tick only, never a repaint)."""
        self.gulls = age(self.gulls)

    def repoint(self, agents: list[Agent], boats: dict[str, Boat], width: int, height: int, frame: int) -> None:
        """The perches moved to the flagship's mast as the boats are this frame (after they move, before drawing)."""
        repoint(self.gulls, boats, height, labelled(agents, width, height), frame)

    def advance(self, agents: list[Agent], boats: dict[str, Boat], width: int, height: int, frame: int) -> None:
        self.age()
        self.repoint(agents, boats, width, height, frame)

    def busy(self) -> bool:
        return bool(self.gulls)

