"""The water and the sky over it: the water row and the boats' wakes. Weather (agent_panel/weather.py), gulls and the
lighthouse's beam belong to the sky too, drawn by the composer after the boats onto blank cells only, so they never
hide a boat's signal. Imports no drawing module (never vessels), so it can be imported by them."""

WAKE = "~-."  # nearest to farthest behind the hull


def draw_water(grid) -> None:
    """The bottom row of the grid is the water."""
    grid[len(grid) - 1] = [("~", "dodger_blue3")] * len(grid[0])


def draw_wake(grid, b, x0: int, hull_y: int, w: int) -> None:
    """A running boat's wake on its hull row, astern of a sprite `w` wide at `x0`, on blank cells only."""
    height, width = len(grid), len(grid[0])
    for i, ch in enumerate(WAKE):
        x = x0 - 1 - i if b.direction == 1 else x0 + w + i
        if 0 <= x < width and 0 <= hull_y < height - 1 and grid[hull_y][x][0] == " ":
            grid[hull_y][x] = (ch, "dodger_blue3" if i < 2 else "grey42")
