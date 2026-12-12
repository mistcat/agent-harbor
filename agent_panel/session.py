"""Finds the Claude session to follow and folds its transcripts into an agent list. Read-only."""
import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from agent_panel.model import Agent
from agent_panel.queuedata import UpNextView
from agent_panel.transcript import TOOL_STALE_S, FileStats, Tail, fold, format_cue, short_model

# A session is running while it is busy: a tool call is open, the model owes a reply, a background watch it started
# is live, or its transcript was written very recently. Each busy state has a bound, so a crash or a killed tool
# anchors the ship in the end instead of sailing forever.
MAIN_RUNNING_S = 10  # main "running" = transcript modified this recently, whatever else
SUBAGENT_STALE_S = 30  # a subagent whose meta lacks `finished` (and is busy with nothing) is done once this quiet
REPLY_STALE_S = 5 * 60  # a reply owed (after a tool result or a prompt) with no write for this long is stale
# TOOL_STALE_S (transcript.py, 30 min): an open tool call with no write and no result for this long is stale.


def slug_dir(cwd: Path, cfg: Path) -> Path:
    # Every non-alphanumeric char becomes "-" (checked against real project dirs).
    return cfg / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(cwd))


def _epoch(ts: str | None) -> float | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() if ts else None
    except (ValueError, AttributeError, TypeError):  # a malformed timestamp must not crash poll()
        return None


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def resolve_project(cwd: Path, explicit: Path | None = None, home: Path | None = None, session: str | None = None) -> Path:
    """The project dir to follow (it may not exist yet).

    Order: --config-dir, then $CLAUDE_CONFIG_DIR, then the profile among ~/.claude and ~/.claude-*
    whose copy of the project has the most recently written transcript (or, with `session`, the one
    that holds that session's transcript). Rex panes don't inherit
    CLAUDE_CONFIG_DIR, so the fallback is what makes a bare `agent-panel` work there.
    """
    if explicit:
        return slug_dir(cwd, Path(explicit))
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    if env:
        return slug_dir(cwd, Path(env))
    home = home or Path.home()
    best, best_t = None, -1.0
    for cfg in [home / ".claude", *sorted(home.glob(".claude-*"))]:
        proj = slug_dir(cwd, cfg)
        if not proj.is_dir():
            continue
        if session and (proj / f"{session}.jsonl").exists():
            return proj
        t = max((_mtime(f) for f in proj.glob("*.jsonl")), default=0.0)
        if t > best_t:
            best, best_t = proj, t
    return best or slug_dir(cwd, home / ".claude")


def pick_session(proj: Path, current: Path | None, now: float, quiet_s: float = 60) -> Path | None:
    files = list(proj.glob("*.jsonl")) if proj.is_dir() else []
    if not files:
        return None
    newest = max(files, key=_mtime)
    if current is None or not current.exists():
        return newest
    if newest != current and now - _mtime(current) >= quiet_s and _mtime(newest) > _mtime(current):
        return newest
    return current


PIN_FILE = "agent-session-claude"  # in a checkout's git dir, written by agent-stop-hook at each turn end
PIN_MAX_BYTES = 8192


class Pin(NamedTuple):
    """The transcript a checkout's Claude last ended a turn in (from the Stop hook), and when the pin was written
    (the file's mtime; kept for diagnostics, no rule reads it since the pin always wins while its transcript exists)."""
    transcript: Path
    written_at: float


def read_pin(git_dir: Path | None) -> Pin | None:
    """The pin in a checkout's git dir, or None: no file, or not both lines (`session_id=<id>`, `transcript_path=<an
    absolute .jsonl path>`). Read-only; the hook writes it with a rename, so it is never half written."""
    if git_dir is None:
        return None
    f = Path(git_dir) / PIN_FILE
    try:
        with open(f, "rb") as fh:
            raw = fh.read(PIN_MAX_BYTES + 1)
        at = os.stat(f).st_mtime
    except OSError:
        return None
    if len(raw) > PIN_MAX_BYTES:
        return None
    fields = dict(line.split("=", 1) for line in raw.decode("utf-8", "replace").splitlines() if "=" in line)
    sid, path = fields.get("session_id", ""), fields.get("transcript_path", "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", sid) or not path.startswith("/") or not path.endswith(".jsonl"):
        return None
    return Pin(Path(path), at)


