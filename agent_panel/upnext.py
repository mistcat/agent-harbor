"""Up next: the fleet queue's top open items, a full-width row directly above the band, on a controller's panel only
(fleet queue design, seam 2; band design, "The band"). Pure functions: a queue view, the ship roots and a width in,
Rich Text out, plus Up next's place in the band's row budget. The app only calls them.

    ─ Up next · from ROADMAP.md · edited 2h ago ─────────────
    1 feat-23: CSV export ◐ feat-23   2 def-41: Login redirect loop ⚑ def-41
    off-list: label-clash ◐ · deps-gems review & delete
"""
from rich.cells import cell_len
from rich.text import Text

from agent_panel.band import band_rows, title
from agent_panel.model import Agent
from agent_panel.queuedata import UpNextView
from agent_panel.tree import BLOCKED_FLAG, BLOCKED_STYLE, cut, fmt_age, idle_for, mark

MAX_LINES = 8  # Up next's most lines, its title row not counted
TITLE_MAX = 30  # an item's title is cut to this many characters
TWO_UP_W = 100  # from this width, two items share a line
STALE_AFTER_S = 5 * 86400  # an off-list worktree idle longer than this is stale: review & delete
GAP = "   "  # between two items on a line
NOT_OPEN = ("merged", "deployed", "done", "finished")
UNSTARTED = ("queued", "next", "waiting")
FEED = "Feed Up next: a GitHub Project, ROADMAP.md, or queue add · agent-session queue setup"
WHY = "why: idle agents always know what's next, and merge order stays visible"
UNREAD_LINE = "no good read of agent-session queue in the last minute"
STALE_WORDS = "review & delete"


def roots(agents: list[Agent]) -> list[Agent]:
    """The agent ship roots Up next knows (seam 5's structural filter): not a subagent, not the flagship or the
    controller's row, not an --also-repo ship (the queue is per repo)."""
    return [a for a in agents if a.parent_id is None and a.ship != "" and ":" not in a.ship and not a.controller
            and not a.other_repo]


def unknown(view: UpNextView) -> bool:
    """Whether the queue's items can't be trusted: no good read (UNREAD), or a source whose rows or cards couldn't be
    read (`source.cached` false; an older `--json` without the field counts as read). Then nothing is stale, and the
    nudge and the coal cue stay quiet."""
    return view.unread or (view.source is not None and view.source.get("cached") is False)


def available(agents: list[Agent]) -> int:
    """How many agents are idle and available for work (seam 5's whole rule, plus def-10: a session whose Claude has
    exited can't take new work)."""
    return sum(1 for a in roots(agents) if a.rex_open is True and a.status == "idle" and a.state_from != "none"
               and a.rex_state != "error" and not a.claude_gone)


def open_items(view: UpNextView) -> list[dict]:
    """The items Up next shows: not inferred, not hidden, not finished, and not merged, deployed or done."""
    return [i for i in view.items if not i.get("inferred") and not i.get("hidden") and not i.get("finished")
            and i.get("state") not in NOT_OPEN]


def unstarted(view: UpNextView) -> int:
    """Open items nobody works on yet: queued, next or waiting."""
    return sum(1 for i in open_items(view) if i.get("state") in UNSTARTED)


def off_list(view: UpNextView, rts: list[Agent]) -> list[Agent]:
    """The roots no item links or matches, over every item (finished and hidden ones too), in roster order. An
    inferred row (the git fallback lists each unlinked worktree as one, its `agent` itself) is not a link."""
    known = set()
    for i in view.items:
        if i.get("inferred"):
            continue
        if i.get("agent"):
            known.add(i["agent"])
        known.update(m for m in i.get("matches") or () if isinstance(m, str))
    return [a for a in rts if a.worktree not in known]


def stale(a: Agent, now: float) -> float | None:
    """The seconds an idle ship has been idle, when that is past STALE_AFTER_S; else None (and never without an
    activity time)."""
    idle = idle_for(a, now)
    return idle if idle is not None and idle > STALE_AFTER_S else None


def stale_off_list(view: UpNextView | None, agents: list[Agent], now: float) -> list[tuple[str, float]]:
    """(worktree, idle seconds) for each stale off-list root, for Your turn; [] without a queue read or when it is
    UNREAD (staleness needs to know which ships have a row)."""
    if view is None or unknown(view):
        return []
    out = []
    for a in off_list(view, roots(agents)):
        idle = stale(a, now)
        if idle is not None:
            out.append((a.worktree, idle))
    return out


