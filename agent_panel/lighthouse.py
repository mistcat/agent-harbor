"""A lighthouse on its own rock out beyond the quay: lit, its beam turning, while the inbox follower watches; dark
when nothing does (band design, "The sky", item 5). It shows what the header's inbox mark shows (`inbox ● watching` /
`inbox ○ not watching`), from the same Snapshot fields, and never decides it differently: the caller passes a Light
built from them, and nothing here reads a heartbeat or the clock.

Where it stands (`lighthouse_at`): the last TOWER_W columns, its rock GAP clear rows above the top of the tallest
coal pile on the pier (quay.COAL_MAX_ROWS), so it reads as further out, with clear sky under it however long the
queue. It needs a dock (lanes.dock_size: 40 columns) and 15 rows (16 with labels), so its top row clears the fog's
(lanes.SKY_ROWS): on a shorter harbor it drops, and with it its strip, before the weather does.

Its strip (`reserve_for`): the lanes whose drawing reaches the tower's rows, worked out from the drawing itself
(vessels.placed, vessels.signal_at and weather.cloud_at, every tier at both bobs, flags lifted or not), end STRIP_W
columns short of the wall, and in them a blocked ship keeps its whole flag and cloud, not just its hull, clear of the
strip (lanes.Reserve.span). The one Reserve goes to sailing.layout and sailing.step, so no boat, label, wake, pennant,
flag or cloud goes under the tower; the other lanes keep the full width.

The composer draws it last of everything, cell by cell on blank cells only (weather.blank): it never covers anything.
What can still take one of its cells is something passing (a gull, a cannon's shot), or the flag of a blocked ship
that has no room to keep it clear: a neighbour on its left already where its flag would need it to go, or a kind
longer than its lane. That ship keeps its place (its hull still clear of the strip) and the tower yields just the
cells its flag covers, while it is blocked.

The beam turns as a lighthouse's does seen from the side: it reaches out to the left across the sky and back as it
comes round, flashes in the lantern as it faces you, glints once to the right, and is behind the tower for a moment.
It turns with the panel's ticks, not its paints (`Beam`, whose count the caller passes in as Light.turn): one step a
tick at the idle 2 fps, one every five at 10 fps, TURN steps (3 s) a turn either way, never two steps in one tick,
and at 2 fps never one twice. The panel never has to
run at full speed for it."""
from dataclasses import dataclass
from functools import lru_cache

from agent_panel.boats import tier
from agent_panel.lanes import SKY_ROWS, Reserve, dock_size, hull_row, lane_count
from agent_panel.model import Agent
from agent_panel.quay import COAL_MAX_ROWS
from agent_panel.sailing import Boat
from agent_panel.statefiles import DIM_DETECTORS
from agent_panel.vessels import placed, signal_at
from agent_panel.weather import BOB_FRAMES, CLOUD, blank, cloud_x

TOWER_W = 5  # the tower's columns, at the right wall
GAP = 4  # clear rows between the top of the tallest coal pile and its rock: far out, even with a long queue
STRIP_W = TOWER_W + 1  # the columns a covered lane gives up; its boats keep their WALL from the new end

# The look, top row first: the lantern in a red housing, two rows of white tower, its rock with water either side.
TOWER = (" ▐●▌ ",
         " ▐█▌ ",
         " ▐█▌ ",
         "~▟█▙~")
TOWER_ROWS = len(TOWER)
_ROCK = ("dodger_blue3", "grey50", "grey50", "grey50", "dodger_blue3")
_ROCK_DARK = ("dodger_blue3", "grey35", "grey35", "grey35", "dodger_blue3")
STYLES = ("red3", "grey93", "grey93", _ROCK)  # a style per row, or one per cell
DARK_STYLES = ("grey42", "grey35", "grey35", _ROCK_DARK)
LANTERN = (0, 2)  # (row, column) of the light in TOWER
LAMP = ("●", "bold bright_yellow")
OUT = ("○", "grey50")
FLASH = ("✸", "bold bright_white")
# Each step of a turn: (cells to the left, cells to the right, the lantern flashes).
TURN_STEPS = ((4, 0, False), (11, 0, False), (5, 0, False), (0, 0, True), (0, 1, False), (0, 0, False))
TURN = len(TURN_STEPS)
STEP_TENTHS = 5  # tenths of a second a step lasts: one tick at the panel's idle 2 fps
TURN_S = TURN * STEP_TENTHS / 10  # a 3 s turn
# The beam's (glyph, style) out from the lantern, nearest first, the last for the rest; DIM on a fallback detector.
BEAM = (("━", "bold bright_yellow"), ("━", "bold bright_yellow"), ("━", "bright_yellow"), ("─", "yellow"),
        ("─", "yellow"), ("─", "yellow"), ("╌", "dark_goldenrod"), ("╌", "dark_goldenrod"), ("·", "grey50"))
