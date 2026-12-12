"""The fleet: the followed session plus the newest session in each of the repo's other git worktrees, and in
each worktree of any --also-repo. Read-only.

With a RexStatus, every ship `agent-session __ships` lists has a row, with or without a transcript, and each ship's
root carries what Rex says of it (open, state, message, since). A ship whose Rex program status is `blocked` shows
as blocked (spec decision 5); a ship with no transcript takes its status from Rex alone. A fresh record from Claude
(rexstatus.state_fresh_s) decides running and idle for the others; without one, their status stays transcript-
driven. Ships from an --also-repo are matched in that repo's own read. A controller's fleet (the flagship in the
main checkout) also notices an agent's worktree leaving `git worktree list` with its work merged into base: that
ship has landed."""
import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from agent_panel.model import Agent
from agent_panel.queuedata import UNREAD, UpNextView
from agent_panel.rexrecord import claude_record
from agent_panel.rexstatus import AGENT_REFRESH_S, REFRESH_S, RexStatus, state_fresh_s
from agent_panel.rexstream import HERE, RexLive
from agent_panel.statefiles import inbox_watching
from agent_panel.session import MAIN_RUNNING_S, Pin, Snapshot, Watcher, _epoch, read_pin, resolve_project

RESCAN_S = 5.0  # how often `git worktree list` is re-run


