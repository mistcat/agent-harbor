"""Git progress and the last check-in per ship (panel and Rex plan Task 12): read-only git and an inbox listing, on a
background pass at most every PROGRESS_S, never on the drawing thread."""
import subprocess
import threading
import time
from pathlib import Path

from agent_panel.progress import PROGRESS_S, GitInfo, Progress, last_checkin


def git(*args, cwd):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout


def repo_and_worktree(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "repo"
    root.mkdir()
    git("init", "-q", "-b", "master", cwd=root)
    git("commit", "-q", "--allow-empty", "-m", "init", cwd=root)
    wt = tmp_path / "repo-worktrees" / "a1"
    git("worktree", "add", "-q", "-b", "agent/a1", str(wt), cwd=root)
    return root.resolve(), wt.resolve()


def test_git_info_counts_ahead_dirty_and_age(tmp_path):
    root, wt = repo_and_worktree(tmp_path)
    for i in range(3):
        (wt / f"f{i}").write_text(str(i))
        git("add", f"f{i}", cwd=wt)
        git("commit", "-q", "-m", f"c{i}", cwd=wt)
    (wt / "f0").write_text("changed")
    (wt / "new").write_text("untracked")
    at = int(git("log", "-1", "--format=%ct", cwd=wt))
    got = Progress(background=False).get({wt: root, root: root})
    assert got[wt] == GitInfo(ahead=3, dirty=2, commit_at=float(at))
    assert got[root].ahead == 0 and got[root].dirty == 0


class Recorder:
    def __init__(self, fail=(), slow=None):
        self.argvs, self.fail, self.slow = [], fail, slow

    def __call__(self, argv, **kw):
        self.argvs.append((argv, kw))
        if self.slow and self.slow in argv:
            raise subprocess.TimeoutExpired(argv, kw.get("timeout"))
        if any(f in argv for f in self.fail):
            return subprocess.CompletedProcess(argv, 1, "", "")
        if "symbolic-ref" in argv:
            return subprocess.CompletedProcess(argv, 1, "", "")
        if "rev-parse" in argv:
            return subprocess.CompletedProcess(argv, 0, "", "")
        if "status" in argv:
            return subprocess.CompletedProcess(argv, 0, " M a\n?? b\n?? c\n", "")
        if "rev-list" in argv:
            return subprocess.CompletedProcess(argv, 0, "4\n", "")
        if "log" in argv:
            return subprocess.CompletedProcess(argv, 0, "1700000000\n", "")
        return subprocess.CompletedProcess(argv, 1, "", "")


def test_status_never_takes_the_index_lock():
    run = Recorder()
    Progress(runner=run, background=False).get({Path("/w/a1"): Path("/w/repo")})
    status = [a for a, _ in run.argvs if "status" in a]
    assert status and all("--no-optional-locks" in a for a in status)
    assert all(kw.get("timeout") == 2 for _, kw in run.argvs)
    rev = next(a for a, _ in run.argvs if "rev-list" in a)
    assert rev[-1] == "master..HEAD"  # the repo's base, looked up in the same background pass


def test_a_timeout_or_failure_leaves_the_field_empty():
    got = Progress(runner=Recorder(fail=("rev-list",), slow="log"), background=False).get({Path("/w/a1"): Path("/r")})
    assert got[Path("/w/a1")] == GitInfo(ahead=None, dirty=3, commit_at=None)


def test_one_pass_per_five_seconds_off_the_callers_thread():
    """The caller gets the last result at once; a pass runs in the background at most every PROGRESS_S."""
    gate = threading.Event()
    seen_threads = []

    def runner(argv, **kw):
        seen_threads.append(threading.current_thread())
        gate.wait(5)
        return Recorder()(argv, **kw)

    clock = [100.0]
    p = Progress(runner=runner, clock=lambda: clock[0])
    ships = {Path("/w/a1"): Path("/r")}
    t0 = time.monotonic()
    assert p.get(ships) == {}  # nothing yet, and no wait
    assert time.monotonic() - t0 < 0.5
    gate.set()
    deadline = time.monotonic() + 5
    while not p.get(ships) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert p.get(ships)[Path("/w/a1")].ahead == 4
    assert threading.main_thread() not in seen_threads
    n = len(seen_threads)
    clock[0] += PROGRESS_S - 0.1
    p.get(ships)
    time.sleep(0.1)
    assert len(seen_threads) == n  # not due yet
    clock[0] += 0.2
    p.get(ships)
    deadline = time.monotonic() + 5
    while len(seen_threads) == n and time.monotonic() < deadline:
        time.sleep(0.02)
    assert len(seen_threads) > n


def test_last_checkin_is_that_agents_newest_report_read_or_not(tmp_path):
    inbox = tmp_path / "inbox"
    (inbox / "read").mkdir(parents=True)
    for name in ("a-1700000000", "a-1-1700000900", ".a-1.hook.9.tmp"):
        (inbox / name).write_text("x")
    for name in ("a-1700000500", "a-1700000100.42.1"):
        (inbox / "read" / name).write_text("x")
    assert last_checkin(inbox, "a") == 1700000500
    assert last_checkin(inbox, "a-1") == 1700000900
    assert last_checkin(inbox, "b") is None


def test_last_checkin_with_no_inbox_dir_is_none(tmp_path):
    assert last_checkin(tmp_path / "nowhere", "a") is None


def test_checkins_are_listed_in_the_same_pass(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "a1-1700000600").write_text("x")
    p = Progress(runner=Recorder(), background=False)
    p.get({Path("/w/a1"): Path("/r")}, checkins={Path("/w/a1"): (inbox, "a1")})
    assert p.checkins() == {Path("/w/a1"): 1700000600.0}
