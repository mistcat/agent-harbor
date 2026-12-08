"""Pure renderers for the band between the table and the harbor (a controller's panel only): snapshot and width in,
Rich Text out. Build 1 has the Your turn box; the ship's log (the band's right half) and Up next (a full-width row
above it) come later.

Your turn lists only what waits on the user: each blocked agent ship (from Rex, `⚑`) and each of the controller's
asks from todo.json (`▸`), oldest first, with its age."""
from dataclasses import dataclass

from rich.cells import cell_len
from rich.text import Text

from agent_panel.session import Snapshot, _epoch
from agent_panel.tree import BLOCKED_FLAG, BLOCKED_STYLE, fmt_age

MIN_HARBOR_ROWS = 8  # as app.MIN_HARBOR_ROWS: the harbor's rows come before the band's
YOUR_TURN_CAP = 6  # the most rows of items Your turn takes, its overflow line included
YOUR_TURN_MIN = 2  # the items it must show to be shown at all (with its title)
SIDE_BY_SIDE_MIN = 90  # narrower than this, the band's two halves stack, Your turn on top
ASK_MARK = "▸"
EMPTY = "nothing waits on you"
MORE_HINT = " · agent-session todo"
RULE_STYLE = "grey50"


@dataclass(frozen=True)
class Item:
    mark: str
    text: str
    age: float | None  # seconds waited; None when unknown


def your_turn_items(snap: Snapshot, now: float) -> list[Item]:
    """What waits on the user, oldest first (an unknown age last): every blocked agent ship's root (not the
    controller's own: its pane is the one asking), then the controller's asks, merged by age."""
    items = []
    for a in snap.agents:
        if a.parent_id is None and a.status == "blocked" and not a.flagship and not a.controller:
            since = _epoch(a.blocked_at)
            question = " ".join((a.blocked_msg or a.blocked_kind or "blocked").split())  # one row, however many lines
            items.append(Item(BLOCKED_FLAG, f"answer {a.label}: {question}",
                              None if since is None else max(now - since, 0.0)))
    for t in snap.todo or ():
        since = _epoch(t.get("added_at"))
        items.append(Item(ASK_MARK, " ".join(t["line"].split()), None if since is None else max(now - since, 0.0)))
    order = sorted(range(len(items)), key=lambda i: (items[i].age is None, -(items[i].age or 0.0), i))
    return [items[i] for i in order]


def your_turn_rows(n: int) -> int:
    """The rows Your turn wants for n items: its title, then one per item (one for the empty line), up to its cap."""
    return 1 + min(max(n, 1), YOUR_TURN_CAP)


def your_turn_min_rows(n: int) -> int:
    """The fewest rows Your turn is shown in: its title and up to YOUR_TURN_MIN items."""
    return 1 + min(max(n, 1), YOUR_TURN_MIN)


def band_rows(height: int, tree_h: int, want: int, minimum: int) -> int:
    """The band's rows in a pane `height` tall under a table `tree_h` tall: what is left after the header, the table
    and the harbor's MIN_HARBOR_ROWS, up to `want`; 0 (hidden) when that is less than `minimum`."""
    room = height - 1 - tree_h - MIN_HARBOR_ROWS
    return min(want, room) if height > 0 and room >= minimum else 0


def title(name: str, width: int) -> Text:
    """A titled top border: `─ Your turn ───…`, `width` cells."""
    t = Text("─ ", style=RULE_STYLE)
    t.append(name, style="bold")
    t.append(" " + "─" * max(width - cell_len(name) - 3, 0), style=RULE_STYLE)
    t.truncate(max(width, 1))
    return t


def _cut(text: str, room: int) -> str:
    if cell_len(text) <= room:
        return text
    while text and cell_len(text) > room - 1:
        text = text[:-1]
    return text + "…"


def _row(item: Item, width: int) -> Text:
    age = "" if item.age is None else fmt_age(item.age)
    room = width - 2 - (len(age) + 1 if age else 0)  # mark and space; a space and the age
    body = _cut(item.text, max(room, 1))
    t = Text(no_wrap=True)
    t.append(item.mark, style=BLOCKED_STYLE if item.mark == BLOCKED_FLAG else "yellow")
    t.append(" " + body)
    if age:
        t.append(" " * max(width - 2 - cell_len(body) - len(age), 1))
        t.append(age, style="dim")
    return t


def render_your_turn(items: list[Item], width: int, rows: int) -> Text:
    """Your turn in `rows` rows (its title included) and `width` cells. When the items don't fit, the oldest show
    and the last row says how many more, and where to see them all."""
    width = max(width, 8)
    out = Text(no_wrap=True)
    out.append_text(title("Your turn", width))
    room = max(rows - 1, 1)
    if not items:
        out.append("\n")
        out.append(EMPTY[:width], style="dim")
        return out
    shown = items if len(items) <= room else items[:room - 1]
    for item in shown:
        out.append("\n")
        out.append_text(_row(item, width))
    if len(shown) < len(items):
        out.append("\n")
        out.append(_cut(f"+{len(items) - len(shown)} more{MORE_HINT}", width), style="dim")
    return out
