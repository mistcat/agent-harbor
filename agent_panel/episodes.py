"""Blocked episodes, per ship: the one place that decides when a ship's block began while the panel watched. The app
runs one (inside fleetevents.FleetEvents) and hands its result to thunder (sound.FleetCalls), the storm clouds'
lightning (weather.Lightning) and the ship's log (shipslog.ShipsLog). Pure: feed it snapshots. Also here, shared with
checkins.CheckIns: FirstReads (when an --also-repo ship's own first Rex read lands) and Absence (when a ship missing
from snapshots counts as gone)."""

# Snapshots a ship may be missing before it counts as gone (its name, reused, is a new ship; its blocked episode
# ends). 20 at the panel's 0.5 s poll is 10 s: longer than a failed worktree listing hides a ship (until the next 5 s
# rescan).
FORGET_AFTER = 20
# Snapshots after the fleet's baseline in which an --also-repo's own first read may still land (FirstReads). Each repo
# is read every 2 s, so 20 (10 s) leaves it several tries.
FIRST_READ_WAIT = 20


def has_rex(a) -> bool:
    """A ship's root carries a Rex read: some read lists it (its open flag or its Claude's state), or it is blocked
    (only Rex says that)."""
    return a.status == "blocked" or a.rex_state is not None or a.rex_open is not None


