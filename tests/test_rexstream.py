"""RexLive (panel and Rex plan Task 15): one Rex event stream per panel stands in for the `__ships` poll, with a
snapshot at hello, on fleet changes and every RESYNC_S, and polling as the fallback. Unit tests use a fake stream,
FakeRunner and a fake clock; the private-server tests at the end run the real watch.lua."""
import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from agent_panel.fleet import Fleet
from agent_panel.rexstatus import REFRESH_S, STALE_S, RexStatus
from agent_panel.rexstream import (BACKOFF_S, HELLO_WAIT_S, RESNAP_MIN_S, RESYNC_S, SILENT_S, STABLE_S, RexLive,
                                   Stream, watch_argv)
from agent_panel.fleetevents import FleetEvents
from agent_panel.shipslog import ShipsLog
from agent_panel.sound import FleetCalls
from tests.test_fleet import flotilla, repo_with_worktrees
from tests.test_rexstatus import EXE, FakeRunner, ships_json
from tests.helpers import WAIT_S, wait_until

T0 = "2026-12-08T20:00:00.000000-07:00"


def at(seconds: float) -> str:
    """An updated_at `seconds` after T0, in the local-offset form Rex sends."""
    from datetime import datetime, timedelta
    return (datetime.fromisoformat(T0) + timedelta(seconds=seconds)).isoformat()


class FakeStream:
    """Stands in for rexstream.Stream: tests push lines and kill it."""
    made: list = []

    def __init__(self, argv, popen=None):
        self.argv, self.queue, self.started, self.stopped, self.dead = argv, [], False, False, False
        FakeStream.made.append(self)

    def start(self):
        self.started = True

    def lines(self):
        out, self.queue = self.queue, []
        return out

    def alive(self):
        return self.started and not self.stopped and not self.dead

    def stop(self):
        self.stopped = True

    def push(self, *lines):
        self.queue.extend(lines)


@pytest.fixture(autouse=True)
def fresh_streams():
    FakeStream.made = []
    yield


class HookRunner(FakeRunner):
    """FakeRunner that can run a hook as a __ships read starts (a line landing mid-read), and counts queue reads."""
    def __init__(self, out=""):
        super().__init__(out)
        self.hook, self.queue_calls = None, 0

    def __call__(self, argv, **kw):
        if argv[1:2] == ["queue"]:
            self.queue_calls += 1
        elif self.hook is not None:
            self.hook()
        return super().__call__(argv, **kw)


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def tick(self, s):
        self.t += s


def ship_status(state, since, kind=None, msg=None):
    return {"state": state, "kind": kind, "msg": msg, "updated_at": since, "app": "claude-code",
            "effective_app": "claude-code", "title": None, "progress": None, "owner": None}


def record_line(name, state, since, kind=None, msg=None, rid=None, block=None):
    rec = ship_status(state, since, kind, msg)
    return {"t": "status", "sid": "sid-" + name, "block": block or "blk-" + name, "id": rid, "record": rec}


def make(tmp_path, statuses=None, rex="/x/rex"):
    """A repo with worktrees alpha and beta (transcripts too), a RexStatus on a FakeRunner, and a RexLive on a fake
    stream with a fake clock (shared by both)."""
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa"), (beta, "sb")):
        flotilla(cfg, p, sid)
    clock = Clock()
    run = HookRunner(ships_json(root, {"alpha": alpha, "beta": beta}, statuses or {}))
    status = RexStatus(runner=run, exe=EXE, background=False, clock=clock)
    live = RexLive(status, rex=rex, stream=FakeStream, clock=clock)
    return root, cfg, run, clock, live


def ships_calls(run):
    return sum(1 for argv, _ in run.calls if argv[1:2] == ["__ships"])


def alpha_of(data):
    return next(s for s in data["ships"] if s["name"] == "alpha")


# ---- the stream lifecycle ----

def test_watch_argv_runs_the_packaged_watch_lua_without_autostart():
    argv = watch_argv("/opt/rex")
    assert argv[:4] == ["/opt/rex", "--autostart=false", "do", "--all"]
    assert argv[4] == os.path.realpath(Path(__file__).resolve().parent.parent / "agent_panel" / "lua" / "watch.lua")


def test_hello_takes_one_snapshot_and_serves_it(tmp_path):
    root, _, run, clock, live = make(tmp_path)
    assert live.read(root) is None  # the stream starts; nothing to serve before its hello
    assert ships_calls(run) == 0 and live.mode == "starting"
    (stream,) = FakeStream.made
    stream.push({"t": "hello", "v": 1})
    first = live.read(root)
    assert live.mode == "stream" and first is not None and ships_calls(run) == 1
    for _ in range(20):  # many polls, 10 s, no new __ships call
        clock.tick(0.5)
        stream.push({"t": "hb"})
        assert live.read(root) is not None
    assert ships_calls(run) == 1


def test_age_is_none_until_the_first_snapshot(tmp_path):
    """The sounds and the ship's log take their baseline on the first snapshot with an age: a hello or a heartbeat
    must not set it early."""
    root, _, run, clock, live = make(tmp_path)
    live.read(root)
    FakeStream.made[0].push({"t": "hello", "v": 1}, {"t": "hb"})
    run.code = 1  # the snapshot read fails
    live.read(root)
    assert live.age(root) is None
    run.code = 0
    clock.tick(10)
    FakeStream.made[0].push({"t": "hb"})
    live.read(root)
    assert live.age(root) is not None and live.age(root) < 1


def test_status_line_updates_the_ship_without_a_read(tmp_path):
    root, _, run, clock, live = make(tmp_path)
    live.read(root)
    stream = FakeStream.made[0]
    stream.push({"t": "hello", "v": 1})
    live.read(root)
    stream.push(record_line("alpha", "blocked", at(5), "question", "Which branch?"))
    clock.tick(0.5)
    a = alpha_of(live.read(root))
    assert (a["status"]["state"], a["status"]["msg"]) == ("blocked", "Which branch?")
    assert a["records"][0]["id"] is None and a["records"][0]["state"] == "blocked"
    assert ships_calls(run) == 1