def feed_hint(view: UpNextView) -> str:
    """How to feed this repo's Up next, from its source."""
    src = view.source or {}
    if src.get("type") == "gh-project":
        return f"move a card into {src.get('filter') or 'the board'} in {src.get('project') or src.get('name')}"
    if src.get("type") == "roadmap-file":
        return f"add a row near the top of {src.get('name') or 'the roadmap'}'s table"
    if not view.exists and not view.setup_done:
        return "agent-session queue setup"
    return 'agent-session queue add "<title>"'


def _count(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def nudge(view: UpNextView, idle: int) -> str | None:
    """The nudge, when QUEUE_NUDGE is on and agents are idle while Up next is empty or down to QUEUE_LOW unstarted
    items; else None."""
    if unknown(view) or not view.nudge or idle <= 0:
        return None
    who = f"while {_count(idle, 'agent')} {'is' if idle == 1 else 'are'} idle · {feed_hint(view)}"
    if not open_items(view):
        return f"Up next is empty {who}"
    left = unstarted(view)
    return f"Up next has {_count(left, 'item')} left {who}" if left <= view.low else None


def coal_cue(view: UpNextView, idle: int) -> str:
    """The header's low-fuel cue while Up next is hidden: `coal: empty` or `coal: low` when the nudge holds, else ""."""
    if nudge(view, idle) is None:
        return ""
    return "coal: empty" if not open_items(view) else "coal: low"


def source_cue(view: UpNextView) -> str:
    """The header's stale-source cue while Up next is hidden: `acme/7 stale 12m`, else ""."""
    src = view.source or {}
    age = src.get("age")
    if not view.unread and src and src.get("cached") is False:  # rows not read: say why, in place of the coal cue
        return f"{src.get('project') or src.get('name')}: {src.get('error') or 'not read yet'}"
    if view.unread or not src.get("stale") or not isinstance(age, (int, float)):
        return ""
    return f"{src.get('project') or src.get('name')} stale {fmt_age(age)}"


def title_note(view: UpNextView, now: float) -> str:
    """What Up next's title says after its name: the source and its age, a problem with it, pending suggestions."""
    if view.unread:
        return "queue not read"
    src = view.source
    if not src:
        parts = ["from agent-session queue"]
    else:
        parts = [f"from {src.get('name') or src.get('type')}"]
        age = src.get("age")
        if src.get("error"):
            parts.append(str(src["error"]))
        elif src.get("stale") and isinstance(age, (int, float)):
            parts.append(f"stale {fmt_age(age)}")
        elif isinstance(age, (int, float)):
            parts.append(f"{'synced' if src.get('type') == 'gh-project' else 'edited'} {fmt_age(age)} ago")
    if view.suggestions:
        parts.append(_count(view.suggestions, "suggestion"))
    return " · ".join(parts)


def _two_up(width: int) -> bool:
    return width >= TWO_UP_W


def _plan(view: UpNextView, rts: list[Agent], width: int, idle: int) -> tuple[int, bool, bool, bool]:
    """(item lines wanted, the nudge holds, the off-list line shows, an empty or unread line is needed)."""
    items = open_items(view)
    per = 2 if _two_up(width) else 1
    lines = -(-len(items) // per)
    holds = nudge(view, idle) is not None
    off = bool(off_list(view, rts))
    blank = not items and not holds and not (view.unread and off)
    return lines, holds, off, blank


def up_next_lines(view: UpNextView, rts: list[Agent], width: int, idle: int) -> int:
    """How many lines Up next wants below its title: its item lines, the nudge and its why line, the off-list line;
    at least 1, at most MAX_LINES."""
    items, holds, off, blank = _plan(view, rts, width, idle)
    want = items + (2 if holds else 0) + (1 if off else 0) + (1 if blank else 0)
    return max(1, min(want, MAX_LINES))


def _tags(it: dict) -> str:
    """The epic, then the metadata tags as the plain list words them (queue_model.tags)."""
    out = [f"[{it['epic']}]"] if it.get("epic") else []
    meta = it.get("meta") if isinstance(it.get("meta"), dict) else {}
    project = meta.get("project")
    if isinstance(project, dict):
        out += [f"[{v}]" for v in project.values() if v not in (None, "")]
    pr = meta.get("pr")
    if isinstance(pr, dict) and pr.get("number") is not None:
        words = [f"PR #{pr['number']}"]
        if pr.get("state") and pr["state"] != "open":
            words.append(str(pr["state"]))
        if pr.get("checks"):
            words.append(f"checks {pr['checks']}")
        text = " ".join(words)
        if pr.get("review"):
            text += (", " if len(words) > 1 else " ") + str(pr["review"])
        out.append(text)
    return " ".join(out)


def _first_unmet(it: dict, view: UpNextView) -> str | None:
    """The first id in the item's `after` whose item is still open (not finished, not merged); ids not in the list
    are ignored."""
    by_id = {i["id"]: i for i in view.items if not i.get("inferred")}
    for aid in it.get("after") or ():
        other = by_id.get(aid)
        if other is not None and not other.get("finished") and not other.get("merged") \
                and other.get("state") not in NOT_OPEN:
            return aid
    return None


def item_ship(it: dict, by_tree: dict[str, Agent]) -> Agent | None:
    """The ship root an item's row names: the one its `agent` (a worktree) links, from `by_tree` ({worktree: root}
    over roots()); matches alone link none. The rank pennants (pennants.ranks_from) use the same rule."""
    return by_tree.get(it.get("agent") or "")


def _ship_part(it: dict, view: UpNextView, by_tree: dict[str, Agent], names: dict[str, str], frame: int) -> Text:
    a = item_ship(it, by_tree)
    if a is not None:
        m = mark(a, frame)
        t = Text(m, style=BLOCKED_STYLE if m == BLOCKED_FLAG else "")
        t.append(" " + names.get(a.ship, a.worktree))
        return t
    if it.get("waiting") or it.get("state") == "waiting":
        first = _first_unmet(it, view)
        return Text(f"· after {first}" if first else "· waiting", style="dim")
    if len(it.get("matches") or ()) >= 2:
        return Text("2 ships", style="dim")
    return Text("")  # no ship: no mark (Nate's decision, 2026-12-08)


def _item(it: dict, rank: int, room: int, view: UpNextView, by_tree, names, frame: int, tags: bool) -> Text:
    """`<rank> <id>: <title> [tags] <ship part>` in at most `room` cells: the title is cut first, then the whole."""
    head = f"{rank} {it['id']}: "
    tail = _ship_part(it, view, by_tree, names, frame)
    name = cut(" ".join(str(it.get("title") or "").split()), TITLE_MAX)
    extra = _tags(it) if tags else ""
    gap = 1 if tail.cell_len else 0  # the space before the ship part, when there is one
    if extra and cell_len(head + name + " " + extra) + gap + tail.cell_len > room:
        extra = ""  # tags show only when the whole line still fits
    used = cell_len(head) + (cell_len(extra) + 1 if extra else 0) + gap + tail.cell_len
    if cell_len(name) > room - used:
        name = cut(name, max(room - used, 1))
    t = Text(head, style="bold")
    t.append(name)
    if extra:
        t.append(" " + extra, style="dim")
    if gap:
        t.append(" ")
        t.append_text(tail)
    if t.cell_len > room:
        t.truncate(max(room, 1), overflow="ellipsis")
    return t


def _off_line(view: UpNextView, ships: list[Agent], width: int, now: float, frame: int) -> Text:
    t = Text("off-list: ", style="dim")
    for n, a in enumerate(ships):
        if n:
            t.append(" · ", style="dim")
        t.append(a.worktree)
        if not unknown(view) and stale(a, now) is not None:
            t.append(" " + STALE_WORDS, style="yellow")
        else:
            m = mark(a, frame)
            t.append(" " + m, style=BLOCKED_STYLE if m == BLOCKED_FLAG else "")
    t.truncate(width, overflow="ellipsis")
    return t


def _item_lines(items: list[dict], n_lines: int, width: int, view, by_tree, names, frame) -> list[Text]:
    """`n_lines` lines of items, two to a line from TWO_UP_W columns, with `+k more` in the last slot when they don't
    all fit."""
    per = 2 if _two_up(width) else 1
    slots = n_lines * per
    # `+k more` takes the last slot, unless that is the only one: then the first item keeps it.
    shown = items if len(items) <= slots else items[:max(slots - 1, 1)]
    more = len(items) - len(shown)
    slot_w = (width - len(GAP)) // 2 if per == 2 else width
    cells: list[Text] = [_item(it, r, slot_w, view, by_tree, names, frame, tags=per == 1)
                         for r, it in enumerate(shown, 1)]
    if more and len(shown) < slots:
        cells.append(Text(cut(f"+{more} more", slot_w), style="dim"))
    out = []
    for i in range(0, len(cells), per):
        row = cells[i:i + per]
        line = Text(no_wrap=True)
        for j, c in enumerate(row):
            if j:
                line.append(" " * max(slot_w - row[j - 1].cell_len, 0) + GAP)
            line.append_text(c)
        out.append(line)
    return out


def render_up_next(view: UpNextView, rts: list[Agent], width: int, lines: int, now: float, names: dict[str, str],
                   idle: int, frame: int = 0) -> Text:
    """Up next's title row, then exactly `lines` lines. From the bottom when there are 2 or more: the off-list line,
    the nudge above it, the items from the top, and a spare line for the nudge's why line. At 1 line: the items, else
    the nudge, else the empty line (an unread queue: its off-list line)."""
    width = max(width, 8)
    lines = max(lines, 1)
    items = open_items(view)
    by_tree = {a.worktree: a for a in rts}
    off_ships = off_list(view, rts)
    text = nudge(view, idle)
    off = _off_line(view, off_ships, width, now, frame) if off_ships else None
    src = view.source or {}
    if view.unread:
        empty = Text(cut(UNREAD_LINE, width), style="dim")
    elif unknown(view):
        why = src.get("error") or "not read yet"
        empty = Text(cut(f"can't read {src.get('name')}: {why} · agent-session queue setup", width), style="yellow")
    elif not view.exists and not view.setup_done and not view.source:
        empty = Text(cut(FEED, width), style="dim")
    else:
        empty = Text(cut(f"Up next is empty · {feed_hint(view)}", width), style="dim")
    nudge_line = Text(cut(text, width), style="yellow") if text else None

    if lines == 1:
        if items:
            body = _item_lines(items, 1, width, view, by_tree, names, frame)
        elif nudge_line is not None:
            body = [nudge_line]
        elif view.unread and off is not None:
            body = [off]
        else:
            body = [empty]
    else:
        bottom = [off] if off is not None else []
        left = lines - len(bottom)
        if nudge_line is not None and left >= 1:
            bottom.insert(0, nudge_line)
            left -= 1
        top: list[Text] = []
        if items and left > 0:
            want = -(-len(items) // (2 if _two_up(width) else 1))
            top = _item_lines(items, min(left, want), width, view, by_tree, names, frame)
        elif not items and nudge_line is None and left > 0:
            top = [empty]
        spare = left - len(top)
        if spare > 0 and nudge_line is not None:
            bottom.insert(1, Text(cut(WHY, width), style="dim"))
            spare -= 1
        body = top + [Text("")] * max(spare, 0) + bottom
    out = Text(no_wrap=True)
    out.append_text(title("Up next", width, title_note(view, now)))
    for line in body[:lines]:
        out.append("\n")
        out.append_text(line)
    return out


def budget(height: int, tree_h: int, turn_want: int, turn_min: int, empty: bool, log_want: int, log_min: int,
           side: bool, un_want: int) -> tuple[int, int, int, int]:
    """(the band's rows, Your turn's, the log's, Up next's) in a pane `height` tall under a table `tree_h` tall. The
    band design's order: Up next takes rows only from what band_rows gives Your turn (so never the harbor's, and
    nothing when Your turn can't have its minimum), after Your turn's minimum and the log's; first its first line
    (with its title, 2 rows), then extras go to Your turn, the log and Up next, up to their wants. Side by side the two
    boxes share rows. With `un_want` 0 this is band.band_split exactly."""
    total = band_rows(height, tree_h, max(height, 0), turn_min, empty)
    if total == 0:
        return 0, 0, 0, 0
    turn, log, un = turn_min, 0, 0

    def band() -> int:
        return max(turn, log) if side else turn + log
    if log_want and (max(turn, log_min) if side else turn + log_min) <= total:
        log = log_min
    if un_want >= 2 and total - band() >= 2:
        un = 2
    if side:
        turn = min(turn_want, total - un)
        if log:
            log = min(log_want, total - un)
    else:
        turn += max(min(turn_want - turn, total - band() - un), 0)
        if log:
            log += max(min(log_want - log, total - band() - un), 0)
    if un:
        un += max(min(un_want - un, total - band() - un), 0)
    return band(), turn, log, un
