"""Rank pennants: the ships working on the top RANKS Up next items fly a pennant in their rank's colour, and their
label takes that colour too (band design, "The sky", item 3). A ranked ship's subagent boats carry its rank as label
colour only, with no pennant. The rank is the number Up next's rows already show (upnext._item); ranks_from reads it
off the queue view, and nothing here ranks anything.

A pennant is two small triangles pointing astern (◂◂ on a boat sailing right), trailing just behind the boat from the
tip of its stern's upcurve: outside its stern, one row above the hull, so above the wake, which runs on the hull row.
Every rank flies it in the same place and shape; only the colour differs. It takes no room in a boat's footprint, so
a rank appearing, changing or leaving never moves a boat; the layout keeps lanes.WALL columns of water at each
wall a stern can face, so a ship there still has room astern. The composer draws it last of everything in the harbor
(after the weather and the gulls), whole or not at all, on blank cells only (weather.blank): it never covers a boat,
label, wake, signal, cloud, fog, sun, gull, shot or count, and nothing drawn before it is decided with it. Where any
of its cells is taken (a neighbour close astern, a passing gull) or off the harbor, it is hidden that frame.

Two motions, each behind a switch, both counted in frames (nothing here reads the clock):
  FLUTTER  the pair ripples, ◂◂ ◃◂ ◂◃, a step every FLUTTER_SAILING frames while the ship sails, every
           FLUTTER_ANCHORED while it is anchored; each ship at its own point in the ripple.
  HOIST    a ship that comes into the top three, or changes rank, runs its pennant up: one triangle beside the stern
           on the hull row, then the pair there, then one at its place, then the pair (HOIST_STEP frames each).
           Hoists tracks when each began; the panel runs at full speed while one is under way."""
from dataclasses import dataclass

from rich.cells import cell_len

from agent_panel.lanes import LABEL_STYLE
from agent_panel.model import Agent
from agent_panel.queuedata import UpNextView
from agent_panel.sailing import Boat
from agent_panel.upnext import open_items, roots, unknown
from agent_panel.vessels import placed
from agent_panel.weather import blank

RANKS = 3  # the top three Up next items fly a pennant
RANK_STYLES = {1: "bold gold3", 2: "bold grey78", 3: "bold light_salmon3"}  # gold, silver, bronze


def _one(ch: str, fallback: str) -> str:
    """`ch` where the terminal draws it in one cell, else `fallback` (as boats.py does for its emblems)."""
    return ch if cell_len(ch) == 1 else fallback


PENNANT = (_one("◂", "<"), _one("▸", ">"))  # (sailing right, sailing left): pointing astern
LIGHT = (_one("◃", "<"), _one("▹", ">"))  # the same, open: a triangle catching the wind (flutter)
PENNANT_W = 2  # cells, astern of the stern
PENNANT_UP = 1  # rows above the hull row (the wake's)

FLUTTER = True  # the switch
# Each step of the ripple: which of the two cells (the one by the stern, the outer one) shows open.
RIPPLE = ((False, False), (False, True), (True, False))
FLUTTER_SAILING = 2  # frames a step holds while the ship sails
FLUTTER_ANCHORED = 6  # and while it is anchored

HOIST = True  # the switch
# Each stage of a hoist: (rows below its place, cells shown, from the stern out).
HOIST_STAGES = ((PENNANT_UP, 1), (PENNANT_UP, 2), (0, 1), (0, 2))
HOIST_STEP = 2  # frames a stage holds
HOIST_FRAMES = len(HOIST_STAGES) * HOIST_STEP


@dataclass(frozen=True)
class Rank:
    """A boat's Up next rank. `pennant`: it flies one (a ranked ship); False for a ranked ship's subagent boat, whose
    label takes the rank's colour only."""
    n: int
    pennant: bool = True


def ranked(ranks) -> dict[str, Rank]:
    """The boats a rank shows on, from {agent id: Rank}: rank 1 to RANKS; anything else shows nothing."""
    return {i: r for i, r in (ranks or {}).items() if isinstance(r, Rank) and 1 <= r.n <= RANKS}


