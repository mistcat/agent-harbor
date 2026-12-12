"""The harbor's map, in cells: its lanes, the dock's footprint at the right end of lane 0, the label rows, and where a
boat sits this frame. Numbers only, no drawing, so every part of the harbor (and anything drawn over it later) can
find a boat's rows without importing the code that draws it."""
from dataclasses import dataclass, field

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


SKY_ROWS = 2  # the top rows of the harbor, which fog fills (weather)


@dataclass(frozen=True)
class Reserve:
    """The lighthouse's strip (lighthouse.reserve_for): `cols` columns at the right wall, given up by `lanes`, so no
    boat there draws past the strip's edge. `spans`: for a ship whose drawing is wider than its footprint (a blocked
    ship's flag, from its sprite's left edge), the columns it draws from its x; in a covered lane its right limit
    keeps that whole width clear of the strip."""
    cols: int
    lanes: frozenset[int]
    spans: dict[str, int] = field(default_factory=dict)

    def span(self, lane: int, agent_id: str, w: int, lane_w: int) -> int:
        """The width boat `agent_id` (footprint `w`) keeps inside lane `lane` (open water `lane_w` wide): its drawn
        width in a covered lane, at most the lane; its footprint elsewhere."""
        if lane not in self.lanes:
            return w
        return max(w, min(self.spans.get(agent_id, w), lane_w))


def lane_width(lane: int, width: int, reserve: Reserve | None = None) -> int:
    """Where a lane's open water ends: lane 0 at the dock, a lane the lighthouse's strip covers (`reserve`) short of
    it, any other at the wall. It starts at WALL. The one right limit: sailing.bounds() keeps a boat inside it."""
    end = dock_x(width) if lane == 0 else width
    return min(end, width - reserve.cols) if reserve is not None and lane in reserve.lanes else end


BOB_PERIOD = 4  # frames a boat holds each bob height: every boat flips at once, every BOB_PERIOD frames


def _bob(agent_id: str, frame: int, sprite: list[str]) -> int:
    """Lift a boat one row on alternate beats, but only when that still leaves its lane a clear top row."""
    return ((frame // BOB_PERIOD) + sum(map(ord, agent_id))) % 2 if len(sprite) <= LANE_H - 2 else 0
