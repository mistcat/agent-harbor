"""The fleet's events, worked out once per snapshot: which ships checked in (checkins.CheckIns) and which blocked
episodes began (episodes.BlockedEpisodes), with one baseline for both (episodes.FirstReads for an --also-repo ship's
own first read). The app owns one FleetEvents, feeds it each poll's snapshot, and hands the one result to the cannon
and thunder (sound.FleetCalls), the ship's log (shipslog.ShipsLog, whose check-ins launch the gulls) and the
lightning (weather.Lightning), so they never disagree. Pure: feed it snapshots."""
from dataclasses import dataclass, field

from agent_panel.checkins import CheckIns
from agent_panel.episodes import BlockedEpisodes, FirstReads


@dataclass(frozen=True)
class Events:
    """One snapshot's events. A replayed snapshot (the same one again: a failed poll) has none, only `known`."""
    checkins: dict = field(default_factory=dict)  # ship key -> its turn's first line (None: Rex told it first)
    caught_up: dict = field(default_factory=dict)  # ship key -> the text of a check-in Rex told before the transcript
    began: dict = field(default_factory=dict)  # new blocked episodes: ship key -> root agent's id
    quiet: dict = field(default_factory=dict)  # episodes on screen at a baseline, not new: ship key -> root id
    resumed: dict = field(default_factory=dict)  # episodes back after a gap in the Rex read: ship key -> root id
    known: dict = field(default_factory=dict)  # every current episode: ship key -> its blocked_at


class FleetEvents:
    """Every snapshot counts, a controller's or not (an agent's panel has lightning too; a controller's that reads
    one snapshot as not a controller's, a failed listing, starts nothing over). Its consumers decide what they do
    with a snapshot that isn't a controller's."""

    def __init__(self):
        self._reads = FirstReads()
        self._checkins = CheckIns()
        self._episodes = BlockedEpisodes()
        self._started = False
        self._last = None
        self._known: dict = {}

    def update(self, snap, now: float | None = None) -> Events:
        """This snapshot's events, taken at `now` (epoch seconds; None if unknown: check-ins then compare Rex's
        times with the transcript's only)."""
        if snap is self._last:
            return Events(known=self._known)
        self._last = snap
        ships = {a.ship: a for a in snap.agents if a.parent_id is None}
        first = self._reads.update(ships, self._started, snap.landed)
        self._started = self._started or snap.rex_age is not None
        checkins = self._checkins.update(snap, now, first)
        began = self._episodes.update(snap, first)
        self._known = dict(self._episodes.known)
        return Events(checkins, dict(self._checkins.caught_up), began, dict(self._episodes.quiet),
                      dict(self._episodes.resumed), self._known)
