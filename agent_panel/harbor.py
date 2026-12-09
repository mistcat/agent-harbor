"""Pure harbor layout and rendering: agents -> boats -> Rich Text."""
from rich.cells import cell_len
from rich.text import Text

from agent_panel.boats import EMBLEM, SAIL, SPRITES, STERN_W, mirror, sprite_key, sprite_width, tier
from agent_panel.colors import model_color
from agent_panel.effects import gunport, overlay
from agent_panel.lanes import LABEL_MIN_W, LABEL_STYLE, PILE_STEP, _bob, dock_size, dock_x, hull_row, labelled
from agent_panel.labels import (  # noqa: F401  re-exported: the naming code moved to labels.py
    CREW_LABEL, FLAGSHIP_LABEL, LABEL_MAX, ROLES, SHIP_LABEL, TICKET, _ship_word, _words, boat_label, role, ship_labels)
from agent_panel.model import Agent
from agent_panel.sailing import Boat, active_ids, docked, flagship_boat

WAKE = "~-."  # nearest to farthest behind the hull
CAPTAIN_COLOR = "yellow"  # the skull; not used by any model family
HAT_STYLE = "bold bright_white"
CAPTAIN_W = STERN_W
SKULL = "☠" if cell_len("☠") == 1 else "x"
CALL_OUT = "Fire!"
FLAG = "⚑" if cell_len("⚑") == 1 else "!"  # a blocked ship flies it, with its kind, where an idle one shows zzz
FLAG_STYLE = "bold red"  # a signal flag; yellow is the skull's alone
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
# Captain facing right (stern on the left, flotilla astern); mirrored when sailing left.
# Rows: tricorn crown, brim with skull, head (and arm), body.
_HAT = [" ▄▄▄ ", "▀▀" + SKULL + "▀▀"]
_CAPTAIN = {
    "idle": _HAT + ["  o  ", " /|\\ "],
    "commanding": _HAT + [" \\o  ", "  |\\ "],
    "firing": _HAT + ["  o/ ", " /|  "],
}


def captain_pose(agents: list[Agent], flash: bool) -> str:
    """"firing" during the cannon flash, "commanding" while any of the flagship's subagents runs, else "idle"."""
    if flash:
        return "firing"
    return "commanding" if any(a.status == "running" and a.parent_id and not a.ship for a in agents) else "idle"


def _captain_lines(pose: str, direction: int) -> list[str]:
    lines = _CAPTAIN[pose]
    return lines if direction > 0 else mirror(lines)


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


def _draw_coal(grid, n: int, lab: bool) -> None:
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


