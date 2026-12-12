"""The quay at the right end of lane 0: the pier, the finished boats moored against it like a deck of cards, and the
coal pile, whose size follows the fleet queue's unstarted items."""
from agent_panel.boats import SAIL, SPRITES, sprite_width, tier
from agent_panel.colors import model_color
from agent_panel.labels import role
from agent_panel.lanes import LABEL_MIN_W, LABEL_STYLE, PILE_STEP, dock_size, dock_x, hull_row
from agent_panel.model import Agent

# The coal pile on the quay (fleet queue Phase B): its size follows the queue's unstarted items, in three steps.
COAL_W = 7
# Four greys, darkest first, mixed cell by cell so the pile reads as lumps: darker at the foot and the edges, a few
# light glints near the top. Mid greys, so every shade shows on a dark terminal and on a light one.
COAL_SHADES = ("grey27", "grey39", "grey50", "grey62")
# Each size: (least items, rows, shades). A shade digit indexes COAL_SHADES for the glyph above it; fixed, so the
# pile never flickers.
_COAL = (
    (6, ["  ▗▆▖  ", " ▄███▆ ", "▆█████▅"],
        ["  132  ", " 02310 ", "0120110"]),
    (3, [" ▗▆▖ ", "▅███▆"],
        [" 132 ", "01210"]),
    (1, ["▗▆▖"],
        ["031"]),
)


COAL_MAX_ROWS = max(len(rows) for _, rows, _ in _COAL)  # the tallest pile (the lighthouse stands clear above it)


def coal_pile(n: int) -> list[str]:
    """The coal pile's rows for `n` unstarted queue items, bottom row last, each at most COAL_W wide: three sizes
    (1 to 2, 3 to 5, 6 or more); [] for none."""
    return [row for row, _ in _coal_rows(n)]


def _coal_rows(n: int) -> list[tuple[str, str]]:
    """The pile's (row, shades) pairs for `n` items, bottom row last; [] for none."""
    for least, rows, shades in _COAL:
        if n >= least:
            return list(zip(rows, shades))
    return []


def draw_coal(grid, n: int, lab: bool) -> None:
    """The pile on the quay, right-aligned in the last COAL_W columns, standing on lane 0's hull row. Drawn before
    the boats and the pier, so any of them wins a shared cell."""
    height, width = len(grid), len(grid[0])
    rows = _coal_rows(n)
    if not rows or width < LABEL_MIN_W:
        return
    base = hull_row(height, 0, lab) - 1  # on the planks
    for i, (row, shades) in enumerate(reversed(rows)):
        y = base - i
        if not 0 <= y < height - 1:
            continue
        for dx, (ch, shade) in enumerate(zip(row.center(COAL_W), shades.center(COAL_W))):
            x = width - COAL_W + dx
            if ch != " " and 0 <= x < width and grid[y][x][0] == " ":
                grid[y][x] = (ch, COAL_SHADES[int(shade)])


def draw_dock(grid, moored: list[Agent], room: int, lab: bool = False) -> None:
    """The pier at the right end of lane 0, with the newest finished boats fanned against it like a deck of
    cards and a count of the ones that don't fit. Below 40 columns only the count is shown, top left, in at
    most `room` columns (the overflow count holds the right end of that row): shortened to "+N", or dropped.
    With labels, the pile's roles are named once under it when the names fit."""
    height, width = len(grid), len(grid[0])
    cards, pier = dock_size(width)
    hidden = len(moored) - min(len(moored), cards)
    if not cards:
        text = next((t for t in (f"+{hidden} docked", f"+{hidden}") if len(t) <= room), "")
        if hidden and height > 1:
            for i, ch in enumerate(text):
                grid[0][i] = (ch, "green")
        return
    hull_y = hull_row(height, 0, lab)
    x0 = dock_x(width)
    px = width - pier
    if hull_y < 1:
        return
    for x in range(px, width):  # the planks, on posts that stand in the water
        grid[hull_y][x] = ("╤" if (x - px) % 3 == 0 else "═", "tan")
        if (x - px) % 3 == 0:
            for y in range(hull_y + 1, height):
                grid[y][x] = ("║", "tan")
    shown = moored[len(moored) - min(len(moored), cards):]
    # The newest card ends at the pier; the others step left from its bow, whatever their size.
    top_x = px - 1 - sprite_width(tier(shown[-1].burn)) if shown else px
    for i, a in enumerate(shown):  # oldest first, so the newest lies on top
        sprite = SPRITES[tier(a.burn)]
        x = top_x - PILE_STEP * (len(shown) - 1 - i)
        top = hull_y - len(sprite) + 1
        if i < len(shown) - 1:  # the next card covers all but this one's bow: close its hull there
            sprite = sprite[:-1] + [sprite[-1][:PILE_STEP - 1] + "/" + sprite[-1][PILE_STEP:]]
        for dy, line in enumerate(sprite):
            for dx, ch in enumerate(line):
                if ch != " " and top + dy >= 0 and x0 <= x + dx < px:
                    grid[top + dy][x + dx] = (ch, model_color(a.model) if ch == SAIL else "grey50")
    if lab and shown:
        text = " ".join(dict.fromkeys(role(a) for a in shown))  # moored boats are subagents: their roles
        if 0 < len(text) <= px - x0:
            for i, ch in enumerate(text):
                grid[hull_y + 1][px - 1 - len(text) + i + 1] = (ch, LABEL_STYLE)
    if hidden:
        label = f"+{hidden}"[:pier]
        for i, ch in enumerate(label):
            grid[hull_y - 1][px + i] = (ch, "green")