def test_a_child_record_updates_records_only(tmp_path):
    root, _, run, clock, live = make(tmp_path, {"alpha": ship_status("working", at(1))})
    live.read(root)
    FakeStream.made[0].push({"t": "hello", "v": 1})
    live.read(root)
    FakeStream.made[0].push(record_line("alpha", "working", at(2), rid="sub/x"),
                            {"t": "status_removed", "sid": "sid-alpha", "block": "blk-alpha", "ids": ["gone"]})
    a = alpha_of(live.read(root))
    assert a["status"]["state"] == "working"
    assert [r.get("id") for r in a["records"]] == [None, "sub/x"]
    FakeStream.made[0].push({"t": "status_removed", "sid": "sid-alpha", "block": "blk-alpha", "ids": ["sub/x"]})
    assert [r.get("id") for r in alpha_of(live.read(root))["records"]] == [None]


def test_status_for_a_non_claude_block_is_ignored(tmp_path):
    root, _, run, clock, live = make(tmp_path)
    live.read(root)
    FakeStream.made[0].push({"t": "hello", "v": 1})
    live.read(root)
    FakeStream.made[0].push(record_line("alpha", "blocked", at(5), "question", "x", block="blk-tests"),
                            record_line("nobody", "blocked", at(5), "question", "x"))
    assert alpha_of(live.read(root))["status"] is None


def test_unknown_and_malformed_lines_are_ignored(tmp_path):
    root, _, run, clock, live = make(tmp_path)
    live.read(root)
    FakeStream.made[0].push({"t": "hello", "v": 1})
    before = json.dumps(live.read(root), sort_keys=True)
    FakeStream.made[0].push({"t": "something_new", "x": 1}, {"no": "type"}, {"t": "status"},
                            {"t": "status", "sid": "sid-alpha", "block": "blk-alpha", "record": "odd"},
                            {"t": "exit", "sid": 7}, {"t": "status_removed", "ids": 3}, "not a dict")
    assert json.dumps(live.read(root), sort_keys=True) == before


def test_an_older_status_line_never_replaces_a_newer_record(tmp_path):
    root, _, run, clock, live = make(tmp_path, {"alpha": ship_status("done", at(10))})
    live.read(root)
    FakeStream.made[0].push({"t": "hello", "v": 1})
    live.read(root)
    FakeStream.made[0].push(record_line("alpha", "working", at(5)))
    assert alpha_of(live.read(root))["status"]["state"] == "done"


def test_exit_line_sets_the_exit_code_and_marks_claude_gone(tmp_path):
    from agent_panel.tree import render_tree
    root, cfg, run, clock, live = make(tmp_path, {"alpha": ship_status("working", at(1))})
    fleet = Fleet(root, cfg, rex=live)
    fleet.poll()
    FakeStream.made[0].push({"t": "hello", "v": 1})
    fleet.poll()
    FakeStream.made[0].push({"t": "exit", "sid": "sid-alpha", "block": "blk-alpha", "code": 3})
    snap = fleet.poll()
    a = next(a for a in snap.agents if a.label == "alpha")
    assert (a.claude_gone, a.exit_code) == (True, 3)
    ls = render_tree(snap.agents, 80, 0, None, now=time.time()).plain.split("\n")
    i = next(i for i, line in enumerate(ls) if "alpha" in line)
    assert ls[i + 1].split(" · ")[0] == "   ↳ Claude exited (3)"


def test_session_line_triggers_one_resnapshot_at_most_every_two_seconds(tmp_path):
    root, _, run, clock, live = make(tmp_path)
    live.read(root)
    stream = FakeStream.made[0]
    stream.push({"t": "hello", "v": 1})
    live.read(root)
    assert ships_calls(run) == 1
    for _ in range(10):  # a fleet change every 0.4 s for 4 s (a new session, then renames of known ones)
        clock.tick(0.4)
        stream.push({"t": "session", "sid": "sid-alpha", "what": "label"})
        live.read(root)
    calls = ships_calls(run)
    assert 2 <= calls <= 1 + 4 / RESNAP_MIN_S + 1  # hello's, then at most one per RESNAP_MIN_S
    for _ in range(6):  # no change for 6 s: at most the one still owed
        clock.tick(1)
        live.read(root)
    assert ships_calls(run) <= calls + 1


def test_a_claude_block_process_change_is_no_fleet_change(tmp_path):
    """terminal.process_changed fires on every tool call in Claude's own block: only another block's (the Tests or
    Server tab's) counts."""
    root, _, run, clock, live = make(tmp_path)
    live.read(root)
    stream = FakeStream.made[0]
    stream.push({"t": "hello", "v": 1})
    live.read(root)
    for _ in range(10):
        clock.tick(RESNAP_MIN_S)
        stream.push({"t": "changed", "sid": "sid-alpha", "block": "blk-alpha"})
        live.read(root)
    assert ships_calls(run) == 1
    stream.push({"t": "changed", "sid": "sid-alpha", "block": "blk-tests"})
    clock.tick(RESNAP_MIN_S)
    live.read(root)
    assert ships_calls(run) == 2


def test_every_root_is_resynced_every_minute(tmp_path):
    root, _, run, clock, live = make(tmp_path)
    live.read(root)
    stream = FakeStream.made[0]
    stream.push({"t": "hello", "v": 1})
    live.read(root)
    for _ in range(int(RESYNC_S / 5) + 1):
        clock.tick(5)
        stream.push({"t": "hb"})
        live.read(root)
    assert ships_calls(run) == 2


