"""Blocked episodes, per ship: the one place that decides when a ship's block began while the panel watched. The deep
cannon (sound.FleetCalls) and the storm clouds' lightning (weather.Lightning) each run one. Pure: feed it snapshots."""

# Snapshots a ship may be missing before it counts as gone (FleetCalls forgets it, so its name, reused, is a new ship;
# its blocked episode ends). 20 at the panel's 0.5 s poll is 10 s: longer than a failed worktree listing hides a ship
# (until the next 5 s rescan).
FORGET_AFTER = 20


class BlockedEpisodes:
    """A blocked episode is one time a ship's Claude reported it's blocked: its Rex record's updated_at (the root's
    `blocked_at`), per ship (its key: `Agent.ship`, "" for the flagship). The same updated_at read again is the same
    episode, a new one (even with the same question) is a new episode, and a snapshot showing the ship not blocked
    ends it. A ship missing from a snapshot (a failed worktree listing) keeps its episode, so it is the same one when
    the ship is back, until the ship has been gone FORGET_AFTER snapshots in a row or landed.

    The baseline is the first snapshot that carries a Rex read (snap.rex_age set; it lands after the panel's first
    snapshot): every episode on screen then is quiet, so a panel opening on a fleet already blocked doesn't call it
    new. A failed Rex read doesn't end or restart one: RexStatus keeps the last good read for up to STALE_S."""

    def __init__(self):
        self.known: dict[str, str | None] = {}  # each ship's current episode: its blocked_at
        self._missing: dict[str, int] = {}  # ships with an episode, absent from the latest snapshots: how many in a row
        self._started = False  # the baseline has been seen

    def update(self, snap) -> dict[str, str]:
        """The episodes that began with this snapshot: ship key -> its root agent's id."""
        ships = {a.ship: a for a in snap.agents if a.parent_id is None}
        baseline = not self._started and getattr(snap, "rex_age", None) is not None
        new = {}
        for key, a in ships.items():
            self._missing.pop(key, None)
            if a.status != "blocked":
                self.known.pop(key, None)
                continue
            if self._started and (key not in self.known or self.known[key] != a.blocked_at):
                new[key] = a.id
            self.known[key] = a.blocked_at
        for key in [k for k in self.known if k not in ships]:
            self._missing[key] = self._missing.get(key, 0) + 1
            if self._missing[key] >= FORGET_AFTER or key in snap.landed:
                del self.known[key], self._missing[key]
        self._started = self._started or baseline
        return new
