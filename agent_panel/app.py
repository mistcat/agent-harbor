import time
from dataclasses import dataclass
from pathlib import Path

from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Static

from agent_panel.band import (MIN_HARBOR_ROWS, render_your_turn, your_turn_items, your_turn_min_rows,
                              your_turn_rows)
from agent_panel.fleetevents import FleetEvents
from agent_panel.shipslog import ShipsLog, log_min_rows, log_rows, render_log
from agent_panel.labels import ship_labels
from agent_panel.upnext import (available, budget, coal_cue, render_up_next, roots, source_cue, stale_off_list,
                                unstarted, up_next_lines)

from agent_panel.effects import FLASH_FRAMES, Shot, advance, fire
from agent_panel.gulls import Flock
from agent_panel.harbor import render_harbor
from agent_panel.pennants import Hoists, ranks_from, trusted
from agent_panel.lanes import labelled
from agent_panel.lighthouse import Beam, Light, reserve_for
from agent_panel.weather import Lightning, Weather
from agent_panel.sailing import KEEP_DONE_S, Boat, flagship_boat, layout, retire, step
from agent_panel.model import Agent
from agent_panel.fleet import Fleet
from agent_panel.session import Snapshot, Watcher
from agent_panel.sound import Attention, Boomer, FleetCalls, LoudClock
from agent_panel.rexstatus import REX_LATE_S, STALE_S
from agent_panel.rexstream import DORMANT, ENDED, HERE
from agent_panel.tree import cut, fmt_age, render_tree, table_rows

POLL_S = 0.5
TREE_MAX_FRAC = 0.6
SIDE_BY_SIDE_W = 90  # the band's Your turn and ship's log sit side by side from this width; below it they stack


def fps_for(agents: list[Agent]) -> float:
    return 10 if any(a.status == "running" for a in agents) else 2


def lighthouse(snap: Snapshot | None, turn: int) -> Light | None:
    """The harbor's lighthouse for this snapshot: there exactly when the snapshot carries the header's inbox mark
    (Snapshot.inbox_watching is not None, which only a controller's panel reads), lit when the mark says watching,
    its beam dimmer on a fallback detector (statefiles.DIM_DETECTORS; the header names every detector in its hint).
    `turn`: how far the beam has turned, in tenths of a second (the panel's lighthouse.Beam); it never asks for a
    faster tick."""
    if snap is None or snap.inbox_watching is None:
        return None
    return Light(snap.inbox_watching is True, snap.inbox_detector, turn)


def tree_max_lines(height: int) -> int | None:
    """The tree's share of a pane `height` rows tall; None (no limit) before layout, while the size is still 0."""
    return int(height * TREE_MAX_FRAC) if height > 0 else None


def rex_stale(snap: Snapshot) -> bool:
    """The last good Rex read no longer decides state (older than Snapshot.rex_fresh_s, else REX_LATE_S) but still
    stands in (up to STALE_S): the header's "rex stale", and the harbor's fog. Older, or none, is "no rex": no fog."""
    age = snap.rex_age
    late = snap.rex_fresh_s if snap.rex_fresh_s is not None else REX_LATE_S
    return age is not None and late < age <= STALE_S


def local_hour() -> int:
    """The local clock's hour, for the harbor's sun or moon: the one place the panel reads it."""
    return time.localtime().tm_hour


def rex_mark(snap: Snapshot) -> str:
    """The header's Rex health: stale once the last good read no longer decides state (rex_stale), "no rex" when
    one is expected and missing."""
    age = snap.rex_age
    if rex_stale(snap):
        return f" · rex stale {fmt_age(age)}"
    if snap.rex_expected and (age is None or age > STALE_S):
        return " · no rex"
    return ""