def test_local_reads_keep_their_cadence_in_stream_mode(tmp_path):
    """The accepted adjustment: the stream skips only the __ships call. The heartbeat file, todo.json and
    `queue --json` are still read on their own cadence through the wrapped RexStatus."""
    root, _, run, clock, live = make(tmp_path)
    beats = []
    live.status._beat = lambda r, result: beats.append(clock()) or None
    live.read(root, REFRESH_S, heartbeat=True, todo=True, queue=True)
    FakeStream.made[0].push({"t": "hello", "v": 1})
    for _ in range(40):  # 20 s
        clock.tick(0.5)
        FakeStream.made[0].push({"t": "hb"})
        live.read(root, REFRESH_S, heartbeat=True, todo=True, queue=True)
    assert len(beats) >= 9  # every 2 s
    assert run.queue_calls >= 2  # every QUEUE_REFRESH_S (10 s; a failed read backs off as long)
    assert ships_calls(run) == 1  # the stream's snapshot stands in for __ships


def test_silent_stream_goes_stale_and_polling_takes_over(tmp_path):
    root, cfg, run, clock, live = make(tmp_path)
    live.read(root)
    stream = FakeStream.made[0]
    stream.push({"t": "hello", "v": 1})
    live.read(root)
    clock.tick(SILENT_S + 1)  # no line, not even a heartbeat
    live.read(root)
    assert live.mode == "poll" and stream.stopped
    calls = ships_calls(run)
    for _ in range(int(REFRESH_S / 0.5) * 3):
        clock.tick(0.5)
        live.read(root)
    assert ships_calls(run) >= calls + 2  # polling, on its cadence
    assert live.age(root) is not None


def test_a_dead_child_is_noticed_at_once(tmp_path):
    root, _, run, clock, live = make(tmp_path)
    live.read(root)
    stream = FakeStream.made[0]
    stream.push({"t": "hello", "v": 1})
    live.read(root)
    stream.dead = True  # Rex restarted: `server went away`
    clock.tick(0.5)
    live.read(root)
    assert live.mode == "poll"


def test_stream_restarts_with_backoff_and_resnapshots(tmp_path):
    root, _, run, clock, live = make(tmp_path)
    live.read(root)
    FakeStream.made[0].dead = True  # dies before hello: a failed start
    starts = []
    for _ in range(200):  # 20 s at 0.1 s
        clock.tick(0.1)
        live.read(root)
        if len(FakeStream.made) > len(starts) + 1:
            starts.append(round(clock() - 1000.0, 1))
            FakeStream.made[-1].dead = True
    gaps = [b - a for a, b in zip([0.0] + starts, starts)]
    assert [round(g) for g in gaps[:4]] == [BACKOFF_S[0], BACKOFF_S[1], BACKOFF_S[2], BACKOFF_S[3]]
    # A stream that comes back says hello: one new snapshot, and the stream serves again.
    for _ in range(int((BACKOFF_S[-1] + 2) / 0.5)):  # the next start, within the longest backoff
        clock.tick(0.5)
        live.read(root)
        if not FakeStream.made[-1].dead and live.mode == "starting":
            break
    s = FakeStream.made[-1]
    assert not s.dead and live.mode == "starting"
    calls = ships_calls(run)
    s.push({"t": "hello", "v": 1})
    live.read(root)
    assert live.mode == "stream" and ships_calls(run) == calls + 1


def test_a_child_that_never_says_hello_is_a_failed_start(tmp_path):
    root, _, run, clock, live = make(tmp_path)
    live.read(root)
    clock.tick(HELLO_WAIT_S + 0.1)
    live.read(root)
    assert live.mode == "poll" and FakeStream.made[0].stopped
    assert ships_calls(run) >= 1  # polling serves meanwhile


def test_the_backoff_resets_only_after_the_stream_stayed_up(tmp_path):
    root, _, run, clock, live = make(tmp_path)

    def cycle(up_for):
        live.read(root)
        s = FakeStream.made[-1]
        s.push({"t": "hello", "v": 1})
        live.read(root)
        for _ in range(int(up_for)):
            clock.tick(1)
            s.push({"t": "hb"})
            live.read(root)
        s.dead = True
        live.read(root)
        return live.retry_in()
    first = cycle(1)
    clock.tick(first + 0.01)
    second = cycle(1)
    assert second > first  # hello then death: the backoff still grows
    clock.tick(second + 0.01)
    assert cycle(STABLE_S + 1) == BACKOFF_S[0]  # up long enough: back to the first step


def test_no_rex_binary_is_poll_mode_from_the_start(tmp_path):
    root, _, run, clock, live = make(tmp_path, rex=None)
    assert live.read(root) is not None
    assert live.mode == "poll" and FakeStream.made == []


def test_rexlive_has_every_name_fleet_uses():
    import re
    src = (Path(__file__).resolve().parent.parent / "agent_panel" / "fleet.py").read_text()
    names = set(re.findall(r"self\.rex\.(\w+)", src))
    assert names, "fleet.py no longer uses self.rex"
    for n in names:
        assert hasattr(RexLive, n) or n in ("exe",), n
    live = RexLive(RexStatus(runner=FakeRunner(""), exe=EXE, background=False), rex=None)
    assert live.exe == EXE


# ---- no gap, no step back: the sounds and the ship's log at the consumer ----

def consumers(tmp_path, statuses):
    root, cfg, run, clock, live = make(tmp_path, statuses)
    fleet = Fleet(root, cfg, rex=live)
    events, calls, log = FleetEvents(), FleetCalls(), ShipsLog()  # as the app wires them: one FleetEvents
    rang, logged = [], []

    def poll():
        snap = fleet.poll()
        now = time.time()
        ev = events.update(snap, now)
        rang.append(calls.update(snap, ev))
        logged.extend(e.kind for e in log.update(snap, now, ev))
        if "blocked" in rang[-1]:
            calls.blocked_rang()
        return snap
    return root, cfg, run, clock, live, poll, rang, logged


