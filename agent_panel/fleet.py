"""The fleet: the followed session plus the newest session in each of the repo's other git worktrees, and in
each worktree of any --also-repo. Read-only.

With a RexStatus, a ship whose Rex program status is `blocked` shows as blocked (spec decision 5); every other
status stays transcript-driven. A controller's fleet (the flagship in the main checkout) also notices an agent's
worktree leaving `git worktree list` with its work merged into base: that ship has landed."""
import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from agent_panel.rexstatus import AGENT_REFRESH_S, REFRESH_S, RexStatus
from agent_panel.session import Snapshot, Watcher, resolve_project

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


def _git_ok(root: Path, *args: str) -> bool:
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, timeout=2).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def git_landed(root: Path, branch: str | None, sha: str | None) -> bool:
    """Whether a removed worktree's work is merged into base, as `agent-session done` judges it: its branch (or,
    once `done` has deleted that merged branch, the commit last seen checked out) is an ancestor of base. Base is
    origin's default branch (origin/HEAD), else master; origin/<base> when there is no local copy of it."""
    try:
        r = subprocess.run(["git", "-C", str(root), "symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
                           capture_output=True, text=True, timeout=2)
        base = r.stdout.strip().removeprefix("origin/") if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return False
    base = base or "master"
    if not _git_ok(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{base}"):
        base = f"origin/{base}"
    if branch and _git_ok(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"):
        ref = branch  # still there: `done` keeps an unmerged branch
    elif sha:
        ref = sha
    else:
        return False
    return branch != base.removeprefix("origin/") and _git_ok(root, "merge-base", "--is-ancestor", ref, base)


def _rename(snap: Snapshot, key: str, path: Path, controller: bool) -> list:
    """A ship's agents, marked as ship `key`, with ids prefixed by it so they can't collide with the flagship's.
    Its root also carries the worktree folder name, whether it is the main checkout's (the controller's), and
    whether its session's turn has ended."""
    out = []
    for a in snap.agents:
        a = replace(a, id=f"{key}/{a.id}", parent_id=f"{key}/{a.parent_id}" if a.parent_id else None, ship=key)
        out.append(replace(a, label=key, worktree=path.name, controller=controller, turn_ended=snap.turn_ended)
                   if a.parent_id is None else a)
    return out


def _mark_blocked(a, path: Path, statuses: dict[str, dict]):
    """A ship's root, marked blocked when Rex says its Claude is; otherwise unchanged."""
    for p, st in statuses.items():
        if st.get("state") == "blocked" and _same(Path(p), path):
            return replace(a, status="blocked", watching=False, blocked_kind=st.get("kind") or None,
                           blocked_msg=st.get("msg") or None, blocked_at=st.get("updated_at"))
    return a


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
                 landed: Callable[[Path, str | None, str | None], bool] = git_landed):
        self.cwd = cwd.resolve()
        self.also_repos = list(also_repos)
        self.config_dir = config_dir
        self.flagship = Watcher(lambda: resolve_project(self.cwd, config_dir, session=pinned), pinned=pinned)
        self._list = list_worktrees
        self.ships: dict[Path, Watcher] = {}
        self.keys: dict[Path, str] = {}  # ship label and id prefix, kept for as long as the worktree is listed
        self._projs: dict[Path, Path] = {}  # each ship's project dir, resolved once per scan
        self._scanned_at: float | None = None
        self._main: Path | None = None  # the flagship repo's main checkout (git lists it first)
        self._own: Path | None = None  # the worktree the flagship runs in
        self.rex = rex
        self._heads_of = worktree_heads
        self._landed_check = landed
        self._heads: dict[Path, tuple[str | None, str | None]] | None = None  # the controller's last listing
        self._landed: list[str] = []  # landed ships not yet reported in a snapshot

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
        before = dict(self.keys)
        names = {p: p.name for p in paths if p != own and p.is_dir()}
        for repo in self.also_repos:
            main, *worktrees = self._list(repo) or [None]  # git lists the main checkout first
            for p in worktrees:
                if p != own and p not in names and p.is_dir():
                    names[p] = f"{main.name}:{p.name}"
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
        self.ships = {p: self.ships.get(p) or Watcher(lambda p=p: self._projs[p]) for p in paths}
        self._watch_landings(before, heads)

    def poll(self, now: float | None = None) -> Snapshot | None:
        now = time.time() if now is None else now
        snap = self.flagship.poll(now)
        if snap is None:
            return None
        if self._scanned_at is None or now - self._scanned_at >= RESCAN_S:
            self._scanned_at = now
            self._rescan()
        agents = list(snap.agents)
        if self.ships and agents:  # with no other ship nothing is labelled, and the view stays a lone Watcher's
            own = self._own
            agents[0] = replace(agents[0], worktree=own.name if own else "",
                                controller=own is not None and self._main is not None and _same(own, self._main))
        paths = {0: self._own or self.cwd} if agents else {}
        for path, watcher in self.ships.items():
            try:
                ship = watcher.poll(now)
            except Exception:  # one unreadable ship must not sink the flagship's view
                continue
            if ship is not None:
                paths[len(agents)] = path
                agents += _rename(ship, self.keys[path], path, self._main is not None and _same(path, self._main))
        # Only a controller's panel needs Rex often (it plays the fleet sounds); an agent's shows flags only.
        every = REFRESH_S if self.controller else AGENT_REFRESH_S
        statuses = self.rex.statuses(self._main, every) if self.rex is not None and self._main is not None else None
        if statuses:
            for i, path in paths.items():
                agents[i] = _mark_blocked(agents[i], path, statuses)
        landed, self._landed = tuple(self._landed), []
        return replace(snap, agents=agents, controller=self.controller, landed=landed)