DIM = (("━", "yellow"), ("━", "yellow"), ("─", "dark_goldenrod"), ("─", "dark_goldenrod"), ("╌", "grey50"),
       ("╌", "grey50"), ("·", "grey42"))


@dataclass(frozen=True)
class Light:
    """What the lighthouse shows: `watching`, the header's mark (Snapshot.inbox_watching is True); `detector`, the
    follower's last block check (Snapshot.inbox_detector), which only changes how bright the beam is; `turn`, how far
    the beam has turned, in tenths of a second (Beam.tenths: only its place in the turn matters)."""
    watching: bool
    detector: str | None = None
    turn: int = 0

    @property
    def fallback(self) -> bool:
        """Lit on a fallback detector (statefiles.DIM_DETECTORS): a dimmer beam, no flash."""
        return self.watching and self.detector in DIM_DETECTORS


class Beam:
    """The beam's turn, counted in the panel's ticks: each tick moves it on by one tick's length at the panel's frame
    rate, in whole tenths of a second (exact), so a step lasts one tick at 2 fps and five at 10 fps, and a turn takes
    TURN_S either way. Only ticks move it, never a paint (a poll's), so at 2 fps no step is shown twice or skipped,
    the flash included. Pure: the caller passes the fps."""

    def __init__(self):
        self.tenths = 0

    def tick(self, fps: float) -> None:
        self.tenths += max(1, round(10 / fps))