def start(live, poll):
    poll()
    FakeStream.made[-1].push({"t": "hello", "v": 1})
    poll()
    poll()


@pytest.mark.parametrize("order", ["before", "between", "after"])
def test_one_checkin_per_turn_end_whatever_the_order(tmp_path, order):
    """alpha's turn ends (Rex: working -> done). The status line may arrive before a snapshot read starts, during
    it (the read still shows `working`), or after it: one check-in, and no sound or log line from the snapshot."""
    root, cfg, run, clock, live, poll, rang, logged = consumers(tmp_path, {"alpha": ship_status("working", at(1))})
    start(live, poll)
    assert logged == [] and not any(rang)
    stream = FakeStream.made[-1]
    working_json = run.out
    done = record_line("alpha", "done", at(30))
    if order == "before":
        stream.push(done)
        run.out = run.out.replace('"state": "working"', '"state": "done"').replace(at(1), at(30))
        stream.push({"t": "session", "sid": "sid-alpha", "what": "label"})
    elif order == "between":
        def during():  # the line lands while the read is under way; the read still says working
            stream.push(done)
            run.hook = None
        run.hook = during
        stream.push({"t": "session", "sid": "sid-alpha", "what": "label"})
    for _ in range(3):
        clock.tick(RESNAP_MIN_S)
        poll()
    if order == "after":
        stream.push(done)
        poll()
    for _ in range(6):
        clock.tick(RESNAP_MIN_S)
        stream.push({"t": "session", "sid": "sid-alpha", "what": "label"})
        poll()
    assert logged.count("checkin") == 1, (order, logged)
    assert working_json  # the snapshot path ran with the old record in "between"


def test_a_reconnect_or_a_fallback_rings_nothing_again(tmp_path):
    """beta is blocked when the panel starts (quiet), alpha blocks after: one thunder. Then the stream dies, the
    panel polls, and the stream comes back: no sound and no log line again."""
    root, cfg, run, clock, live, poll, rang, logged = consumers(
        tmp_path, {"beta": ship_status("blocked", at(0), "question", "Old?")})
    start(live, poll)
    stream = FakeStream.made[-1]
    stream.push(record_line("alpha", "blocked", at(20), "question", "Which branch?"))
    poll()
    assert sum("blocked" in r for r in rang) == 1 and logged.count("blocked") == 1
    # The poll read the panel falls back on is older than the stream's view: it hasn't seen alpha block yet.
    rang.clear()
    logged.clear()
    stream.dead = True
    for _ in range(4):
        clock.tick(0.5)
        poll()
    assert live.mode != "stream"  # polling (a new child may already be starting)
    # The poll catches up with Rex: alpha blocked, same episode.
    data = json.loads(run.out)
    alpha_of(data)["status"] = ship_status("blocked", at(20), "question", "Which branch?")
    run.out = json.dumps(data)
    for _ in range(int(30 / 0.5)):  # long enough for a backoff and a reconnect
        clock.tick(0.5)
        if FakeStream.made[-1] is not stream and not FakeStream.made[-1].queue:
            FakeStream.made[-1].push({"t": "hello", "v": 1}, {"t": "hb"})
        poll()
    assert live.mode == "stream"
    assert not any(rang) and logged == [], (rang, logged)


def test_fallback_keeps_the_patched_view_until_a_newer_read(tmp_path):
    root, _, run, clock, live = make(tmp_path)
    live.read(root)
    stream = FakeStream.made[0]
    stream.push({"t": "hello", "v": 1})
    live.read(root)
    stream.push(record_line("alpha", "blocked", at(5), "question", "Q"))
    live.read(root)
    run.code = 1  # Rex is restarting: polls fail
    stream.dead = True
    for _ in range(10):
        clock.tick(0.5)
        data = live.read(root)
        assert data is not None and alpha_of(data)["status"]["state"] == "blocked"
    assert live.age(root) >= 4.5  # aged from the last line: the header shows it going stale
    clock.tick(STALE_S)
    live.read(root)
    assert live.read(root) is None  # and past STALE_S it is gone, as a stale poll read is


# ---- the real child (private server only) ----

@pytest.mark.load_sensitive
def test_stream_child_exits_when_its_reader_goes(rex_server):
    s = Stream(watch_argv(str(rex_server.bin / "rex")))
    s.start()
    try:
        deadline = time.monotonic() + 10
        got = []
        while not any(line.get("t") == "hello" for line in got) and time.monotonic() < deadline:
            got += s.lines()
            time.sleep(0.05)
        assert any(line.get("t") == "hello" for line in got)
    finally:
        s.stop()
    # As when the panel dies: its end of the pipe closes, and the child stops at its next write (a heartbeat).
    p = subprocess.Popen(watch_argv(str(rex_server.bin / "rex")), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, text=True)
    try:
        assert json.loads(p.stdout.readline()) == {"t": "hello", "v": 1}
        p.stdout.close()
        t = time.monotonic()
        p.wait(10)
        assert time.monotonic() - t < 10
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
    s2 = Stream(watch_argv(str(rex_server.bin / "rex")))
    s2.start()
    time.sleep(1)
    t = time.monotonic()
    s2.stop()
    while s2.alive() and time.monotonic() - t < 3:
        time.sleep(0.05)
    assert not s2.alive() and time.monotonic() - t < 2


def test_stream_leaves_rex_as_it_found_it(world):
    from tests.test_outcomes import new
    from tests.test_ships import snapshot
    new(world, "a1")
    time.sleep(1)
    before = snapshot(world)
    s = Stream(watch_argv(str(world.server.bin / "rex")))
    s.start()
    try:
        time.sleep(3)
    finally:
        s.stop()
        wait_until(lambda: not s.alive(), fail=False)
    assert not s.alive()
    assert snapshot(world) == before


