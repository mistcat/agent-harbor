"""Rank pennants: the ships working on the top RANKS Up next items fly a pennant at the tip of their mast, in their
rank's colour, and their label reads their rank (band design, "The sky", item 3). The rank is the number Up next's
rows already show (upnext._item); the caller passes it, by agent id, and nothing here ranks anything.

A pennant streams astern from the mast tip, in the sprite's own top row: the cell beside the tip, which every sprite
leaves blank. So it never touches the masthead row above the tip, which the zzz, a blocked ship's flag, a storm
cloud (and the lift that raises it) and the gulls' takeoff and perches all share, and it never widens a boat. It is
drawn by the composer right after the boats, on blank cells only (weather.blank), so a boat crossing it, or a
captain, keeps its cells. Below the boats' layer only: the weather and the gulls are drawn after it, so an unraised
storm cloud's bottom row, which fills the blank cells around the mast tip, flows around it.

The look and the label's rank mark are each picked from a few named variants (LOOKS, LABEL_LOOKS), for the preview;
LOOK and LABEL_LOOK are the ones the panel uses."""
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


# Each look: rank -> (the glyph sailing right, the glyph sailing left). A pennant streams astern, its point aft.
LOOKS: dict[str, dict[int, tuple[str, str]]] = {
    "streamer": {r: (_one("◂", "<"), _one("▸", ">")) for r in range(1, RANKS + 1)},
    "peak": {r: (_one("◥", "/"), _one("◤", "\\")) for r in range(1, RANKS + 1)},
    "digit": {r: (_one(s, str(r)), _one(s, str(r))) for r, s in zip(range(1, RANKS + 1), "¹²³")},
}
LOOK = "streamer"

# Each label look: (what the label gains in front, from the rank; how many cells it adds). "tint" adds nothing: the
# label takes its rank's colour, so a rank appearing, changing or leaving can never move a boat.
LABEL_LOOKS: dict[str, tuple] = {
    "tint": (lambda r: "", 0),
    "circled": (lambda r: _one("①②③"[r - 1], str(r)), 1),
    "dot": (lambda r: f"{r}·", 2),
}
LABEL_LOOK = "tint"


def ranked(pennants) -> dict[str, int]:
    """The ids that fly a pennant: rank 1 to RANKS; anything else flies none."""
    return {i: r for i, r in (pennants or {}).items() if isinstance(r, int) and 1 <= r <= RANKS}


def label_mark(rank: int, look: str | None = None) -> str:
    """What a ranked ship's label gains in front of its name: "" (tint), "①", "1·"."""
    return LABEL_LOOKS[look or LABEL_LOOK][0](rank)


def ranked_label(rank: int, label: str, look: str | None = None) -> str:
    """A ranked ship's label as it reads: its mark, then its name. The mark is never "-N", the clash number."""
    return label_mark(rank, look) + label if label else label


def pennant_at(b: Boat, frame: int, height: int, lab: bool) -> tuple[int, int]:
    """(x, row) of boat `b`'s pennant this frame: in its sprite's top drawn row, one cell astern of the mast tip. It
    bobs with the boat."""
    sprite, x0, top = placed(b, frame, height, lab)
    r = next(i for i, line in enumerate(sprite) if line.strip())
    col = len(sprite[r]) - len(sprite[r].lstrip())
    return x0 + col - b.direction, top + r


def glyph(rank: int, direction: int, look: str | None = None) -> str:
    right, left = LOOKS[look or LOOK][rank]
    return right if direction > 0 else left


def draw_pennants(grid, boats: dict[str, Boat], pennants, frame: int, lab: bool, look: str | None = None,
                  label_look: str | None = None) -> None:
    """A pennant on each ranked boat afloat, on a blank cell only; its label's rank mark (or, for "tint", the whole
    label) in its rank's colour. A ranked ship without a boat (in "+N more", or no lane) flies nothing."""
    height = len(grid)
    for i, rank in ranked(pennants).items():
        b = boats.get(i)
        if b is None:
            continue
        style = RANK_STYLES[rank]
        x, y = pennant_at(b, frame, height, lab)
        if blank(grid, x, y):
            grid[y][x] = (glyph(rank, b.direction, look), style)
        if lab and b.label:
            _tint_label(grid, b, rank, style, frame, lab, label_look)


def _tint_label(grid, b: Boat, rank: int, style: str, frame: int, lab: bool, label_look: str | None) -> None:
    """The label's rank mark in the rank's colour, or the whole label for "tint"; only cells still showing it."""
    mark = label_mark(rank, label_look)
    if mark and not b.label.startswith(mark):
        return
    n = len(mark) or len(b.label)
    sprite, x0, top = placed(b, frame, len(grid), lab)
    y = top + len(sprite)
    for k in range(n):
        x = x0 + k
        if 0 <= y < len(grid) - 1 and 0 <= x < len(grid[0]) and grid[y][x] == (b.label[k], LABEL_STYLE):
            grid[y][x] = (b.label[k], style)