def step(light: Light) -> tuple[int, int, bool]:
    """(cells left, cells right, flash) of the turn `light.turn` tenths of a second in."""
    return TURN_STEPS[light.turn // STEP_TENTHS % TURN]


def lighthouse_at(width: int, height: int, lab: bool) -> tuple[int, int] | None:
    """(left column, top row) of the tower: its rock GAP clear rows above the top of the tallest coal pile
    (quay.COAL_MAX_ROWS on lane 0's planks), measured from that pile so the gap holds whatever the queue; or None
    where it doesn't stand: a harbor with no dock (lanes.dock_size: under 40 columns), or too short for its top row
    to clear the fog's rows (under 15 rows, 16 with labels)."""
    bottom = hull_row(height, 0, lab) - COAL_MAX_ROWS - GAP - 1
    top = bottom - TOWER_ROWS + 1
    if not dock_size(width)[0] or top < SKY_ROWS:
        return None
    return width - TOWER_W, top


_PROBE_BURNS = (1_000, 80_000, 400_000)  # a boat of every tier


def _probe(burn: int, flagship: bool) -> Agent:
    """A blocked agent to measure the drawing with."""
    return Agent("probe", None, 0, "probe", "", "", None, "blocked", burn, 0, 0, None, blocked_kind="question",
                 ship="" if flagship else "probe")


def _reach(n: int, width: int, height: int, lab: bool) -> tuple[int, int]:
    """(top row, bottom row) lane `n`'s drawing can take, from the drawing itself: every tier's sprite at both bobs, a
    blocked ship's flag (or the captain's call of it, on lane 0) lifted or not, and the storm cloud around it; down to
    the label row."""
    top = hull_row(height, n, lab)
    for burn in _PROBE_BURNS:
        for flagship in (False, True) if n == 0 else (False,):
            a = _probe(burn, flagship)
            b = Boat(a.id, 0.0, n, 1, tier(burn), flagship, "", lab)
            for f in BOB_FRAMES:
                for lift in (False, True):
                    sig = signal_at(b, a, height, width, lab, f, True, lift)
                    top = min(top, placed(b, f, height, lab)[2], sig.y - 1)  # the storm cloud's top: weather.cloud_at
    return top, hull_row(height, n, lab) + lab


def _span(a: Agent, width: int, height: int, lab: bool) -> int:
    """The columns blocked ship `a` draws from its boat's x: its flag (signal_at: from the sprite's left edge, the
    flag's whole text; a flagship's captain calls it over his hat) and its storm cloud (weather.cloud_at, centred on
    what the signal flies over), as well as its sprite, facing either way, at both bobs, lifted or not."""
    out = 0
    for d in (1, -1):
        b = Boat(a.id, 0.0, 0, d, tier(a.burn), a.flagship, "", lab)
        x0 = placed(b, 0, height, lab)[1]
        for f in BOB_FRAMES:
            for lift in (False, True):
                sig = signal_at(b, a, height, width, lab, f, True, lift)
                out = max(out, sig.x + len(sig.text) - x0, cloud_x(sig) + len(CLOUD) - x0)
    return out


def reserve_for(agents: list[Agent], width: int, height: int, lab: bool) -> Reserve | None:
    """The strip a harbor with the lighthouse keeps clear, for sailing.layout and sailing.step: the lanes whose
    drawing (`_reach`) reaches the tower's rows, each ending STRIP_W columns short of the wall, and each blocked ship's
    drawn width (`_span`), which a covered lane keeps clear of the strip. None where the lighthouse doesn't stand."""
    if lighthouse_at(width, height, lab) is None:
        return None
    spans = {a.id: _span(a, width, height, lab) for a in agents if a.status == "blocked"}
    return Reserve(STRIP_W, _covered(width, height, lab), spans)


@lru_cache(maxsize=32)
def _covered(width: int, height: int, lab: bool) -> frozenset[int]:
    """The lanes whose drawing (`_reach`) reaches the tower's rows: once per harbor size, not every paint."""
    _, top = lighthouse_at(width, height, lab)
    bottom = top + TOWER_ROWS - 1
    return frozenset(n for n in range(lane_count(width, height, lab))
                     if (r := _reach(n, width, height, lab))[0] <= bottom and r[1] >= top)


def tower_cells(light: Light, x0: int, top: int) -> list[tuple[int, int, str, str]]:
    """(x, row, glyph, style) of each of the tower's drawn cells, with the lantern lit, out or flashing."""
    _, _, flash = step(light)
    out = []
    for r, row in enumerate(TOWER):
        for c, ch in enumerate(row):
            if ch == " ":
                continue
            style = STYLES[r] if light.watching else DARK_STYLES[r]
            style = style if isinstance(style, str) else style[c]
            if (r, c) == LANTERN:
                if not light.watching:
                    ch, style = OUT
                elif light.fallback:
                    ch, style = LAMP[0], DIM[0][1]
                else:
                    ch, style = FLASH if flash else LAMP
            out.append((x0 + c, top + r, ch, style))
    return out


def beam_cells(light: Light, x0: int, top: int, width: int) -> list[tuple[int, int, str, str]]:
    """(x, row, glyph, style) of the beam's cells, on the lantern's row: none while dark."""
    if not light.watching:
        return []
    left, right, _ = step(light)
    row = TOWER[LANTERN[0]]
    edge_l = x0 + len(row) - len(row.lstrip())  # the first column left of the housing is edge_l - 1
    edge_r = x0 + len(row.rstrip())
    shades = DIM if light.fallback else BEAM
    y = top + LANTERN[0]
    out = [(edge_l - 1 - d, y, *shades[min(d, len(shades) - 1)]) for d in range(left)]
    out += [(edge_r + d, y, *shades[min(d, len(shades) - 1)]) for d in range(right) if edge_r + d < width]
    return out


def draw_lighthouse(grid, light: Light | None, lab: bool) -> None:
    """The lighthouse onto the harbor, tower then beam, each cell only where it is blank. None: no lighthouse (an
    agent's panel, or a snapshot with no heartbeat read). The composer calls it last."""
    if light is None:
        return
    width = len(grid[0])
    at = lighthouse_at(width, len(grid), lab)
    if at is None:
        return
    for x, y, ch, style in tower_cells(light, *at) + beam_cells(light, *at, width):
        if blank(grid, x, y):
            grid[y][x] = (ch, style)