def render_harbor(agents: list[Agent], boats: dict[str, Boat], width: int, height: int, frame: int,
                  shots=(), flash: bool = False, captain: bool = True, coal: int | None = None) -> Text:
    """The harbor in `width` x `height` cells. `coal`: the queue's unstarted items, for the coal pile on the quay
    (None or 0: no pile, as before the queue)."""
    width, height = max(width, 1), max(height, 1)
    grid = [[(" ", "")] * width for _ in range(height)]
    grid[height - 1] = [("~", "dodger_blue3")] * width
    by_id = {a.id: a for a in agents}
    active = active_ids(agents)
    lab = labelled(agents, width, height)
    if coal:
        _draw_coal(grid, coal, lab)
    for b in sorted(boats.values(), key=lambda b: b.flagship):  # the flagship last, so a crossing boat can't hide the captain
        a = by_id.get(b.agent_id)
        if a is None:
            continue
        key = sprite_key(b.flagship, b.tier)
        sprite = SPRITES[key] if b.direction > 0 or not b.flagship else mirror(SPRITES[key])
        bob = _bob(b.agent_id, frame, sprite)
        top = hull_row(height, b.lane, lab) - len(sprite) + 1 - bob  # lane 0 sits on the water (or on its labels)
        x0 = int(round(b.x))
        if lab and b.label:  # under the hull, bobbing with it
            y = hull_row(height, b.lane, lab) + 1 - bob
            for i, ch in enumerate(b.label):
                if 0 <= y < height - 1 and 0 <= x0 + i < width:
                    grid[y][x0 + i] = (ch, LABEL_STYLE)
        for dy, line in enumerate(sprite):
            y = top + dy
            for dx, ch in enumerate(line):
                x = x0 + dx
                if ch != " " and 0 <= y < height - 1 and 0 <= x < width:
                    grid[y][x] = (ch, model_color(a.model) if ch == SAIL else "bold bright_white" if ch in EMBLEM else "grey70")
        hull_y = top + len(sprite) - 1
        # A blocked ship flies its flag even while a subagent of its runs; an anchored one otherwise snoozes.
        signal = f"{FLAG}{a.blocked_kind or 'blocked'}" if a.status == "blocked" else "zzz" if a.id not in active else ""
        seated = captain and b.flagship and _seat_captain(
            grid, b, x0, hull_y, len(sprite[0]), height, CALL_OUT if flash else signal, captain_pose(agents, flash))
        if a.id in active:
            for i, ch in enumerate(WAKE):
                x = x0 - 1 - i if b.direction == 1 else x0 + len(sprite[0]) + i
                if 0 <= x < width and 0 <= hull_y < height - 1 and grid[hull_y][x][0] == " ":
                    grid[hull_y][x] = (ch, "dodger_blue3" if i < 2 else "grey42")
        if signal and not seated:  # zzz over an anchored boat's sail, or a blocked ship's flag from its bow
            zx = x0 if a.status == "blocked" else x0 + len(sprite[0]) // 2 + 1
            for i, ch in enumerate(signal):
                if 0 <= top - 1 < height - 1 and 0 <= zx + i < width and grid[top - 1][zx + i][0] == " ":
                    grid[top - 1][zx + i] = (ch, FLAG_STYLE if a.status == "blocked" else "grey50")
    over = len(agents) - len(docked(agents)) - len(boats)
    more = f"+{over} more"[:width] if over > 0 else ""
    _draw_dock(grid, docked(agents), width - len(more) - 1 if more else width, lab)
    if shots or flash:
        main = flagship_boat(boats)
        overlay(grid, list(shots), gunport(main) if flash and main else None)
    for i, ch in enumerate(more):
        grid[0][width - len(more) + i] = (ch, "bold yellow")
    out = Text(no_wrap=True)
    for y, row in enumerate(grid):
        for ch, style in row:
            out.append(ch, style=style or None)
        if y < height - 1:
            out.append("\n")
    return out


def _draw_dock(grid, moored: list[Agent], room: int, lab: bool = False) -> None:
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


def _seat_captain(grid, b: Boat, x0: int, hull_y: int, w: int, height: int, say: str, pose: str) -> bool:
    """Stand the captain on the clear stern deck of the main ship, with `say` above his hat. Returns False
    (nothing drawn) if he would leave the harbor; a call-out that doesn't fit is dropped, not the captain."""
    width = len(grid[0])
    figure = _captain_lines(pose, b.direction)
    cx = x0 if b.direction > 0 else x0 + w - CAPTAIN_W
    top = hull_y - len(figure)
    if cx < 0 or cx + CAPTAIN_W > width or top < 0 or hull_y > height - 2:
        return False
    for dy, line in enumerate(figure):
        for dx, ch in enumerate(line):
            if ch != " ":
                hat = dy < 2
                style = f"bold {CAPTAIN_COLOR}" if ch == SKULL else HAT_STYLE if hat else "bright_white"
                grid[top + dy][cx + dx] = (ch, style)
    y = top - 1
    if say.startswith(FLAG) and cx + len(say) > width:
        say = FLAG  # a blocked flagship's kind that doesn't fit: the flag alone
    if say and y >= 0 and cx + len(say) <= width and all(grid[y][cx + i][0] == " " for i in range(len(say))):
        for i, ch in enumerate(say):
            grid[y][cx + i] = (ch, "bold red" if say == CALL_OUT else FLAG_STYLE if say.startswith(FLAG) else "grey50")
    return True
