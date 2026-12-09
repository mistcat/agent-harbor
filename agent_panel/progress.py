"""Git progress and the last check-in per ship, for the tree's second line (panel and Rex plan Task 12). Read-only.

Each pass runs, per ship worktree, three read-only git commands (each limited to 2 seconds):
`git --no-optional-locks status --porcelain` (dirty files; never takes the index lock), `git rev-list --count HEAD
^refs/heads/<base> ^refs/remotes/origin/<base>` (commits on neither copy of its repo's base, fleet.git_base, looked up
once per repo in the same pass, a ref that doesn't exist left out) and
`git log -1 --format=%ct` (the last commit's time). It also lists each agent's inbox and its read/ folder, names only,
for the newest report's time (last_checkin). A pass runs on a background thread at most every PROGRESS_S; `get`
returns the last pass's results at once, so the drawing thread never waits on git. A failed or slow command leaves
that field None."""
import os
import re
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from agent_panel.fleet import git_base

PROGRESS_S = 5.0
GIT_TIMEOUT_S = 2


@dataclass(frozen=True)
class GitInfo:
    ahead: int | None  # commits on HEAD not on the repo's base
    dirty: int | None  # `status --porcelain` lines: changed and untracked files
    commit_at: float | None  # the last commit's time, epoch seconds


REPORT_NAME = re.compile(r"(.+)-(\d+)(?:\.\d+)*")


def inbox_times(inbox: Path) -> dict[str, float]:
    """Each agent's newest report time in an inbox, read reports (inbox/read) included, from one listing of each
    folder: a file named `<name>-<epoch>`, with any `.<n>` suffixes (the hook's pid suffix, the archive's). From the
    name, not the file's mtime. A dotfile (a writer's temp file) is no report."""
    out: dict[str, float] = {}
    for d in (Path(inbox), Path(inbox) / "read"):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            m = None if n.startswith(".") else REPORT_NAME.fullmatch(n)
            if m:
                out[m.group(1)] = max(out.get(m.group(1), 0.0), float(m.group(2)))
    return out


def last_checkin(inbox: Path, name: str) -> float | None:
    """The newest report time of agent `name` in an inbox (inbox_times), or None."""
    return inbox_times(inbox).get(name)


class Progress:
    """`get(ships, checkins)` -> {worktree: GitInfo} from the last pass; a new pass starts when PROGRESS_S have passed
    since the last one started (in a background thread, or inline with background=False, for tests). `ships` maps each
    worktree to its repo's main checkout (for the base); `checkins` maps a worktree to (inbox, agent name)."""

    def __init__(self, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run, background: bool = True,
                 clock: Callable[[], float] = time.monotonic):
        self.runner = runner
        self.background = background
        self.clock = clock
        self._git: dict[Path, GitInfo] = {}
        self._checkins: dict[Path, float | None] = {}
        self._due = float("-inf")
        self._busy = False
        self._lock = threading.Lock()

    def _run(self, *argv: str) -> str | None:
        try:
            r = self.runner(list(argv), capture_output=True, text=True, timeout=GIT_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout if r.returncode == 0 else None

    def _base_refs(self, main: Path) -> list[str]:
        """The refs that hold the repo's base: the local branch and origin's copy, each only when it exists."""
        base = git_base(main, runner=self.runner)
        if base is None:
            return []
        name = base.removeprefix("origin/")
        return [ref for ref in (f"refs/heads/{name}", f"refs/remotes/origin/{name}")
                if self._run("git", "-C", str(main), "rev-parse", "--verify", "--quiet", ref) is not None]

    def _info(self, wt: Path, refs: list[str]) -> GitInfo:
        status = self._run("git", "-C", str(wt), "--no-optional-locks", "status", "--porcelain")
        count = self._run("git", "-C", str(wt), "rev-list", "--count", "HEAD", *(f"^{r}" for r in refs)) if refs else None
        last = self._run("git", "-C", str(wt), "log", "-1", "--format=%ct")

        def num(text, cast):
            try:
                return cast(text.strip())
            except (AttributeError, ValueError):
                return None
        dirty = None if status is None else sum(1 for line in status.splitlines() if line.strip())
        return GitInfo(ahead=num(count, int), dirty=dirty, commit_at=num(last, float))

    def _pass(self, ships: dict[Path, Path | None], checkins: dict[Path, tuple[Path, str]]) -> None:
        try:
            bases: dict[Path, list[str]] = {}
            git = {}
            for wt, main in ships.items():
                if main is not None and main not in bases:
                    bases[main] = self._base_refs(main)
                git[wt] = self._info(wt, bases.get(main, []) if main is not None else [])
            listings: dict[Path, dict[str, float]] = {}  # each inbox listed once per pass, however many ships share it
            seen = {}
            for wt, (inbox, name) in checkins.items():
                if inbox not in listings:
                    listings[inbox] = inbox_times(inbox)
                seen[wt] = listings[inbox].get(name)
            with self._lock:
                self._git, self._checkins = git, seen
        finally:
            with self._lock:
                self._busy = False

    def get(self, ships: dict[Path, Path | None],
            checkins: dict[Path, tuple[Path, str]] | None = None) -> dict[Path, GitInfo]:
        with self._lock:
            start = not self._busy and self.clock() >= self._due
            if start:
                self._busy, self._due = True, self.clock() + PROGRESS_S
        if start:
            args = (dict(ships), dict(checkins or {}))
            if self.background:
                threading.Thread(target=self._pass, args=args, daemon=True).start()
            else:
                self._pass(*args)
        with self._lock:
            return dict(self._git)

    def checkins(self) -> dict[Path, float | None]:
        """Each listed worktree's last check-in time from the last pass (None: no report)."""
        with self._lock:
            return dict(self._checkins)
