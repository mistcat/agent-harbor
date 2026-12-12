"""A lighthouse on its own rock beyond the quay: lit, its beam turning, while the inbox follower watches; dark when
nothing does (band design, "The sky", item 5). It shows what the header's inbox mark shows (`inbox ● watching` /
`inbox ○ not watching`), from the same Snapshot fields, and never decides it differently: the caller passes a Light
built from them, and nothing here reads a heartbeat or the clock.

Where it stands: the right end of lane 0's top three rows (TOWER_ROWS rows from lane 0's clear row down, the last
TOWER_W columns). Lane 0's open water ends at the dock, and the coal pile stands at most three rows on the planks, so
no boat, card, coal, count, cloud, gull perch or pennant uses those cells; drawn there, it reads as a rock further out
than the pier. It needs the dock (DOCK_MIN_W columns: below that lane 0 runs to the wall) and its top row clear of the
sky's fog rows (weather.SKY_ROWS), so it drops on a harbor shorter than 10 rows (11 with labels).

The composer draws it last of everything, on blank cells only (weather.blank): the tower whole or not at all, the beam
cell by cell (it passes behind a mast or a flag on its row), and only with the tower. Nothing drawn before it is
decided with it. The cannon's shots can fly through its cells, so while they do the composer decides it on the
harbor without them, as it does the storm clouds: a shot takes a cell for a frame, never the whole lighthouse.

The beam turns as a lighthouse's does seen from the side: it reaches out to the left across the harbor and back as it
comes round, flashes in the lantern as it faces you, glints once to the right, and is behind the tower for a moment.
It turns by time, not frames, so it keeps the same pace at the panel's 2 fps and 10 fps: the caller passes the seconds
it has turned (Light.at, from its own clock), a step every STEP_S seconds, TURN_S a turn. The panel never has to run
at full speed for it: a step lasts a whole 2 fps frame."""
from dataclasses import dataclass

from agent_panel.lanes import dock_size, hull_row
from agent_panel.weather import SKY_ROWS, blank

FALLBACK_DETECTORS = ("poll", "once", "bash")  # a follower checking without the stream: lit, a dimmer beam


@dataclass(frozen=True)
class Light:
    """What the lighthouse shows: `watching`, the header's mark (Snapshot.inbox_watching is True); `detector`, the
    follower's last block check (Snapshot.inbox_detector), which only changes how bright the beam is; `at`, the
    seconds the beam has turned (any running clock the caller keeps: only its value modulo TURN_S matters)."""
    watching: bool
    detector: str | None = None
    at: float = 0.0

    @property
    def fallback(self) -> bool:
        return self.watching and self.detector in FALLBACK_DETECTORS


@dataclass(frozen=True)
class Look:
    """A lighthouse's drawing. `tower`: its rows top to bottom, each TOWER_W cells, " " left out; `styles`: a style
    per row (lit), or a tuple of one per cell; `dark`: the same unlit. `lantern`: (row, column) of the light in
    `tower`, drawn `lamp` lit, `out` dark, `flash` as the beam faces you. `turn`: (cells left, cells right, flash) for each step of a turn. `beam`:
    (glyph, style) for each cell out from the lantern, nearest first, its last entry for the rest; `dim`: the same
    for a fallback detector."""
    tower: tuple[str, ...]
    styles: tuple
    dark: tuple
    lantern: tuple[int, int]
    lamp: tuple[str, str]
    out: tuple[str, str]
    flash: tuple[str, str]
    turn: tuple[tuple[int, int, bool], ...]
    beam: tuple[tuple[str, str], ...]
    dim: tuple[tuple[str, str], ...]


TOWER_W = 5
TOWER_ROWS = 3
TOP_DY = 6  # the tower's top row: this many rows above lane 0's hull row (lane 0's clear row)
DOCK_MIN_W = 40  # lanes.dock_size: from here the harbor has a dock, so lane 0 stops short of the wall
STEP_S = 0.5  # seconds a step of the turn holds: one frame at the panel's idle 2 fps, five at 10 fps