def inbox_mark(snap: Snapshot, short: bool = False, hint: bool = False) -> Text:
    """The header's inbox follower mark (Snapshot.inbox_watching): empty when the snapshot has none. `short` leaves
    out the words after the dot; `hint` adds which detector a watching follower's last block check used
    (Snapshot.inbox_detector: `(stream)`, `(poll)`, `(once)`, `(bash)` or `(waiting)`), when it names one."""
    if snap.inbox_watching is None:
        return Text("")
    t = Text(" · inbox ")
    t.append("●" if snap.inbox_watching else "○", style="green" if snap.inbox_watching else "red")
    if not short:
        t.append(" watching" if snap.inbox_watching else " not watching", style="dim" if snap.inbox_watching else "red")
        if hint and snap.inbox_watching and snap.inbox_detector:
            t.append(f" ({snap.inbox_detector})", style="dim")
    return t


@dataclass(frozen=True)
class HeaderParts:
    """The header's left parts, each its bare text ("" when absent): the panel's name, the session id, the repo,
    `N ships` and `K done`."""
    name: str = "agent-panel"
    sid: str = ""
    repo: str = ""
    ships: str = ""
    done: str = ""


SEP = " · "
CUE_STYLE = "yellow"


def _line(left: list[str], marks: Text) -> Text:
    """The left parts joined by ` · `, then the marks (each starts with its own separator); a line that starts with a
    mark drops that separator."""
    if left:
        return Text(SEP.join(left)) + marks
    out = marks.copy()
    lead = len(SEP) if out.plain.startswith(SEP) else 1 if out.plain.startswith(" ") else 0
    return out[lead:]


def fit_header(parts: HeaderParts, snap: Snapshot, width: int, cues: tuple[str, ...] = ()) -> Text:
    """The header in `width` cells (0: unknown, the full form): the left parts, then the Rex mark, the inbox mark and
    `cues` (an unrecognised transcript format, then the coal cue, then a stale source), each a warning. The inbox
    mark's detector hint shows only in the fullest form: it is the first thing to go. Whole parts drop in the user's
    order (fleet queue seam 3, decision 10): the session id, `K done`, `N ships`, the word `agent-panel`; then the healthy inbox mark
    shortens to `inbox ●`; the repo name is cut with `…`, then goes; then the healthy mark is the dot alone. Warnings
    never drop: when they alone don't fit, `inbox ○ not watching` shortens to `inbox ○`, then `○`, and the rest is
    cut at the right."""
    rex = Text(rex_mark(snap))
    tail = Text("")
    for cue in cues:
        if cue:
            tail.append(SEP)
            tail.append(cue, style=CUE_STYLE)
    full, short = inbox_mark(snap), inbox_mark(snap, short=True)
    healthy = snap.inbox_watching is True
    dot = Text(" ") + short[len(short) - 1:] if short else Text("")
    sid, done, ships = ([parts.sid] if parts.sid else []), ([parts.done] if parts.done else []), (
        [parts.ships] if parts.ships else [])
    repo = [parts.repo] if parts.repo else []
    name = [parts.name] if parts.name else []
    shortened = short if healthy else full
    marks_full, marks_short = rex + full + tail, rex + shortened + tail
    hinted = rex + inbox_mark(snap, hint=True) + tail
    forms = [(name + sid + repo + ships + done, hinted), (name + sid + repo + ships + done, marks_full),
             (name + repo + ships + done, marks_full),
             (name + repo + ships, marks_full), (name + repo, marks_full), (repo, marks_full), (repo, marks_short)]
    if width <= 0:
        return _line(forms[0][0], forms[0][1])
    for left, marks in forms:
        line = _line(left, marks)
        if line.cell_len <= width:
            return line
    room = width - (marks_short.cell_len if marks_short.plain else 0)
    if parts.repo and room >= 2:  # at least one character and the `…`
        return _line([cut(parts.repo, room)], marks_short)
    last = _line([], rex + (dot if healthy else full) + tail)
    if healthy and _line([], marks_short).cell_len <= width:
        return _line([], marks_short)
    if last.cell_len <= width:
        return last
    if healthy and (rex.plain or tail.plain):  # the healthy dot is decoration: it goes before a warning is cut
        last = _line([], rex + tail)
        if last.cell_len <= width:
            return last
    if not healthy and snap.inbox_watching is False:  # the warnings alone don't fit: `inbox ○`, then `○`
        for mark in (short, Text(SEP) + short[len(short) - 1:]):
            last = _line([], rex + mark + tail)
            if last.cell_len <= width:
                return last
    if not last.plain and parts.repo:  # no marks at all: the repo, cut
        last = Text(parts.repo)
    last = last.copy()
    last.truncate(max(width, 1), overflow="ellipsis")
    return last


