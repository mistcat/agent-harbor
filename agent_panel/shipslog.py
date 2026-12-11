"""The ship's log: the band's right half on a controller's panel. The last fleet events, newest first, each with
its time and one short line:

    14:44 ✓ feat-23 checked in: <first line of its last message>
    14:46 ⚑ def-41 blocked: <question>          (red while that same question still waits)
    14:31 ⚓ feat-19 merged
    14:02 ⛵ feat-27 launched
    14:20 ◆ advisor call

ShipsLog is fed snapshots (like sound.FleetCalls) and keeps the last LOG_KEEP events in memory; render_log is pure.
Its check-ins and its blocked episodes come from the app's one fleetevents.FleetEvents, which the cannon, thunder
and the lightning read too, so a log line, its sound, its gull and its flash agree.
It follows their baseline rule: what the panel finds when it starts (the first snapshot, and the first one with a
Rex read, or an --also-repo ship's own first read) is not news. Ships blocked at that point are listed, timed from
when they blocked, but not as new events. Events from before the panel started are not reconstructed."""
import re
from collections import deque
from dataclasses import dataclass, field

import time

from rich.cells import cell_len
from rich.text import Text

from agent_panel.episodes import Absence
from agent_panel.fleetevents import Events, FleetEvents
from agent_panel.session import Snapshot, _epoch
from agent_panel.tree import BLOCKED_FLAG, BLOCKED_STYLE, cut

LOG_KEEP = 50  # events kept in memory
LOG_CAP = 6  # the most events shown
LOG_MIN = 2  # the events it must show to be shown at all (with its title)
TITLE = "Ship's log"
MARKS = {"checkin": "✓", "blocked": BLOCKED_FLAG, "merged": "⚓", "launched": "⛵", "advisor": "◆"}
MARK_STYLES = {"checkin": "green", "blocked": "dim", "merged": "blue", "launched": "cyan", "advisor": "grey70"}
TIME_STYLE = "dim"
MARK_W = max(cell_len(m) for m in MARKS.values())


@dataclass
class Event:
    at: float  # epoch seconds
    kind: str  # a MARKS key
    line: str  # the words after the mark: "a1 checked in: …"
    ship: str = ""
    episode: str | None = None  # a blocked event: the Rex record's updated_at (the blocked episode it reports)


@dataclass
class ShipsLog:
    keep: int = LOG_KEEP
    _events: deque = field(default_factory=deque)
    _seen: set = field(default_factory=set)
    _absent: Absence = field(default_factory=Absence)
    _own: FleetEvents | None = None  # used only when no events are passed in
    _told: dict = field(default_factory=dict)  # each ship's last check-in event, for the transcript's late text
    _polled: bool = False  # a first snapshot has been seen
    _started: bool = False  # the baseline (the first snapshot with a Rex read) has been seen
    _last: object = None  # the last snapshot fed: the same one again (a failed poll repeats it) is no news

    def newest(self) -> list[Event]:
        return list(reversed(self._events))

    def _add(self, out: list, ev: Event) -> None:
        self._events.append(ev)
        while len(self._events) > self.keep:
            self._events.popleft()
        out.append(ev)

    def update(self, snap: Snapshot, now: float, events: Events | None = None) -> list[Event]:
        """Fold in a snapshot taken at `now`, with its fleetevents.Events (else worked out here); return the new
        events (not the startup entries)."""
        if events is None:
            self._own = self._own or FleetEvents()
            events = self._own.update(snap, now)
        if not snap.controller:  # an agent's panel has no log; one such snapshot (a failed listing) keeps it
            return []
        if snap is self._last:
            return []
        self._last = snap
        out: list[Event] = []
        baseline = not self._started and snap.rex_age is not None
        quiet = not self._polled or baseline  # what is on screen from the start is not news
        ships = {a.ship: a for a in snap.agents if a.parent_id is None and a.ship and not a.controller}
        for key, a in ships.items():
            if key not in self._seen and not quiet:
                self._add(out, Event(now, "launched", f"{key} launched", key))
            if key in events.checkins:
                self._told[key] = Event(now, "checkin", _checkin(key, events.checkins[key]), key)
                self._add(out, self._told[key])
            elif key in events.caught_up and key in self._told:
                self._told[key].line = _checkin(key, events.caught_up[key])  # the transcript caught up with Rex
            if key in events.began or key in events.quiet:
                question = " ".join((a.blocked_msg or a.blocked_kind or "blocked").split())
                ev = Event(now, "blocked", f"{key} blocked: {question}", key, a.blocked_at)
                if key in events.began:
                    self._add(out, ev)
                else:  # on screen from the start: listed, timed from when it blocked, but not new
                    ev.at = _epoch(a.blocked_at) or now
                    self._events.append(ev)
                    self._events = deque(sorted(self._events, key=lambda e: e.at))
        for key in snap.landed:
            self._add(out, Event(now, "merged", f"{key} merged", key))
        if snap.new_shots:
            self._add(out, Event(now, "advisor", "advisor call" + (f" ×{snap.new_shots}" if snap.new_shots > 1 else "")))
        # A ship that left (landed, or missing FORGET_AFTER snapshots in a row) is forgotten: a ship with its name
        # later is a new one. One that drops out briefly (a failed listing) and returns hasn't launched.
        self._seen |= set(ships)
        for key in self._absent.update(self._seen, set(ships), snap.landed):
            self._seen.discard(key)
            self._told.pop(key, None)
        self._polled = True
        self._started = self._started or baseline
        return out


