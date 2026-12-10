"""Weather that means something, drawn last by the composer onto blank cells only, so it never hides a boat, label,
signal, dock, coal, shot or count: a storm cloud over each blocked ship (lit by lightning on the frames the caller
says), fog in the sky rows while Rex status is stale, and a sun or moon by the clock.

Pure: the caller passes the hour and which clouds are lit; nothing here reads the time. Weather is decoration, so it
is the first thing to go: below WEATHER_MIN_ROWS rows the harbor shows none of it. Imports no drawing module."""
from dataclasses import dataclass, field

from rich.cells import cell_len

from agent_panel.boats import SPRITES, sprite_key
from agent_panel.lanes import LANE_H, hull_row
from agent_panel.model import Agent
from agent_panel.sailing import Boat

SKY_ROWS = 2  # the top rows of the harbor that fog fills
WEATHER_MIN_ROWS = 10  # MIN_HARBOR_ROWS plus SKY_ROWS: a shorter harbor drops all weather
DAY_START, DAY_END = 7, 19  # local hours: the sun from DAY_START up to (not including) DAY_END, else the moon

SUN = "☀" if cell_len("☀") == 1 else "O"
MOON = "☾" if cell_len("☾") == 1 else "C"
SUN_STYLE = "bold gold1"
MOON_STYLE = "grey85"
CLOUD = "▄▆█▆▄"
CLOUD_STYLE = "grey50"
BOLT = "ϟ" if cell_len("ϟ") == 1 else "/"
LIT_STYLE = "bold bright_white"  # the cloud during its lightning flash
BOLT_STYLE = "bold bright_yellow"
FOG = "·"
FOG_STYLE = "grey50"


@dataclass(frozen=True)
class Weather:
    """What the sky shows this frame. `hour`: the local hour (0-23) for the sun or moon; None shows neither.
    `fog`: Rex status is stale. `lit`: ids of the blocked ships whose cloud flashes this frame."""
    hour: int | None = None
    fog: bool = False
    lit: frozenset[str] = field(default_factory=frozenset)


def is_day(hour: int) -> bool:
    return DAY_START <= hour < DAY_END


def draw_weather(grid, agents: list[Agent], boats: dict[str, Boat], lab: bool, weather: Weather, frame: int) -> None:
    """All of it, in order: storm clouds, then the sun or moon, then fog (each on blank cells only)."""
    if len(grid) < WEATHER_MIN_ROWS:
        return
    draw_storms(grid, agents, boats, lab, weather.lit)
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


def cloud_at(b: Boat, height: int, lab: bool) -> tuple[int, int]:
    """(x, row) of the cloud's left cell over boat `b`: centred on its sprite, two rows above its sprite's top (the
    row between is its signal's: the flag, or the captain's call-out), one more for a sprite that bobs, so the cloud
    holds still while the boat bobs under it."""
    sprite = SPRITES[sprite_key(b.flagship, b.tier)]
    top = hull_row(height, b.lane, lab) - len(sprite) + 1
    bobs = len(sprite) <= LANE_H - 2  # lanes._bob's rule
    return int(round(b.x)) + len(sprite[0]) // 2 - len(CLOUD) // 2, top - 2 - bobs


def draw_storms(grid, agents: list[Agent], boats: dict[str, Boat], lab: bool,
                lit: frozenset[str] = frozenset()) -> None:
    """A cloud over each blocked ship that has a boat afloat; on a lit frame it turns white around a bolt. A cloud is
    drawn whole or not at all: where any of its cells is off the grid or taken (an upper lane's boat or label), the
    ship's flag alone says it is blocked."""
    height = len(grid)
    for a in agents:
        b = boats.get(a.id)
        if a.status != "blocked" or b is None:
            continue
        x, y = cloud_at(b, height, lab)
        if not all(_blank(grid, x + i, y) for i in range(len(CLOUD))):
            continue
        flash = a.id in lit
        mid = len(CLOUD) // 2
        for i, ch in enumerate(CLOUD):
            if flash and i == mid:
                _put(grid, x + i, y, BOLT, BOLT_STYLE)
            else:
                _put(grid, x + i, y, ch, LIT_STYLE if flash else CLOUD_STYLE)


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
