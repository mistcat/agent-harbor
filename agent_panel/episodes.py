"""Blocked episodes, per ship: the one place that decides when a ship's block began while the panel watched. The app
runs one (inside fleetevents.FleetEvents) and hands its result to thunder (sound.FleetCalls), the storm clouds'
lightning (weather.Lightning) and the ship's log (shipslog.ShipsLog). Pure: feed it snapshots. Also here, shared with
checkins.CheckIns: FirstReads (when an --also-repo ship's own first Rex read lands) and Absence (when a ship missing
from snapshots counts as gone)."""

# Snapshots a ship may be missing before it counts as gone (its name, reused, is a new ship; its blocked episode
# ends). 20 at the panel's 0.5 s poll is 10 s: longer than a failed worktree listing hides a ship (until the next 5 s
# rescan).
FORGET_AFTER = 20


def has_rex(a) -> bool:
    """A ship's root carries a Rex read: some read lists it (its open flag or its Claude's state), or it is blocked
    (only Rex says that)."""
    return a.status == "blocked" or a.rex_state is not None or a.rex_open is not None


class Absence:
    """Ships missing from snapshots: one that dropped out briefly (a failed worktree listing) is the same ship when it
    returns; one gone FORGET_AFTER snapshots in a row, or landed, is gone (a ship with its name later is a new one)."""

    def __init__(self):
        self._missing: dict[str, int] = {}

    def update(self, tracked, present, landed=()) -> set[str]:
        """The `tracked` keys gone with this snapshot, whose ships are `present`."""
        gone = set()
        for key in set(tracked) - set(present):
            self._missing[key] = self._missing.get(key, 0) + 1
            if self._missing[key] >= FORGET_AFTER or key in landed:
                gone.add(key)
        self._missing = {k: n for k, n in self._missing.items() if k in tracked and k not in present and k not in gone}
        return gone


class FirstReads:
    """Each --also-repo is read in its own main checkout, apart from the fleet's read (snap.rex_age is the panel's own
    repo's), so its first read can land later. An --also-repo ship on screen, with no Rex read, before the fleet's
    baseline waits for its own: the snapshot where it first carries one is that ship's baseline, once. What Rex shows
    then (blocked, done) was there before the panel looked, like what the fleet's baseline shows; its transcript
    is no part of that read. A ship first seen after the fleet's baseline has joined: what it shows is news, whenever
    its read lands. (A bare ship, one with no transcript, only appears once a read lists it, so it never waits: one
    listed by its repo's late first read counts as joined.)"""

    def __init__(self):
        self._seen: set[str] = set()  # --also-repo ships seen
        self._waiting: set[str] = set()  # those still waiting for their own first Rex read
        self._absent = Absence()

    def update(self, ships: dict, started: bool, landed=()) -> set[str]:
        """The ships whose own first Rex read is in this snapshot. `ships`: ship key -> root; `started`: the fleet's
        baseline was seen before this snapshot."""
        first = set()
        mine = {k: a for k, a in ships.items() if a.other_repo}
        for key, a in mine.items():
            if key not in self._seen and not started and not has_rex(a):
                self._waiting.add(key)
            self._seen.add(key)
            if key in self._waiting and has_rex(a):
                self._waiting.discard(key)
                first.add(key)
        for key in self._absent.update(self._seen, set(mine), landed):
            self._seen.discard(key)
            self._waiting.discard(key)
        return first


class BlockedEpisodes:
    """A blocked episode is one time a ship's Claude reported it's blocked: its Rex record's updated_at (the root's
    `blocked_at`), per ship (its key: `Agent.ship`, "" for the flagship). The same updated_at read again is the same
    episode, a new one (even with the same question) is a new episode, and a snapshot showing the ship not blocked
    ends it. The same updated_at back after such a snapshot (a gap in the Rex read: a new report always has a new
    one) resumes that episode, never a new one. A record without updated_at counts once per block. A ship missing from
    a snapshot (a failed worktree listing) keeps its episode, so it is the same one when the ship is back, until the
    ship has been gone FORGET_AFTER snapshots in a row or landed.

    The baseline is the first snapshot that carries a Rex read (snap.rex_age set; it lands after the panel's first
    snapshot): every episode on screen then is quiet, so a panel opening on a fleet already blocked doesn't call it
    new. An --also-repo ship's own first read is its baseline too (FirstReads). A failed Rex read doesn't end or
    restart one: RexStatus keeps the last good read for up to STALE_S. After each update, `quiet` holds the episodes
    that began without being new (a baseline's) and `resumed` those back after a gap: ship key -> root agent's id."""

    def __init__(self):
        self.known: dict[str, str | None] = {}  # each ship's current episode: its blocked_at
        self.quiet: dict[str, str] = {}
        self.resumed: dict[str, str] = {}
        self._past: dict[str, str] = {}  # each ship's last ended episode with an updated_at
        self._absent = Absence()
        self._reads = FirstReads()  # its own, unless the caller passes `first`
        self._started = False  # the baseline has been seen

    def update(self, snap, first: set[str] | None = None) -> dict[str, str]:
        """The episodes that began with this snapshot: ship key -> its root agent's id. `first`: the ships whose own
        first Rex read is in it (FirstReads), when the caller works that out once for all its detectors."""
        ships = {a.ship: a for a in snap.agents if a.parent_id is None}
        baseline = not self._started and getattr(snap, "rex_age", None) is not None
        if first is None:
            first = self._reads.update(ships, self._started, snap.landed)
        new, self.quiet, self.resumed = {}, {}, {}
        for key, a in ships.items():
            if a.status != "blocked":
                if self.known.get(key) is not None:
                    self._past[key] = self.known[key]
                self.known.pop(key, None)
                continue
            if key not in self.known or self.known[key] != a.blocked_at:
                if a.blocked_at is not None and self._past.get(key) == a.blocked_at:
                    self.resumed[key] = a.id
                elif self._started and key not in first:
                    new[key] = a.id
                else:
                    self.quiet[key] = a.id
            self.known[key] = a.blocked_at
        for key in self._absent.update(set(self.known) | set(self._past), set(ships), snap.landed):
            self.known.pop(key, None)
            self._past.pop(key, None)
        self._started = self._started or baseline
        return new
