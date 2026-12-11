"""The fleet's events, worked out once per snapshot: which ships joined, which checked in (checkins.CheckIns) and which
blocked episodes began (episodes.BlockedEpisodes), with one root map and one baseline for all of them
(episodes.FirstReads for an --also-repo ship's own first read). The app owns one FleetEvents, feeds it each poll's
snapshot, and hands the one result to the cannon and thunder (sound.FleetCalls), the ship's log (shipslog.ShipsLog,
whose check-ins launch the gulls) and the lightning (weather.Lightning), so they never disagree. Pure: feed it
snapshots."""
from dataclasses import dataclass, field

from agent_panel.checkins import CheckIns
from agent_panel.episodes import FORGET_AFTER, Absence, BlockedEpisodes, FirstReads, roots

# Non-controller snapshots in a row whose news is held for the next controller one. A failed listing is one or two;
# an agent's panel never has a controller snapshot, so what it held is dropped.
HOLD_MAX = FORGET_AFTER


@dataclass(frozen=True)
class News:
    """What a controller's panel tells of (the cannon, thunder, the log, the gulls), by ship key: its root as seen
    with that news, or for `checkins` (the first line of its turn's message, None if Rex told it first) and
    `caught_up` (the text of a check-in Rex told before the transcript) a (text, root) pair."""
    joined: dict = field(default_factory=dict)  # ships that joined after the baseline (the log's "launched")
    checkins: dict = field(default_factory=dict)
    caught_up: dict = field(default_factory=dict)
    began: dict = field(default_factory=dict)  # new blocked episodes: thunder
    quiet: dict = field(default_factory=dict)  # episodes already on screen at a baseline: listed, not new

    def __bool__(self) -> bool:
        return any((self.joined, self.checkins, self.caught_up, self.began, self.quiet))

    def then(self, later: "News") -> "News":
        """This news followed by `later`'s."""
        return News(*({**getattr(self, f), **getattr(later, f)} for f in News.__dataclass_fields__))


@dataclass(frozen=True)
class Events:
    """One snapshot's events. `roots` (ship key -> root) and `known` (ship key -> its blocked episode's updated_at)
    describe the snapshot; `began` and `resumed` are its blocked episodes for the sky (ship key -> root id), on any
    panel; `news` is a controller's: empty on a snapshot that isn't a controller's, and on one that is, its own news
    after any held from the non-controller snapshots just before it. A replayed snapshot (the same one again: a
    failed poll) has none of either."""
    roots: dict = field(default_factory=dict)
    known: dict = field(default_factory=dict)
    began: dict = field(default_factory=dict)
    resumed: dict = field(default_factory=dict)
    news: News = field(default_factory=News)

    @property
    def ships(self) -> dict:
        """The other ships' roots: keyed, and not the controller."""
        return {k: a for k, a in self.roots.items() if k and not a.controller}


class FleetEvents:
    """Every snapshot counts, a controller's or not: an agent's panel has lightning too, and a controller's that reads
    one snapshot as not a controller's (a failed listing) starts nothing over and loses nothing, since its news waits
    (up to HOLD_MAX snapshots) for the next controller snapshot. The baseline: the first snapshot, and the first one
    with a Rex read (snap.rex_age set), are quiet: no ship joins, no turn checks in; no episode is new until after the
    latter."""

    def __init__(self):
        self._reads = FirstReads()
        self._checkins = CheckIns()
        self._episodes = BlockedEpisodes()
        self._seen: set[str] = set()  # ships seen: one that drops out briefly and returns hasn't joined
        self._absent = Absence()
        self._polled = False  # a first snapshot has been seen
        self._started = False  # the baseline (the first snapshot with a Rex read) has been seen
        self._held = News()
        self._held_for = 0
        self._last = None
        self._now = Events()

    def update(self, snap, now: float | None = None) -> Events:
        """This snapshot's events, taken at `now` (epoch seconds; None if unknown: check-ins then compare Rex's
        times with the transcript's only)."""
        if snap is self._last:
            return Events(self._now.roots, self._now.known)
        self._last = snap
        every = roots(snap)
        ships = {k: a for k, a in every.items() if k and not a.controller}
        baseline = not self._started and snap.rex_age is not None
        quiet = not self._polled or baseline
        first = self._reads.update(every, self._started, snap.landed)
        checkins = self._checkins.update(ships, snap.landed, now, quiet, first)
        began = self._episodes.update(snap, every, self._started, first)
        joined = {k: a for k, a in ships.items() if k not in self._seen and not quiet and k not in first}
        self._seen |= set(ships)
        self._seen -= self._absent.update(self._seen, set(ships), snap.landed)
        self._polled, self._started = True, self._started or baseline

        def at(keys):
            return {k: every[k] for k in keys}
        news = News(joined, {k: (m, every[k]) for k, m in checkins.items()},
                    {k: (m, every[k]) for k, m in self._checkins.caught_up.items()},
                    at(began), at(self._episodes.quiet))
        if snap.controller:
            news, self._held, self._held_for = self._held.then(news), News(), 0
        else:
            self._held_for += 1
            self._held = self._held.then(news) if self._held_for <= HOLD_MAX else News()
            news = News()
        self._now = Events(every, dict(self._episodes.known), began, dict(self._episodes.resumed), news)
        return self._now
