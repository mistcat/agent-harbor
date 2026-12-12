"""The small state files the panel's Rex refresh reads, read only and bounded: the inbox follower's heartbeat
(<state>/inbox.heartbeat, named by `__ships --json --wide`, see bin/agent-session-inbox), whose pid is checked with signal 0, and the controller's asks in
<state>/todo.json (written only by `agent-session todo`). A non-blocking open, so a FIFO left at a path can't hang
the refresh."""
import json
import math
import os
import stat
from pathlib import Path

# The follower counts as watching while its pid is alive and its last beat is at most
# min(BEAT_CAP_S, max(BEAT_MIN_S, 5 * interval + BEAT_SLACK_S)) old. A pass beats once, then waits up to
# max(10 s, 3 intervals) on __ships and sleeps one interval, so beats can be 4 intervals (13 s below 3.3 s) apart. The
# slack covers the beat's whole seconds and a panel read up to one back-off old. The cap keeps a huge --interval from
# stretching the window: a follower with an interval over 2 minutes can read as not watching between beats. A beat
# more than BEAT_FUTURE_S ahead of the panel's clock (the clock stepped back) is stale.
BEAT_MIN_S = 30.0
BEAT_SLACK_S = 15.0
BEAT_CAP_S = 600.0
BEAT_FUTURE_S = 5.0
BEAT_MAX_BYTES = 4096
TODO_MAX_BYTES = 1 << 20  # a todo.json past this (its details are free text) is a failed read


def heartbeat_path(ships: dict | None) -> Path | None:
    """The follower's heartbeat file for a `__ships` read: its `heartbeat` key, which agent-session names (the one
    source of the path); None when that key is there but isn't an absolute file path. An older agent-session has no
    such key; its follower wrote beside the inbox, so then the inbox path, trailing slashes dropped, plus
    ".heartbeat" (None unless that inbox is absolute)."""
    ships = ships or {}
    if "heartbeat" in ships:
        named = ships["heartbeat"]
        return Path(named) if isinstance(named, str) and named.startswith("/") and named.strip("/") else None
    inbox = ships.get("inbox")
    if not isinstance(inbox, str) or not inbox.startswith("/") or not inbox.strip("/"):
        return None
    return Path(inbox.rstrip("/") + ".heartbeat")


def read_bounded(path: Path, limit: int) -> bytes | None:
    """Up to `limit + 1` bytes of a regular file (so a caller can tell one past its limit), or None when it isn't a
    regular file or can't be read. Raises FileNotFoundError when it is missing. Non-blocking: a FIFO left at the path
    must not hang the refresh."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        raise
    except OSError:
        return None
    try:
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return None
            return f.read(limit + 1)
    except OSError:
        return None


DETECTORS = ("stream", "poll", "once", "bash", "waiting")  # what made the follower's last block check (bin/agent-session-inbox)
# The ones that are a fallback from the stream (the feed polling, `--once`, the pure-bash check): the harbor's
# lighthouse dims its beam for them. `stream` and `waiting` (a new feed, not yet trusted) keep it bright.
DIM_DETECTORS = ("poll", "once", "bash")


def read_heartbeat(path: Path) -> dict | None:
    """{"pid", "at", "interval"} from a heartbeat file, plus "inbox" (the inbox its follower watches) when the file
    names one (an older follower's doesn't) and "detector" (one of DETECTORS) when it names a known one, or None when
    it is missing, unreadable or malformed."""
    try:
        raw = read_bounded(path, BEAT_MAX_BYTES)
    except FileNotFoundError:
        return None
    if raw is None:
        return None
    text = raw[:BEAT_MAX_BYTES].decode("utf-8", "replace")
    fields = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    try:
        beat = {"pid": int(fields["pid"]), "at": float(fields["at"]), "interval": float(fields["interval"])}
    except (KeyError, ValueError):
        return None
    if not (math.isfinite(beat["at"]) and math.isfinite(beat["interval"]) and beat["interval"] > 0):
        return None
    if "inbox" in fields:
        beat["inbox"] = fields["inbox"]
    if fields.get("detector") in DETECTORS:
        beat["detector"] = fields["detector"]
    return beat


def same_inbox(a, b) -> bool:
    """Whether two inbox paths name the same inbox, trailing slashes aside."""
    return isinstance(a, str) and isinstance(b, str) and (a.rstrip("/") or "/") == (b.rstrip("/") or "/")


def todo_path(state) -> Path | None:
    """The controller's todo store in an agent-session state directory. None unless the path is absolute."""
    if not isinstance(state, str) or not state.startswith("/") or not state.strip("/"):
        return None
    return Path(state.rstrip("/")) / "todo.json"


def read_todo(path: Path) -> tuple[dict, ...] | None:
    """Each item's {"id", "line", "added_at"} from a todo store, in file order: () when the file is missing, None when
    it can't be read (not a regular file, past TODO_MAX_BYTES) or isn't a store `agent-session todo` writes."""
    try:
        raw = read_bounded(path, TODO_MAX_BYTES)
    except FileNotFoundError:
        return ()
    if raw is None or len(raw) > TODO_MAX_BYTES:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return None
    out = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not isinstance(item.get("line"), str):
            return None
        at = item.get("added_at")
        out.append({"id": item["id"], "line": item["line"], "added_at": at if isinstance(at, str) else None})
    return tuple(out)


def pid_alive(pid: int) -> bool:
    """Whether process `pid` exists. Signal 0 sends nothing; another user's process (EPERM) counts as alive."""
    if not isinstance(pid, int) or pid <= 0:  # 0 and negatives name process groups
        return False
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OverflowError, OSError):  # ProcessLookupError among them
        return False
    return True


def inbox_watching(beat: dict | None, now: float) -> bool:
    """Whether a follower with this last beat still runs, at wall-clock `now` (see BEAT_MIN_S): its pid was alive
    when the beat was read ("alive", set by RexStatus) and the beat is fresh."""
    if beat is None or beat.get("alive") is not True:
        return False
    age = now - beat["at"]
    return -BEAT_FUTURE_S <= age <= min(BEAT_CAP_S, max(BEAT_MIN_S, 5 * beat["interval"] + BEAT_SLACK_S))
