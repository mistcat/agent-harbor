"""The panel's sounds. Playing a bundled WAV is the one side effect besides drawing.

Every panel booms the cannon for its flagship's advisor calls and the deep cannon when its flagship's turn ends
and it waits on the user (Attention). A controller's panel (its flagship in the main checkout) also plays the
fleet's sounds (spec decision 6, see FleetCalls): thunder when any ship turns blocked, the controller included
(it sounds like the ship's storm cloud, weather.py), the cannon when another ship checks in, and "Ahoy, matey"
when an agent's merged work lands."""
import shutil
import subprocess
from pathlib import Path

from agent_panel.episodes import FORGET_AFTER, BlockedEpisodes  # FORGET_AFTER: shipslog reads it here

ASSETS = Path(__file__).parent / "assets"
WAV = ASSETS / "cannon.wav"
ATTENTION_WAV = ASSETS / "attention.wav"  # a deeper cannon with a longer tail
THUNDER_WAV = ASSETS / "thunder.wav"  # a high crack and a rolling rumble (scripts/make_thunder.py)
AHOY_WAV = ASSETS / "ahoy.wav"  # a gravelly "Ah-hoy ... may-tee" in the Daniel voice (scripts/make_ahoy.sh)
CANNON_GAP_S = 2.0  # the cannon (advisor shots and check-ins) never repeats sooner than this
ATTENTION_GAP_S = 30.0  # the attention call waits this long after the last loud call (its own ring or a thunder)
THUNDER_GAP_S = 4.0  # about one clap: thunders never stack (a burst of blocks plays one; the lightning marks each
# ship). Thunder never waits on the deep cannon: it rings with its ship's first lightning flash, whatever that just did
AHOY_GAP_S = 10.0  # "Ahoy, matey" never repeats sooner than this
SETTLE_S = 6.0  # the call waits this long with nothing running, so a controller about to resume stays quiet


