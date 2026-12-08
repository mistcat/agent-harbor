"""A controller's panel reads the queue (`agent-session queue --json`) on its Rex refresh, by the heartbeat read's rules:
asked only for a controller's main checkout, at most every 10 s, bounded at 5 s, last, after the Rex, beat and todo
results are stored; a failed read keeps the last good view for 60 s. Fake runner only."""
import json
import subprocess
import threading
import time

from agent_panel.queuedata import UNREAD, UpNextView, parse_queue
from agent_panel.rexstatus import (BACKOFF_S, QUEUE_MAX_BYTES, QUEUE_REFRESH_S, QUEUE_TIMEOUT_S, STALE_S,
                                   RexStatus)
from tests.test_fleet import flotilla, repo_with_worktrees
from tests.test_rexstatus import ships_json
from tests.upnexthelp import EXE, SHIPS, ArgvRunner, item, model


def test_parse_queue_accepts_version_one_only():
    v = parse_queue(json.dumps(model(items=[item("a")], suggestions=[{"sid": "s1"}])))
    assert v.items[0]["id"] == "a" and v.suggestions == 1 and v.nudge is True and v.low == 1
    assert isinstance(v, UpNextView) and not v.unread
    for out in ("not json", "[]", '{"version": 2, "items": [], "config": {}}', '{"version": 1, "config": {}}',
                '{"version": 1, "items": [{"id": 3}], "config": {}}', '{"version": 1, "items": [], "config": []}',
                '{"version": 1, "items": ["a"], "config": {}}', ""):
        assert parse_queue(out) is None, out


def test_parse_queue_reads_the_fields_up_next_uses():
    src = {"type": "roadmap-file", "name": "ROADMAP.md", "age": 7200, "stale": False, "error": None}
    v = parse_queue(json.dumps(model(exists=False, setup_done=False, source=src,
                                     config={"nudge": False, "low": 3})))
    assert (v.exists, v.setup_done, v.nudge, v.low, v.source) == (False, False, False, 3, src)
    assert UNREAD.unread and UNREAD.items == () and not UNREAD.nudge


def test_the_queue_is_read_only_when_asked_and_bounded(tmp_path):
    run = ArgvRunner({"__ships": SHIPS, "queue": json.dumps(model(items=[]))})
    clock = [100.0]
    rs = RexStatus(runner=run, exe=EXE, background=False, clock=lambda: clock[0])
    rs.read(tmp_path, queue=False)
    assert rs.queue(tmp_path) is None and not run.calls_for("queue") and not rs.queue_tried(tmp_path)
    clock[0] += 2  # the queue rides the next Rex refresh
    rs.read(tmp_path, queue=True)
    (argv, kw), = run.calls_for("queue")
    assert argv == [EXE, "queue", "--json"] and kw["timeout"] == QUEUE_TIMEOUT_S == 5.0
    assert kw["cwd"] == str(tmp_path)
    assert kw["env"]["AGENT_SESSION_NO_AUTOSTART"] == "1" and kw["stdin"] == kw["stderr"] == subprocess.DEVNULL
    assert rs.queue(tmp_path).items == () and rs.queue_tried(tmp_path)


def test_every_ten_seconds_and_last_good_for_sixty(tmp_path):
    clock = [100.0]
    run = ArgvRunner({"__ships": SHIPS, "queue": json.dumps(model(items=[item("a")]))})
    rs = RexStatus(runner=run, exe=EXE, background=False, clock=lambda: clock[0])
    for t in (100.0, 102.0, 104.0):
        clock[0] = t
        rs.read(tmp_path, queue=True)
    assert len(run.calls_for("queue")) == 1 and len(run.calls_for("__ships")) == 3
    clock[0] = 100.0 + QUEUE_REFRESH_S
    rs.read(tmp_path, queue=True)
    assert len(run.calls_for("queue")) == 2
    good_at = clock[0]
    run.answers["queue"] = "not json"
    clock[0] += QUEUE_REFRESH_S
    rs.read(tmp_path, queue=True)
    assert len(run.calls_for("queue")) == 3 and rs.queue(tmp_path).items[0]["id"] == "a"  # the last good view
    clock[0] += 2  # a failed read waits BACKOFF_S, not QUEUE_REFRESH_S, before the next; the __ships reads go on
    rs.read(tmp_path, queue=True)
    assert len(run.calls_for("queue")) == 3
    clock[0] = good_at + QUEUE_REFRESH_S + BACKOFF_S
    rs.read(tmp_path, queue=True)
    assert len(run.calls_for("queue")) == 4
    clock[0] = good_at + STALE_S
    assert rs.queue(tmp_path) is not None
    clock[0] = good_at + STALE_S + 0.1
    assert rs.queue(tmp_path) is None and rs.queue_tried(tmp_path)


def test_a_queue_read_that_raises_or_overflows_never_stops_the_refreshes(tmp_path):
    for bad in (OSError("boom"), subprocess.TimeoutExpired("x", 5), "x" * (QUEUE_MAX_BYTES + 1),
                json.dumps(model()) + " " * QUEUE_MAX_BYTES):
        clock = [100.0]
        run = ArgvRunner({"__ships": SHIPS, "queue": bad})
        rs = RexStatus(runner=run, exe=EXE, background=False, clock=lambda: clock[0])
        assert rs.read(tmp_path, queue=True) is not None  # the __ships result is stored
        assert rs.queue(tmp_path) is None and rs.queue_tried(tmp_path)
        clock[0] += 2
        rs.read(tmp_path, queue=True)
        assert len(run.calls_for("__ships")) == 2  # the root is free: the next refresh started


