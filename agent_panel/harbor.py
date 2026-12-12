"""The harbor, composed: agents -> boats -> Rich Text. The parts draw onto one (char, style) grid in a fixed order,
each later one winning a shared cell unless it draws on blank cells only: the water (sky), the coal pile (quay), the
boats with their signals and the captain (vessels), the dock (quay), the cannon's shots and flash (effects), the
overflow count, then the weather (weather), the gulls (gulls), the rank pennants (pennants) and last the lighthouse
(lighthouse), all four on blank cells only: a pennant or the lighthouse never covers anything, and nothing before
either is decided with it."""
from rich.text import Text

from agent_panel.effects import gunport, overlay
from agent_panel.gulls import draw_gulls
from agent_panel.lanes import BOB_PERIOD, labelled
from agent_panel.lighthouse import Light, draw_lighthouse, stands
from agent_panel.model import Agent
from agent_panel.pennants import draw_pennants
from agent_panel.quay import draw_coal, draw_dock
from agent_panel.sailing import Boat, active_ids, docked, flagship_boat
from agent_panel.sky import draw_water
from agent_panel.vessels import draw_boats
from agent_panel.weather import WEATHER_MIN_ROWS, Weather, cloud_at, cloud_fits, draw_weather, raised_ids


def compose_harbor(agents: list[Agent], boats: dict[str, Boat], width: int, height: int, frame: int,
                   shots=(), flash: bool = False, captain: bool = True, coal: int | None = None, *,
                   weather: Weather | None = None, gulls=(), lab: bool | None = None,
                   ranks=None, hoists=None, lighthouse: Light | None = None) -> list[list[tuple[str, str]]]:
    """The harbor's (char, style) grid; render_harbor's arguments. With weather, on WEATHER_MIN_ROWS or more (the one
    gate), the ships as compose_lifted draws them, the cannon's shots and flash over them, then the weather onto
    their blank cells. The gulls, then the pennants, then the lighthouse go onto the cells still blank, with or without
    weather; while shots fly the lighthouse is decided on the harbor without them, as the clouds are. `lab`: the frame's lanes.labelled, when the caller has it already."""
    width, height = max(width, 1), max(height, 1)
    lab = labelled(agents, width, height) if lab is None else lab
    active = active_ids(agents)  # once a frame: the boats' wakes and signals, the pennants' flutter
    effects = bool(shots or flash)
    if weather is None or height < WEATHER_MIN_ROWS:
        grid = compose_ships(agents, boats, width, height, frame, shots, flash, captain, coal, lab=lab, active=active)
        tower = None  # decided on this grid, unless shots fly: then on the harbor without them
        if effects and lighthouse is not None:
            tower = stands(compose_ships(agents, boats, width, height, frame, (), flash, captain, coal, lab=lab,
                                         effects=False, active=active), lighthouse, frame, lab)
        draw_gulls(grid, gulls)
        draw_pennants(grid, boats, ranks, frame, lab, active, hoists)
        draw_lighthouse(grid, lighthouse, frame, lab, shown=tower)
        return grid
    grid, lift, shown = compose_lifted(agents, boats, width, height, frame, flash, captain, coal, lab, active)
    tower = stands(grid, lighthouse, frame, lab) if effects else None  # the harbor without the shots
    if effects:  # the same harbor, with the shots and the gunport flash this time
        grid = compose_ships(agents, boats, width, height, frame, shots, flash, captain, coal, lift, lab,
                             active=active)
    draw_weather(grid, agents, boats, lab, weather, frame, captain, lift, shown)
    draw_gulls(grid, gulls)
    draw_pennants(grid, boats, ranks, frame, lab, active, hoists)
    draw_lighthouse(grid, lighthouse, frame, lab, shown=tower)
    return grid


