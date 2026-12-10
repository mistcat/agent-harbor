"""Weather that means something, drawn last by the composer onto blank cells only, so it never hides a boat, label,
signal, dock, coal, shot or count: a storm cloud around each blocked ship's flag (lit by lightning on the frames
the caller says), fog in the sky rows while Rex status is stale, and a sun or moon by the clock.

Pure: the caller passes the hour and which clouds are lit; nothing here reads the time. Weather is decoration, so it
is the first thing to go: below WEATHER_MIN_ROWS rows the harbor shows none of it. Imports no drawing module."""
from dataclasses import dataclass, field

from rich.cells import cell_len

from agent_panel.boats import MAIN_ROWS, SPRITES, STERN_W, sprite_key
from agent_panel.lanes import LANE_H, _bob, hull_row, lane_h
from agent_panel.model import Agent
from agent_panel.sailing import Boat, _clear
from agent_panel.sky import WAKE

SKY_ROWS = 2  # the top rows of the harbor that fog fills
WEATHER_MIN_ROWS = 10  # MIN_HARBOR_ROWS plus SKY_ROWS: a shorter harbor drops all weather
DAY_START, DAY_END = 7, 19  # local hours: the sun from DAY_START up to (not including) DAY_END, else the moon

SUN = "☀" if cell_len("☀") == 1 else "O"
MOON = "☾" if cell_len("☾") == 1 else "C"
SUN_STYLE = "bold gold1"
MOON_STYLE = "grey85"
CLOUD = "▄▆█▆▄"  # the top row, above the signal
CLOUD_BOTTOM = "▝▜█▛▘"  # the rounded bottom row, below it (its middle is usually the mast tip)
BOTTOM_BOLT_AT = (3, 1, 4, 0)  # where the bottom row's small bolt goes: the first blank of these (clear of the mast)
CLOUD_STYLE = "grey50"
BOLT = "ϟ" if cell_len("ϟ") == 1 else "/"
LIT_STYLE = "bold bright_white"  # the cloud during its lightning flash
BOLT_STYLE = "bold bright_yellow"  # a lit frame's bolts
SMALL_BOLT_STYLE = "yellow"  # the bottom row's bolt between flashes
FOG = "·"
FOG_STYLE = "grey50"


@dataclass(frozen=True)
class Weather:
    """What the sky shows this frame. `hour`: the local hour (0-23) for the sun or moon; None shows neither.
    `fog`: Rex status is stale. `lit`: ids of the blocked ships whose cloud flashes this frame. `raised` (variant
    A+): where there is room, a blocked ship's flag goes one row higher, so the cloud's bottom row sits above its mast
    rather than around it (raised_ids); False (variant A) keeps the flag where it is."""
    hour: int | None = None
    fog: bool = False
    lit: frozenset[str] = field(default_factory=frozenset)
    raised: bool = False


def is_day(hour: int) -> bool:
    return DAY_START <= hour < DAY_END


def draw_weather(grid, agents: list[Agent], boats: dict[str, Boat], lab: bool, weather: Weather, frame: int,
                 captain: bool = True, raised: frozenset[str] = frozenset()) -> None:
    """All of it, in order: storm clouds, then the sun or moon, then fog (each on blank cells only). `raised`: the
    blocked ships whose flag the boats were drawn lifted for (raised_ids)."""
    if len(grid) < WEATHER_MIN_ROWS:
        return
    draw_storms(grid, agents, boats, lab, weather.lit, frame, captain, raised)
    if weather.hour is not None:
        draw_sky_light(grid, weather.hour)
    if weather.fog:
        draw_fog(grid, frame)


def _put(grid, x: int, y: int, ch: str, style: str) -> None:
    """One cell, if it is on the grid above the water and blank."""
    if _blank(grid, x, y):
        grid[y][x] = (ch, style)


def _blank(grid, x: int, y: int) -> bool:
    return 0 <= y < len(grid) - 1 and 0 <= x < len(grid[0]) and grid[y][x][0] == " "


def _signal_row(b: Boat, sprite: list[str], top: int, captain: bool) -> int:
    """The row of a boat's signal, unlifted, for a sprite whose top row is `top` (vessels' rows): the captain's
    call-out above his hat on the flagship, else the flag just above the sprite."""
    return top + len(sprite) - 1 - MAIN_ROWS if captain and b.flagship else top - 1


