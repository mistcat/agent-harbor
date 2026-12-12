"""The harbor's map, in cells: its lanes, the dock's footprint at the right end of lane 0, the label rows, and where a
boat sits this frame. Numbers only, no drawing, so every part of the harbor (and anything drawn over it later) can
find a boat's rows without importing the code that draws it."""
from dataclasses import dataclass

from agent_panel.model import Agent

LANE_H = 7  # tallest sprite plus a row of clear water above it
SLOT_W = 10  # widest sprite plus a gap
WALL = 2  # open water starts this many columns in from the left wall: room for a stern's rank pennant (pennants)
PILE_STEP = 3  # docked boats fan out like a deck of cards, this many columns apart: a covered card shows \_/
PILE_W = 7  # the widest subagent sprite: the first card of the pile
LABEL_MIN_W = 50  # narrower harbors drop the labels first
LABEL_STYLE = "dim"


def _lanes(width: int, height: int, labelled: bool = False) -> tuple[int, int]:
    return max(0, (height - 1) // lane_h(labelled)), max(0, width // SLOT_W)


def lane_count(width: int, height: int, labelled: bool = False) -> int:
    """How many lanes the harbor has: the top one (lane_count - 1) has only sky above it."""
    return _lanes(width, height, labelled)[0]


def lane_h(labelled: bool) -> int:
    """A lane's rows: with labels, one more for the label row under the hulls."""
    return LANE_H + labelled


def hull_row(height: int, lane: int, labelled: bool) -> int:
    """The grid row of a lane's hulls (bob lifts a sprite above it); its label row is the one below."""
    return (height - 2) - lane * lane_h(labelled) - labelled


def labelled(agents: list[Agent], width: int, height: int) -> bool:
    """Labels show with more than one ship, at LABEL_MIN_W columns and up, and only while the harbor still has
    a lane with them and their extra row per lane doesn't cost it one of its first two lanes."""
    lanes, _ = _lanes(width, height)
    return (len({a.ship for a in agents}) > 1 and width >= LABEL_MIN_W
            and _lanes(width, height, True)[0] >= max(1, min(lanes, 2)))


def dock_size(width: int) -> tuple[int, int]:
    """(cards shown in the pile, pier width). Below 40 columns there is no dock, only a count."""
    if width >= 80:
        return 5, 6
    if width >= 40:
        return 3, 4
    return 0, 0


def dock_x(width: int) -> int:
    """Where the dock starts: the right end of lane 0's open water."""
    cards, pier = dock_size(width)
    return width - (PILE_W + PILE_STEP * (cards - 1) + 1 + pier) if cards else width


def lane_width(lane: int, width: int, reserve: "Reserve | None" = None) -> int:
    """Where a lane's open water ends: lane 0 at the dock, a lane the lighthouse's strip covers (`reserve`) short of
    it, any other at the wall. It starts at WALL. The one right limit: sailing.bounds() keeps a boat inside it."""
    end = dock_x(width) if lane == 0 else width
    return min(end, width - reserve.cols) if reserve is not None and lane in reserve.lanes else end


# The lighthouse (agent_panel/lighthouse.py) stands at the right wall, a few rows of clear sky above the dock's coal
# pile, in a strip the lanes beside it leave clear: here, so placement (sailing) and drawing (lighthouse) share one
# geometry.
SKY_ROWS = 2  # the top rows of the harbor, which fog fills (weather)
LIGHTHOUSE_W = 5  # the tower's columns, at the right wall
LIGHTHOUSE_ROWS = 4
LIGHTHOUSE_GAP = 4  # clear rows between the top of the tallest coal pile and its rock: far out, even with a long queue
LIGHTHOUSE_MIN_W = 40  # narrower harbors have no dock and no lighthouse
STRIP_W = LIGHTHOUSE_W + 1  # the columns a covered lane gives up; its boats keep their WALL from the new end
COAL_ROWS = 3  # the tallest coal pile (quay), on lane 0's planks
REACH_UP = 7  # rows above its hull row a lane's boats draw in: the sprite at its highest bob, its flag, lifted a row


@dataclass(frozen=True)
class Reserve:
    """The lighthouse's strip: `cols` columns at the right wall, given up by `lanes`."""
    cols: int
    lanes: frozenset[int]


def lighthouse_at(width: int, height: int, lab: bool) -> tuple[int, int] | None:
    """(left column, top row) of the lighthouse's tower: its rock LIGHTHOUSE_GAP clear rows above the top of the
    tallest coal pile (COAL_ROWS on lane 0's planks), measured from the tallest pile so the gap holds whatever the
    queue; or None where it doesn't stand: under LIGHTHOUSE_MIN_W columns, or a harbor too short for its top row to
    clear the fog's rows (SKY_ROWS: under 15 rows, 16 with labels)."""
    bottom = hull_row(height, 0, lab) - COAL_ROWS - LIGHTHOUSE_GAP - 1
    top = bottom - LIGHTHOUSE_ROWS + 1
    if width < LIGHTHOUSE_MIN_W or top < SKY_ROWS:
        return None
    return width - LIGHTHOUSE_W, top


def reserve_for(width: int, height: int, lab: bool) -> Reserve | None:
    """The strip a harbor with a lighthouse keeps clear: the lanes whose boats, flags or labels reach the tower's
    rows (hull row - REACH_UP to the label row) end STRIP_W columns short of the wall. None where the lighthouse
    doesn't stand. The only lanes it touches are those beside the tower; the lanes below keep the full width."""
    at = lighthouse_at(width, height, lab)
    if at is None:
        return None
    top, bottom = at[1], at[1] + LIGHTHOUSE_ROWS - 1
    covered = frozenset(n for n in range(lane_count(width, height, lab))
                        if hull_row(height, n, lab) - REACH_UP <= bottom and hull_row(height, n, lab) + lab >= top)
    return Reserve(STRIP_W, covered)


BOB_PERIOD = 4  # frames a boat holds each bob height: every boat flips at once, every BOB_PERIOD frames


def _bob(agent_id: str, frame: int, sprite: list[str]) -> int:
    """Lift a boat one row on alternate beats, but only when that still leaves its lane a clear top row."""
    return ((frame // BOB_PERIOD) + sum(map(ord, agent_id))) % 2 if len(sprite) <= LANE_H - 2 else 0
