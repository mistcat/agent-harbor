"""Blocked episodes, per ship: the one place that decides when a ship's block began while the panel watched. The deep
cannon (sound.FleetCalls), the storm clouds' lightning (weather.Lightning) and the ship's log (shipslog.ShipsLog) each
run one. Pure: feed it snapshots. FirstReads, which it shares with checkins.CheckIns, says when an --also-repo ship's
own first Rex read lands."""

# Snapshots a ship may be missing before it counts as gone (FleetCalls forgets it, so its name, reused, is a new ship;
# its blocked episode ends). 20 at the panel's 0.5 s poll is 10 s: longer than a failed worktree listing hides a ship
# (until the next 5 s rescan).
FORGET_AFTER = 20


def has_rex(a) -> bool:
    """A ship's root carries a Rex read: some read lists it (its open flag or its Claude's state), or it is blocked
    (only Rex says that)."""
    return a.status == "blocked" or a.rex_state is not None or a.rex_open is not None


class FirstReads:
    """Each --also-repo is read in its own main checkout, apart from the fleet's read (snap.rex_age is the panel's own
    repo's), so its first read can land later. An --also-repo ship on screen, with no Rex read, before the fleet's
    baseline waits for its own: the snapshot where it first carries one is that ship's baseline, once. What it shows
    then was there before the panel looked, like what the fleet's baseline shows. A ship first seen after the fleet's
    baseline has joined: what it shows is news, whenever its read lands. (A bare ship, one with no transcript, only
    appears once a read lists it, so it never waits: one listed by its repo's late first read counts as joined.)"""

    def __init__(self):
        self._seen: set[str] = set()  # --also-repo ships seen
        self._waiting: set[str] = set()  # those still waiting for their own first Rex read
        self._missing: dict[str, int] = {}

    def update(self, ships: dict, started: bool, landed=()) -> set[str]:
        """The ships whose own first Rex read is in this snapshot. `ships`: ship key -> root; `started`: the caller's
        fleet baseline was seen before this snapshot."""
        first = set()
        for key, a in ships.items():
            if not a.other_repo:
                continue
            self._missing.pop(key, None)
            if key not in self._seen and not started and not has_rex(a):
                self._waiting.add(key)
            self._seen.add(key)
            if key in self._waiting and has_rex(a):
                self._waiting.discard(key)
                first.add(key)
        for key in self._seen - set(ships):
            self._missing[key] = self._missing.get(key, 0) + 1
            if self._missing[key] >= FORGET_AFTER or key in landed:
                self._seen.discard(key)
                self._waiting.discard(key)
                del self._missing[key]
        return first


class BlockedEpisodes:
    """A blocked episode is one time a ship's Claude reported it's blocked: its Rex record's updated_at (the root's
    `blocked_at`), per ship (its key: `Agent.ship`, "" for the flagship). The same updated_at read again is the same
    episode, a new one (even with the same question) is a new episode, and a snapshot showing the ship not blocked
    ends it. A ship missing from a snapshot (a failed worktree listing) keeps its episode, so it is the same one when
    the ship is back, until the ship has been gone FORGET_AFTER snapshots in a row or landed.

    The baseline is the first snapshot that carries a Rex read (snap.rex_age set; it lands after the panel's first
    snapshot): every episode on screen then is quiet, so a panel opening on a fleet already blocked doesn't call it
    new. An --also-repo ship's own first read is its baseline too (FirstReads). A failed Rex read doesn't end or
    restart one: RexStatus keeps the last good read for up to STALE_S. `quiet` holds the episodes that began with the
    last snapshot without being new (a baseline's)."""

    def __init__(self):
        self.known: dict[str, str | None] = {}  # each ship's current episode: its blocked_at
        self.quiet: dict[str, str] = {}  # the episodes the last snapshot began quietly: ship key -> root agent's id
        self._missing: dict[str, int] = {}  # ships with an episode, absent from the latest snapshots: how many in a row
        self._started = False  # the baseline has been seen
        self._reads = FirstReads()

    def update(self, snap) -> dict[str, str]:
        """The episodes that began with this snapshot: ship key -> its root agent's id."""
        ships = {a.ship: a for a in snap.agents if a.parent_id is None}
        baseline = not self._started and getattr(snap, "rex_age", None) is not None
        first = self._reads.update(ships, self._started, snap.landed)
        new, self.quiet = {}, {}
        for key, a in ships.items():
            self._missing.pop(key, None)
            if a.status != "blocked":
                self.known.pop(key, None)
                continue
            if key not in self.known or self.known[key] != a.blocked_at:
                if self._started and key not in first:
                    new[key] = a.id
                else:
                    self.quiet[key] = a.id
            self.known[key] = a.blocked_at
        for key in [k for k in self.known if k not in ships]:
            self._missing[key] = self._missing.get(key, 0) + 1
            if self._missing[key] >= FORGET_AFTER or key in snap.landed:
                del self.known[key], self._missing[key]
        self._started = self._started or baseline
        return new
