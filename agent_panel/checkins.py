"""Check-ins, per ship: the one place that decides when another ship's turn ended while the panel watched. The app
runs one (inside fleetevents.FleetEvents) and hands its result to the cannon (sound.FleetCalls) and the ship's log
(shipslog.ShipsLog, whose check-ins launch the gulls), so the cannon, the log line and the gull always agree. Pure:
feed it snapshots."""
from dataclasses import dataclass

from agent_panel.episodes import Absence
from agent_panel.session import _epoch

# A Rex `done` stamped up to this long after the turn end the last check-in told of is that turn's: the Stop hook
# writes it a moment after the transcript's last entry, and the panel may have seen that entry first.
DONE_GRACE_S = 5.0


@dataclass
class _Turn:
    ended: bool = False  # the transcript's turn is over
    rex: str | None = None  # Rex's state for its Claude
    armed: bool = True  # a turn is under way: its end is still to be told
    checked: bool = False  # this turn has checked in
    checked_at: float | None = None  # when the panel told its last check-in (the caller's `now`)
    turn_end: float | None = None  # a check-in the transcript told: its turn's last entry
    done_seen: str | None = None  # the updated_at of the last Rex `done` record told or absorbed


class CheckIns:
    """A check-in is a ship's turn ending: its transcript's turn end, or Rex's `done` for its Claude, whichever comes
    first (Rex alone for a ship whose transcript lags or that has none). One turn checks in once. A new turn (the
    transcript reopens, or Rex says working while the transcript shows no ended turn) arms the next one.

    Rex is read every 2 s, so its `done` can arrive after the transcript showed that turn's end and even the next
    prompt. A `done` record already seen, written before the panel told the last check-in, or stamped within
    DONE_GRACE_S of that check-in's turn end (the transcript's last entry), is that old turn's: it is absorbed, and
    the turn now under way stays armed.

    Ships: every root with a ship key that isn't the controller (the flagship's turn end is sound.Attention's). The
    baseline: what the first snapshot shows, and what the first one with a Rex read (snap.rex_age set) shows, is not
    news; nor is what Rex shows of an --also-repo ship at its own first Rex read (`first`: episodes.FirstReads),
    though a turn end its transcript shows then still checks in. A ship that joins later with its turn ended checks
    in. A ship missing from a snapshot keeps its turn, until it has been gone FORGET_AFTER snapshots in a row or
    landed: a ship with its name later is a new one. Every snapshot counts, a controller's or not: one that isn't (a
    failed listing) starts nothing over. Feed each snapshot once."""

    def __init__(self):
        self._ships: dict[str, _Turn] = {}
        self._absent = Absence()
        self._polled = False  # a first snapshot has been seen
        self._started = False  # the baseline (the first snapshot with a Rex read) has been seen
        self.caught_up: dict[str, str] = {}  # the last snapshot: ships whose check-in (Rex's) now has its text

    def update(self, snap, now: float | None, first: set[str] = frozenset()) -> dict[str, str | None]:
        """The ships that checked in with this snapshot, taken at `now` (epoch seconds, None if unknown): ship key ->
        the first line of the message its turn ended with (None when Rex told it before the transcript did)."""
        self.caught_up = {}
        baseline = not self._started and snap.rex_age is not None
        quiet = not self._polled or baseline  # what is on screen from the start is not news
        ships = {a.ship: a for a in snap.agents if a.parent_id is None and a.ship and not a.controller}
        out: dict[str, str | None] = {}
        for key, a in ships.items():
            st = self._ships.setdefault(key, _Turn())
            ended = a.turn_ended and a.has_transcript
            done = a.rex_state == "done"
            if quiet:
                st.armed = not (ended or done)
                st.done_seen = a.rex_since if done else st.done_seen
            else:
                if key in first:  # its own first Rex read: what Rex says was there before; the transcript is news
                    st.rex = a.rex_state
                    st.done_seen = a.rex_since if done else st.done_seen
                # A new turn: the transcript reopens it, or Rex says working while the transcript shows no ended
                # turn (Rex is read less often, so a late `working` can follow the transcript's turn end).
                if (st.ended and not ended) or (a.rex_state == "working" and st.rex != "working" and not ended):
                    st.armed, st.checked = True, False
                rose = ended and not st.ended
                if done and st.rex != "done":
                    since = _epoch(a.rex_since)
                    old = a.rex_since is not None and (
                        a.rex_since == st.done_seen or since is not None and (
                            st.checked_at is not None and since <= st.checked_at
                            or st.turn_end is not None and since <= st.turn_end + DONE_GRACE_S))
                    rose = rose or not old
                    st.done_seen = a.rex_since if a.rex_since is not None else st.done_seen
                if rose and st.armed:
                    st.armed, st.checked, st.checked_at = False, True, now
                    st.turn_end = _epoch(a.last_entry_at) if ended else None  # Rex's own: done_seen
                    out[key] = a.last_message if ended else None
                elif ended and not st.ended and st.checked and a.last_message:
                    self.caught_up[key] = a.last_message  # the transcript caught up with Rex
            st.ended, st.rex = ended, a.rex_state
        for key in self._absent.update(set(self._ships), set(ships), snap.landed):
            del self._ships[key]
        self._polled = True
        self._started = self._started or baseline
        return out