_LEAD = re.compile(r"^\s*(?:#{1,6}\s+|>\s*|[-*+]\s+|\d+[.)]\s+)")  # a heading, quote or list marker
_LINK = re.compile(r"\[([^\]]+)\]\([^)\s]*\)")
_CODE = re.compile(r"`([^`]+)`")
_STRONG = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1")
# A single * or _ only around a word, never inside one (snake_case, a*b, *.py) or with spaces inside (2 * 3).
_EM = re.compile(r"(?<![\w*])([*_])(?=[^\s*_])([^*_\n]*?[^\s*_])\1(?![\w*])")


def plain(text: str) -> str:
    """One line of Markdown as plain text, for the log: links, inline code, bold and italics keep their words, and a
    leading heading, quote or list marker goes. Anything that isn't clearly Markdown is left as it is."""
    text = _LEAD.sub("", text, count=1)
    text = _LINK.sub(r"\1", text)
    text = _CODE.sub(r"\1", text)
    text = _STRONG.sub(r"\2", text)
    text = _EM.sub(r"\2", text)
    return " ".join(text.split())


def _checkin(key: str, message: str | None) -> str:
    message = plain(message) if message else None
    if message is not None and not message.strip("*_`# "):  # only markup: nothing to say
        message = None
    return f"{key} checked in: {message}" if message else f"{key} checked in"


def log_rows(n: int) -> int:
    """The rows the log wants for n events: its title and one per event, up to its cap; none without events."""
    return 1 + min(n, LOG_CAP) if n else 0


def log_min_rows(n: int) -> int:
    """The fewest rows the log is shown in: its title and up to LOG_MIN events."""
    return 1 + min(n, LOG_MIN) if n else 0


def _still_blocked(ev: Event, snap: Snapshot | None) -> bool:
    return snap is not None and any(a.parent_id is None and a.ship == ev.ship and a.status == "blocked"
                                    and a.blocked_at == ev.episode for a in snap.agents)


def render_log(events: list[Event], snap: Snapshot | None, width: int, rows: int) -> Text:
    """The log in up to `rows` rows (its title included) and `width` cells: the newest events that fit, one row
    each. A blocked line is red while its ship is still blocked on the same question (`snap`)."""
    from agent_panel.band import title  # band imports this module's row counts
    width = max(width, 8)
    out = Text(no_wrap=True)
    out.append_text(title(TITLE, width))
    for ev in events[:max(rows - 1, 0)]:
        stamp = time.strftime("%H:%M", time.localtime(ev.at))
        mark = MARKS[ev.kind]
        live = ev.kind == "blocked" and _still_blocked(ev, snap)
        row = Text(no_wrap=True)
        row.append(stamp, style=TIME_STYLE)
        row.append(" ")
        row.append(mark, style=BLOCKED_STYLE if live else MARK_STYLES[ev.kind])
        row.append(" " * (MARK_W + 1 - cell_len(mark)))  # ⚓ and ⛵ take 2 cells: the text starts in one column
        room = width - row.cell_len
        row.append(cut(ev.line, max(room, 1)), style=BLOCKED_STYLE if live else "")
        row.truncate(width)
        out.append("\n")
        out.append_text(row)
    return out
