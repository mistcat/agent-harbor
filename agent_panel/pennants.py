"""Rank pennants: the ships working on the top RANKS Up next items fly a pennant in their rank's colour, and their
label takes that colour too (band design, "The sky", item 3). A ranked ship's subagent boats carry its rank as label
colour only, with no pennant. The rank is the number Up next's rows already show (upnext._item); the caller passes
it, by agent id, and nothing here ranks anything.

A pennant is two small triangles pointing astern (◂◂ on a boat sailing right), trailing just behind the boat from the
tip of its stern's upcurve: outside its stern, one row above the hull, so above the wake, which runs on the hull row.
Every rank flies it in the same place and shape; only the colour differs. It takes no room in a boat's footprint, so
a rank appearing, changing or leaving never moves a boat. The composer draws it last of everything in the harbor
(after the weather and the gulls), whole or not at all, on blank cells only (weather.blank): it never covers a boat,
label, wake, signal, cloud, fog, sun, gull, shot or count, and nothing drawn before it is decided with it. Where any
of its cells is taken (a neighbour close astern, a passing gull) or off the harbor (a stern against its edge), it is
hidden that frame."""
from dataclasses import dataclass

from rich.cells import cell_len

from agent_panel.lanes import LABEL_STYLE
from agent_panel.sailing import Boat
from agent_panel.vessels import placed
from agent_panel.weather import blank

RANKS = 3  # the top three Up next items fly a pennant
RANK_STYLES = {1: "bold gold3", 2: "bold grey78", 3: "bold light_salmon3"}  # gold, silver, bronze


def _one(ch: str, fallback: str) -> str:
    """`ch` where the terminal draws it in one cell, else `fallback` (as boats.py does for its emblems)."""
    return ch if cell_len(ch) == 1 else fallback


PENNANT = (_one("◂", "<"), _one("▸", ">"))  # (sailing right, sailing left): pointing astern
PENNANT_W = 2  # cells, astern of the stern
PENNANT_UP = 1  # rows above the hull row (the wake's)


@dataclass(frozen=True)
class Rank:
    """A boat's Up next rank. `pennant`: it flies one (a ranked ship); False for a ranked ship's subagent boat, whose
    label takes the rank's colour only."""
    n: int
    pennant: bool = True


def ranked(ranks) -> dict[str, Rank]:
    """The boats a rank shows on, from {agent id: Rank, or a bare rank for a ship flying a pennant}: rank 1 to RANKS;
    anything else shows nothing."""
    out = {}
    for i, r in (ranks or {}).items():
        r = Rank(r) if isinstance(r, int) and not isinstance(r, bool) else r
        if isinstance(r, Rank) and 1 <= r.n <= RANKS:
            out[i] = r
    return out


def pennant_cells(b: Boat, frame: int, height: int, lab: bool) -> list[tuple[int, int, str]]:
    """(x, row, glyph) of each of boat `b`'s pennant cells this frame: astern of its stern, PENNANT_UP rows above its
    hull. It bobs with the boat."""
    sprite, x0, top = placed(b, frame, height, lab)
    stern = x0 if b.direction > 0 else x0 + len(sprite[0]) - 1
    ch = PENNANT[0] if b.direction > 0 else PENNANT[1]
    return [(stern - k * b.direction, top + len(sprite) - 1 - PENNANT_UP, ch) for k in range(1, PENNANT_W + 1)]


def draw_pennants(grid, boats: dict[str, Boat], ranks, frame: int, lab: bool) -> None:
    """A pennant on each ranked ship's boat afloat, whole, when all its cells are blank; each ranked boat's label in
    its rank's colour. A ranked ship without a boat (in "+N more", or no lane) shows nothing. The composer calls it
    last."""
    height = len(grid)
    for i, rank in ranked(ranks).items():
        b = boats.get(i)
        if b is None:
            continue
        style = RANK_STYLES[rank.n]
        if rank.pennant:
            cells = pennant_cells(b, frame, height, lab)
            if all(blank(grid, x, y) for x, y, _ in cells):
                for x, y, ch in cells:
                    grid[y][x] = (ch, style)
        if lab and b.label:
            _tint_label(grid, b, style, frame, lab)


def _tint_label(grid, b: Boat, style: str, frame: int, lab: bool) -> None:
    """The boat's label in its rank's colour, on the cells that still show it."""
    sprite, x0, top = placed(b, frame, len(grid), lab)
    y = top + len(sprite)
    for k, ch in enumerate(b.label):
        x = x0 + k
        if 0 <= y < len(grid) - 1 and 0 <= x < len(grid[0]) and grid[y][x] == (ch, LABEL_STYLE):
            grid[y][x] = (ch, style)