def roots(snap) -> dict:
    """Each ship's root in a snapshot, by ship key ("" for the flagship)."""
    return {a.ship: a for a in snap.agents if a.parent_id is None}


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
    repo's), so its first read can land later. Until FIRST_READ_WAIT snapshots after the fleet's baseline, an
    --also-repo ship's own first read is a baseline for that ship, once: what Rex shows of it then (blocked, done) was
    there before the panel looked. That is the first snapshot in which it carries a Rex read, for a ship on screen
    without one, or the snapshot it first appears in, for a bare ship (no transcript: only a read shows it). After that
    window every ship is through its first read: what Rex shows is news, for a ship its repo's read never listed and
    for a new worktree alike. (So a new --also-repo worktree already blocked in the window's first seconds is quiet.)"""

    def __init__(self):
        self._seen: set[str] = set()  # --also-repo ships seen
        self._waiting: set[str] = set()  # those still waiting for their own first Rex read
        self._absent = Absence()
        self._after = 0  # snapshots since the fleet's baseline

    def update(self, ships: dict, started: bool, landed=()) -> set[str]:
        """The ships whose own first Rex read is in this snapshot. `ships`: ship key -> root; `started`: the fleet's
        baseline was seen before this snapshot."""
        self._after += started
        open_ = self._after <= FIRST_READ_WAIT
        if not open_:
            self._waiting.clear()
        first = set()
        mine = {k: a for k, a in ships.items() if a.other_repo}
        for key, a in mine.items():
            if key not in self._seen and open_:
                if not has_rex(a):
                    self._waiting.add(key)
                elif started:
                    first.add(key)  # a bare ship, shown by its repo's late first read
            self._seen.add(key)
            if key in self._waiting and has_rex(a):
                self._waiting.discard(key)
                first.add(key)
        for key in self._absent.update(self._seen, set(mine), landed):
            self._seen.discard(key)
            self._waiting.discard(key)
        return first


BEGAN, RESUMED, ENDED = "began", "resumed", "ended"


class EpisodeRule:
    """The one rule for "a ship's Claude is blocked", shared by the panel (BlockedEpisodes) and the inbox follower's
    block feed (blockfeed.BlockFeed), so the two never disagree. An episode is one time Claude reported it's blocked:
    its Rex record's updated_at (`blocked_at`). Per ship key, `see` takes what one read shows of the ship:
    - blocked, with the updated_at already known: the same episode (None);
    - blocked with another updated_at: a new episode (BEGAN), unless it is the one the ship was in before a gap
      (RESUMED);
    - not blocked, as Rex read it (`read`): the episode is over (ENDED);
    - not blocked for want of a Rex read (`read` false): a gap; the episode may come back.
    A ship missing from a read is not seen at all: `forget` drops its episode only once it has been missing
    FORGET_AFTER reads in a row, or has landed. A record without updated_at (None) counts once per block. `known` maps
    each ship key in an episode to its blocked_at; a caller may preload it (the feed, from its markers)."""

    def __init__(self):
        self.known: dict[str, str | None] = {}
        self._gap: dict[str, str] = {}  # an episode its ship is out of only for want of a read: its blocked_at
        self._absent = Absence()

    def see(self, key: str, blocked: bool, blocked_at: str | None = None, read: bool = True) -> str | None:
        if not blocked:
            ended = key in self.known
            if self.known.get(key) is not None and not read:
                self._gap[key] = self.known[key]  # no read for it: it may be back
            elif read:
                self._gap.pop(key, None)  # a read shows it unblocked: that episode is over
            self.known.pop(key, None)
            return ENDED if ended and read else None
        verdict = None
        if key not in self.known or self.known[key] != blocked_at:
            verdict = RESUMED if blocked_at is not None and self._gap.get(key) == blocked_at else BEGAN
        self._gap.pop(key, None)
        self.known[key] = blocked_at
        return verdict

    def drop(self, key: str) -> None:
        """Forget `key`'s episode now (its report couldn't be written: the next read sees it as new again)."""
        self.known.pop(key, None)
        self._gap.pop(key, None)

    def forget(self, present, landed=()) -> set[str]:
        """After a read listing the ship keys `present`: the keys whose episode is dropped because their ship has
        been missing FORGET_AFTER reads in a row, or landed."""
        gone = self._absent.update(set(self.known) | set(self._gap), set(present), landed)
        for key in gone:
            self.drop(key)
        return gone


class BlockedEpisodes:
    """A blocked episode is one time a ship's Claude reported it's blocked: its Rex record's updated_at (the root's
    `blocked_at`), per ship (its key: `Agent.ship`, "" for the flagship). The same updated_at read again is the same
    episode, a new one (even with the same question) is a new episode, and a snapshot showing the ship not blocked
    ends it. The same updated_at back after snapshots that only lacked a Rex read for the ship (a gap: RexStatus's
    kept read went stale) or missed it resumes that episode, never a new one; once a read showed it unblocked (Rex
    stated something else), it is a new one. A record without updated_at counts once per block. A ship missing from a
    snapshot (a failed worktree listing) keeps its episode, so it is the same one when the ship is back, until the
    ship has been gone FORGET_AFTER snapshots in a row or landed.

    The baseline: nothing is new until the fleet's baseline has been seen (`started`: the first snapshot that carries
    a Rex read, snap.rex_age set) before this snapshot, so a panel opening on a fleet already blocked doesn't call it
    new; nor is an --also-repo ship's at its own first read (`first`: FirstReads). Used alone (a test's), it keeps its
    own baseline. After each update, `quiet` holds the episodes that began without being new (a baseline's) and
    `resumed` those back after a gap: ship key -> root agent's id."""

    def __init__(self):
        self.rule = EpisodeRule()
        self.quiet: dict[str, str] = {}
        self.resumed: dict[str, str] = {}
        self._started = False  # used alone: the baseline has been seen

    @property
    def known(self) -> dict[str, str | None]:
        """Each ship's current episode: its blocked_at."""
        return self.rule.known

    def update(self, snap, ships: dict | None = None, started: bool | None = None,
               first=frozenset()) -> dict[str, str]:
        """The episodes that began with this snapshot: ship key -> its root agent's id. `ships` (roots(snap)),
        `started` and `first` are FleetEvents', worked out once for all its detectors."""
        ships = roots(snap) if ships is None else ships
        if started is None:
            started = self._started
            self._started = self._started or getattr(snap, "rex_age", None) is not None
        new, self.quiet, self.resumed = {}, {}, {}
        for key, a in ships.items():
            verdict = self.rule.see(key, a.status == "blocked", a.blocked_at, read=has_rex(a))
            if verdict == RESUMED:
                self.resumed[key] = a.id
            elif verdict == BEGAN:
                if started and key not in first:
                    new[key] = a.id
                else:
                    self.quiet[key] = a.id
        self.rule.forget(set(ships), snap.landed)
        return new