def git_worktree_heads(cwd: Path) -> dict[Path, tuple[str | None, str | None]] | None:
    """Each worktree's (branch, HEAD commit) from `git worktree list --porcelain`, or None if that can't be read.
    The branch is None for a detached HEAD."""
    try:
        out = subprocess.run(["git", "-C", str(cwd), "worktree", "list", "--porcelain"],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    heads: dict[Path, tuple[str | None, str | None]] = {}
    path = None
    for line in out.stdout.splitlines():
        if line.startswith("worktree "):
            path = Path(line[len("worktree "):]).resolve()
            heads[path] = (None, None)
        elif path is not None and line.startswith("HEAD "):
            heads[path] = (heads[path][0], line[len("HEAD "):])
        elif path is not None and line.startswith("branch "):
            heads[path] = (line[len("branch "):].removeprefix("refs/heads/"), heads[path][1])
    return heads


def git_worktrees(cwd: Path) -> list[Path]:
    """Every worktree of the repo holding `cwd` (the main checkout included, first), or [] if that can't be read."""
    return list(git_worktree_heads(cwd) or {})


def _git_ok(root: Path, *args: str, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> bool:
    try:
        return runner(["git", "-C", str(root), *args], capture_output=True, timeout=2).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def git_base(root: Path, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> str | None:
    """The base branch of the repo at `root`, as `agent-session done` judges it: origin's default branch (origin/HEAD),
    else master; origin/<base> when there is no local copy of it. None when git can't be asked."""
    try:
        r = runner(["git", "-C", str(root), "symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
                   capture_output=True, text=True, timeout=2)
        base = r.stdout.strip().removeprefix("origin/") if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return None
    base = base or "master"
    if not _git_ok(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{base}", runner=runner):
        base = f"origin/{base}"
    return base


def git_landed(root: Path, branch: str | None, sha: str | None) -> bool:
    """Whether a removed worktree's work is merged into base (git_base), as `agent-session done` judges it: its branch
    (or, once `done` has deleted that merged branch, the commit last seen checked out) is an ancestor of base."""
    base = git_base(root)
    if base is None:
        return False
    if branch and _git_ok(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"):
        ref = branch  # still there: `done` keeps an unmerged branch
    elif sha:
        ref = sha
    else:
        return False
    return branch != base.removeprefix("origin/") and _git_ok(root, "merge-base", "--is-ancestor", ref, base)


def git_dir_of(checkout: Path) -> Path | None:
    """A checkout's own git dir, from its `.git` alone (no subprocess, so cheap on every poll): the directory itself
    in a main checkout, or the `gitdir: <path>` a linked worktree's `.git` file names (relative to the checkout).
    None when there is neither."""
    dot = Path(checkout) / ".git"
    try:
        if dot.is_dir():
            return dot.resolve()
        with open(dot, "rb") as f:
            line = f.read(4096).decode("utf-8", "replace").splitlines()[0] if dot.is_file() else ""
    except (OSError, IndexError):
        return None
    if not line.startswith("gitdir: "):
        return None
    gd = Path(line[len("gitdir: "):].strip())
    gd = (Path(checkout) / gd) if not gd.is_absolute() else gd
    return gd.resolve() if gd.is_dir() else None


def _rename(snap: Snapshot, key: str, path: Path, controller: bool, other_repo: bool = False) -> list:
    """A ship's agents, marked as ship `key`, with ids prefixed by it so they can't collide with the flagship's.
    Its root also carries the worktree folder name, whether it is the main checkout's (the controller's), and
    whether its session's turn has ended, and whether it is an --also-repo's."""
    out = []
    for a in snap.agents:
        a = replace(a, id=f"{key}/{a.id}", parent_id=f"{key}/{a.parent_id}" if a.parent_id else None, ship=key)
        out.append(replace(a, label=key, worktree=path.name, controller=controller, turn_ended=snap.turn_ended,
                           other_repo=other_repo)
                   if a.parent_id is None else a)
    return out


def ship_at(read: dict | None, path: Path) -> dict | None:
    """The ship in a `__ships` read whose path is `path` (the same file, however spelled), or None."""
    for ship in (read or {}).get("ships") or []:
        if isinstance(ship.get("path"), str) and _same(Path(ship["path"]), path):
            return ship
    return None


def _apply_rex(a: Agent, ship: dict, fresh: bool = True, now: float | None = None,
               turn_ended: bool | None = None) -> Agent:
    """A ship's root with what Rex says of it: open, and its Claude's state, message and since (a record that isn't
    Claude's, or has an unknown state, is ignored). Rex's `blocked` marks it blocked. A root with no transcript takes
    its status from Rex alone (working runs, anything else is idle). With a `fresh` read (state_fresh_s), Rex also
    decides running and idle for a root with a transcript: working runs; idle, done and error stop it, unless the
    transcript says it only keeps watch. An older read leaves that to the transcript.

    A `working` record can outlive its Claude (killed mid-turn, its hook never ran). So one whose own updated_at is
    older than MAIN_RUNNING_S (the quiet after which the transcript itself calls a session idle) yields to a
    transcript whose turn has ended and that is idle on its own terms (no open tool, no reply owed, no live watch),
    unless a child record (a background subagent's, a Monitor's) is still working: the live check saw the root stay
    working, with an old updated_at, for as long as a background subagent ran after the turn ended.
    `turn_ended` is the flagship's (it lives on its Snapshot); other roots carry their own."""
    st = claude_record(ship) or {}
    is_open = ship.get("open")
    state = st.get("state")
    a = replace(a, rex_open=is_open if isinstance(is_open, bool) else None, rex_state=state or None,
                rex_msg=st.get("msg") or None, rex_since=st.get("updated_at") or None, **_wide_fields(ship))
    if state == "blocked":
        return replace(a, status="blocked", watching=False, blocked_kind=st.get("kind") or None,
                       blocked_msg=st.get("msg") or None, blocked_at=st.get("updated_at"), state_from="rex")
    if not a.has_transcript:
        return replace(a, status="running" if state == "working" else "idle", state_from="rex" if st else "none")
    if st and fresh:
        if state == "working":
            since = _epoch(st.get("updated_at"))
            ended = a.turn_ended if turn_ended is None else turn_ended
            child_working = any(isinstance(r, dict) and r.get("id") and r.get("state") == "working"
                                for r in ship.get("records") or [])
            if (now is not None and since is not None and now - since > MAIN_RUNNING_S and ended
                    and a.status == "idle" and not child_working):
                return a  # the record outlived its Claude: the transcript decides
            return replace(a, status="running", watching=False, state_from="rex")
        return replace(a, status="running" if a.watching else "idle", state_from="rex")
    return a


def _wide_fields(ship: dict) -> dict:
    """What `__ships --json --wide` adds to a ship, for its root: the tabs (a dict, else None), the LS_VALUES that have
    a value, as (label, value) pairs, and an exit_code key (only a stream adds one). Odd shapes are ignored."""
    tabs = ship.get("tabs")
    values = ship.get("values")
    pairs = tuple((v["label"], v["value"]) for v in values if isinstance(v, dict) and isinstance(v.get("label"), str)
                  and isinstance(v.get("value"), str)) if isinstance(values, list) else ()
    code = ship.get("exit_code")
    return {"tabs": tabs if isinstance(tabs, dict) else None, "values": pairs,
            "exit_code": code if isinstance(code, int) and not isinstance(code, bool) else None}


def _bare_root(key: str, path: Path, controller: bool, ship: dict, other_repo: bool = False) -> Agent:
    """The one row of a ship Rex lists before its Claude has written a transcript."""
    a = Agent(id=f"{key}/main" if key else "main", parent_id=None, depth=0, label=key or "main", agent_type="main",
              model="?", effort=None, status="idle", burn=0, cache_read=0, advisor_calls=0, last_advisor_at=None,
              ship=key, worktree=path.name, controller=controller, has_transcript=False, state_from="none",
              other_repo=other_repo)
    return _apply_rex(a, ship)


def _same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)  # also matches a path spelled in another case on a case-insensitive disk
    except OSError:
        return a == b


class Fleet:
    """Same poll() surface as Watcher. The flagship is the `cwd` session; each other worktree adds a ship.

    Each of `also_repos` adds a ship per worktree of that repo, but not its main checkout (where that repo's
    own controller usually runs). Those ships are labelled `<repo>:<worktree>`, so two repos with a worktree
    of the same name stay apart; a path that is no git repo, or can't be read, adds nothing."""

    def __init__(self, cwd: Path, config_dir: Path | None = None, pinned: str | None = None,
                 list_worktrees: Callable[[Path], list[Path]] = git_worktrees, also_repos: list[Path] = (),
                 rex: RexStatus | None = None,
                 worktree_heads: Callable[[Path], dict | None] = git_worktree_heads,
                 landed: Callable[[Path, str | None, str | None], bool] = git_landed, in_rex: bool = False,
                 progress=None):
        self.cwd = cwd.resolve()
        self.also_repos = list(also_repos)
        self.config_dir = config_dir
        self.flagship = Watcher(lambda: resolve_project(self.cwd, config_dir, session=pinned), pinned=pinned,
                                pin=lambda: self._pin(self._own or self.cwd))
        self._list = list_worktrees
        self.ships: dict[Path, Watcher] = {}
        self.keys: dict[Path, str] = {}  # ship label and id prefix, kept for as long as the worktree is listed
        self._projs: dict[Path, Path] = {}  # each ship's project dir, resolved once per scan
        self._scanned_at: float | None = None
        self._main: Path | None = None  # the flagship repo's main checkout (git lists it first)
        self._own: Path | None = None  # the worktree the flagship runs in
        self.rex = rex
        self.in_rex = in_rex  # the panel runs in a Rex pane (the caller says so: Fleet never reads the environment)
        self._heads_of = worktree_heads
        self._landed_check = landed
        self._heads: dict[Path, tuple[str | None, str | None]] | None = None  # the controller's last listing
        self._landed: list[str] = []  # landed ships not yet reported in a snapshot
        self._git: list[Path] = []  # the flagship repo's worktrees, from the last rescan
        self._listed: list[Path] = []  # agent paths __ships lists that git doesn't (they are ships too)
        self._also_mains: list[Path] = []  # each --also-repo's main checkout, from the last rescan
        self._repo_of: dict[Path, Path] = {}  # an --also-repo ship's path -> its repo's main checkout
        # Per ship: (the serial of the last read counted, how many reads in a row showed it open with no Claude block).
        self._gone: dict[Path, tuple[int, int]] = {}
        self.progress = progress  # progress.Progress: each agent ship's git progress and last check-in (None: none)

    def home_state(self) -> str:
        """Whether the panel's own Rex session is here, closed and maybe held for an undo (dormant), or gone for good
        (ended): rexstream.HERE, DORMANT or ENDED, from the live Rex (RexLive.home_state); HERE without one. Asked
        before each poll: a dormant panel doesn't poll."""
        return self.rex.home_state() if isinstance(self.rex, RexLive) else HERE

    def _pin(self, checkout: Path) -> Pin | None:
        """The Stop hook's pin for a checkout (session.read_pin). With --config-dir, only a pin to a transcript in that
        profile counts: the user chose the profile."""
        pin = read_pin(git_dir_of(checkout))
        if pin is not None and self.config_dir is not None:
            projects = (Path(self.config_dir) / "projects").resolve()
            if not pin.transcript.resolve().is_relative_to(projects):
                return None
        return pin

    @property
    def controller(self) -> bool:
        """The flagship runs in its repo's main checkout."""
        return self._own is not None and self._main is not None and _same(self._own, self._main)

    def _watch_landings(self, keys: dict[Path, str], heads: dict | None) -> None:
        """On a controller's rescan: an agent worktree that left the listing with its work merged has landed. A
        listing that can't be read is no news; the first one is the baseline. `heads` is this rescan's listing
        when it already read one (the default lister), else it is read here."""
        if not self.controller:
            self._heads = None
            return
        if heads is None:
            heads = self._heads_of(self._main)
        if not heads:
            return
        if self._heads is not None:
            for p, (branch, sha) in self._heads.items():
                if p not in heads and not _same(p, self._main) and self._landed_check(self._main, branch, sha):
                    self._landed.append(keys.get(p, p.name))
        self._heads = heads

    def _rescan(self) -> None:
        # With the default lister, one `git worktree list --porcelain` gives both the paths and their heads.
        heads = self._heads_of(self.cwd) if self._list is git_worktrees else None
        paths = list(heads or {}) if self._list is git_worktrees else self._list(self.cwd)
        # The flagship's own worktree is skipped, also when --cwd is a folder inside it (the deepest match,
        # since a worktree can sit inside the main checkout).
        mine = [self.cwd, *self.cwd.parents]
        own = max((p for p in paths if any(_same(p, c) for c in mine)), key=lambda p: len(p.parts), default=None)
        self._main, self._own = (paths[0] if paths else None), own
        self._git = list(paths)
        before = dict(self.keys)
        names = {p: p.name for p in [*paths, *self._listed] if p != own and p.is_dir()}
        self._also_mains, self._repo_of = [], {}
        for repo in self.also_repos:
            main, *worktrees = self._list(repo) or [None]  # git lists the main checkout first
            if main is not None:
                self._also_mains.append(main)
            for p in worktrees:
                if p != own and p not in names and p.is_dir():
                    names[p] = f"{main.name}:{p.name}"
                    self._repo_of[p] = main
        paths = list(names)
        self.keys = {p: k for p, k in self.keys.items() if p in names}
        taken = {"main", *self.keys.values()}
        for p in paths:
            if p not in self.keys:
                key, n = names[p], 2
                while key in taken:
                    key, n = f"{names[p]}-{n}", n + 1
                self.keys[p] = key
                taken.add(key)
        self._projs = {p: resolve_project(p, self.config_dir) for p in paths}
        self.ships = {p: self.ships.get(p) or Watcher(lambda p=p: self._projs[p], pin=lambda p=p: self._pin(p))
                      for p in paths}
        self._watch_landings(before, heads)

    def _strays(self, read: dict | None) -> list[Path]:
        """Agent paths in a `__ships` read that are directories and no ship yet: none of git's worktrees, not the
        panel's own checkout, and no --also-repo's worktree or main checkout (those keep their repo's key and read)."""
        if read is None:
            return self._listed  # no news: keep what the last good read said
        known = [*self._git, *self._repo_of, *self._also_mains, self.cwd, *([self._own] if self._own else [])]
        out = []
        for ship in read["ships"]:
            if ship.get("role") == "agent" and isinstance(ship.get("path"), str):
                p = Path(ship["path"])
                if p.is_dir() and not any(_same(p, k) for k in known):
                    out.append(p)
        return out

    def _apply_progress(self, agents: list, roots: dict[int, Path], read_for) -> None:
        """Each agent ship's git progress and last check-in, from the last background pass (progress.Progress). Not
        the controller's row (the main checkout is its own base) and not for a ship whose repo main isn't known."""
        ships, checkins, at = {}, {}, {}
        for i, path in roots.items():
            main = self._repo_of.get(path, self._main)
            if agents[i].controller or main is None or _same(path, main):
                continue
            ships[path], at[i] = main, path
            inbox = (read_for(path) or {}).get("inbox")
            listed = ship_at(read_for(path), path)
            name = listed.get("name") if listed and isinstance(listed.get("name"), str) else path.name
            if isinstance(inbox, str) and inbox.startswith("/"):
                checkins[path] = (Path(inbox), name)
        if not ships:
            return
        git = self.progress.get(ships, checkins)
        seen = self.progress.checkins()
        for i, path in at.items():
            agents[i] = replace(agents[i], git=git.get(path), checkin_at=seen.get(path))

    def _claude_gone(self, path: Path, listed: dict | None) -> bool:
        """Whether a ship's Claude has exited: two good reads in a row (RexStatus.serial; polls between reads don't
        count) show its session open with no Claude block. One such read can be a session caught mid-close. A --wide
        read whose tabs are null couldn't read the session's view at all, which also leaves claude_block null: that
        is no sign of an exit (a plain read, from an older launcher, can't tell the two apart)."""
        if self.rex is None or listed is None:
            self._gone.pop(path, None)
            return False
        serial = self.rex.serial(self._repo_of.get(path, self._main))
        code = listed.get("exit_code")
        if listed.get("open") is True and listed.get("claude_block") is None and isinstance(code, int):
            # A stream saw Claude's program exit: no need to wait for a second read. Counted as two, so the reads
            # after it (no block, and no exit code: only the stream saw it) keep it on.
            self._gone[path] = (serial, 2)
            return True
        last, count = self._gone.get(path, (-1, 0))
        if serial != last:
            read = "tabs" not in listed or isinstance(listed.get("tabs"), dict)
            missing = listed.get("open") is True and listed.get("claude_block") is None and read
            count = count + 1 if missing else 0
            self._gone[path] = (serial, count)
        return count >= 2

    def _queue(self) -> UpNextView | None:
        """A controller's queue view for its main checkout: the last good one, UNREAD once a read has finished and
        none is good (no good read in the last minute), None before any finished or on an agent's panel."""
        if not self.controller or self.rex is None or self._main is None:
            return None
        view = self.rex.queue(self._main)
        return view if view is not None else UNREAD if self.rex.queue_tried(self._main) else None

    def poll(self, now: float | None = None) -> Snapshot | None:
        now = time.time() if now is None else now
        snap = self.flagship.poll(now)
        if self._scanned_at is None or now - self._scanned_at >= RESCAN_S:
            self._scanned_at = now
            self._rescan()
        # Only a controller's panel needs Rex often (it plays the fleet sounds); an agent's shows flags only.
        every = REFRESH_S if self.controller else AGENT_REFRESH_S
        read = (self.rex.read(self._main, every, heartbeat=self.controller, todo=self.controller,
                              queue=self.controller)
                if self.rex is not None and self._main is not None else None)
        # Each --also-repo is asked in its own main checkout, and its ships are matched in that read only.
        also = {m: self.rex.read(m, every) for m in self._also_mains} if self.rex is not None else {}

        def read_for(path: Path) -> dict | None:
            return also.get(self._repo_of[path]) if path in self._repo_of else read

        def fresh_for(path: Path) -> bool:
            main = self._repo_of.get(path, self._main)
            age = self.rex.age(main) if self.rex is not None and main is not None else None
            return age is not None and age <= state_fresh_s(every)
        strays = self._strays(read)
        if strays != self._listed:
            self._listed = strays
            self._rescan()
        own_path = self._own or self.cwd
        if snap is None:
            # No transcript yet. With --session that stays "no session ..."; else an open session Rex lists here
            # (a Claude at its trust prompt, say) is shown as a bare flagship root.
            mine = ship_at(read, own_path) if not self.flagship.pinned else None
            if mine is None or mine.get("open") is not True:
                return None
            snap = Snapshot("", [_bare_root("", own_path, False, mine)], 0, None)
        agents = list(snap.agents)
        if self.ships and agents:  # with no other ship nothing is labelled, and the view stays a lone Watcher's
            own = self._own
            agents[0] = replace(agents[0], worktree=own.name if own else "",
                                controller=own is not None and self._main is not None and _same(own, self._main))
        paths = {0: own_path} if agents and agents[0].has_transcript else {}
        bare = {} if paths or not agents else {0: own_path}  # roots with no transcript (a bare flagship, then ships)
        for path, watcher in self.ships.items():
            try:
                key, controller = self.keys[path], self._main is not None and _same(path, self._main)
                ship = watcher.poll(now)
            except Exception:  # one unreadable (or unnamed) ship must not sink the flagship's view
                continue
            if ship is not None:
                paths[len(agents)] = path
                agents += _rename(ship, key, path, controller, path in self._repo_of)
            elif (listed := ship_at(read_for(path), path)) is not None:
                bare[len(agents)] = path
                agents.append(_bare_root(key, path, controller, listed, path in self._repo_of))
        for i, path in paths.items():
            if (listed := ship_at(read_for(path), path)) is not None:
                agents[i] = _apply_rex(agents[i], listed, fresh_for(path), now, snap.turn_ended if i == 0 else None)
        for i, path in {**paths, **bare}.items():
            agents[i] = replace(agents[i], claude_gone=self._claude_gone(path, ship_at(read_for(path), path)))
        if self.progress is not None:
            self._apply_progress(agents, {**paths, **bare}, read_for)
        landed, self._landed = tuple(self._landed), []
        age = self.rex.age(self._main) if self.rex is not None and self._main is not None else None
        # Without agent-session to ask (no exe), the panel shows transcripts alone: Rex isn't expected. Nor is it
        # before the first read has finished (the first paints): that isn't Rex being gone.
        expected = (self.rex is not None and bool(self.rex.exe) and self._main is not None
                    and self.rex.tried(self._main) and (self.in_rex or age is not None))
        # Only a controller's panel marks the inbox follower, and only once agent-session has named the inbox.
        watching = detector = None
        if self.controller and self.rex is not None and self.rex.inbox(self._main) is not None:
            beat = self.rex.heartbeat(self._main)
            watching = inbox_watching(beat, now)
            detector = beat.get("detector") if watching else None
        return replace(snap, agents=agents, controller=self.controller, landed=landed, rex_age=age,
                       rex_expected=expected, rex_fresh_s=state_fresh_s(every) if age is not None else None,
                       inbox_watching=watching, inbox_detector=detector,
                       todo=self.rex.todo(self._main) if self.controller and self.rex is not None else None,
                       todo_stale=self.controller and self.rex is not None and self.rex.todo_stale(self._main),
                       queue=self._queue())
