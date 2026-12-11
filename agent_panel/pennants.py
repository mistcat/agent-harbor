"""Rank pennants: the ships working on the top RANKS Up next items fly a pennant in their rank's colour, and their
label takes that colour too (band design, "The sky", item 3). A ranked ship's subagent boats carry its rank as label
colour only, with no pennant. The rank is the number Up next's rows already show (upnext._item); the caller passes
it, by agent id, and nothing here ranks anything.

A pennant is two small triangles pointing astern, from the tip of the stern's upcurve (the top of the hull's end
slant, `\\` on a boat sailing right): the row above the hull at its stern end, or higher.
  stern-trail       trails just behind the boat, outside its stern, a row above the hull: above the wake
  stern-trail-high  the same two rows above the hull
  stern-deck        from the stern tip forward, inside the boat's outline, a row above the hull
  pair              from the mast tip, in the sprite's top row (a comparison)
A pennant takes no room in a boat's footprint, so a rank appearing, changing or leaving never moves a boat. It is
drawn last of everything in the harbor (after the weather and the gulls), whole or not at all, on blank cells only
(weather.blank): it never covers a boat, label, wake, signal, cloud, fog, sun, gull, shot or count, and nothing drawn
before it is decided with it. Where any of its cells is taken (a neighbour close astern, its label or its sails, a
passing gull or cloud), it is hidden that frame. The stern-trail looks sit outside the sprite, astern, on rows the
wake (the hull row) never uses.

One more look, HULL_PEAK, flies nothing: it gives the hull's two end slants, `\\` and `/`, the rank's colour as the
solid triangles of the same slant, `◥` and `◤`. Those are the boat's own cells, so it is drawn on them only while
they still show the boat's hull end (never over another boat), and the boat keeps its width, its label and its wake.

EVERY_LOOK holds the looks to pick from; LOOK is the one the panel draws."""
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


# A mast look: its cells, each (columns astern of the mast tip, rows below the tip's row, glyph sailing right,
# glyph sailing left). Astern is left for a boat sailing right.
LOOKS: dict[str, tuple[tuple[int, int, str, str], ...]] = {
    "pair": ((1, 0, _one("◂", "<"), _one("▸", ">")), (2, 0, _one("◂", "<"), _one("▸", ">"))),
}
STERN = (_one("◂", "<"), _one("▸", ">"))  # (sailing right, sailing left): pointing astern
# A stern look: (its cells, in columns astern of the stern tip (0 the stern's own column, -1 one forward of it); the
# rows above the hull row).
STERN_TRAIL, STERN_TRAIL_HIGH, STERN_DECK = "stern-trail", "stern-trail-high", "stern-deck"
STERN_LOOKS: dict[str, tuple[tuple[int, ...], int]] = {
    STERN_TRAIL: ((1, 2), 1),
    STERN_TRAIL_HIGH: ((1, 2), 2),
    STERN_DECK: ((0, -1), 1),
}
HULL_PEAK = "hull-peak"  # no pennant: the hull's end slants in the rank's colour, as solid triangles
# (column, 0 the first and -1 the last; the hull's glyph there; the peak's)
HULL_ENDS = ((0, "\\", _one("◥", "\\")), (-1, "/", _one("◤", "/")))
HULL_STYLE = "grey70"  # the hull as vessels draws it
EVERY_LOOK = (*STERN_LOOKS, *LOOKS, HULL_PEAK)
LOOK = STERN_TRAIL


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


def pennant_cells(b: Boat, frame: int, height: int, lab: bool, look: str | None = None) -> list[tuple[int, int, str]]:
    """(x, row, glyph) of each of boat `b`'s pennant cells this frame: for a stern look, by the tip of its stern's
    upcurve, the row above its hull (or two); for a mast look, astern of its mast tip in its sprite's top drawn row;
    for HULL_PEAK, its hull's two ends. It bobs with the boat."""
    sprite, x0, top = placed(b, frame, height, lab)
    name = look or LOOK
    w = len(sprite[0])
    if name in STERN_LOOKS:
        ks, up = STERN_LOOKS[name]
        stern = x0 if b.direction > 0 else x0 + w - 1
        ch = STERN[0] if b.direction > 0 else STERN[1]
        return [(stern - k * b.direction, top + len(sprite) - 1 - up, ch) for k in ks]
    if name == HULL_PEAK:
        return [(x0 + (col % w), top + len(sprite) - 1, peak) for col, _, peak in HULL_ENDS]
    r = next(i for i, line in enumerate(sprite) if line.strip())
    tip = x0 + len(sprite[r]) - len(sprite[r].lstrip())
    return [(tip - k * b.direction, top + r + dy, right if b.direction > 0 else left)
            for k, dy, right, left in LOOKS[name]]


def draw_pennants(grid, boats: dict[str, Boat], ranks, frame: int, lab: bool, look: str | None = None) -> None:
    """A pennant on each ranked ship's boat afloat, whole, when all its cells are blank (for HULL_PEAK, when both its
    hull ends still show); each ranked boat's label in its rank's colour. A ranked ship without a boat (in "+N more",
    or no lane) shows nothing. The composer calls it last."""
    height = len(grid)
    for i, rank in ranked(ranks).items():
        b = boats.get(i)
        if b is None:
            continue
        style = RANK_STYLES[rank.n]
        if rank.pennant:
            cells = pennant_cells(b, frame, height, lab, look)
            if (look or LOOK) == HULL_PEAK:
                free = all(_on(grid, x, y) and grid[y][x] == (hull, HULL_STYLE)
                           for (x, y, _), (_, hull, _) in zip(cells, HULL_ENDS))
            else:
                free = all(blank(grid, x, y) for x, y, _ in cells)
            if free:
                for x, y, ch in cells:
                    grid[y][x] = (ch, style)
        if lab and b.label:
            _tint_label(grid, b, style, frame, lab)


def _on(grid, x: int, y: int) -> bool:
    return 0 <= y < len(grid) - 1 and 0 <= x < len(grid[0])


def _tint_label(grid, b: Boat, style: str, frame: int, lab: bool) -> None:
    """The boat's label in its rank's colour, on the cells that still show it."""
    sprite, x0, top = placed(b, frame, len(grid), lab)
    y = top + len(sprite)
    for k, ch in enumerate(b.label):
        x = x0 + k
        if 0 <= y < len(grid) - 1 and 0 <= x < len(grid[0]) and grid[y][x] == (ch, LABEL_STYLE):
            grid[y][x] = (ch, style)
