"""Check-ins, per ship: the one place that decides when another ship's turn ended while the panel watched. The cannon
(sound.FleetCalls) and the ship's log (shipslog.ShipsLog, whose check-ins launch the gulls) each run one, so the
cannon, the log line and the gull always agree. Pure: feed it snapshots and the time."""
from dataclasses import dataclass

from agent_panel.episodes import FORGET_AFTER, FirstReads
from agent_panel.session import _epoch


@dataclass
class _Turn:
    ended: bool = False  # the transcript's turn is over
    rex: str | None = None  # Rex's state for its Claude
    armed: bool = True  # a turn is under way: its end is still to be told
    checked: bool = False  # this turn has checked in
    checked_at: float | None = None  # when its last check-in was told
    done_seen: str | None = None  # the updated_at of the last Rex `done` record told or absorbed


class CheckIns:
    """A check-in is a ship's turn ending: its transcript's turn end, or Rex's `done` for its Claude, whichever comes
    first (Rex alone for a ship whose transcript lags or that has none). One turn checks in once. A new turn (the
    transcript reopens, or Rex says working while the transcript shows no ended turn) arms the next one.

    Rex is read every 2 s, so its `done` can arrive after the transcript showed that turn's end and even the next
    prompt. A `done` record written before the last check-in (or one already seen) is that old turn's: it is
    absorbed, and the turn now under way stays armed.

    Ships: every root with a ship key that isn't the controller (the flagship's turn end is sound.Attention's). The
    baseline: what the first snapshot shows, and what the first one with a Rex read (snap.rex_age set) shows, is not
    news; nor is what an --also-repo ship shows at its own first Rex read (episodes.FirstReads). A ship that joins
    later with its turn ended checks in. A ship missing from a snapshot keeps its turn, until it has been gone
    FORGET_AFTER snapshots in a row or landed: a ship with its name later is a new one. A replayed snapshot (the same
    one again: a failed poll) is no news. A snapshot that isn't a controller's starts it over."""

    def __init__(self):
        self._ships: dict[str, _Turn] = {}
        self._missing: dict[str, int] = {}
        self._reads = FirstReads()
        self._polled = False  # a first snapshot has been seen
        self._started = False  # the baseline (the first snapshot with a Rex read) has been seen
        self._last = None
        self.caught_up: dict[str, str] = {}  # the last snapshot: ships whose check-in (Rex's) now has its text

    def update(self, snap, now: float) -> dict[str, str | None]:
        """The ships that checked in with this snapshot, taken at `now` (epoch seconds): ship key -> the first line
        of the message its turn ended with (None when Rex told it before the transcript did)."""
        self.caught_up = {}
        if not snap.controller:
            self.__init__()
            return {}
        if snap is self._last:
            return {}
        self._last = snap
        baseline = not self._started and snap.rex_age is not None
        quiet = not self._polled or baseline  # what is on screen from the start is not news
        ships = {a.ship: a for a in snap.agents if a.parent_id is None and a.ship and not a.controller}
        first = self._reads.update(ships, self._started, snap.landed)
        out: dict[str, str | None] = {}
        for key, a in ships.items():
            st = self._ships.setdefault(key, _Turn())
            ended = a.turn_ended and a.has_transcript
            done = a.rex_state == "done"
            if quiet or key in first:
                st.armed = not (ended or done)
                st.done_seen = a.rex_since if done else st.done_seen
            else:
                # A new turn: the transcript reopens it, or Rex says working while the transcript shows no ended
                # turn (Rex is read less often, so a late `working` can follow the transcript's turn end).
                if (st.ended and not ended) or (a.rex_state == "working" and st.rex != "working" and not ended):
                    st.armed, st.checked = True, False
                rose = ended and not st.ended
                if done and st.rex != "done":
                    since = _epoch(a.rex_since)
                    old = a.rex_since is not None and (a.rex_since == st.done_seen or since is not None
                                                       and st.checked_at is not None and since <= st.checked_at)
                    rose = rose or not old
                    st.done_seen = a.rex_since if a.rex_since is not None else st.done_seen
                if rose and st.armed:
                    st.armed, st.checked, st.checked_at = False, True, now
                    out[key] = a.last_message if ended else None
                elif ended and not st.ended and st.checked and a.last_message:
                    self.caught_up[key] = a.last_message  # the transcript caught up with Rex
            st.ended, st.rex = ended, a.rex_state
        self._forget(set(ships), set(snap.landed))
        self._polled = True
        self._started = self._started or baseline
        return out

    def _forget(self, present: set, landed: set) -> None:
        for key in set(self._ships) - present:
            self._missing[key] = self._missing.get(key, 0) + 1
        for key in present:
            self._missing.pop(key, None)
        gone = {k for k, n in self._missing.items() if n >= FORGET_AFTER} | (landed - present)
        for key in gone:
            self._missing.pop(key, None)
            self._ships.pop(key, None)
