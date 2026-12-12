"""The boats as drawn afloat: each sprite with its bob, the ship's label under the hull, its signal (zzz, or a
blocked ship's red flag) and, on the flagship's stern deck, the captain."""
from dataclasses import dataclass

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
CAPTAIN_ROWS = 4  # the captain figure: tricorn crown, brim, head, body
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


@dataclass(frozen=True)
class Signal:
    """Where a boat's signal is drawn: `text` from (x, y), over a thing `over_w` cells wide at `over_x` (the
    captain, when `seated`, else the sprite)."""
    x: int
    y: int
    text: str
    over_x: int
    over_w: int
    seated: bool


def placed(b: Boat, frame: int, height: int, lab: bool) -> tuple[list[str], int, int]:
    """(sprite, x, top row) of a boat as drawn this frame: facing its way, bobbing."""
    key = sprite_key(b.flagship, b.tier)
    sprite = SPRITES[key] if b.direction > 0 or not b.flagship else mirror(SPRITES[key])
    top = hull_row(height, b.lane, lab) - len(sprite) + 1 - _bob(b.agent_id, frame, sprite)
    return sprite, int(round(b.x)), top  # lane 0 sits on the water (or on its labels)


def _captain_spot(b: Boat, x0: int, hull_y: int, w: int, width: int, height: int) -> tuple[int, int] | None:
    """(x, top row) of the captain on the main ship's stern deck, or None where he would leave the harbor."""
    cx = x0 if b.direction > 0 else x0 + w - CAPTAIN_W
    top = hull_y - CAPTAIN_ROWS
    if cx < 0 or cx + CAPTAIN_W > width or top < 0 or hull_y > height - 2:
        return None
    return cx, top


def _signal(b: Boat, text: str, blocked: bool, height: int, width: int, lab: bool, frame: int, captain: bool,
            lift: bool = False, flash: bool = False) -> Signal:
    """Where `text` (zzz, a blocked ship's ⚑kind) goes: the captain calls it above his hat when he is seated (the
    cannon's call-out instead while it flashes), else it flies over the sail (zzz) or from the bow (a flag). `lift`:
    one row higher, over a storm cloud's bottom row (weather). A blocked flagship's kind that doesn't fit, past the
    harbor's edge or into its own rig (a galleon's mast top shares the row above the hat), leaves the flag alone."""
    sprite, x0, top = placed(b, frame, height, lab)
    w = len(sprite[0])
    spot = _captain_spot(b, x0, top + len(sprite) - 1, w, width, height) if captain and b.flagship else None
    if spot:
        cx, ctop = spot
        say, y = CALL_OUT if flash else text, ctop - 1 - lift
        if say.startswith(FLAG) and (cx + len(say) > width or _crosses_rig(sprite, x0, top, cx, y, len(say))):
            say = FLAG  # the flag alone, which always clears the rig: the hat's columns are open above it
        return Signal(cx, y, say, cx, CAPTAIN_W, True)
    return Signal(x0 if blocked else x0 + w // 2 + 1, top - 1 - lift, text, x0, w, False)


def _crosses_rig(sprite: list[str], x0: int, top: int, x: int, y: int, n: int) -> bool:
    """Whether `n` cells from (x, y) cross a drawn cell of the boat's own sprite (at x0, top)."""
    r = y - top
    return 0 <= r < len(sprite) and sprite[r][max(x - x0, 0):max(x - x0 + n, 0)].strip() != ""


def blocked_text(a: Agent) -> str:
    """A blocked ship's flag and kind, as it flies (⚑permission)."""
    return f"{FLAG}{a.blocked_kind or 'blocked'}"


def signal_at(b: Boat, a: Agent, height: int, width: int, lab: bool, frame: int, captain: bool = True,
              lift: bool = False) -> Signal:
    """Where blocked ship `a`'s flag (or the captain's call of it) is drawn on boat `b` this frame: the one source
    of that geometry for vessels and weather."""
    return _signal(b, blocked_text(a), True, height, width, lab, frame, captain, lift)


def draw_boats(grid, agents: list[Agent], boats: dict[str, Boat], frame: int, flash: bool, captain: bool,
               lab: bool, lift: frozenset[str] = frozenset(), active=None) -> None:
    """Each sailing boat onto the grid: its label under the hull, its sprite (bobbing), the captain on the flagship's
    deck, its wake while it runs, and its signal (zzz, or a blocked ship's flag). `lift`: ids of blocked ships whose
    flag or call-out goes one row higher, to make room for a storm cloud's bottom row under it (weather.raised_ids).
    `active`: sailing.active_ids(agents), when the caller has it already."""
    height, width = len(grid), len(grid[0])
    by_id = {a.id: a for a in agents}
    active = active_ids(agents) if active is None else active
    for b in sorted(boats.values(), key=lambda b: b.flagship):  # the flagship last, so a crossing boat can't hide the captain
        a = by_id.get(b.agent_id)
        if a is None:
            continue
        sprite, x0, top = placed(b, frame, height, lab)
        if lab and b.label:  # under the hull, bobbing with it
            y = top + len(sprite)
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
        blocked = a.status == "blocked"
        text = blocked_text(a) if blocked else "zzz" if a.id not in active else ""
        sig = _signal(b, text, blocked, height, width, lab, frame, captain, a.id in lift, flash)
        if sig.seated:
            _draw_captain(grid, b, sig.over_x, hull_y - CAPTAIN_ROWS, captain_pose(agents, flash))
        if a.id in active:
            draw_wake(grid, b, x0, hull_y, len(sprite[0]))
        if sig.seated:  # the call-out above his hat, whole or not at all
            if sig.text and sig.y >= 0 and sig.x + len(sig.text) <= width and all(
                    grid[sig.y][sig.x + i][0] == " " for i in range(len(sig.text))):
                for i, ch in enumerate(sig.text):
                    grid[sig.y][sig.x + i] = (ch, "bold red" if sig.text == CALL_OUT
                                              else FLAG_STYLE if sig.text.startswith(FLAG) else "grey50")
        elif sig.text:  # zzz over an anchored boat's sail, or a blocked ship's flag from its bow
            for i, ch in enumerate(sig.text):
                if 0 <= sig.y < height - 1 and 0 <= sig.x + i < width and grid[sig.y][sig.x + i][0] == " ":
                    grid[sig.y][sig.x + i] = (ch, FLAG_STYLE if blocked else "grey50")


def _draw_captain(grid, b: Boat, cx: int, top: int, pose: str) -> None:
    """Stand the captain on the clear stern deck of the main ship, at (cx, top) from _captain_spot."""
    for dy, line in enumerate(_captain_lines(pose, b.direction)):
        for dx, ch in enumerate(line):
            if ch != " ":
                hat = dy < 2
                style = f"bold {CAPTAIN_COLOR}" if ch == SKULL else HAT_STYLE if hat else "bright_white"
                grid[top + dy][cx + dx] = (ch, style)
