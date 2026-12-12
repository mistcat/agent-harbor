"""A lighthouse on its own rock far out, at the top right of the harbor: lit, its beam turning, while the inbox follower
watches; dark when nothing does (band design, "The sky", item 5). It shows what the header's inbox mark shows
(`inbox ● watching` / `inbox ○ not watching`), from the same Snapshot fields, and never decides it differently: the
caller passes a Light built from them, and nothing here reads a heartbeat or the clock.

Where it stands (lanes.lighthouse_at, the one geometry placement and drawing share): the last LIGHTHOUSE_W columns of
rows LIGHTHOUSE_TOP on, just under the fog's rows (lanes.SKY_ROWS), with at least a clear row between its rock and the
tallest coal pile on the pier, so it reads as further out. The lanes whose boats would reach those rows end short of
the wall while it stands (lanes.reserve_for, passed to sailing.layout and sailing.step), so no boat, label, wake or
pennant goes under it; the lanes below keep the full width. It needs LIGHTHOUSE_MIN_W columns and 12 rows (13 with
labels): on a shorter harbor it drops, and with it the strip, before the weather does.

The composer draws it last of everything, cell by cell on blank cells only (weather.blank): it never covers anything.
Nothing else stands in its strip, so what can take one of its cells is only something passing (a gull, a cannon's
shot) or a flag whose kind runs long, and then that cell alone yields, for as long as it is there.

The beam turns as a lighthouse's does seen from the side: it reaches out to the left across the sky and back as it
comes round, flashes in the lantern as it faces you, glints once to the right, and is behind the tower for a moment.
It turns by time, not frames, so it keeps the same pace at the panel's 2 fps and 10 fps: the caller passes the seconds
it has turned (Light.at, from its own clock), a step every STEP_S seconds, TURN_S a turn. The panel never has to run
at full speed for it: a step lasts a whole 2 fps frame."""
from dataclasses import dataclass

from agent_panel.lanes import lighthouse_at
from agent_panel.weather import blank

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
    """A lighthouse's drawing. `tower`: its rows top to bottom, each LIGHTHOUSE_W cells, " " left out; `styles`: a
    style per row (lit), or a tuple of one per cell; `dark`: the same unlit. `lantern`: (row, column) of the light
    in `tower`, drawn `lamp` lit, `out` dark, `flash` as the beam faces you. `turn`: (cells left, cells right, flash)
    for each step of a turn. `beam`: (glyph, style) for each cell out from the lantern, nearest first, its last entry
    for the rest; `dim`: the same for a fallback detector."""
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


STEP_S = 0.5  # seconds a step of the turn holds: one frame at the panel's idle 2 fps, five at 10 fps
_ROCK = ("dodger_blue3", "grey50", "grey50", "grey50", "dodger_blue3")
_ROCK_DARK = ("dodger_blue3", "grey35", "grey35", "grey35", "dodger_blue3")

LOOK = Look(
    tower=(" ▐●▌ ",
           " ▐█▌ ",
           " ▐█▌ ",
           "~▟█▙~"),
    styles=("red3", "grey93", "grey93", _ROCK),
    dark=("grey42", "grey35", "grey35", _ROCK_DARK),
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


tower_at = lighthouse_at  # (left column, top row) of the tower, or None where it doesn't stand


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
    lr, _ = look.lantern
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


def draw_lighthouse(grid, light: Light | None, lab: bool, look: Look = LOOK) -> None:
    """The lighthouse onto the harbor, tower then beam, each cell only where it is blank. None: no lighthouse (an
    agent's panel, or a snapshot with no heartbeat read). The composer calls it last."""
    if light is None:
        return
    width = len(grid[0])
    at = tower_at(width, len(grid), lab)
    if at is None:
        return
    for x, y, ch, style in tower_cells(light, *at, look) + beam_cells(light, *at, width, look):
        if blank(grid, x, y):
            grid[y][x] = (ch, style)
