"""Pure renderer: agent list -> Rich Text. No terminal needed."""
from datetime import datetime

from rich.cells import cell_len, set_cell_size
from rich.text import Text

from agent_panel.colors import model_color
from agent_panel.model import Agent

SPINNER = "◐◓◑◒"
BAR_STEPS = (1_000, 10_000, 50_000, 200_000, 1_000_000)
MIN_LABEL = 4
BLOCKED_FLAG = "⚑" if cell_len("⚑") == 1 else "!"  # a signal flag: this ship's Claude waits on you (from Rex)
BLOCKED_STYLE = "bold red"  # as the harbor's flag
DETAIL_MIN_WIDTH = 40  # narrower than this, a ship's root gets no second line
DETAIL_PREFIX = "   ↳ "
CHECKIN_SAME_S = 60  # a check-in this close to when an idle row's idle time starts says nothing new


def fmt_burn(n: int) -> str:
    if n < 1000:
        return str(n)
    if n < 1_000_000:
        return f"{n / 1000:.0f}k"
    return f"{n / 1_000_000:.1f}M"


def fmt_age(seconds: float) -> str:
    """How long, floored to one unit: 45s, 3m, 2h, 4d."""
    s = max(int(seconds), 0)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m"
    if s < 86400:
        return f"{s // 3600}h"
    return f"{s // 86400}d"


def _epoch(ts: str | None) -> float | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() if ts else None
    except (ValueError, AttributeError, TypeError):
        return None


def detail_parts(a: Agent, now: float) -> list[str]:
    """What a ship's second line says, most important first (Rex's view of the ship)."""
    parts = []
    if a.rex_open is False:
        parts.append("session closed")
    elif a.claude_gone:
        parts.append("Claude exited" if a.exit_code is None else f"Claude exited ({a.exit_code})")
    if a.status == "blocked":
        since = _epoch(a.rex_since)
        waited = None if since is None else f"waited {fmt_age(now - since)}"
        text = " · ".join(x for x in (a.blocked_msg, waited) if x)
        if text:
            parts.append(text)
    elif a.rex_state == "error" and a.state_from == "rex":  # as the ✗ mark: only when Rex decides the row
        parts.append(f"error: {a.rex_msg}" if a.rex_msg else "error")
    elif a.rex_state == "working" and a.rex_msg and a.status == "running":  # activity only on a running row
        parts.append(a.rex_msg)
    elif a.tool and a.status == "running":  # without Rex's activity line, the transcript's open tool call
        parts.append(a.tool)
    parts += _tab_parts(a.tabs)
    if a.checkin_at is not None:
        idle = idle_for(a, now)
        # An idle row already says `idle 12m`: a check-in from that same moment would say it twice.
        if idle is None or abs((now - idle) - a.checkin_at) >= CHECKIN_SAME_S:
            parts.append(f"checked in {fmt_age(now - a.checkin_at)} ago")
    parts += _git_parts(a.git, now)
    parts += [f"{label} {value}" for label, value in a.values]
    if a.context > 0:
        parts.append(f"ctx {fmt_burn(a.context)}")
    return parts


def _git_parts(git, now: float) -> list[str]:
    """`+3 · 2 dirty · 12m`: commits ahead of base, changed files (left out when 0), the last commit's age; each left
    out when unknown."""
    if git is None:
        return []
    out = []
    if git.ahead is not None:
        out.append(f"+{git.ahead}")
    if git.dirty:
        out.append(f"{git.dirty} dirty")
    if git.commit_at is not None:
        out.append(fmt_age(now - git.commit_at))
    return out