LOOK = Look(
    tower=(" ▐●▌ ",
           " ▐█▌ ",
           "~▟█▙~"),
    styles=("red3", "grey93", ("dodger_blue3", "grey50", "grey50", "grey50", "dodger_blue3")),
    dark=("grey42", "grey35", ("dodger_blue3", "grey35", "grey35", "grey35", "dodger_blue3")),
    lantern=(0, 2),
    lamp=("●", "bold bright_yellow"),
    out=("○", "grey50"),
    flash=("✸", "bold bright_white"),
    turn=((4, 0, False), (11, 0, False), (5, 0, False), (0, 0, True), (0, 1, False), (0, 0, False)),
    beam=(("━", "bold bright_yellow"), ("━", "bold bright_yellow"), ("━", "bright_yellow"), ("─", "yellow"),
          ("─", "yellow"), ("─", "yellow"), ("╌", "dark_goldenrod"), ("╌", "dark_goldenrod"), ("·", "grey50")),
    dim=(("━", "yellow"), ("━", "yellow"), ("─", "dark_goldenrod"), ("─", "dark_goldenrod"), ("╌", "grey50"),
         ("╌", "grey50"), ("·", "grey42")),
)
TURN = len(LOOK.turn)
TURN_S = TURN * STEP_S  # a 3 s turn


def step(light: Light, look: Look = LOOK) -> tuple[int, int, bool]:
    """(cells left, cells right, flash) of the turn at `light.at` seconds."""
    return look.turn[int(light.at // STEP_S) % len(look.turn)]


def tower_at(width: int, height: int, lab: bool) -> tuple[int, int] | None:
    """(left column, top row) of the tower on a `width` x `height` harbor, or None where it doesn't stand: no dock,
    or its top row in the sky's fog rows."""
    if width < DOCK_MIN_W or dock_size(width)[0] == 0:
        return None
    top = hull_row(height, 0, lab) - TOP_DY
    return (width - TOWER_W, top) if top >= SKY_ROWS else None


def tower_cells(light: Light, x0: int, top: int, look: Look = LOOK) -> list[tuple[int, int, str, str]]:
    """(x, row, glyph, style) of each of the tower's drawn cells, with the lantern lit, out or flashing."""
    _, _, flash = step(light, look)
    lr, lc = look.lantern
    out = []
    for r, row in enumerate(look.tower):
        for c, ch in enumerate(row):
            if ch == " ":
                continue
            style = look.styles[r] if light.watching else look.dark[r]
            style = style if isinstance(style, str) else style[c]
            if (r, c) == (lr, lc):
                if not light.watching:
                    ch, style = look.out
                elif flash and not light.fallback:
                    ch, style = look.flash
                else:
                    ch, style = look.lamp if not light.fallback else (look.lamp[0], look.dim[0][1])
            out.append((x0 + c, top + r, ch, style))
    return out


def beam_cells(light: Light, x0: int, top: int, width: int, look: Look = LOOK) -> list[tuple[int, int, str, str]]:
    """(x, row, glyph, style) of the beam's cells, on the lantern's row: none while dark."""
    if not light.watching:
        return []
    left, right, _ = step(light, look)
    lr, lc = look.lantern
    row = look.tower[lr]
    edge_l = x0 + len(row) - len(row.lstrip())  # the first column left of the housing is edge_l - 1
    edge_r = x0 + len(row.rstrip())
    shades = look.dim if light.fallback else look.beam
    out = []
    for d in range(left):
        ch, style = shades[min(d, len(shades) - 1)]
        out.append((edge_l - 1 - d, top + lr, ch, style))
    for d in range(right):
        if edge_r + d < width:
            ch, style = shades[min(d, len(shades) - 1)]
            out.append((edge_r + d, top + lr, ch, style))
    return out


def stands(grid, light: Light | None, lab: bool, look: Look = LOOK) -> bool:
    """Whether the tower is drawn on `grid`: there is a light, the harbor has room for it, and all its cells are
    blank."""
    if light is None:
        return False
    at = tower_at(len(grid[0]), len(grid), lab)
    return at is not None and all(blank(grid, x, y) for x, y, _, _ in tower_cells(light, *at, look))


def draw_lighthouse(grid, light: Light | None, lab: bool, look: Look = LOOK,
                    shown: bool | None = None) -> None:
    """The lighthouse onto the harbor: the tower when it `stands`, then the beam on the blank cells of its row. None:
    no lighthouse (an agent's panel, or a snapshot with no heartbeat read). `shown`: whether it stands, when the
    composer decided it on the harbor without the cannon's shots (None: decided here, on this grid); then every
    cell, the tower's too, goes only on a blank one, so a shot passing takes a cell for a frame, not the whole
    lighthouse (as a storm cloud does). The composer calls it last."""
    if not (stands(grid, light, lab, look) if shown is None else shown and light is not None):
        return
    width = len(grid[0])
    at = tower_at(width, len(grid), lab)
    if at is None:
        return
    for x, y, ch, style in tower_cells(light, *at, look) + beam_cells(light, *at, width, look):
        if blank(grid, x, y):
            grid[y][x] = (ch, style)
