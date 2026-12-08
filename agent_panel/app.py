import time
from pathlib import Path

from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Static

from agent_panel.band import (MIN_HARBOR_ROWS, band_rows, render_your_turn, your_turn_items, your_turn_min_rows,
                              your_turn_rows)

from agent_panel.effects import FLASH_FRAMES, Shot, advance, fire
from agent_panel.harbor import KEEP_DONE_S, Boat, flagship_boat, layout, render_harbor, retire, step
from agent_panel.model import Agent
from agent_panel.fleet import Fleet
from agent_panel.session import Snapshot, Watcher
from agent_panel.sound import Attention, Boomer, FleetCalls
from agent_panel.rexstatus import REX_LATE_S, STALE_S
from agent_panel.tree import fmt_age, render_tree, table_rows

POLL_S = 0.5
TREE_MAX_FRAC = 0.6


def fps_for(agents: list[Agent]) -> float:
    return 10 if any(a.status == "running" for a in agents) else 2


def tree_max_lines(height: int) -> int | None:
    """The tree's share of a pane `height` rows tall; None (no limit) before layout, while the size is still 0."""
    return int(height * TREE_MAX_FRAC) if height > 0 else None


def rex_mark(snap: Snapshot) -> str:
    """The header's Rex health: stale once the last good read no longer decides state (Snapshot.rex_fresh_s, else
    REX_LATE_S), "no rex" when one is expected and missing."""
    age = snap.rex_age
    late = snap.rex_fresh_s if snap.rex_fresh_s is not None else REX_LATE_S
    if age is not None and late < age <= STALE_S:
        return f" · rex stale {fmt_age(age)}"
    if snap.rex_expected and (age is None or age > STALE_S):
        return " · no rex"
    return ""


def inbox_mark(snap: Snapshot, short: bool = False) -> Text:
    """The header's inbox follower mark (Snapshot.inbox_watching): empty when the snapshot has none. `short` leaves
    out the words after the dot."""
    if snap.inbox_watching is None:
        return Text("")
    t = Text(" · inbox ")
    t.append("●" if snap.inbox_watching else "○", style="green" if snap.inbox_watching else "red")
    if not short:
        t.append(" watching" if snap.inbox_watching else " not watching", style="dim" if snap.inbox_watching else "red")
    return t


