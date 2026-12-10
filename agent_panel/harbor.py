"""The harbor, composed: agents -> boats -> Rich Text. The parts draw onto one (char, style) grid in a fixed order,
each later one winning a shared cell unless it draws on blank cells only: the water (sky), the coal pile (quay), the
boats with their signals and the captain (vessels), the dock (quay), the cannon's shots and flash (effects), the
overflow count, and last the weather (weather), on blank cells only."""
from rich.text import Text

from agent_panel.effects import gunport, overlay
from agent_panel.lanes import labelled
from agent_panel.model import Agent
from agent_panel.quay import draw_coal, draw_dock
from agent_panel.sailing import Boat, docked, flagship_boat
from agent_panel.sky import draw_water
from agent_panel.vessels import draw_boats
from agent_panel.weather import BOB_FRAMES, WEATHER_MIN_ROWS, Weather, cloud_at, cloud_fits, draw_weather, raised_ids


def compose_harbor(agents: list[Agent], boats: dict[str, Boat], width: int, height: int, frame: int,
                   shots=(), flash: bool = False, captain: bool = True, coal: int | None = None, *,
                   weather: Weather | None = None) -> list[list[tuple[str, str]]]:
    """The harbor's (char, style) grid; render_harbor's arguments. With weather, on WEATHER_MIN_ROWS or more (the one
    gate), the ships as compose_lifted draws them, then the weather onto their blank cells."""
    width, height = max(width, 1), max(height, 1)
    lab = labelled(agents, width, height)
    if weather is None or height < WEATHER_MIN_ROWS:
        return compose_ships(agents, boats, width, height, frame, shots, flash, captain, coal, lab=lab)
    grid, lift = compose_lifted(agents, boats, width, height, frame, shots, flash, captain, coal, lab)
    draw_weather(grid, agents, boats, lab, weather, frame, captain, lift)
    return grid


def compose_lifted(agents: list[Agent], boats: dict[str, Boat], width: int, height: int, frame: int,
                   shots=(), flash: bool = False, captain: bool = True, coal: int | None = None,
                   lab: bool | None = None) -> tuple[list[list[tuple[str, str]]], frozenset[str]]:
    """(the ships' grid, the lifted ids) for a harbor with weather: a blocked ship with room flies its flag one row
    up inside its storm cloud. The ships raised_ids finds room for, less any whose cloud then doesn't fit the harbor
    as drawn (cloud_fits, the check the cloud itself is drawn by) at either bob, redrawn without them until every
    lifted flag has its cloud. Every boat flips its bob together every BOB_FRAMES[1] frames, so `frame` and the frame
    a bob later are the only two harbors there are: checked at both, a lift holds while the boats bob."""
    if lab is None:
        lab = labelled(agents, width, height)
    lift = raised_ids(agents, boats, height, width, lab, captain)
    by_id = {a.id: a for a in agents}
    while True:
        grids = [compose_ships(agents, boats, width, height, f, shots, flash, captain, coal, lift, lab)
                 for f in (frame, frame + BOB_FRAMES[1])]
        bare = {i for i in lift for f, grid in zip((frame, frame + BOB_FRAMES[1]), grids) if not cloud_fits(
            grid, *cloud_at(boats[i], by_id[i], height, width, lab, f, captain, True), True)}
        if not bare:
            return grids[0], lift
        lift -= bare


def compose_ships(agents: list[Agent], boats: dict[str, Boat], width: int, height: int, frame: int,
                  shots=(), flash: bool = False, captain: bool = True, coal: int | None = None,
                  lift: frozenset[str] = frozenset(), lab: bool | None = None) -> list[list[tuple[str, str]]]:
    """Everything but the weather; `lift`: the blocked ships whose flag goes one row up for a cloud. `lab`: whether
    the harbor shows labels, when the caller has already worked it out."""
    width, height = max(width, 1), max(height, 1)
    grid = [[(" ", "")] * width for _ in range(height)]
    draw_water(grid)
    if lab is None:
        lab = labelled(agents, width, height)
    if coal:
        draw_coal(grid, coal, lab)
    draw_boats(grid, agents, boats, frame, flash, captain, lab, lift)
    over = len(agents) - len(docked(agents)) - len(boats)
    more = f"+{over} more"[:width] if over > 0 else ""
    draw_dock(grid, docked(agents), width - len(more) - 1 if more else width, lab)
    if shots or flash:
        main = flagship_boat(boats)
        overlay(grid, list(shots), gunport(main) if flash and main else None)
    for i, ch in enumerate(more):
        grid[0][width - len(more) + i] = (ch, "bold yellow")
    return grid


def render_harbor(agents: list[Agent], boats: dict[str, Boat], width: int, height: int, frame: int,
                  shots=(), flash: bool = False, captain: bool = True, coal: int | None = None, *,
                  weather: Weather | None = None) -> Text:
    """The harbor in `width` x `height` cells. `coal`: the queue's unstarted items, for the coal pile on the quay
    (None or 0: no pile, as before the queue). `weather`: what the sky shows (agent_panel/weather.py); None, the
    default, shows no weather at all, not even a cloud over a blocked ship."""
    grid = compose_harbor(agents, boats, width, height, frame, shots, flash, captain, coal, weather=weather)
    out = Text(no_wrap=True)
    for y, row in enumerate(grid):
        for ch, style in row:
            out.append(ch, style=style or None)
        if y < len(grid) - 1:
            out.append("\n")
    return out