def raised_ids(agents: list[Agent], boats: dict[str, Boat], height: int, lab: bool, captain: bool = True
               ) -> frozenset[str]:
    """The blocked ships with room for variant A+: their flag one row up and the cloud around it, all three rows
    (cloud top, flag, cloud bottom) on the grid at the boat's highest bob, and either inside its own lane, or above
    it where no boat of the lane above (nor its label or wake) is over the flag and the cloud; the top lane has only
    sky above it. Worked out from the layout alone, never from what is drawn, so a ship gets the same answer on every
    bob, and a lifted flag never lands on another boat. The others keep A."""
    lanes = max(0, (height - 1) // lane_h(lab))
    out = set()
    for a in agents:
        b = boats.get(a.id)
        if a.status != "blocked" or b is None:
            continue
        sprite = SPRITES[sprite_key(b.flagship, b.tier)]
        hull = hull_row(height, b.lane, lab)
        top = hull - len(sprite) + 1 - (len(sprite) <= LANE_H - 2)  # at its highest bob (lanes._bob's rule)
        cloud_top = _signal_row(b, sprite, top, captain) - 2
        if cloud_top < 0:
            continue
        if b.lane == lanes - 1 or cloud_top >= hull - LANE_H + 1:
            out.add(a.id)
            continue
        # The flag's columns and the cloud's, padded by a wake each side: clear of every boat in the lane above?
        x, _ = cloud_at(b, height, lab, 0, captain)
        flag_x = x if captain and b.flagship else int(round(b.x))  # the call-out over the captain, or the bow's flag
        left = min(x, flag_x) - len(WAKE)
        right = max(x + len(CLOUD), flag_x + 1 + len(a.blocked_kind or "blocked")) + len(WAKE)  # vessels' ⚑kind
        if _clear(left, right - left, b.lane + 1, boats.values()):
            out.add(a.id)
    return frozenset(out)


def cloud_at(b: Boat, height: int, lab: bool, frame: int = 0, captain: bool = True, raised: bool = False
             ) -> tuple[int, int]:
    """(x, row) of the left cell of the cloud's top row over boat `b`, centred on its sprite. The cloud sandwiches
    the boat's signal row (its flag, or the captain's call-out above his hat): its top row just above, its bottom row
    just below. It bobs with the boat, as the signal does. A flagship's cloud sits over the captain instead.
    `raised` (A+): the signal is one row up, so the cloud is too, and its bottom row takes the signal's old row."""
    sprite = SPRITES[sprite_key(b.flagship, b.tier)]
    top = hull_row(height, b.lane, lab) - len(sprite) + 1 - _bob(b.agent_id, frame, sprite)
    hull_y = top + len(sprite) - 1
    x0, w = int(round(b.x)), len(sprite[0])
    if captain and b.flagship:  # over the captain on the stern deck, whose call-out is the signal
        x = (x0 if b.direction > 0 else x0 + w - STERN_W) + STERN_W // 2 - len(CLOUD) // 2
    else:
        x = x0 + w // 2 - len(CLOUD) // 2
    return x, _signal_row(b, sprite, top, captain) - 1 - raised


def draw_storms(grid, agents: list[Agent], boats: dict[str, Boat], lab: bool, lit: frozenset[str] = frozenset(),
                frame: int = 0, captain: bool = True, raised: frozenset[str] = frozenset()) -> None:
    """A cloud around each blocked ship's signal, for each one with a boat afloat: its top row above the flag, its
    rounded bottom row (with a small yellow bolt) below it, the mast poking through. On a lit frame the cloud turns
    white and a bright bolt strikes from its top row's middle as well. The top row is drawn whole or not at all: where
    any of its cells is off the grid or taken (an upper lane's boat or label), there is no cloud and the flag alone
    says blocked. The bottom row lies in the boat's own top row, so it fills only the blank cells around its rig; for
    a ship in `raised` (A+) it lies in the row its flag left, above the rig."""
    height = len(grid)
    for a in agents:
        b = boats.get(a.id)
        if a.status != "blocked" or b is None:
            continue
        x, y = cloud_at(b, height, lab, frame, captain, a.id in raised)
        if not all(_blank(grid, x + i, y) for i in range(len(CLOUD))):
            continue
        flash = a.id in lit
        style = LIT_STYLE if flash else CLOUD_STYLE
        for i, ch in enumerate(CLOUD):
            _put(grid, x + i, y, *((BOLT, BOLT_STYLE) if flash and i == len(CLOUD) // 2 else (ch, style)))
        # The small bolt: the first blank cell of the bottom row, from just right of the middle outward.
        bolt = next((i for i in BOTTOM_BOLT_AT if _blank(grid, x + i, y + 2)), None)
        for i, ch in enumerate(CLOUD_BOTTOM):
            _put(grid, x + i, y + 2, *((BOLT, BOLT_STYLE if flash else SMALL_BOLT_STYLE) if i == bolt else (ch, style)))


def draw_sky_light(grid, hour: int) -> None:
    """The sun by day, the moon by night, in the top-right corner (one cell in from the edge)."""
    day = is_day(hour)
    _put(grid, len(grid[0]) - 2, 0, SUN if day else MOON, SUN_STYLE if day else MOON_STYLE)


def draw_fog(grid, frame: int) -> None:
    """Light dots over the sky rows, one cell in four, drifting one column every eight frames."""
    drift = frame // 8
    for y in range(min(SKY_ROWS, len(grid) - 1)):
        for x in range(len(grid[0])):
            if (x + 2 * y + drift) % 4 == 0:
                _put(grid, x, y, FOG, FOG_STYLE)