def _tab_parts(tabs: dict | None) -> list[str]:
    """The Tests and Server tabs, when they have something to say: a command running in the Tests shell, or that
    shell gone; the server's first port, or the server gone. A tab that isn't there, or couldn't be read, says nothing."""
    tabs = tabs if isinstance(tabs, dict) else {}
    out = []
    tests, server = tabs.get("tests"), tabs.get("server")
    if isinstance(tests, dict):
        if isinstance(tests.get("exit"), int):
            out.append(f"tests shell exited ({tests['exit']})")
        elif tests.get("running") is True:
            out.append("tests running")
    if isinstance(server, dict):
        ports = [p for p in server.get("ports") or [] if isinstance(p, int)]
        if isinstance(server.get("exit"), int):
            out.append(f"server exited ({server['exit']})")
        elif ports:
            out.append(f"server :{ports[0]}")
    return out


def idle_for(a: Agent, now: float) -> float | None:
    """How long an idle agent ship has been idle (its root only; not the flagship, not the controller's row): from the
    newer of its transcript's last entry and, when Rex decides the row, Rex's record time. None without either, and
    for a row Rex marks as an error."""
    if a.parent_id is not None or not a.ship or a.controller or a.status != "idle":
        return None
    if a.rex_state == "error" and a.state_from == "rex":  # the row says ✗, not idle
        return None
    times = [_epoch(a.last_entry_at)]
    if a.state_from == "rex":
        times.append(_epoch(a.rex_since))
    known = [t for t in times if t is not None]
    return max(now - max(known), 0.0) if known else None


def cut(text: str, room: int) -> str:
    """`text` in at most `room` cells: whole when it fits, else cut once to `room - 1` cells and ended with `…` (a
    wide character that would straddle the cut becomes a space). Fast however long the text is."""
    if cell_len(text) <= room:
        return text
    return set_cell_size(text, max(room - 1, 0)) + "…"


def _detail_line(parts: list[str], width: int) -> Text:
    return Text(cut(DETAIL_PREFIX + " · ".join(parts), width), style="dim")


def bar(burn: int) -> str:
    filled = sum(burn >= s for s in BAR_STEPS)
    return "▮" * filled + "▯" * (len(BAR_STEPS) - filled)


def _prefix(a: Agent, last: bool, frame: int) -> str:
    if a.depth == 0:
        return " "
    slots = ["─"] * 3
    if a.status == "running":
        slots[frame % 3] = "•"
    return " " + "  " * (a.depth - 1) + ("└" if last else "├") + "".join(slots) + "▶ "


def _mark(a: Agent, frame: int) -> str:
    if a.status == "blocked":
        return f"{BLOCKED_FLAG} {a.blocked_kind or 'blocked'}"
    if a.parent_id is None and a.rex_state == "error" and a.state_from == "rex":  # a fresh record decides the row
        return "✗"
    if a.status == "done":
        return "✓"
    if a.status == "running":
        return SPINNER[frame % len(SPINNER)]
    return "·"


def mark(a: Agent, frame: int) -> str:
    """The row's state mark as one glyph (the spinner, the flag, `·`, `✗`, `✓`), for Up next's ships."""
    return BLOCKED_FLAG if a.status == "blocked" else _mark(a, frame)