def _break_cycles(kids: dict[str, list], ids: list[str], key) -> None:
    """Subagents whose parents claim each other in a loop never hang from main, so the tree would drop them.
    Move one agent of each loop under main, unlinked; the rest of the loop and its children hang from it."""
    parent = {aid: pid for pid, ks in kids.items() for _, aid, _ in ks}
    while True:
        seen, todo = set(), ["main"]
        while todo:
            for _, aid, _ in kids.get(todo.pop(), []):
                if aid not in seen:
                    seen.add(aid)
                    todo.append(aid)
        lost = [aid for aid in ids if aid not in seen]
        if not lost:
            return
        cur, path = lost[0], []
        while cur not in path:  # walk up from a lost agent until the walk repeats: that agent is in the loop
            path.append(cur)
            cur = parent[cur]
        kids[parent[cur]] = [k for k in kids[parent[cur]] if k[1] != cur]
        kids["main"].append((key(cur), cur, False))
        parent[cur] = "main"


def busy(stats: FileStats, quiet: float, now: float) -> tuple[bool, bool]:
    """(busy, only keeping watch) for a transcript last written `quiet` seconds ago."""
    if stats.open_tools and quiet < TOOL_STALE_S or stats.awaiting_reply and quiet < REPLY_STALE_S:
        return True, False
    live = any(now < d if d is not None else quiet < TOOL_STALE_S for d in stats.watches.values())
    return live, live


@dataclass
class Snapshot:
    session_id: str
    agents: list[Agent]
    new_shots: int
    advisor_model: str | None
    turn_ended: bool = False  # the flagship's last turn is over: it waits on the user (or a subagent)
    controller: bool = False  # the flagship runs in its repo's main checkout (set by Fleet)
    landed: tuple[str, ...] = ()  # ships whose merged worktree went away since the last snapshot (set by Fleet)
    rex_age: float | None = None  # seconds since the fleet's last good Rex read, None if none (set by Fleet)
    rex_expected: bool = False  # Rex should be answering: the panel runs in Rex, or has read it before (set by Fleet)
    rex_fresh_s: float | None = None  # a read up to this old still decides state, and isn't stale (set by Fleet)
    inbox_watching: bool | None = None  # a controller's inbox follower beats; None: no mark (set by Fleet)
    inbox_detector: str | None = None  # a watching follower's last block check: stream, poll, once, bash or waiting (Fleet)
    todo: tuple[dict, ...] | None = None  # a controller's asks from todo.json ({"id", "line", "added_at"}) (set by Fleet)
    todo_stale: bool = False  # the last read of todo.json failed after a good one: `todo` may be out of date (Fleet)
    # A controller's fleet queue (`queue --json`): the last good view, UNREAD once a read was tried and none is good in
    # the last minute, None before any read finished or on an agent's panel (set by Fleet). Up next shows it.
    queue: UpNextView | None = None