def live_fleet(world, rex_bin):
    from agent_panel.session import slug_dir
    from tests.test_outcomes import SESSION
    from tests.test_session import make_session
    cfg = world.tmp / "panel-cfg"
    for p in (world.repo, *[world.wt(n) for n in ("a1", "a2") if world.wt(n).exists()]):
        if not slug_dir(p.resolve(), cfg).exists():
            make_session(slug_dir(p.resolve(), cfg), "s-" + p.name)
    calls = {"n": 0}

    def runner(argv, **kw):
        if argv[1:2] == ["__ships"]:
            calls["n"] += 1
        from agent_panel.launcher import run_bounded
        return run_bounded(argv, **kw)
    live = RexLive(RexStatus(runner=runner, exe=str(SESSION), env=world.env, background=False), rex=rex_bin)
    return Fleet(world.repo, cfg, rex=live), live, calls


def test_a_status_change_reaches_the_model_without_a_poll(world):
    from tests.test_outcomes import Status, controller, new
    status = Status(world)  # installs the fake Claude whose Rex status the test sets
    controller(world)
    new(world, "a1")
    fleet, live, calls = live_fleet(world, str(world.server.bin / "rex"))
    try:
        assert wait_until(lambda: fleet.poll() and live.mode == "stream" and calls["n"] == 1)
        status.set("a1", "blocked", "question", "Which branch?")

        def blocked():
            a1 = next((a for a in fleet.poll().agents if a.label == "a1"), None)
            return a1 is not None and a1.status == "blocked" and a1.blocked_msg == "Which branch?"
        assert wait_until(blocked)
        assert calls["n"] == 1
    finally:
        live.stop()


def test_a_new_session_shows_up_through_a_resnapshot(world):
    from tests.test_outcomes import controller, new
    controller(world)
    new(world, "a1")
    fleet, live, calls = live_fleet(world, str(world.server.bin / "rex"))
    try:
        assert wait_until(lambda: fleet.poll() and live.mode == "stream")
        new(world, "a2")
        assert wait_until(lambda: any(a.label == "a2" for a in fleet.poll().agents))
    finally:
        live.stop()