def test_a_non_zero_exit_is_no_result(tmp_path):
    class Failing(ArgvRunner):
        def __call__(self, argv, **kw):
            r = super().__call__(argv, **kw)
            return subprocess.CompletedProcess(argv, 1 if argv[1] == "queue" else 0, r.stdout, None)
    rs = RexStatus(runner=Failing({"__ships": SHIPS, "queue": json.dumps(model())}), exe=EXE, background=False)
    rs.read(tmp_path, queue=True)
    assert rs.queue(tmp_path) is None


def test_a_refresh_not_asked_for_the_queue_keeps_the_stored_one(tmp_path):
    clock = [100.0]
    run = ArgvRunner({"__ships": SHIPS, "queue": json.dumps(model(items=[item("a")]))})
    rs = RexStatus(runner=run, exe=EXE, background=False, clock=lambda: clock[0])
    rs.read(tmp_path, queue=True)
    stored = rs.queue(tmp_path)
    clock[0] += QUEUE_REFRESH_S
    rs.read(tmp_path, queue=False)
    assert len(run.calls_for("queue")) == 1 and rs.queue(tmp_path) == stored


def test_rex_results_are_stored_before_the_queue_call(tmp_path):
    gate = threading.Event()
    run = ArgvRunner({"__ships": SHIPS, "queue": (gate, json.dumps(model(items=[item("a")])))})
    rs = RexStatus(runner=run, exe=EXE, background=True)
    rs.read(tmp_path, queue=True)
    deadline = time.monotonic() + 5
    while rs.read(tmp_path, queue=True) is None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert rs.read(tmp_path, queue=True)["prefix"] == "p-"  # the __ships object, while the queue call blocks
    assert rs.queue(tmp_path) is None and len(run.calls_for("__ships")) == 1  # the root stays busy
    gate.set()
    while rs.queue(tmp_path) is None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert rs.queue(tmp_path).items[0]["id"] == "a"


def fleet_runner(root, worktrees, queue_out):
    return ArgvRunner({"__ships": ships_json(root, worktrees, {}), "queue": queue_out})


def test_only_a_controllers_fleet_asks(tmp_path):
    from agent_panel.fleet import Fleet
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for name, p in {"root": root, "alpha": alpha}.items():
        flotilla(cfg, p, "s-" + name)
    out = json.dumps(model(items=[item("alpha", agent="alpha")]))

    ctl_run = fleet_runner(root, {"alpha": alpha, "beta": beta}, out)
    snap = Fleet(root, cfg, rex=RexStatus(runner=ctl_run, exe=EXE, background=False)).poll()
    assert snap.controller and snap.queue.items[0]["agent"] == "alpha"
    assert [kw["cwd"] for _, kw in ctl_run.calls_for("queue")] == [str(root)]

    agent_run = fleet_runner(root, {"alpha": alpha, "beta": beta}, out)
    snap = Fleet(alpha, cfg, rex=RexStatus(runner=agent_run, exe=EXE, background=False)).poll()
    assert not snap.controller and snap.queue is None and not agent_run.calls_for("queue")


def test_an_also_repo_read_never_asks(tmp_path):
    from agent_panel.fleet import Fleet
    root, (alpha,) = repo_with_worktrees(tmp_path, names=("alpha",))
    other, (gamma,) = repo_with_worktrees(tmp_path, names=("gamma",), repo="other")
    cfg = tmp_path / "cfg"
    flotilla(cfg, root, "s-root")

    class ByRoot(ArgvRunner):
        def __call__(self, argv, **kw):
            self.answers["__ships"] = (ships_json(other, {"gamma": gamma}, {}) if kw["cwd"] == str(other)
                                       else ships_json(root, {"alpha": alpha}, {}))
            return super().__call__(argv, **kw)
    run = ByRoot({"queue": json.dumps(model())})
    snap = Fleet(root, cfg, also_repos=[other], rex=RexStatus(runner=run, exe=EXE, background=False)).poll()
    assert snap.controller and snap.queue is not None
    assert {kw["cwd"] for _, kw in run.calls_for("__ships")} == {str(root), str(other)}
    assert [kw["cwd"] for _, kw in run.calls_for("queue")] == [str(root)]


def test_a_tried_read_with_no_good_view_is_unread(tmp_path):
    from agent_panel.fleet import Fleet
    root, (alpha,) = repo_with_worktrees(tmp_path, names=("alpha",))
    cfg = tmp_path / "cfg"
    flotilla(cfg, root, "s-root")
    rex = RexStatus(runner=fleet_runner(root, {"alpha": alpha}, "not json"), exe=EXE, background=False)
    assert Fleet(root, cfg, rex=rex).poll().queue is UNREAD
    # Before any queue read has finished there is no view at all (no Up next yet), not UNREAD.
    never = RexStatus(runner=fleet_runner(root, {"alpha": alpha}, "x"), exe=None, background=False)
    assert Fleet(root, cfg, rex=never).poll().queue is None
