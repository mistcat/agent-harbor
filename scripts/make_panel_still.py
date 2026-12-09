"""Render the README's still of the whole panel into media/agent-panel.png: header, agent table and harbor.

Run from the repo root: .venv/bin/python scripts/make_panel_still.py [OUT_PATH]   (default: media/agent-panel.png)

The fleet is made up (a repo called acme-shop), so no real session, repo or ticket reaches the image. It is drawn
with the panel's own `render_tree`, `layout`, `step` and `render_harbor`, in the same fonts and colors as
make_harbor_gifs.py (macOS system fonts, and Pillow in your venv only). Nothing is random, so a re-run writes the
same file.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from rich.text import Text  # noqa: E402

from agent_panel.harbor import render_harbor  # noqa: E402
from agent_panel.sailing import layout, step  # noqa: E402
from agent_panel.model import Agent  # noqa: E402
from agent_panel.tree import render_tree  # noqa: E402
from make_harbor_gifs import CELL_H, CELL_W, FPS, MARGIN, THEME, _fonts, cells, style_rgb  # noqa: E402

COLS = 100
HARBOR_ROWS = 18
SETTLE = 70  # frames the harbor sails before the still is taken, so the boats are spread out
HEADER = "agent-panel · 4f2c9a1e · acme-shop · 4 ships · 12 done"
HEADER_STYLE = "bold bright_white"


def a(id, parent, depth, label, model, status, burn, *, ship="", effort="medium", **kw) -> Agent:
    return Agent(id, parent, depth, label, "general-purpose", model, effort, status, burn, 0, 0, None, ship=ship, **kw)


FLEET = [
    Agent("main", None, 0, "main", "general-purpose", "sonnet 5.5", "medium", "running", 1_400_000, 0, 18,
          "2026-12-07T21:45:00Z", controller=True),
    a("rev", "main", 1, "Review the CSV export diff", "opus 5.5", "running", 140_000),
    a("scout", "main", 1, "Find the callers of slugify", "haiku 4.5", "done", 22_000, finished_at=0.0),
    a("feat-23/main", None, 0, "feat-23-csv-export", "opus 5.5", "running", 310_000, ship="feat-23-csv-export"),
    a("feat-23/test", "feat-23/main", 1, "Test the CSV export", "sonnet 5.5", "running", 45_000,
      ship="feat-23-csv-export"),
    a("def-41/main", None, 0, "def-41-login-redirect", "sonnet 5.5", "blocked", 120_000, ship="def-41-login-redirect",
      blocked_kind="permission"),
    a("feat-27/main", None, 0, "feat-27-dark-mode", "haiku 4.5", "idle", 60_000, ship="feat-27-dark-mode",
      turn_ended=True),
]


def harbor_grid():
    boats = {}
    text = None
    for f in range(SETTLE + 1):
        boats, _ = layout(FLEET, COLS, HARBOR_ROWS, boats)
        if f:
            step(boats, FLEET, 1 / FPS, COLS)
        text = render_harbor(FLEET, boats, COLS, HARBOR_ROWS, f, [], False)
    return cells(text)


def main() -> None:
    from PIL import Image, ImageDraw

    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "media" / "agent-panel.png"
    fonts = _fonts()
    header = cells(Text(HEADER, style=HEADER_STYLE))
    tree = cells(render_tree(FLEET, COLS, 1, "fable 5.1"))
    grid = header + tree + [[]] + harbor_grid()
    img = Image.new("RGB", (COLS * CELL_W + 2 * MARGIN, len(grid) * CELL_H + 2 * MARGIN), tuple(THEME.background_color))
    pen = ImageDraw.Draw(img)
    for y, row in enumerate(grid):
        for x, (ch, style) in enumerate(row):
            if ch != " ":
                rgb, bold = style_rgb(style)
                pen.text((MARGIN + x * CELL_W, MARGIN + y * CELL_H), ch, font=fonts(ch, bold), fill=rgb)
    img.save(out, optimize=True)
    print(f"{out}  {out.stat().st_size / 1e3:.0f} kB")


if __name__ == "__main__":
    main()