def fit_header(left: Text, snap: Snapshot, width: int) -> Text:
    """The header in `width` cells (0: unknown): the left part, then the Rex mark, then the inbox mark. Warnings never
    drop before decoration, so when it doesn't fit the left part is cut first (`…`); when the marks alone don't fit
    beside at least that `…`, the inbox mark shortens to `inbox ●`, then to the dot, then goes. A Rex warning is cut
    last."""
    rex = Text(rex_mark(snap))
    full, short = inbox_mark(snap), inbox_mark(snap, short=True)
    dot = Text(" ") + short[len(short) - 1:] if short else Text("")
    if not rex and not full:  # no marks: the header as it always was
        return left
    if width <= 0 or left.cell_len + rex.cell_len + full.cell_len <= width:
        return left + rex + full
    for marks in (rex + full, rex + short, rex + dot, *([rex] if rex and full else [])):
        room = width - marks.cell_len
        if room >= 1:  # Rich won't truncate to nothing, so the left part keeps at least its `…`
            if left.cell_len > room:
                left = left.copy()
                left.truncate(room, overflow="ellipsis")
            return left + marks
    # Too narrow for the left part at all: the Rex warning alone (cut if it must be), else the dot alone.
    if rex:
        out = rex[len(" · "):]
        out.truncate(width, overflow="ellipsis")
        return out
    return dot[1:]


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
                 ahoy: Boomer | None = None):
        super().__init__()
        self.pinned = pinned
        self.attention = Attention()
        self.attention_player = attention if attention is not None else Boomer(False)  # the deep cannon
        self.fleet_calls = FleetCalls()
        self.ahoy_player = ahoy if ahoy is not None else Boomer(False)
        self.keep_done = keep_done
        self.captain = captain
        self.boomer = boomer if boomer is not None else Boomer(True)
        self.shots: list[Shot] = []
        self.flash = 0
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

    def compose(self) -> ComposeResult:
        yield Static("agent-panel", id="header")
        yield Static("", id="tree")
        # Up next's place, full width directly above the band: hidden and empty until the queue build fills it.
        yield Static("", id="upnext")
        # The band (a controller's panel only): Your turn and the ship's log side by side. Build 1 fills Your turn
        # alone; the log's half stays hidden and empty.
        with Vertical(id="band"):
            with Horizontal(id="band-row"):
                yield Static("", id="yourturn")
                yield Static("", id="log")
        yield Static("", id="harbor")

    def on_mount(self) -> None:
        self.poll()
        self.set_interval(POLL_S, self.poll)
        self._timer = self.set_interval(1 / self._fps, self.tick)

    def poll(self) -> None:
        try:
            self.snapshot = self.watcher.poll() if self.watcher else None
        except Exception:  # a transcript shape we didn't expect: keep the last view, retry next tick
            pass
        # Your turn's items, worked out once a poll rather than on every frame (their ages move by the second).
        snap = self.snapshot
        self._turn = your_turn_items(snap, time.time()) if snap is not None and snap.controller else None
        self.paint()  # first, so the main boat exists to fire from
        if self.snapshot and self.snapshot.new_shots:
            self.fire_shots(self.snapshot.new_shots)
        if self.snapshot and self.attention.update(self.snapshot, time.monotonic()):
            self.attention_player.boom(time.monotonic())
        if self.snapshot:
            self.play_fleet(self.fleet_calls.update(self.snapshot))
        self.set_fps(10 if self.shots or self.flash else fps_for(self.snapshot.agents) if self.snapshot else 2)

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

    def play_fleet(self, calls: set[str]) -> None:
        """A controller's fleet sounds (spec decision 6): blocked -> deep cannon, check-in -> cannon, landed -> ahoy.
        A blocked call the deep cannon's gap holds back is asked for again next poll, and one that sounds makes
        the attention call wait out the gap too, so neither drops the other."""
        now = time.monotonic()
        if "blocked" in calls and self.attention_player.boom(now):
            self.fleet_calls.blocked_rang()
            self.attention.rang(now)
        if "checkin" in calls:
            self.boomer.boom(now)
        if "landed" in calls:
            self.ahoy_player.boom(now)

    def tick(self) -> None:
        now = time.monotonic()
        self._dt, self._last_tick = now - self._last_tick, now
        self.frame += 1
        self.shots = advance(self.shots)
        self.paint()
        self.flash = max(self.flash - 1, 0)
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
            return
        agents, retired = retire(snap.agents, time.time(), self.keep_done)
        ships = len({a.ship for a in agents})
        fleet = f" · {ships} ships" if ships > 1 else ""
        done = f" · {retired} done" if retired else ""
        sid = f" · {snap.session_id[:8]}" if snap.session_id else ""  # none yet: a ship Rex lists before its transcript
        self._show(header, fit_header(Text(f"agent-panel{sid} · {self.waiting_dir.name}{fleet}{done}"), snap,
                                      header.size.width))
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
        rendered = render_tree(agents, width, self.frame, snap.advisor_model, now=now, max_lines=cap)
        # The table's rows on screen: its lines, up to the CSS cap (TREE_MAX_FRAC of the pane). Worked out once for
        # the band and the harbor.
        tree_h = min(rendered.plain.count("\n") + 1, int(height * TREE_MAX_FRAC))
        band = 0
        if items is not None:
            band = band_rows(height, tree_h, your_turn_rows(len(items)), your_turn_min_rows(len(items)),
                             empty=not items)
            if band:
                self.paint_band(items, band, snap.todo is not None, snap.todo_stale)
        self.query_one("#band").display = band > 0
        self._show(tree, rendered)
        self.paint_harbor(agents, tree_h, band)

    def paint_band(self, items, rows: int, read: bool, stale: bool = False) -> None:
        """The band in `rows` rows. Its log half stays hidden in this build, so Your turn takes the full width (the
        side-by-side and stacking rule arrives with the log)."""
        self.query_one("#band").styles.height = rows
        self._show(self.query_one("#yourturn", Static), render_your_turn(items, self.size.width, rows, read, stale))

    def paint_harbor(self, agents: list[Agent], tree_h: int, band: int = 0) -> None:
        """The harbor in the rows below the header, the table (`tree_h` rows on screen) and the band."""
        harbor = self.query_one("#harbor", Static)
        rows = self.size.height - 1 - tree_h - band
        harbor.display = rows >= MIN_HARBOR_ROWS
        if not harbor.display:
            return
        width = self.size.width
        self.boats, _ = layout(agents, width, rows, self.boats)
        step(self.boats, agents, self._dt, width)
        self._show(harbor, render_harbor(agents, self.boats, width, rows, self.frame, self.shots, self.flash > 0, self.captain))

    def _show(self, widget: Static, text: Text) -> None:
        if self._shown.get(widget.id) != text:
            self._shown[widget.id] = text
            widget.update(text)
