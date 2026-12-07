"""Render the README's sketch of a GitHub Project board into media/project-board.png.

Run from the repo root: .venv/bin/python scripts/make_board_mock.py [OUT_PATH]   (default: media/project-board.png)

A made-up roadmap for the same made-up repo as make_panel_still.py (acme-shop), so the issues in progress here
are the agents sailing in media/agent-panel.png. It is a sketch in the panel's colors, not a copy of GitHub's
UI. Needs macOS (Helvetica and Menlo) and Pillow in your venv only. Nothing is random, so a re-run writes the
same file.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SANS = "/System/Library/Fonts/Helvetica.ttc"  # face 0 regular, face 1 bold
MONO = "/System/Library/Fonts/Menlo.ttc"

BG = (41, 41, 41)  # the panel stills' background (Rich's SVG export theme)
COLUMN = (52, 52, 52)
CARD = (66, 66, 66)
TEXT = (222, 222, 222)
MUTED = (150, 150, 150)
PRIORITY = {"Top": (215, 80, 80), "Secondary": (200, 160, 60), "Nice to have": (120, 120, 120)}
MODEL = {"opus": (170, 130, 230), "sonnet": (230, 130, 40), "haiku": (40, 140, 230)}  # sail colors, as the panel

# column -> [(issue, title, priority, agent or None, model or None)]
BOARD = {
    "Backlog": [(44, "Slack alerts", "Nice to have", None, None),
                (38, "Archive old invoices", "Nice to have", None, None)],
    "Ready": [(31, "Bulk invoice import", "Top", None, None),
              (35, "Audit log page", "Secondary", None, None)],
    "In progress": [(23, "CSV export", "Top", "feat-23", "opus"),
                    (41, "Login redirect loops", "Top", "def-41", "sonnet"),
                    (27, "Dark mode", "Secondary", "feat-27", "haiku")],
    "In review": [(19, "Search filters", "Secondary", None, None)],
    "Done": [(12, "Password reset email", "Top", None, None),
             (15, "Payment webhooks", "Secondary", None, None)],
}

W = 1020
MARGIN, GAP = 16, 10
COL_W = (W - 2 * MARGIN - (len(BOARD) - 1) * GAP) // len(BOARD)
TITLE_H, HEAD_H, CARD_H, CARD_GAP = 48, 34, 70, 8


def main() -> None:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        sys.exit("make_board_mock.py needs Pillow, in your venv only: .venv/bin/pip install pillow")
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "media" / "project-board.png"
    title_f = ImageFont.truetype(SANS, 20, index=1)
    head_f = ImageFont.truetype(SANS, 15, index=1)
    card_f = ImageFont.truetype(SANS, 14)
    num_f = ImageFont.truetype(SANS, 12)
    chip_f = ImageFont.truetype(SANS, 11, index=1)
    mono_f = ImageFont.truetype(MONO, 12)

    rows = max(len(cards) for cards in BOARD.values())
    col_h = HEAD_H + rows * (CARD_H + CARD_GAP) + 4
    img = Image.new("RGB", (W, MARGIN + TITLE_H + col_h + MARGIN), BG)
    pen = ImageDraw.Draw(img)
    pen.text((MARGIN, MARGIN), "acme-shop roadmap", font=title_f, fill=TEXT)
    pen.text((MARGIN + 14 + pen.textlength("acme-shop roadmap", font=title_f), MARGIN + 6), "Board · grouped by Status · sorted by Priority", font=num_f, fill=MUTED)

    top = MARGIN + TITLE_H
    for i, (name, cards) in enumerate(BOARD.items()):
        x = MARGIN + i * (COL_W + GAP)
        pen.rounded_rectangle((x, top, x + COL_W, top + col_h), radius=8, fill=COLUMN)
        pen.text((x + 10, top + 9), name, font=head_f, fill=TEXT)
        pen.text((x + 14 + pen.textlength(name, font=head_f), top + 11), str(len(cards)), font=num_f, fill=MUTED)
        for j, (num, title, prio, agent, model) in enumerate(cards):
            cy = top + HEAD_H + j * (CARD_H + CARD_GAP)
            pen.rounded_rectangle((x + 6, cy, x + COL_W - 6, cy + CARD_H), radius=6, fill=CARD)
            pen.text((x + 14, cy + 8), f"acme-shop #{num}", font=num_f, fill=MUTED)
            pen.text((x + 14, cy + 25), title, font=card_f, fill=TEXT)
            cx = x + 14
            for text, color, font in [(prio, PRIORITY[prio], chip_f)] + (
                    [(agent, MODEL[model], mono_f)] if agent else []):
                tw = pen.textlength(text, font=font)
                pen.rounded_rectangle((cx, cy + 46, cx + tw + 14, cy + 63), radius=8, outline=color, width=1)
                pen.text((cx + 7, cy + 48), text, font=font, fill=color)
                cx += tw + 20
    img.save(out, optimize=True)
    print(f"{out}  {out.stat().st_size / 1e3:.0f} kB")


if __name__ == "__main__":
    main()
