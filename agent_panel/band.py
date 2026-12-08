"""Pure renderers for the band between the table and the harbor (a controller's panel only): snapshot and width in,
Rich Text out, plus the band's row budget. Your turn is the left half; the ship's log (agent_panel/shipslog.py) is
the right half; Up next (a full-width row above it) comes with the fleet queue.

Your turn lists only what waits on the user: each blocked agent ship (from Rex, `⚑`) and each of the controller's
asks from todo.json (`▸`), oldest first, with its age."""
from collections.abc import Sequence
from dataclasses import dataclass

from rich.cells import cell_len
from rich.text import Text

from agent_panel.session import Snapshot, _epoch
from agent_panel.tree import BLOCKED_FLAG, BLOCKED_STYLE, cut, fmt_age

MIN_HARBOR_ROWS = 8  # the harbor hides below this; its rows come before the band's (app.py imports it from here)
YOUR_TURN_CAP = 6  # the most rows of items Your turn takes, its overflow line included
YOUR_TURN_MIN = 2  # the items it must show to be shown at all (with its title)
ASK_MARK = "▸"
EMPTY = "nothing waits on you"
STALE = "stale"  # the last read of todo.json failed after a good one: the list shown may be out of date
NOT_READ = "todo list not read"  # the panel has no read of todo.json yet (no agent-session, or no good __ships)
MORE_HINT = " · agent-session todo"
RULE_STYLE = "grey50"
# The title row when something waits: a solid bar, white on a deep red that reads on dark and light themes alike.
BANNER_STYLE = "bold #ffffff on #b71c1c"
ASK_STYLE = "bold yellow"
AGE_STYLE = "yellow"
AGE_LATE_STYLE = "bold red"
AGE_LATE_S = 3600  # an item waiting this long has its age in red


@dataclass(frozen=True)
class Item:
    mark: str
    text: str
    age: float | None  # seconds waited; None when unknown
    local: bool = True  # `agent-session todo` (this repo only) lists it: not an --also-repo ship


def your_turn_items(snap: Snapshot, now: float, stale: Sequence[tuple[str, float]] = ()) -> list[Item]:
    """What waits on the user, oldest first (an unknown age last): every blocked agent ship's root (not the
    controller's own: its pane is the one asking), then the controller's asks, merged by age; then each stale
    off-list worktree in `stale` ((name, idle seconds), from upnext.stale_off_list), with its idle time in its text
    and no age column, so it sorts after the dated items (the user's decision 8)."""
    items = []
    for a in snap.agents:
        if a.parent_id is None and a.status == "blocked" and not a.flagship and not a.controller:
            since = _epoch(a.blocked_at)
            question = " ".join((a.blocked_msg or a.blocked_kind or "blocked").split())  # one row, however many lines
            # This repo's `agent-session todo` doesn't list an --also-repo ship.
            items.append(Item(BLOCKED_FLAG, f"answer {a.label}: {question}",
                              None if since is None else max(now - since, 0.0), local=not a.other_repo))
    for t in snap.todo or ():
        since = _epoch(t.get("added_at"))
        items.append(Item(ASK_MARK, " ".join(t["line"].split()), None if since is None else max(now - since, 0.0)))
    for name, idle in stale:
        items.append(Item(ASK_MARK, f"review & delete: {name} (idle {fmt_age(idle)})", None))
    order = sorted(range(len(items)), key=lambda i: (items[i].age is None, -(items[i].age or 0.0), i))
    return [items[i] for i in order]


def your_turn_rows(n: int) -> int:
    """The rows Your turn wants for n items: its title, then one per item (one for the empty line), up to its cap."""
    return 1 + min(max(n, 1), YOUR_TURN_CAP)


def your_turn_min_rows(n: int) -> int:
    """The fewest rows Your turn is shown in: its title and up to YOUR_TURN_MIN items."""
    return 1 + min(max(n, 1), YOUR_TURN_MIN)


def band_rows(height: int, tree_h: int, want: int, minimum: int, empty: bool = False) -> int:
    """The band's rows in a pane `height` tall under a table `tree_h` tall, up to `want`; 0 hides it. The user's
    decision of 2026-12-07: Your turn wins over the harbor only when it has items.

    When the band's minimum and the harbor's MIN_HARBOR_ROWS both fit below the table, the band gets what the harbor
    leaves. When they don't: a band with items gets every row below the table and the harbor hides (so with items a
    taller pane never hides a band a shorter one showed); an `empty` box hides and the harbor keeps its rows, unless
    the harbor can't have them anyway (a short pane), when the empty box takes the rows left. Never less than
    `minimum`."""
    if height <= 0:
        return 0
    left = height - 1 - tree_h
    if left - MIN_HARBOR_ROWS >= minimum:
        return min(want, left - MIN_HARBOR_ROWS)
    if empty and left >= MIN_HARBOR_ROWS:
        return 0
    return min(want, left) if left >= minimum else 0