def compose_lifted(agents: list[Agent], boats: dict[str, Boat], width: int, height: int, frame: int,
                   flash: bool = False, captain: bool = True, coal: int | None = None, lab: bool | None = None,
                   active=None) -> tuple[list[list[tuple[str, str]]], frozenset[str], frozenset[str]]:
    """(the ships' grid without the cannon's shots and flash, the lifted ids, the ids whose cloud is shown) for a
    harbor with weather. A blocked ship with room flies its flag one row up inside its storm cloud: the ships
    raised_ids finds room for, less any whose cloud then doesn't fit the harbor as drawn (cloud_fits, the check every
    cloud is shown by) at either bob, redrawn without them until every lifted flag has its cloud. Every boat flips its
    bob together every BOB_PERIOD frames, so `frame` and the frame a bob later are the only two harbors there are:
    checked at both, a lift holds while the boats bob. All of it is decided without the shots and the gunport flash,
    so a passing shot never moves a flag or hides a cloud. With nothing to lift, one grid."""
    if lab is None:
        lab = labelled(agents, width, height)
    lift = raised_ids(agents, boats, height, width, lab, captain)
    by_id = {a.id: a for a in agents}

    def fits(grid, i: str, f: int, raised: bool) -> bool:
        return cloud_fits(grid, *cloud_at(boats[i], by_id[i], height, width, lab, f, captain, raised), raised)
    while True:
        grid = compose_ships(agents, boats, width, height, frame, (), flash, captain, coal, lift, lab, effects=False,
                             active=active)
        if not lift:
            break
        later = compose_ships(agents, boats, width, height, frame + BOB_PERIOD, (), flash, captain, coal, lift, lab,
                              effects=False, active=active)
        bare = {i for i in lift if not (fits(grid, i, frame, True) and fits(later, i, frame + BOB_PERIOD, True))}
        if not bare:
            break
        lift -= bare
    shown = frozenset(a.id for a in agents
                      if a.status == "blocked" and a.id in boats and fits(grid, a.id, frame, a.id in lift))
    return grid, lift, shown


def compose_ships(agents: list[Agent], boats: dict[str, Boat], width: int, height: int, frame: int,
                  shots=(), flash: bool = False, captain: bool = True, coal: int | None = None,
                  lift: frozenset[str] = frozenset(), lab: bool | None = None, effects: bool = True,
                  active=None) -> list[list[tuple[str, str]]]:
    """Everything but the weather; `lift`: the blocked ships whose flag goes one row up for a cloud. `lab`: whether
    the harbor shows labels, when the caller has already worked it out. `effects`: False leaves out the cannon's
    shots, splashes and gunport flash (the harbor the weather is decided on). `active`: sailing.active_ids(agents),
    when the caller has it already."""
    width, height = max(width, 1), max(height, 1)
    grid = [[(" ", "")] * width for _ in range(height)]
    draw_water(grid)
    if lab is None:
        lab = labelled(agents, width, height)
    if coal:
        draw_coal(grid, coal, lab)
    draw_boats(grid, agents, boats, frame, flash, captain, lab, lift, active)
    over = len(agents) - len(docked(agents)) - len(boats)
    more = f"+{over} more"[:width] if over > 0 else ""
    draw_dock(grid, docked(agents), width - len(more) - 1 if more else width, lab)
    if effects and (shots or flash):
        main = flagship_boat(boats)
        overlay(grid, list(shots), gunport(main) if flash and main else None)
    for i, ch in enumerate(more):
        grid[0][width - len(more) + i] = (ch, "bold yellow")
    return grid


def render_harbor(agents: list[Agent], boats: dict[str, Boat], width: int, height: int, frame: int,
                  shots=(), flash: bool = False, captain: bool = True, coal: int | None = None, *,
                  weather: Weather | None = None, gulls=(), lab: bool | None = None, ranks=None,
                  hoists=None, lighthouse: Light | None = None) -> Text:
    """The harbor in `width` x `height` cells. `coal`: the queue's unstarted items, for the coal pile on the quay
    (None or 0: no pile, as before the queue). `weather`: what the sky shows (agent_panel/weather.py); None, the
    default, shows no weather at all, not even a cloud over a blocked ship. `gulls`: the gulls in the air
    (agent_panel/gulls.py); none by default. `lab`: the frame's lanes.labelled, when the caller has it already.
    `ranks`: {agent id: pennants.Rank} for the boats that show a rank, by pennant and label colour
    (agent_panel/pennants.py); none by default. `hoists`: the pennants.Hoists whose pennants are running up.
    `lighthouse`: the inbox follower's lighthouse.Light, lit or dark (agent_panel/lighthouse.py); None, the default,
    draws no lighthouse."""
    grid = compose_harbor(agents, boats, width, height, frame, shots, flash, captain, coal, weather=weather,
                          gulls=gulls, lab=lab, ranks=ranks, hoists=hoists, lighthouse=lighthouse)
    out = Text(no_wrap=True)
    for y, row in enumerate(grid):
        for ch, style in row:
            out.append(ch, style=style or None)
        if y < len(grid) - 1:
            out.append("\n")
    return out
