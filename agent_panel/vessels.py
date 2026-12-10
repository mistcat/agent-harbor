"""The boats as drawn afloat: each sprite with its bob, the ship's label under the hull, its signal (zzz, or a
blocked ship's red flag) and, on the flagship's stern deck, the captain."""
from rich.cells import cell_len

from agent_panel.boats import EMBLEM, SAIL, SPRITES, STERN_W, mirror, sprite_key
from agent_panel.colors import model_color
from agent_panel.lanes import LABEL_STYLE, _bob, hull_row
from agent_panel.model import Agent
from agent_panel.sailing import Boat, active_ids
from agent_panel.sky import draw_wake

CAPTAIN_COLOR = "yellow"  # the skull; not used by any model family
HAT_STYLE = "bold bright_white"
CAPTAIN_W = STERN_W
SKULL = "☠" if cell_len("☠") == 1 else "x"
CALL_OUT = "Fire!"
FLAG = "⚑" if cell_len("⚑") == 1 else "!"  # a blocked ship flies it, with its kind, where an idle one shows zzz
FLAG_STYLE = "bold red"  # a signal flag; yellow is the skull's alone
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


def draw_boats(grid, agents: list[Agent], boats: dict[str, Boat], frame: int, flash: bool, captain: bool,
               lab: bool, lift: frozenset[str] = frozenset()) -> None:
    """Each sailing boat onto the grid: its label under the hull, its sprite (bobbing), the captain on the flagship's
    deck, its wake while it runs, and its signal (zzz, or a blocked ship's flag). `lift`: ids of blocked ships whose
    flag or call-out goes one row higher, to make room for a storm cloud's bottom row under it (weather.raised_ids)."""
    height, width = len(grid), len(grid[0])
    by_id = {a.id: a for a in agents}
    active = active_ids(agents)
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
            grid, b, x0, hull_y, len(sprite[0]), height, CALL_OUT if flash else signal, captain_pose(agents, flash),
            a.id in lift)
        if a.id in active:
            draw_wake(grid, b, x0, hull_y, len(sprite[0]))
        if signal and not seated:  # zzz over an anchored boat's sail, or a blocked ship's flag from its bow
            zx = x0 if a.status == "blocked" else x0 + len(sprite[0]) // 2 + 1
            sy = top - 1 - (a.id in lift)
            for i, ch in enumerate(signal):
                if 0 <= sy < height - 1 and 0 <= zx + i < width and grid[sy][zx + i][0] == " ":
                    grid[sy][zx + i] = (ch, FLAG_STYLE if a.status == "blocked" else "grey50")


def _seat_captain(grid, b: Boat, x0: int, hull_y: int, w: int, height: int, say: str, pose: str,
                  lift: bool = False) -> bool:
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
    y = top - 1 - lift  # lift: one row higher, over a storm cloud's bottom row
    if say.startswith(FLAG) and cx + len(say) > width:
        say = FLAG  # a blocked flagship's kind that doesn't fit: the flag alone
    if say and y >= 0 and cx + len(say) <= width and all(grid[y][cx + i][0] == " " for i in range(len(say))):
        for i, ch in enumerate(say):
            grid[y][cx + i] = (ch, "bold red" if say == CALL_OUT else FLAG_STYLE if say.startswith(FLAG) else "grey50")
    return True