class Watcher:
    def __init__(self, proj: "Path | Callable[[], Path]", pinned: str | None = None,
                 pin: "Callable[[], Pin | None] | None" = None):
        # A callable is re-evaluated each poll, so a project dir that appears later is found.
        self._proj = proj
        self.pinned = pinned  # --session: always that transcript
        self._pin = pin  # the Stop hook's pin for this checkout (read_pin), asked each poll
        self.current: Path | None = None
        self._tails: dict[Path, Tail] = {}
        self._stats: dict[Path, FileStats] = {}
        self._first = True

    def _reset(self):
        self._tails, self._stats, self._first = {}, {}, True

    def _read(self, path: Path, skip_sidechain: bool) -> int:
        tail = self._tails.setdefault(path, Tail(path))
        entries = tail.poll()
        if tail.was_reset:  # a replaced file is a re-baseline: its old calls are not new shots
            self._stats[path] = FileStats()
            fold(self._stats[path], entries, skip_sidechain)
            return 0
        stats = self._stats.setdefault(path, FileStats())
        return fold(stats, entries, skip_sidechain)

    def poll(self, now: float | None = None) -> Snapshot | None:
        now = time.time() if now is None else now
        self.proj = self._proj() if callable(self._proj) else self._proj
        pin = None
        if not self.pinned and self._pin is not None:
            try:
                pin = self._pin()
                pin = pin if pin is not None and pin.transcript.is_file() else None
            except Exception:  # a pin that can't be read is no pin: the guess decides
                pin = None
        if self.pinned:
            picked = self.proj / f"{self.pinned}.jsonl"
            picked = picked if picked.exists() else None
        elif pin is not None:
            picked = self._follow_pin(pin, now)
        else:
            picked = pick_session(self.proj, self.current, now)
        if picked is None:
            return None
        if picked != self.current:
            self._reset()
            self.current = picked
        main = picked
        shots = self._read(main, skip_sidechain=True)
        if self._first:
            shots = 0
        self._first = False

        sub_dir = main.with_suffix("") / "subagents"
        ids = sorted({p.name.split(".")[0].removeprefix("agent-") for p in sub_dir.glob("agent-*")}) if sub_dir.is_dir() else []
        files, metas = {}, {}
        for aid in ids:
            f = sub_dir / f"agent-{aid}.jsonl"
            files[aid] = f
            if f.exists():
                self._read(f, skip_sidechain=False)
            try:
                meta = json.loads((sub_dir / f"agent-{aid}.meta.json").read_text())
            except (OSError, ValueError):
                meta = {}
            metas[aid] = meta if isinstance(meta, dict) else {}

        # toolUseId -> (owner id, call order within that owner's transcript)
        owner: dict[str, tuple[str, int]] = {}
        for oid, path in [("main", main)] + [(a, files[a]) for a in ids]:
            for i, tid in enumerate(self._stats.get(path, FileStats()).agent_calls):
                owner[tid] = (oid, i)

        main_stats = self._stats[main]
        quiet = now - _mtime(main)
        working, watching = busy(main_stats, quiet, now)
        agents = [self._agent("main", None, 0, "main", "main", main_stats,
                              "running" if quiet < MAIN_RUNNING_S or working else "idle", None, True)]
        agents[0].watching = watching and quiet >= MAIN_RUNNING_S
        agents[0].last_entry_at = main_stats.last_entry_at
        agents[0].last_message = main_stats.last_message
        kids: dict[str, list[tuple[tuple, str, bool]]] = {"main": []}
        for aid in ids:
            tid = metas[aid].get("toolUseId")
            parent, idx = owner.get(tid, ("main", 10**9)) if tid else ("main", 10**9)
            linked = tid in owner and parent != aid
            if not linked:
                parent, idx = "main", 10**9
            kids.setdefault(parent, []).append(((idx, _mtime(files[aid]), aid), aid, linked))
        _break_cycles(kids, ids, lambda aid: (10**9, _mtime(files[aid]), aid))

        def add(pid: str, depth: int):
            for _, aid, linked in sorted(kids.get(pid, [])):
                meta, stats = metas[aid], self._stats.get(files[aid], FileStats())
                call = owner.get(meta.get("toolUseId"))
                desc = meta.get("description")
                if not desc and call:
                    desc = self._stats[main if call[0] == "main" else files[call[0]]].agent_calls[meta["toolUseId"]].get("description")
                fin = meta.get("finished") is True  # authoritative; a missing (or odd) marker falls back to the transcript
                working = watching = False
                if not fin:  # with no transcript yet, the meta file's age (a meta with none at all is done once quiet)
                    quiet = now - _mtime(files[aid] if files[aid].exists() else sub_dir / f"agent-{aid}.meta.json")
                    working, watching = busy(stats, quiet, now)
                    fin = quiet >= SUBAGENT_STALE_S and not working
                    watching = watching and quiet >= SUBAGENT_STALE_S
                agent = self._agent(aid, pid, depth, desc or aid, meta.get("agentType") or "", stats,
                                    "done" if fin else "running", meta.get("model"), linked)
                agent.watching = watching
                if fin:  # the last entry's timestamp; the file's mtime matches it to within 0.1s on real transcripts
                    agent.finished_at = _epoch(stats.last_entry_at) or _mtime(files[aid]) or None
                agents.append(agent)
                add(aid, depth + 1)

        add("main", 1)
        # A foreground Agent call keeps main's own file quiet for as long as the subagent works: main waits on it.
        if agents[0].status == "idle" and main_stats.open_tools & {m.get("toolUseId") for aid, m in metas.items()
                                                                   if any(a.id == aid and a.status == "running" for a in agents)}:
            agents[0].status, agents[0].watching = "running", False
        return Snapshot(main.stem, agents, shots, short_model(main_stats.advisor_model) if main_stats.advisor_model else None,
                        main_stats.turn_ended)

    def _follow_pin(self, pin: Pin, now: float) -> Path:
        """The pinned transcript, and its folder becomes the project dir. While it exists the pin wins, however new
        another transcript in that folder is: a second Claude in the worktree (the Tests tab, a `claude -p`) must
        never take the ship's row. After a /clear or a new session, the Stop hook moves the pin at the main Claude's
        next turn end; until then the panel shows the old transcript."""
        self.proj = pin.transcript.parent
        return pin.transcript

    @staticmethod
    def _agent(aid, parent, depth, label, agent_type, stats: FileStats, status, meta_model, linked) -> Agent:
        return Agent(
            id=aid, parent_id=parent, depth=depth, label=label, agent_type=agent_type,
            model=short_model(stats.model) if stats.model else (meta_model or "?"),
            effort=stats.effort, status=status, burn=stats.burn, cache_read=stats.cache_read,
            advisor_calls=stats.advisor_calls, last_advisor_at=stats.last_advisor_at, linked=linked,
            tool=next(reversed(stats.tools.values()), None), context=stats.context, format_cue=format_cue(stats),
        )