class AgentPanelApp(App):
    CSS = """
    #header { height: 1; background: $boost; color: $text; padding: 0 1; }
    #tree { height: auto; max-height: 60%; overflow-y: auto; }
    #harbor { height: 1fr; }
    #band { height: auto; display: none; }
    #upnext { height: auto; display: none; }
    #band-row { height: auto; }
    #yourturn { width: 1fr; height: auto; }
    #log { width: 1fr; height: auto; display: none; }
    """

    def __init__(self, watcher: Watcher | Fleet | None, waiting_dir: Path, boomer: Boomer | None = None, captain: bool = True,
                 keep_done: float = KEEP_DONE_S, attention: Boomer | None = None, pinned: str | None = None,
                 ahoy: Boomer | None = None, thunder: Boomer | None = None):
        super().__init__()
        self.pinned = pinned
        self.loud = LoudClock()  # the gap between loud calls: thunder marks it, the attention call waits on it
        self.attention = Attention(clock=self.loud)
        self.attention_player = attention if attention is not None else Boomer(False)  # the deep cannon
        self.fleet_calls = FleetCalls()
        self.fleet_events = FleetEvents()  # check-ins and blocked episodes, once a poll: for the sounds, log and sky
        self.ahoy_player = ahoy if ahoy is not None else Boomer(False)
        self.thunder_player = thunder if thunder is not None else Boomer(False)  # blocked ships
        self.keep_done = keep_done
        self.captain = captain
        self.boomer = boomer if boomer is not None else Boomer(True)
        self.shots: list[Shot] = []
        self.flash = 0
        self.lightning = Lightning()  # the storm clouds' lightning, on every panel (an agent's too)
        self._lit: frozenset[str] = frozenset()  # the clouds lit this frame
        self.watcher = watcher
        self.waiting_dir = waiting_dir
        self.snapshot: Snapshot | None = None
        self.frame = 0
        self.boats: dict[str, Boat] = {}
        self._fps = 2.0
        self._dt = 0.0
        self._timer = None
        self._last_tick = time.monotonic()
        self._shown: dict[str, Text] = {}  # last content per widget, so unchanged frames cost nothing
        self._turn = None  # Your turn's items from the last poll (a controller's panel), else None
        self.ships_log = ShipsLog()  # the band's right half: fed each fresh snapshot
        self.flock = Flock()  # the gulls: one from each ship the log sees check in, to the flagship's mast
        self.hoists = Hoists()  # the rank pennants running up, as ships come into Up next's top three
        self.beam = Beam()  # the lighthouse's turn: moved on by the ticks only, never by a poll's paint

    def compose(self) -> ComposeResult:
        yield Static("agent-panel", id="header")
        yield Static("", id="tree")
        # Up next, full width directly above the band (a controller's panel, once the queue has been read).
        yield Static("", id="upnext")
        # The band (a controller's panel only): Your turn and the ship's log, side by side from SIDE_BY_SIDE_W
        # columns, stacked below that. The log stays hidden until it has an event, and Your turn takes the width.
        with Vertical(id="band"):
            with Horizontal(id="band-row"):
                yield Static("", id="yourturn")
                yield Static("", id="log")
        yield Static("", id="harbor")

    def on_mount(self) -> None:
        self._timer = self.set_interval(1 / self._fps, self.tick)  # first: a poll that finds it unset starts one
        self.poll()
        self.set_interval(POLL_S, self.poll)

    def on_unmount(self) -> None:
        """The panel is closing: stop its Rex event stream child (RexLive), if it has one."""
        stop = getattr(getattr(self.watcher, "rex", None), "stop", None)
        if callable(stop):
            try:
                stop()
            except Exception:
                pass

    def poll(self) -> None:
        if not self.home():
            return
        fresh = False
        try:
            self.snapshot = self.watcher.poll() if self.watcher else None
            fresh = True
        except Exception:  # a transcript shape we didn't expect: keep the last view, retry next tick
            pass
        # The poll's one look at the fleet's check-ins and blocks (a kept view replayed: none new).
        wall = time.time()
        events = self.fleet_events.update(self.snapshot, wall) if self.snapshot is not None else None
        if fresh and self.snapshot is not None:  # a kept view is no news for the log
            self.flock.checkin(e.ship for e in self.ships_log.update(self.snapshot, wall, events)
                               if e.kind == "checkin")
        # Your turn's items, worked out once a poll rather than on every frame (their ages move by the second).
        snap = self.snapshot
        now = time.time()
        self._turn = (your_turn_items(snap, now, stale_off_list(snap.queue, snap.agents, now))
                      if snap is not None and snap.controller else None)
        self.paint()  # first, so the main boat exists to fire from (and this poll's gulls take off)
        if self.snapshot and self.snapshot.new_shots:
            self.fire_shots(self.snapshot.new_shots)
        if self.snapshot:
            self.play_calls(self.snapshot, time.monotonic(), events)
            self.lightning.update(time.monotonic(), events)
        self.set_fps(10 if self.shots or self.flash or self.flock.busy() or self.hoists.busy(self.frame)
                     or self.lightning.busy(time.monotonic(), 1 / self._fps)
                     else fps_for(self.snapshot.agents) if self.snapshot else 2)

    def home(self) -> bool:
        """Whether this poll goes ahead (def-13). The panel's own Rex session closed: dormant, it neither polls nor
        draws (Fleet.home_state stops the stream child and checks now and then for an undo) until the session comes
        back, and it exits once Rex holds it longer than it ever does."""
        state = self.watcher.home_state() if isinstance(self.watcher, Fleet) else HERE
        if state == ENDED:
            self.exit()  # on_unmount stops the stream child
            return False
        if state == DORMANT:
            if self._timer is not None:
                self._timer.stop()
                self._timer = None
            return False
        if self._timer is None and self.is_running:
            self._timer = self.set_interval(1 / self._fps, self.tick)
        return True

    def set_fps(self, fps: float) -> None:
        if fps != self._fps and self._timer is not None:
            self._fps = fps
            self._timer.stop()
            self._timer = self.set_interval(1 / fps, self.tick)

    def fire_shots(self, n: int) -> None:
        """One shot per new advisor call, one boom in total (the Boomer rate-limits anyway)."""
        main = flagship_boat(self.boats)
        if main:
            self.shots += [fire(main, i) for i in range(n)]
            self.flash = FLASH_FRAMES
        self.boomer.boom(time.monotonic())

    def play_calls(self, snap, now: float, events) -> None:
        """This snapshot's sounds, all at one moment: the attention call, then the fleet's (play_fleet)."""
        if self.attention.update(snap, now):
            self.attention_player.boom(now)
        self.play_fleet(self.fleet_calls.update(snap, events), now)

    def play_fleet(self, calls: set[str], now: float) -> None:
        """A controller's fleet sounds (spec decision 6): blocked -> thunder, check-in -> cannon, landed -> ahoy.
        Thunder never waits on the deep cannon: it rings with the ship's first lightning flash, whatever that just
        did, and is answered on that one try. Its own short gap keeps a burst of blocks to one clap (the rest are
        dropped; the lightning still marks each ship). A thunder marks the LoudClock, so a pending attention call waits out
        its gap and sounds afterwards; it is never dropped."""
        if "blocked" in calls:
            if self.thunder_player.boom(now):
                self.loud.mark(now)
            self.fleet_calls.blocked_rang()
        if "checkin" in calls:
            self.boomer.boom(now)
        if "landed" in calls:
            self.ahoy_player.boom(now)

    def tick(self) -> None:
        now = time.monotonic()
        self._dt, self._last_tick = now - self._last_tick, now
        self.frame += 1
        self.beam.tick(self._fps)
        self.shots = advance(self.shots)
        self.flock.age()  # here only: paint also runs from poll
        self._lit = self.lightning.frame(now)
        self.paint()
        self.flash = max(self.flash - 1, 0)
        if self.lightning.busy(now, 1 / self._fps):
            self.set_fps(10)  # a flash under way or due by the next tick: full speed; the next poll sets the pace
        self._dt = 0.0

    def paint(self) -> None:
        if not self.query("#tree"):  # a timer can fire before compose finishes or during shutdown
            return
        snap = self.snapshot
        header = self.query_one("#header", Static)
        tree = self.query_one("#tree", Static)
        if snap is None:
            self._show(header, Text(f"agent-panel · {self.waiting_dir.name}"))
            wait = (f" no session {self.pinned} for {self.waiting_dir} (check --session and --config-dir)" if self.pinned
                    else f" waiting for a Claude session in {self.waiting_dir}")
            self._show(tree, Text(wait, style="dim"))
            self.query_one("#harbor", Static).display = False
            self.query_one("#band").display = False
            self.query_one("#upnext", Static).display = False
            self.flock.clear()  # no harbor: its gulls go, never to show up long after their news
            return
        agents, retired = retire(snap.agents, time.time(), self.keep_done)
        ships = len({a.ship for a in agents})
        # No session id yet: a ship Rex lists before its transcript.
        parts = HeaderParts(sid=snap.session_id[:8], repo=self.waiting_dir.name,
                            ships=f"{ships} ships" if ships > 1 else "", done=f"{retired} done" if retired else "")
        width = tree.size.width or self.size.width
        now = time.time()
        height = self.size.height
        cap = tree_max_lines(height)
        items = self._turn if snap.controller else None
        if items and cap is not None:
            # The harbor's rows, then the band's minimum, come before the table's second lines: the table's cap
            # leaves them room, so second lines (never rows) give way in the one render. When the rows alone leave
            # no room for the harbor, it hides anyway and only the band's minimum is kept. An empty Your turn never
            # costs them.
            minimum = your_turn_min_rows(len(items))
            both = height - 1 - MIN_HARBOR_ROWS - minimum
            cap = min(cap, max(both if table_rows(agents) <= both else height - 1 - minimum, 1))
        elif cap is not None and table_rows(agents) <= height - 1 - MIN_HARBOR_ROWS:
            # No items (an empty Your turn, or an agent's panel): the harbor's rows still come before the table's
            # second lines, whenever the rows alone leave it room. Only the rows themselves can hide it.
            cap = min(cap, height - 1 - MIN_HARBOR_ROWS)
        rendered = render_tree(agents, width, self.frame, snap.advisor_model, now=now, max_lines=cap)
        # The table's rows on screen: its lines, up to the CSS cap (TREE_MAX_FRAC of the pane). Worked out once for
        # the band and the harbor.
        tree_h = min(rendered.plain.count("\n") + 1, int(height * TREE_MAX_FRAC))
        band = upnext = 0
        view = None
        if items is not None:
            events = self.ships_log.newest()
            side = self.size.width >= SIDE_BY_SIDE_W
            view = snap.queue
            ships, idle = (roots(agents), available(agents)) if view is not None else ([], 0)
            # Up next's rows: its title and its lines (0 without a queue read: no Up next).
            want = up_next_lines(view, ships, self.size.width, idle) + 1 if view is not None else 0
            band, turn, log, upnext = budget(height, tree_h, your_turn_rows(len(items)), your_turn_min_rows(len(items)),
                                             not items, log_rows(len(events)), log_min_rows(len(events)), side, want)
            if band:
                self.paint_band(items, band, turn, log, events, side, snap.todo is not None, snap.todo_stale)
            if upnext:
                self.paint_up_next(view, ships, upnext, now, ship_labels(agents), idle)
        self.query_one("#band").display = band > 0
        self.query_one("#upnext", Static).display = upnext > 0
        # The coal and stale-source cues only while Up next is hidden: shown, its nudge and title say the same.
        cues = (coal_cue(view, idle), source_cue(view)) if view is not None and not upnext else ()
        # A transcript the panel can't read (Claude Code changed its fields): always, first, or the fleet looks frozen.
        cues = (next((a.format_cue for a in agents if a.format_cue), None),) + cues
        self._show(header, fit_header(parts, snap, header.size.width, cues))
        self._show(tree, rendered)
        coal = unstarted(view) if view is not None and not view.unread else None
        # The ships on Up next's top items fly a rank pennant (a controller's panel only: view is None elsewhere).
        self.paint_harbor(agents, tree_h, band + upnext, coal, ranks_from(view, agents), trusted(view))

    def paint_up_next(self, view, ships: list[Agent], rows: int, now: float, names: dict[str, str], idle: int) -> None:
        """Up next in `rows` rows, its title included, the pane's full width."""
        widget = self.query_one("#upnext", Static)
        widget.styles.height = rows
        self._show(widget, render_up_next(view, ships, self.size.width, rows - 1, now, names, idle, self.frame))

    def paint_band(self, items, rows: int, turn_rows: int, log_rows_: int, events, side: bool, read: bool,
                   stale: bool = False) -> None:
        """The band in `rows` rows: Your turn in `turn_rows`, the ship's log in `log_rows_` (0: hidden, and Your
        turn takes the full width). `side`: side by side, Your turn on the left, with a column between them; else the
        log stacks below Your turn. Both widths are worked out here, never read back from the widgets."""
        width = self.size.width
        turn, log = self.query_one("#yourturn", Static), self.query_one("#log", Static)
        self.query_one("#band").styles.height = rows
        self.query_one("#band-row").styles.layout = "horizontal" if side else "vertical"
        log.display = log_rows_ > 0
        if not log_rows_:
            turn_w, log_w = width, 0
        elif side:
            log_w = (width - 1) // 2  # its text; the column before it is the gap
            turn_w = width - 1 - log_w
        else:
            turn_w = log_w = width
        turn.styles.width = turn_w
        turn.styles.height = turn_rows if log_rows_ and not side else "auto"
        self._show(turn, render_your_turn(items, turn_w, turn_rows, read, stale))
        if log_rows_:
            gap = 1 if side else 0
            log.styles.width = log_w + gap
            log.styles.height = log_rows_
            log.styles.padding = (0, 0, 0, gap)
            self._show(log, render_log(events, self.snapshot, log_w, log_rows_))

    def paint_harbor(self, agents: list[Agent], tree_h: int, band: int = 0, coal: int | None = None,
                     ranks=None, good: bool = False) -> None:
        """The harbor in the rows below the header, the table (`tree_h` rows on screen), Up next and the band (`band`
        counts both). `coal`: the queue's unstarted items, for the coal pile (None: no queue read). `ranks`: the
        boats that show an Up next rank (pennants.ranks_from); none by default. `good`: they come from a trusted read
        of the queue (pennants.trusted), the only kind that can start a hoist."""
        harbor = self.query_one("#harbor", Static)
        rows = self.size.height - 1 - tree_h - band
        harbor.display = rows >= MIN_HARBOR_ROWS
        if not harbor.display:
            self.flock.clear()  # gulls and check-ins no one could see: none of them shows up later
            return
        width = self.size.width
        lab = labelled(agents, width, rows)
        light = lighthouse(self.snapshot, self.beam.tenths)
        reserve = reserve_for(agents, width, rows, lab) if light is not None else None  # its strip
        self.boats, _ = layout(agents, width, rows, self.boats, reserve)
        step(self.boats, agents, self._dt, width, reserve)
        self.hoists.update(ranks, self.frame, good)  # a ship new to the top three, or at a new rank: its pennant runs
        # After the boats move: launched from, and perched by, the masts as this frame draws them.
        self.flock.repoint(agents, self.boats, width, rows, lab, self.frame, self.captain)
        snap = self.snapshot
        weather = Weather(hour=local_hour(), fog=snap is not None and rex_stale(snap), lit=self._lit)
        self._show(harbor, render_harbor(agents, self.boats, width, rows, self.frame, self.shots, self.flash > 0,
                                         self.captain, coal, weather=weather, gulls=self.flock.gulls, lab=lab,
                                         ranks=ranks, hoists=self.hoists, lighthouse=light))

    def _show(self, widget: Static, text: Text) -> None:
        if self._shown.get(widget.id) != text:
            self._shown[widget.id] = text
            widget.update(text)