def start_server(real, root):
    sock = root / "s"
    proc = subprocess.Popen([str(real), "server", "run", "--listen", str(sock), "--state-dir", str(root / "state"),
                             "--restore=false", "--config", str(root / "init.lua")],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    def up():
        assert proc.poll() is None, "throwaway server exited"
        return subprocess.run([str(real), "-S", str(sock), "--autostart=false", "ls", "--json"],
                              capture_output=True).returncode == 0
    wait_until(up, step=0.1)
    return proc


def test_a_rex_restart_falls_back_to_polling_and_comes_back(tmp_path):
    """Nate may restart Rex for an update: the stream ends, the panel polls (never a gap), and the stream comes back
    once Rex does. A throwaway server of its own, never the session's shared one."""
    import signal
    import tempfile
    from tests.rexserver import find_rex
    real = find_rex()
    if real is None:
        pytest.skip("Rex binary not found (set AGENT_HARBOR_REX)")
    root = Path(tempfile.mkdtemp(prefix="rx.", dir="/tmp"))
    (root / "init.lua").write_text("")
    shim = root / "rex"
    shim.write_text(f'#!/bin/sh\nexec "{real}" -S "{root / "s"}" --autostart=false "$@"\n')
    shim.chmod(0o755)
    proc = start_server(real, root)
    repo, (alpha, beta) = repo_with_worktrees(tmp_path)
    run = HookRunner(ships_json(repo, {"alpha": alpha, "beta": beta}, {}))
    live = RexLive(RexStatus(runner=run, exe=EXE, background=False), rex=str(shim))
    try:
        assert wait_until(lambda: live.read(repo) is not None and live.mode == "stream")
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(5)
        assert wait_until(lambda: live.read(repo) is not None and live.mode != "stream")
        polled = ships_calls(run)
        assert wait_until(lambda: live.read(repo) is not None and ships_calls(run) > polled + 1)
        proc = start_server(real, root)
        assert wait_until(lambda: live.read(repo) is not None and live.mode == "stream", timeout=40, step=0.5)
    finally:
        live.stop()
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(5)
        import shutil
        shutil.rmtree(root, ignore_errors=True)


def test_the_cli_builds_a_live_rex(monkeypatch):
    from agent_panel import cli
    seen = {}

    class App:
        def __init__(self, watcher, *a, **kw):
            seen["rex"] = watcher.rex

        def run(self):
            pass

    monkeypatch.setattr("agent_panel.app.AgentPanelApp", App)
    cli.main(["--no-sound"])
    assert isinstance(seen["rex"], RexLive) and isinstance(seen["rex"].status, RexStatus)
    assert seen["rex"].rex is None  # the tripwire: no test reaches the real `rex` on PATH
    assert seen["rex"]._stream is None  # the stream starts with the first read, never before


def test_the_panel_stops_its_stream_when_it_closes():
    import asyncio
    from agent_panel.app import AgentPanelApp
    stopped = []

    class Rex:
        def stop(self):
            stopped.append(True)

    class Watcher:
        rex = Rex()

        def poll(self, now=None):
            return None

    async def go():
        app = AgentPanelApp(Watcher(), Path("/proj/demo"))
        async with app.run_test(size=(60, 20)) as pilot:
            await pilot.pause(0.2)
    asyncio.run(go())
    assert stopped == [True]


def test_an_agents_panel_is_never_busier_than_its_poll(tmp_path):
    """A busy Tests tab changes its foreground process constantly. On an agent's panel (one read per 10 s when
    polling), fleet changes re-read at most once per that interval too."""
    from agent_panel.rexstatus import AGENT_REFRESH_S
    root, _, run, clock, live = make(tmp_path)
    live.read(root, AGENT_REFRESH_S)
    FakeStream.made[0].push({"t": "hello", "v": 1})
    live.read(root, AGENT_REFRESH_S)
    for _ in range(60):  # 30 s of a busy Tests tab
        clock.tick(0.5)
        FakeStream.made[0].push({"t": "changed", "sid": "sid-alpha", "block": "blk-tests"})
        live.read(root, AGENT_REFRESH_S)
    assert ships_calls(run) <= 1 + 30 / AGENT_REFRESH_S


def test_claude_exited_stays_through_the_next_snapshots(tmp_path):
    """After an exit line, the next __ships snapshot shows the session open with no Claude block but no exit code
    (only the stream saw it): Claude exited must not flicker off until two more reads."""
    root, cfg, run, clock, live = make(tmp_path, {"alpha": ship_status("working", at(1))})
    fleet = Fleet(root, cfg, rex=live)
    fleet.poll()
    stream = FakeStream.made[0]
    stream.push({"t": "hello", "v": 1})
    fleet.poll()
    stream.push({"t": "exit", "sid": "sid-alpha", "block": "blk-alpha", "code": 3})
    assert next(a for a in fleet.poll().agents if a.label == "alpha").claude_gone
    data = json.loads(run.out)
    alpha_of(data)["claude_block"], alpha_of(data)["status"] = None, None
    run.out = json.dumps(data)
    for _ in range(6):  # resnapshots: each shows no block and no exit code
        clock.tick(RESNAP_MIN_S)
        stream.push({"t": "session", "sid": "sid-alpha", "what": "label"})
        a = next(a for a in fleet.poll().agents if a.label == "alpha")
        assert a.claude_gone, live.serial(root)


def test_no_rex_mark_while_waiting_for_hello(tmp_path):
    """At panel start, inside Rex, the panel waits for the stream's hello before its first __ships read: that is not
    Rex missing, so the header has no `no rex`. A read skipping __ships doesn't count as tried."""
    from agent_panel.app import rex_mark
    root, cfg, run, clock, live = make(tmp_path)
    snap = Fleet(root, cfg, rex=live, in_rex=True).poll()
    assert live.mode == "starting" and not live.tried(root)
    assert rex_mark(snap) == ""
    live.status.read(root, ships=False)
    assert not live.status.tried(root)


@pytest.mark.parametrize("transcript_ends", [False, True])
def test_a_turn_end_behind_a_flood_of_lines_checks_in_once(tmp_path, transcript_ends):
    """More than BUFFER_MAX other lines (session renames, process changes) arrive between two snapshots, then alpha's
    turn ends (Rex: done; and, in the second case, its transcript's end_turn too). The next snapshot still reads
    `working`: the replay must keep the newest status line, and the log shows exactly one check-in."""
    from agent_panel.rexstream import BUFFER_MAX
    from agent_panel.session import slug_dir
    from tests.helpers import write_jsonl
    from tests.test_transcript import ended
    root, cfg, run, clock, live, poll, rang, logged = consumers(tmp_path, {"alpha": ship_status("working", at(1))})
    start(live, poll)
    stream = FakeStream.made[-1]
    clock.tick(RESNAP_MIN_S)
    flood = [{"t": "session", "sid": "sid-alpha", "what": "label"} if i % 2 else
             {"t": "changed", "sid": "sid-alpha", "block": "blk-tests"} for i in range(BUFFER_MAX + 50)]
    stream.push(*flood, record_line("alpha", "done", at(30)))
    if transcript_ends:
        transcript = slug_dir(Path(alpha_path(root)), cfg) / "sa.jsonl"
        with open(transcript, "a") as f:
            f.write(json.dumps(ended("all done")) + "\n")
    poll()  # the flood marks the fleet changed: a snapshot (still `working`) lands in this same poll
    for _ in range(4):
        clock.tick(RESNAP_MIN_S)
        poll()
    assert logged.count("checkin") == 1, logged


def alpha_path(root):
    return Path(str(root) + "-worktrees") / "alpha"


@pytest.mark.parametrize("line", [
    record_line("alpha", "working", at(9), block="blk-resumed"),  # `controller` resumed Claude into a new block
    {"t": "exit", "sid": "sid-alpha", "block": "blk-tests", "code": 1},  # the Tests tab's shell exited
], ids=["new-claude-block", "tests-shell-exit"])
def test_a_line_from_another_block_of_a_known_session_asks_for_a_snapshot(tmp_path, line):
    root, _, run, clock, live = make(tmp_path)
    live.read(root)
    FakeStream.made[0].push({"t": "hello", "v": 1})
    live.read(root)
    clock.tick(RESNAP_MIN_S)
    FakeStream.made[0].push(line)
    live.read(root)
    assert ships_calls(run) == 2
    assert alpha_of(live.read(root))["claude_block"] == "blk-alpha"  # applied to nothing: the snapshot decides


def test_the_exit_code_survives_the_snapshots_after_the_exit(tmp_path):
    """Claude's block has no exit option: once Claude exits, Rex reports child_exited with its code, then the block
    goes. The snapshots after that show no block and carry no code (only the stream saw it): the code must stay on
    the row ("Claude exited (0)") until a new Claude block appears."""
    root, cfg, run, clock, live = make(tmp_path, {"alpha": ship_status("working", at(1))})
    fleet = Fleet(root, cfg, rex=live)
    fleet.poll()
    stream = FakeStream.made[0]
    stream.push({"t": "hello", "v": 1})
    fleet.poll()
    stream.push({"t": "exit", "sid": "sid-alpha", "block": "blk-alpha", "code": 0})
    data = json.loads(run.out)
    alpha_of(data)["claude_block"], alpha_of(data)["status"] = None, None  # what Rex says once the block is gone
    run.out = json.dumps(data)
    for _ in range(int(RESYNC_S / RESNAP_MIN_S) + 5):  # the exit's own resnapshot, then a resync past a minute
        clock.tick(RESNAP_MIN_S)
        stream.push({"t": "hb"})
        a = next(a for a in fleet.poll().agents if a.label == "alpha")
        assert (a.claude_gone, a.exit_code) == (True, 0), live.serial(root)
    alpha_of(data)["claude_block"] = "blk-resumed"  # `controller` resumed Claude into a new block
    run.out = json.dumps(data)
    stream.push({"t": "session", "sid": "sid-alpha", "what": "label"})
    clock.tick(RESNAP_MIN_S)
    a = next(a for a in fleet.poll().agents if a.label == "alpha")
    assert (a.claude_gone, a.exit_code) == (False, None)


# ---- def-13: the panel's own session closed by hand (dormant until an undo, or until Rex closes it) ----

HOME_SID, BLOCK = "session:home", "block:pane"


class Whoami:
    """A fake `rex whoami --json`: `answer` is the session id it reports, None for a session closed but held (Rex
    answers without one), or False for a Rex that doesn't answer."""

    def __init__(self, answer=HOME_SID):
        self.answer, self.calls = answer, 0

    def __call__(self, argv, **kw):
        assert argv[1:] == ["--autostart=false", "whoami", "--json"] and kw["timeout"] > 0
        self.calls += 1
        if self.answer is False:
            return subprocess.CompletedProcess(argv, 1, "", "no server")
        d = {"instance_id": "i", "pid": 1}
        if self.answer is not None:
            d.update(session_id=self.answer, block_id=BLOCK)
        return subprocess.CompletedProcess(argv, 0, json.dumps(d), "")


def home_for(clock, who, env=None):
    from agent_panel.rexstream import Home
    return Home("/x/rex", env={"REX_BLOCK": BLOCK} if env is None else env, run=who, background=False, clock=clock)


def live_home(tmp_path, answer=HOME_SID):
    root, _, run, clock, live = make(tmp_path)
    who = Whoami(answer)
    live.home = home_for(clock, who)
    return root, run, clock, live, who


def test_whoami_reads_the_session_or_says_rex_holds_it_or_did_not_answer():
    from agent_panel.rexstream import whoami
    assert whoami("/x/rex", {}, Whoami()) == (True, HOME_SID)
    assert whoami("/x/rex", {}, Whoami(None)) == (True, None)  # closed, held for an undo
    assert whoami("/x/rex", {}, Whoami(False)) == (False, None)
    for out in ("not json", "[]", '{"session_id": "s"}'):  # no instance_id: not Rex's answer
        assert whoami("/x/rex", {}, lambda argv, **kw: subprocess.CompletedProcess(argv, 0, out, "")) == (False, None)

    def boom(argv, **kw):
        raise subprocess.TimeoutExpired(argv, 3)
    assert whoami("/x/rex", {}, boom) == (False, None)


def test_home_is_looked_up_off_the_first_read_and_retried_until_known(tmp_path):
    from agent_panel.rexstream import HOME_RETRY_S
    root, run, clock, live, who = live_home(tmp_path, answer=False)
    live.read(root)
    assert who.calls == 1 and live.home.sid is None
    clock.tick(1)
    live.read(root)
    assert who.calls == 1  # not before HOME_RETRY_S
    who.answer = HOME_SID
    FakeStream.made[0].push({"t": "hello", "v": 1})
    live.read(root)
    assert who.calls == 2 and live.home.sid == HOME_SID  # a hello asks at once
    for _ in range(4):
        clock.tick(HOME_RETRY_S)
        FakeStream.made[0].push({"t": "hb"})
        live.read(root)
    assert who.calls == 2  # known, and the stream is live: the stream will say


def test_home_is_never_asked_outside_a_rex_pane(tmp_path):
    root, _, run, clock, live = make(tmp_path)
    who = Whoami()
    live.home = home_for(clock, who, env={})
    live.read(root)
    assert who.calls == 0 and live.home_state() == "here"


def test_the_cli_follows_its_own_session(monkeypatch):
    from agent_panel import cli
    from agent_panel.rexstream import Home
    seen = {}

    class App:
        def __init__(self, watcher, *a, **kw):
            seen["rex"] = watcher.rex

        def run(self):
            pass

    monkeypatch.setattr("agent_panel.app.AgentPanelApp", App)
    cli.main(["--no-sound"])
    assert isinstance(seen["rex"].home, Home) and seen["rex"].home.active is False  # no rex in tests: never asked


def test_its_own_session_closed_makes_the_panel_dormant_and_an_undo_wakes_it(tmp_path):
    """The stream's destroyed line for its own session (another session's doesn't count): dormant, the stream child
    is stopped and none restarts; whoami every DORMANT_CHECK_S; the session back (an undo) wakes it, with a new
    stream at once and a fresh __ships read."""
    from agent_panel.rexstream import DORMANT_CHECK_S
    root, run, clock, live, who = live_home(tmp_path)
    live.read(root)
    stream = FakeStream.made[0]
    stream.push({"t": "hello", "v": 1})
    live.read(root)
    assert live.home.sid == HOME_SID and live.mode == "stream"
    stream.push({"t": "session", "sid": "session:other", "what": "destroyed"},
                {"t": "session", "sid": HOME_SID, "what": "label"})
    live.read(root)
    assert live.home_state() == "here"
    stream.push({"t": "session", "sid": HOME_SID, "what": "destroyed"})
    live.read(root)
    who.answer = None  # Rex holds the session: whoami answers without it
    assert live.home_state() == "dormant" and stream.stopped and live.mode == "poll"
    calls = who.calls
    for _ in range(2):  # a whoami every DORMANT_CHECK_S, however often it is looked at
        clock.tick(DORMANT_CHECK_S)
        assert live.home_state() == "dormant" and live.home_state() == "dormant" and who.calls == calls + 1
        calls = who.calls
    assert len(FakeStream.made) == 1  # no read restarts the stream while dormant
    who.answer = HOME_SID  # undone
    clock.tick(DORMANT_CHECK_S)
    assert live.home_state() == "dormant"  # this check brings it back...
    assert live.home_state() == "here"  # ...and the next look wakes it up
    before = ships_calls(run)
    live.read(root)
    assert len(FakeStream.made) == 2 and ships_calls(run) == before + 1


def test_a_dormant_panel_ends_once_rex_held_it_longer_than_it_ever_does(tmp_path):
    from agent_panel.rexstream import HOME_GRACE_S, MAX_HOLD_S
    root, run, clock, live, who = live_home(tmp_path)
    live.read(root)
    FakeStream.made[0].push({"t": "hello", "v": 1}, {"t": "session", "sid": HOME_SID, "what": "destroyed"})
    live.read(root)
    who.answer = None
    assert live.home_state() == "dormant"
    clock.tick(MAX_HOLD_S + HOME_GRACE_S - 1)
    assert live.home_state() == "dormant"
    clock.tick(2)
    assert live.home_state() == "ended"


def test_without_a_stream_a_read_finds_its_session_gone(tmp_path):
    """No live stream (never started, or failed): the read that checks the session (whoami, every HOME_CHECK_S)
    sees it gone, as the destroyed line would say."""
    from agent_panel.rexstream import HOME_CHECK_S
    root, _, run, clock, live = make(tmp_path, rex=None)  # no stream at all: polling only
    who = Whoami()
    live.home = home_for(clock, who)
    live.read(root)
    assert live.home.sid == HOME_SID and live.mode == "poll"
    who.answer = None
    clock.tick(HOME_CHECK_S - 1)
    live.read(root)
    assert live.home_state() == "here"
    clock.tick(1)
    live.read(root)
    assert live.home_state() == "dormant"


def test_a_rex_that_does_not_answer_never_makes_it_dormant(tmp_path):
    from agent_panel.rexstream import HOME_CHECK_S
    root, _, run, clock, live = make(tmp_path, rex=None)
    who = Whoami()
    live.home = home_for(clock, who)
    live.read(root)
    who.answer = False
    for _ in range(5):
        clock.tick(HOME_CHECK_S)
        live.read(root)
    assert live.home_state() == "here"


def test_an_answer_from_before_the_close_does_not_wake_it(tmp_path):
    """A whoami that started before the destroyed line can still name the session: it doesn't undo the close."""
    from agent_panel.rexstream import Home
    clock = Clock()

    def run(argv, **kw):
        home.destroyed(HOME_SID)  # the close lands while this whoami runs
        return Whoami()(argv, **kw)
    home = Home("/x/rex", env={"REX_BLOCK": BLOCK}, run=run, background=False, clock=clock)
    home.sid = HOME_SID
    clock.tick(1)
    home.ask(0)
    assert home.state() == "dormant"


def fleet_app(state):
    from agent_panel.fleet import Fleet

    class Rex:
        stopped = []

        def stop(self):
            Rex.stopped.append(True)

    class Panel(Fleet):  # the app's contract: Fleet.home_state and poll
        def __init__(self):
            self.rex, self.polls = Rex(), 0

        def home_state(self):
            return state[0]

        def poll(self, now=None):
            self.polls += 1
            return None
    return Panel(), Rex.stopped


def test_the_panel_sleeps_while_its_session_is_closed_and_wakes_on_an_undo():
    import asyncio
    from agent_panel.app import AgentPanelApp
    state = ["here"]
    w, stopped = fleet_app(state)

    async def go():
        app = AgentPanelApp(w, Path("/proj/demo"))
        async with app.run_test(size=(60, 20)) as pilot:
            await pilot.pause(0.6)
            assert w.polls >= 1 and app._timer is not None
            state[0] = "dormant"
            await pilot.pause(0.6)
            polls, frame = w.polls, app.frame
            await pilot.pause(1.2)
            assert app.is_running and w.polls == polls and app.frame == frame and app._timer is None
            state[0] = "here"
            deadline = time.monotonic() + WAIT_S
            while w.polls == polls and time.monotonic() < deadline:
                await pilot.pause(0.1)
            assert w.polls > polls and app._timer is not None
    asyncio.run(go())


def test_the_panel_exits_once_its_session_is_gone_for_good():
    import asyncio
    from agent_panel.app import AgentPanelApp
    state = ["here"]
    w, stopped = fleet_app(state)

    async def go():
        app = AgentPanelApp(w, Path("/proj/demo"))
        async with app.run_test(size=(60, 20)) as pilot:
            await pilot.pause(0.6)
            assert app.is_running
            state[0] = "ended"
            deadline = time.monotonic() + WAIT_S
            while app.is_running and time.monotonic() < deadline:
                await pilot.pause(0.1)
            assert not app.is_running
    asyncio.run(go())
    assert stopped


def test_a_rexlive_without_home_never_looks_its_session_up(tmp_path, monkeypatch):
    """The inbox follower's block feed (`agent-panel __blockfeed`) builds its RexLive without `home`: no `whoami`, and
    never dormant or ended, so it doesn't pay for the lookup or inherit the panel's exit."""
    import agent_panel.rexstream as rexstream

    def no_whoami(*a, **kw):
        raise AssertionError("whoami asked without home")
    monkeypatch.setattr(rexstream, "whoami", no_whoami)
    root, _, run, clock, live = make(tmp_path)
    assert live.home is None
    for _ in range(3):
        live.read(root)
        FakeStream.made[0].push({"t": "hello", "v": 1}, {"t": "session", "sid": HOME_SID, "what": "destroyed"})
        clock.tick(20)
    assert live.home_state() == "here"


def test_the_block_feed_returns_before_the_panel_builds_its_home(monkeypatch):
    from agent_panel import cli
    import agent_panel.rexstream as rexstream
    built = []
    monkeypatch.setattr(rexstream, "Home", lambda *a, **kw: built.append(True))
    monkeypatch.setattr("agent_panel.blockfeed.main", lambda argv: 0)
    assert cli.main(["__blockfeed"]) == 0 and built == []