def band_split(height: int, tree_h: int, turn_want: int, turn_min: int, empty: bool, log_want: int, log_min: int,
               side: bool) -> tuple[int, int, int]:
    """(the band's rows, Your turn's, the log's) in a pane `height` tall under a table `tree_h` tall; (0, 0, 0)
    hides the band. Your turn has the rows band_rows gives it, as in build 1: only its items ever take the harbor's.
    The log never does. It gets rows only from what Your turn may have (the harbor's 8 kept, unless Your turn's items
    already hid the harbor), and only after Your turn's minimum: then the log's minimum, then extras to Your turn and
    the log, up to their wants. Side by side (`side`) they share rows and the band is as tall as the taller; stacked,
    they add up. Below its minimum the log hides (0 rows), and without Your turn it never shows."""
    budget = band_rows(height, tree_h, max(height, 0), turn_min, empty)
    if budget == 0:
        return 0, 0, 0
    turn = min(turn_want, budget)
    if not log_want:
        return turn, turn, 0
    if side:
        log = min(log_want, budget) if log_min <= budget else 0
        return max(turn, log), turn, log
    if turn_min + log_min > budget:
        return turn, turn, 0
    turn = min(turn_want, budget - log_min)
    log = min(log_want, budget - turn)
    return turn + log, turn, log


def title(name: str, width: int, note: str = "") -> Text:
    """A titled top border: `─ Your turn ───…`, `width` cells, with a dim `· note` after the name when given."""
    t = Text("─ ", style=RULE_STYLE)
    t.append(name, style="bold")
    if note:
        t.append(f" · {note}", style="dim")
    t.append(" " + "─" * max(width - t.cell_len - 1, 0), style=RULE_STYLE)
    t.truncate(max(width, 1))
    return t


def banner(count: int, width: int, note: str = "") -> Text:
    """The title row when `count` items wait: ` ⚑ YOUR TURN · 2 waiting` (and ` · note`), one solid bar `width`
    cells wide."""
    words = f" {BLOCKED_FLAG} YOUR TURN · {count} waiting" + (f" · {note}" if note else "")
    words = cut(words, width)
    return Text(words + " " * max(width - cell_len(words), 0), style=BANNER_STYLE, no_wrap=True)


def _row(item: Item, width: int) -> Text:
    age = "" if item.age is None else fmt_age(item.age)
    room = width - 2 - (len(age) + 1 if age else 0)  # mark and space; a space and the age
    body = cut(item.text, max(room, 1))
    t = Text(no_wrap=True)
    t.append(item.mark, style=BLOCKED_STYLE if item.mark == BLOCKED_FLAG else ASK_STYLE)
    t.append(" ")
    t.append(body, style="bold")
    if age:
        t.append(" " * max(width - 2 - cell_len(body) - len(age), 1))
        t.append(age, style=AGE_LATE_STYLE if item.age >= AGE_LATE_S else AGE_STYLE)
    return t


def render_your_turn(items: list[Item], width: int, rows: int, read: bool = True, stale: bool = False) -> Text:
    """Your turn in `rows` rows (its title included) and `width` cells. When the items don't fit, the oldest show
    and the last row says how many more, and where to see them all (only when that command lists every hidden item).
    `read` False: the controller's list was never read, so the box can't say nothing waits. `stale`: the last read
    of it failed after a good one, so the title says what is shown may be out of date."""
    width = max(width, 8)
    out = Text(no_wrap=True)
    note = STALE if read and stale else "" if read or not items else NOT_READ
    # Loud when something waits (a red bar with the count), calm when nothing does.
    out.append_text(banner(len(items), width, note) if items else title("Your turn", width, note))
    room = max(rows - 1, 1)
    if not items:
        out.append("\n")
        out.append(cut(EMPTY if read else NOT_READ, width), style="dim")
        return out
    shown = items if len(items) <= room else items[:room - 1]
    for item in shown:
        out.append("\n")
        out.append_text(_row(item, width))
    if len(shown) < len(items):
        out.append("\n")
        hidden = items[len(shown):]
        hint = MORE_HINT if all(i.local for i in hidden) else ""
        out.append(cut(f"+{len(hidden)} more{hint}", width), style="dim")
    return out
