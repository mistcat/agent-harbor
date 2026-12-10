"""Weather that means something, drawn last by the composer onto blank cells only, so it never hides a boat, label,
signal, dock, coal, shot or count: a storm cloud around each blocked ship's flag, its flag lifted a row where there
is room (lit by lightning on the frames the caller says), fog in the sky rows while Rex status is stale, and a sun
or moon by the clock.

Pure: the caller passes the hour and which clouds are lit; nothing here reads the time. Weather is decoration, so it
is the first thing to go: below WEATHER_MIN_ROWS rows the harbor shows none of it. Of the drawing modules it imports
only vessels.signal_at, for where a ship's signal is drawn; none of them imports this one."""
from dataclasses import dataclass, field

from rich.cells import cell_len

from agent_panel.band import MIN_HARBOR_ROWS
from agent_panel.effects import FLASH_FRAMES
from agent_panel.lanes import LANE_H, hull_row, lane_count
from agent_panel.model import Agent
from agent_panel.sailing import Boat, lane_clear
from agent_panel.sky import WAKE
from agent_panel.vessels import signal_at

SKY_ROWS = 2  # the top rows of the harbor that fog fills
WEATHER_MIN_ROWS = MIN_HARBOR_ROWS + SKY_ROWS  # a shorter harbor drops all weather (the composer's one gate)
LIGHTNING_EVERY_S = 15.0  # a storm flashes again this often, as long as its ship stays blocked
BOB_FRAMES = (0, 4)  # two frames a bob apart (lanes._bob flips every 4): a boat at both heights
BLANK = (" ", "")  # a grid cell as it starts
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
    `fog`: Rex status is stale. `lit`: ids of the blocked ships whose cloud flashes this frame."""
    hour: int | None = None
    fog: bool = False
    lit: frozenset[str] = field(default_factory=frozenset)


class Lightning:
    """Each storm's lightning, by the clock: a flash (FLASH_FRAMES lit frames) when a ship's blocked episode begins
    while the panel watches, then another every `every` seconds (LIGHTNING_EVERY_S) for as long as that episode lasts,
    since nobody may be looking the first time. Which episodes begin is the caller's to say (FleetCalls.new_blocked:
    never one already blocked at the first Rex read, never again after a failed read); the storm ends when its ship
    unblocks or reports a new episode, which flashes as new. Pure: the caller passes the time."""

    def __init__(self, every: float | None = None, frames: int = FLASH_FRAMES):
        self.every = LIGHTNING_EVERY_S if every is None else every
        self.frames = frames
        self._storms: dict[str, list] = {}  # root id -> [its episode (blocked_at), next flash at, lit frames left]

    def update(self, agents: list[Agent], new: set[str], now: float) -> None:
        """A poll: start a storm for each id in `new` (flashing at the next frame), end those no longer blocked in
        the same episode."""
        blocked = {a.id: a.blocked_at for a in agents if a.status == "blocked"}
        for i in new & blocked.keys():
            self._storms[i] = [blocked[i], now, 0]
        self._storms = {i: s for i, s in self._storms.items() if i in blocked and blocked[i] == s[0]}

    def frame(self, now: float) -> frozenset[str]:
        """A frame: the ids lit in it. A due storm starts a flash and is next due `every` seconds on."""
        for s in self._storms.values():
            if now >= s[1]:
                s[1], s[2] = now + self.every, self.frames
        lit = frozenset(i for i, s in self._storms.items() if s[2] > 0)
        for s in self._storms.values():
            s[2] = max(s[2] - 1, 0)
        return lit

    def flashing(self) -> bool:
        """A flash is under way (the panel ticks fast for it)."""
        return any(s[2] > 0 for s in self._storms.values())

    def storms(self) -> dict[str, float]:
        """Each storm's ship and when it next flashes."""
        return {i: s[1] for i, s in self._storms.items()}


def is_day(hour: int) -> bool:
    return DAY_START <= hour < DAY_END


def draw_weather(grid, agents: list[Agent], boats: dict[str, Boat], lab: bool, weather: Weather, frame: int,
                 captain: bool = True, raised: frozenset[str] = frozenset()) -> None:
    """All of it, in order: storm clouds, then the sun or moon, then fog (each on blank cells only). `raised`: the
    blocked ships whose flag the boats were drawn lifted for (raised_ids). The composer only calls it on a harbor of
    WEATHER_MIN_ROWS or more."""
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
    """Untouched: the cell as the grid starts, (" ", ""). A space with a style (in a label, a count) is text."""
    return 0 <= y < len(grid) - 1 and 0 <= x < len(grid[0]) and grid[y][x] == BLANK


