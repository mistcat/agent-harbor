"""The harbor, composed: agents -> boats -> Rich Text. The parts draw onto one (char, style) grid in a fixed order,
each later one winning a shared cell unless it draws on blank cells only: the water (sky), the coal pile (quay), the
boats with their signals and the captain (vessels), the dock (quay), the cannon's shots and flash (effects), and the
overflow count."""
from rich.text import Text

from agent_panel.effects import gunport, overlay
from agent_panel.labels import (  # noqa: F401  re-exported: the naming code moved to labels.py
    CREW_LABEL, FLAGSHIP_LABEL, LABEL_MAX, ROLES, SHIP_LABEL, TICKET, _ship_word, _words, boat_label, role, ship_labels)
from agent_panel.lanes import labelled
from agent_panel.model import Agent
from agent_panel.quay import draw_coal, draw_dock
from agent_panel.sailing import Boat, docked, flagship_boat
from agent_panel.sky import draw_water
from agent_panel.vessels import draw_boats


def render_harbor(agents: list[Agent], boats: dict[str, Boat], width: int, height: int, frame: int,
                  shots=(), flash: bool = False, captain: bool = True, coal: int | None = None) -> Text:
    """The harbor in `width` x `height` cells. `coal`: the queue's unstarted items, for the coal pile on the quay
    (None or 0: no pile, as before the queue)."""
    width, height = max(width, 1), max(height, 1)
    grid = [[(" ", "")] * width for _ in range(height)]
    draw_water(grid)
    lab = labelled(agents, width, height)
    if coal:
        draw_coal(grid, coal, lab)
    draw_boats(grid, agents, boats, frame, flash, captain, lab)
    over = len(agents) - len(docked(agents)) - len(boats)
    more = f"+{over} more"[:width] if over > 0 else ""
    draw_dock(grid, docked(agents), width - len(more) - 1 if more else width, lab)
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