def _row(a: Agent, last: bool, width: int, frame: int, now: float | None = None) -> Text:
    prefix, mark = _prefix(a, last, frame), _mark(a, frame)
    idle = None if now is None else idle_for(a, now)
    idle_text = "" if idle is None else f" · idle {fmt_age(idle)}"
    burn = fmt_burn(a.burn)
    label = a.label + ("" if a.linked else " ?")
    eff = f" {a.effort}" if a.effort else ""
    show_bar = True
    # A running subagent's open tool call, after its label: only when it fits with everything else whole.
    tool_text = f" [{a.tool}]" if a.tool and a.parent_id is not None and a.status == "running" else ""

    def fixed() -> int:
        return (len(prefix) + len(a.model) + len(" · ") + len(eff) + (6 if show_bar else 0) + 1 + len(burn) + 1
                + len(mark) + len(idle_text) + len(tool_text))

    # Truncate order: an idle ship's idle time first (it shows only beside the whole label), then the label, then
    # effort, then the burn bar, then a blocked ship's kind.
    if tool_text and width - fixed() < len(label):  # the tool goes first: it shows only beside the whole label
        tool_text = ""
    if idle_text and width - fixed() < max(len(label), MIN_LABEL):  # anything would go: the idle time goes first
        idle_text = ""
    room = width - fixed()
    if room < MIN_LABEL:
        eff = ""
        room = width - fixed()
    if room < MIN_LABEL:
        show_bar = False
        room = width - fixed()
    if room < MIN_LABEL and a.status == "blocked":  # last, the blocked kind: the flag alone still says it
        mark = BLOCKED_FLAG
        room = width - fixed()
    room = max(room, 1)
    if len(label) > room:
        label = label[: max(room - 1, 0)] + "…"

    style = "dim" if a.status == "done" else ""
    t = Text(no_wrap=True)
    t.append(prefix, style=style or "grey62")
    t.append(a.model, style=f"bold {model_color(a.model)}" if a.status != "done" else f"dim {model_color(a.model)}")
    t.append(f" · {label}", style=style)
    if tool_text:
        t.append(tool_text, style="dim")
    if eff:
        t.append(eff, style="dim")
    if show_bar:
        t.append(" " + bar(a.burn), style=model_color(a.model) if a.status != "done" else "dim")
    t.append(f" {burn}", style=style)
    t.append(f" {mark}", style="green" if a.status == "done" else BLOCKED_STYLE if a.status == "blocked" else model_color(a.model))
    if idle_text:
        t.append(idle_text, style="dim")
    return t


def _advisor_line(main: Agent, advisor_model: str | None) -> Text:
    t = Text(" ◆ advisor", style="grey70")
    if advisor_model:
        t.append(f" ({advisor_model})")
    t.append(f" · {main.advisor_calls} calls")
    if main.last_advisor_at:
        try:
            when = datetime.fromisoformat(main.last_advisor_at.replace("Z", "+00:00")).astimezone()
            t.append(f" · last {when:%H:%M}")
        except ValueError:
            pass
    return t


def table_rows(agents: list[Agent]) -> int:
    """The lines render_tree draws with no second lines: one row per agent, plus the flagship's advisor line."""
    main = next((a for a in agents if a.flagship), None)
    return len(agents) + (1 if main and main.advisor_calls else 0)


def render_tree(agents: list[Agent], width: int, frame: int, advisor_model: str | None, now: float | None = None,
                max_lines: int | None = None) -> Text:
    """The tree. Given `now`, each ship's root with something to say gets a dim second line, unless the width is
    under DETAIL_MIN_WIDTH. When the tree would run past `max_lines`, second lines go first, from the bottom up,
    until it fits (the rows themselves always stay)."""
    width = max(width, 8)
    main = next((a for a in agents if a.flagship), None)
    # The advisor line closes the flagship's flotilla, before any other ship's rows.
    after = max((i for i, a in enumerate(agents) if not a.ship), default=-1)
    lines: list[tuple[Text, bool]] = []  # (line, is a detail line)
    for i, a in enumerate(agents):
        sibling_after = False
        for b in agents[i + 1:]:
            if b.depth < a.depth or b.ship != a.ship:
                break
            if b.depth == a.depth:
                sibling_after = True
                break
        lines.append((_row(a, not sibling_after, width, frame, now), False))
        if now is not None and a.parent_id is None and width >= DETAIL_MIN_WIDTH:
            parts = detail_parts(a, now)
            if parts:
                lines.append((_detail_line(parts, width), True))
        if i == after and main and main.advisor_calls:
            lines.append((_advisor_line(main, advisor_model), False))
    if max_lines is not None:
        extra = len(lines) - max_lines
        for i in range(len(lines) - 1, -1, -1):
            if extra <= 0:
                break
            if lines[i][1]:
                del lines[i]
                extra -= 1
    out = Text(no_wrap=True)
    for line, _ in lines:
        out.append_text(line)
        out.append("\n")
    out.rstrip()  # no trailing blank line: widget height must equal the line count
    return out