def cloud_at(b: Boat, a: Agent, height: int, width: int, lab: bool, frame: int = 0, captain: bool = True,
             raised: bool = False) -> tuple[int, int]:
    """(x, row) of the left cell of the cloud's top row over blocked ship `a`'s boat `b`. The cloud sandwiches the
    ship's signal (vessels.signal_at: its flag, or the captain's call-out above his hat): its top row just above, its
    bottom row just below, centred on what the signal flies over (the sprite, or the captain). It bobs with the boat,
    as the signal does. `raised`: the signal is one row up, so the cloud is too, and its bottom row takes the
    signal's usual row."""
    sig = signal_at(b, a, height, width, lab, frame, captain, raised)
    return sig.over_x + sig.over_w // 2 - len(CLOUD) // 2, sig.y - 1


def cloud_fits(grid, x: int, y: int, raised: bool) -> bool:
    """Whether a cloud whose top row starts at (x, y) is drawn: its top row all blank, and for a raised one its
    bottom row too (the flag's usual row, which the lift left empty). The one check both the lift and the drawing
    use, so a flag is never lifted for a cloud that isn't drawn."""
    return all(_blank(grid, x + i, y) and (not raised or _blank(grid, x + i, y + 2)) for i in range(len(CLOUD)))


def raised_ids(agents: list[Agent], boats: dict[str, Boat], height: int, width: int, lab: bool,
               captain: bool = True) -> frozenset[str]:
    """The blocked ships with room to fly their flag one row up with the cloud around it: at the boat's highest bob
    the cloud's top row is on the grid, and inside the ship's own lane, or above it where no boat of the lane above
    (nor its label or wake) is over the flag and the cloud; the top lane has only sky above it. Worked out from the
    layout alone, so a ship gets the same answer on every bob. The composer then keeps only those whose cloud fits
    (cloud_fits) on the harbor as drawn; the others keep their flag where it is, and their cloud around the mast, or
    none."""
    top_lane = lane_count(width, height, lab) - 1
    out = set()
    for a in agents:
        b = boats.get(a.id)
        if a.status != "blocked" or b is None:
            continue
        sig = min((signal_at(b, a, height, width, lab, f, captain, True) for f in BOB_FRAMES), key=lambda s: s.y)
        cloud_top = sig.y - 1
        if cloud_top < 0:
            continue
        if b.lane == top_lane or cloud_top >= hull_row(height, b.lane, lab) - LANE_H + 1:
            out.add(a.id)
            continue
        # The flag's columns and the cloud's, padded by a wake each side: clear of every boat in the lane above?
        x = sig.over_x + sig.over_w // 2 - len(CLOUD) // 2
        left = min(x, sig.x) - len(WAKE)
        right = max(x + len(CLOUD), sig.x + len(sig.text)) + len(WAKE)
        if lane_clear(left, right - left, b.lane + 1, boats.values()):
            out.add(a.id)
    return frozenset(out)


def draw_storms(grid, agents: list[Agent], boats: dict[str, Boat], lab: bool, lit: frozenset[str] = frozenset(),
                frame: int = 0, captain: bool = True, raised: frozenset[str] = frozenset()) -> None:
    """A cloud around each blocked ship's signal, for each one with a boat afloat: its top row above the flag, its
    rounded bottom row (with a small yellow bolt) below it. For a ship in `raised` the flag flies one row up, so the
    bottom row takes the flag's usual row, above the rig; for the others (no room) it lies in the boat's own top row
    and fills only the blank cells around its rig, the mast poking through. On a lit frame the cloud turns
    white and a bright bolt strikes from its top row's middle as well. A cloud is drawn whole or not at all
    (cloud_fits): where it doesn't fit, the flag alone says blocked."""
    height, width = len(grid), len(grid[0])
    for a in agents:
        b = boats.get(a.id)
        if a.status != "blocked" or b is None:
            continue
        x, y = cloud_at(b, a, height, width, lab, frame, captain, a.id in raised)
        if not cloud_fits(grid, x, y, a.id in raised):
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