def ranks_from(view: UpNextView | None, agents: list[Agent]) -> dict[str, Rank]:
    """{agent id: Rank} for a controller's harbor: the ship roots working on Up next's top RANKS items, numbered as
    Up next's rows number them (upnext.open_items, from 1), each linked by its item's `agent` (the worktree, as the
    row's ship part links it; matches alone link nothing), and the subagent boats of those ships (the same `ship`)
    with the same rank and no pennant. A ship on two of those items keeps the better rank. No queue read, an
    unreadable one (upnext.unknown) or a stale source: no ranks, since the order may have moved on."""
    if view is None or unknown(view) or (view.source or {}).get("stale"):
        return {}
    by_tree = {a.worktree: a for a in roots(agents)}
    ships: dict[str, tuple[str, int]] = {}  # ship -> (its root's id, its rank)
    for n, it in enumerate(open_items(view)[:RANKS], 1):
        a = by_tree.get(it.get("agent") or "")
        if a is not None and a.ship not in ships:
            ships[a.ship] = (a.id, n)
    out = {}
    for a in agents:
        if a.ship in ships:
            root, n = ships[a.ship]
            out[a.id] = Rank(n, pennant=a.id == root)
    return out


class Hoists:
    """When each ship's pennant began its hoist: on the frame its rank first showed, or changed. Pure: the caller
    passes the frame."""

    def __init__(self):
        self.start: dict[str, int] = {}
        self._seen: dict[str, int] = {}  # id -> the rank it last flew

    def update(self, ranks, frame: int) -> None:
        flying = {i: r.n for i, r in ranked(ranks).items() if r.pennant}
        for i, n in flying.items():
            if self._seen.get(i) != n:
                self.start[i] = frame
        self._seen = flying
        self.start = {i: f for i, f in self.start.items() if i in flying and frame - f < HOIST_FRAMES}

    def stage(self, i: str, frame: int) -> int | None:
        """The hoist stage ship `i` is at this frame (an index into HOIST_STAGES), or None: hoisted."""
        f = self.start.get(i)
        if not HOIST or f is None or not 0 <= frame - f < HOIST_FRAMES:
            return None
        return (frame - f) // HOIST_STEP

    def busy(self, frame: int) -> bool:
        return HOIST and any(0 <= frame - f < HOIST_FRAMES for f in self.start.values())


def _ripple(i: str, frame: int, sailing: bool) -> tuple[bool, bool]:
    if not FLUTTER:
        return RIPPLE[0]
    step = FLUTTER_SAILING if sailing else FLUTTER_ANCHORED
    return RIPPLE[(frame // step + sum(map(ord, i))) % len(RIPPLE)]


def pennant_cells(b: Boat, frame: int, height: int, lab: bool, at=None, open_=(False, False), stage: int | None = None
                  ) -> list[tuple[int, int, str]]:
    """(x, row, glyph) of each of boat `b`'s pennant cells this frame: astern of its stern, PENNANT_UP rows above its
    hull, the one by the stern first. It bobs with the boat. `at`: placed(b, ...) when the caller has it. `open_`:
    which cells show the open triangle (flutter). `stage`: a hoist stage (HOIST_STAGES), lower and fewer cells."""
    sprite, x0, top = at or placed(b, frame, height, lab)
    stern = x0 if b.direction > 0 else x0 + len(sprite[0]) - 1
    k = 0 if b.direction > 0 else 1
    down, n = HOIST_STAGES[stage] if stage is not None else (0, PENNANT_W)
    row = top + len(sprite) - 1 - PENNANT_UP + down
    return [(stern - (c + 1) * b.direction, row, LIGHT[k] if open_[c] else PENNANT[k]) for c in range(n)]


def draw_pennants(grid, boats: dict[str, Boat], ranks, frame: int, lab: bool, sailing=frozenset(),
                  hoists: Hoists | None = None) -> None:
    """A pennant on each ranked ship's boat afloat, whole, when all its cells are blank; each ranked boat's label in
    its rank's colour. A ranked ship without a boat (in "+N more", or no lane) shows nothing. `sailing`: the ids of
    the boats under way (they flutter faster). `hoists`: whose pennants are running up. The composer calls it last."""
    height = len(grid)
    for i, rank in ranked(ranks).items():
        b = boats.get(i)
        if b is None:
            continue
        at = placed(b, frame, height, lab)
        style = RANK_STYLES[rank.n]
        if rank.pennant:
            stage = hoists.stage(i, frame) if hoists is not None else None
            cells = pennant_cells(b, frame, height, lab, at, _ripple(i, frame, i in sailing) if stage is None
                                  else (False, False), stage)
            if all(blank(grid, x, y) for x, y, _ in cells):
                for x, y, ch in cells:
                    grid[y][x] = (ch, style)
        if lab and b.label:
            _tint_label(grid, b, style, at)


def _tint_label(grid, b: Boat, style: str, at) -> None:
    """The boat's label in its rank's colour, on the cells that still show it."""
    sprite, x0, top = at
    y = top + len(sprite)
    for k, ch in enumerate(b.label):
        x = x0 + k
        if 0 <= y < len(grid) - 1 and 0 <= x < len(grid[0]) and grid[y][x] == (ch, LABEL_STYLE):
            grid[y][x] = (ch, style)