class Boomer:
    """Plays `wav` with `player` (or runs `player *args`), at most once per min_gap_s. Missing player or file: silent."""

    def __init__(self, enabled: bool, min_gap_s: float = 2.0, player: str = "afplay", wav: Path = WAV,
                 args: list[str] | None = None):
        self.enabled = enabled
        self.min_gap_s = min_gap_s
        self.player = player
        self.wav = wav
        self.args = args
        self._last: float | None = None
        self._procs: list[subprocess.Popen] = []

    def boom(self, now: float) -> bool:
        if not self.enabled or self.args is None and not self.wav.exists():
            return False
        if self._last is not None and now - self._last < self.min_gap_s:
            return False
        exe = shutil.which(self.player)
        if exe is None:
            return False
        self._procs = [p for p in self._procs if p.poll() is None]  # reap finished players
        try:
            argv = [exe, *self.args] if self.args is not None else [exe, str(self.wav)]
            self._procs.append(subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        except OSError:
            return False
        self._last = now
        return True


def players(enabled: bool, player: str = "afplay") -> dict[str, Boomer]:
    """The panel's four sounds, each with its own gap so a burst plays once: "cannon", "deep", "thunder" and "ahoy".
    The deep cannon's gap is the attention call's; the link to thunder is the app's LoudClock, not the players'.
    --no-sound (enabled=False) silences them all."""
    return {"cannon": Boomer(enabled, CANNON_GAP_S, player, WAV),
            "deep": Boomer(enabled, ATTENTION_GAP_S, player, ATTENTION_WAV),
            "thunder": Boomer(enabled, THUNDER_GAP_S, player, THUNDER_WAV),
            "ahoy": Boomer(enabled, AHOY_GAP_S, player, AHOY_WAV)}


class LoudClock:
    """When the last loud call sounded: the attention call's own ring, or a blocked ship's thunder. The one place
    the gap between them lives. The attention call (Attention) marks it and waits out `gap_s` from it, so a ring
    pending behind a thunder is delayed, never cleared and then refused. Thunder marks it and never waits on it."""

    def __init__(self, gap_s: float = ATTENTION_GAP_S):
        self.gap_s = gap_s
        self.last: float | None = None

    def mark(self, now: float) -> None:
        self.last = now

    def holds(self, now: float) -> bool:
        return self.last is not None and now - self.last < self.gap_s


def waiting_on_user(snap) -> bool:
    """The flagship's turn has ended and nothing else runs, no subagent and no other worktree's session:
    the controller waits on the user, not on its fleet. A controller ship that only keeps watch (a Monitor on the
    inbox) doesn't count: it waits on the fleet itself, so the flagship agent's call isn't held for it."""
    return snap.turn_ended and not any(a.status == "running" and not a.flagship and not (a.watching and a.controller)
                                       for a in snap.agents)


class Attention:
    """Rings at most once per ended turn of the flagship. Pure: feed it snapshots and the time.

    Only the flagship's own `turn_ended` going False -> True (a new end_turn) arms the call. Subagents and
    other worktrees' sessions never arm it; while one runs it only holds a pending ring, because those
    statuses are quiet-time guesses. The ring sounds once nothing else has run for SETTLE_S, and a new turn
    starting first cancels it. The gap on `clock` (from its own last ring or a thunder) delays a pending ring; it
    never drops one."""

    def __init__(self, min_gap_s: float = ATTENTION_GAP_S, settle_s: float = SETTLE_S, clock: LoudClock | None = None):
        self.clock = clock if clock is not None else LoudClock(min_gap_s)
        self.settle_s = settle_s
        self._session: str | None = None
        self._ended = False
        self._pending = False
        self._quiet_since: float | None = None

    def update(self, snap, now: float) -> bool:
        if snap.session_id != self._session:  # a first poll, or a switch: an already idle session stays quiet
            self._session, self._ended, self._pending = snap.session_id, snap.turn_ended, False
            return False
        if snap.turn_ended and not self._ended:
            self._pending, self._quiet_since = True, None
        elif not snap.turn_ended:
            self._pending = False
        self._ended = snap.turn_ended
        if not self._pending:
            return False
        if not waiting_on_user(snap):
            self._quiet_since = None
            return False
        if self._quiet_since is None:
            self._quiet_since = now
        if now - self._quiet_since < self.settle_s or self.clock.holds(now):
            return False
        self._pending = False
        self.clock.mark(now)
        return True




class FleetCalls:
    """What the fleet asks of a controller's panel, per snapshot: a set of "blocked" (any ship's Rex status turned
    blocked, the controller included: thunder), "checkin" (another ship's turn ended: the cannon) and "landed" (an agent's
    merged worktree went away: "Ahoy, matey"). Pure: feed it snapshots.

    A panel beside an agent (snap.controller False) gets nothing. The baseline is the first snapshot that carries a
    Rex read (snap.rex_age set; the read lands in the background, after the panel's first snapshot): every ship
    seen up to then, and every blocked episode it shows, is quiet, so a panel opening on a fleet already blocked or
    idle stays quiet. Until then a known ship's check-in still rings, so a panel without Rex keeps its cannon. A
    ship that joins after the baseline already blocked sounds thunder, and one that joins with its turn
    already ended checks in, once each. A ship that drops out of a snapshot and returns (a failed worktree listing,
    a stale Rex read) hasn't joined, unless it landed or stayed away FORGET_AFTER snapshots: then a ship with its
    name is a new one (a worktree name reused). Which blocked episodes began is episodes.BlockedEpisodes' to say
    (the same updated_at is the same episode, across a failed Rex read or a ship missing from a snapshot).
    "blocked" is asked for on every snapshot until `blocked_rang()` says it was answered, or until no unannounced
    episode is still blocked. The app answers on the first ask, whether thunder sounded or not: one held by
    thunder's own short gap (a burst of blocks) is dropped, not retried, and a muted or missing player is answered
    the same way rather than asked forever."""

    def __init__(self):
        self._ended: dict[str, bool] = {}
        self._episodes = BlockedEpisodes()
        self._unrung: set[str] = set()  # ships with a blocked episode thunder hasn't announced yet
        self._started = False  # the baseline (the first snapshot with a Rex read) has been seen
        self._seen: set[str] = set()  # every ship key seen so far: one that drops out and returns hasn't joined
        self._missing: dict[str, int] = {}  # seen ships absent from the latest snapshots: how many in a row

    def blocked_rang(self) -> None:
        self._unrung.clear()

    def update(self, snap) -> set[str]:
        if not snap.controller:
            self._ended, self._unrung, self._started, self._seen = {}, set(), False, set()
            self._episodes = BlockedEpisodes()
            self._missing = {}
            return set()
        out = {"landed"} if snap.landed else set()
        # Every ship's root, the flagship's (the controller's, key "") too: its blocked episodes ring like any
        # other ship's, while its turn end stays Attention's (no check-in for it).
        ships = {a.ship: a for a in snap.agents if a.parent_id is None}
        baseline = not self._started and getattr(snap, "rex_age", None) is not None
        self._unrung |= set(self._episodes.update(snap))
        for key, a in ships.items():
            joined = self._started and key not in self._seen  # first seen after the baseline, in either state
            if (key in self._ended or joined) and key and a.turn_ended and not self._ended.get(key, False):
                out.add("checkin")
            self._ended[key] = a.turn_ended
            if a.status != "blocked":
                self._unrung.discard(key)
        for k in [k for k in self._ended if k not in ships]:
            del self._ended[k]
        self._unrung &= set(ships)
        self._seen |= set(ships)
        for key in self._seen - set(ships):
            self._missing[key] = self._missing.get(key, 0) + 1
        for key in set(ships):
            self._missing.pop(key, None)
        gone = {k for k, n in self._missing.items() if n >= FORGET_AFTER} | (set(snap.landed) - set(ships))
        self._seen -= gone
        for key in gone:
            self._missing.pop(key, None)
        self._started = self._started or baseline
        if self._unrung:
            out.add("blocked")
        return out
