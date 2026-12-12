"""The inbox follower's block feed (feat-9, agent_panel/blockfeed.py): episodes by the panel's EpisodeRule, reports and
markers in the follower's format and files, the --now and --beat files, and the loop on a fake Rex stream."""
import argparse
import json
import os
import subprocess
import time
from pathlib import Path

from agent_panel import blockfeed
from agent_panel.blockfeed import BlockFeed
from agent_panel.episodes import FORGET_AFTER
from agent_panel.rexstatus import RexStatus
from agent_panel.rexstream import RexLive
from tests.test_rexstatus import EXE, FakeRunner
from tests.test_rexstream import Clock, FakeStream, fresh_streams, record_line  # noqa: F401  (fixture)

T1 = "2026-12-11T14:37:11.95058-07:00"
T2 = "2026-12-11T14:42:29.365825-07:00"


def ship(name, state=None, at=T1, kind="permission", msg="approve Bash: touch x", role="agent", open_=True):
    st = None if state is None else {"state": state, "kind": kind, "msg": msg, "updated_at": at}
    return {"name": name, "role": role, "session_id": "sid-" + name, "claude_block": "blk-" + name,
            "open": open_, "status": st}


def view(state_dir, *ships):
    return {"state": str(state_dir), "inbox": str(state_dir / "inbox"), "ships": list(ships)}


def setup(tmp_path):
    state = tmp_path / "state"
    inbox = tmp_path / "inbox"
    return state, inbox, BlockFeed(inbox, pid=4242, clock=lambda: 1765489031.0)


def reports(inbox: Path):
    return sorted(p.name for p in inbox.iterdir() if p.is_file() and not p.name.startswith(".")) \
        if inbox.exists() else []


def marker(state: Path, name: str):
    """A marker's episode (its first line), or None."""
    f = state / "blocked" / name
    return f.read_text().splitlines()[0] if f.exists() else None


def test_a_new_block_is_reported_once_with_its_marker(tmp_path):
    state, inbox, feed = setup(tmp_path)
    v = view(state, ship("alpha", "blocked"), ship("controller", "blocked", role="controller"))
    assert feed.step(v) == ["unfurl sid-alpha", "blocked sid-alpha"]
    assert reports(inbox) == ["alpha-1765489031"]
    body = (inbox / "alpha-1765489031").read_text()
    lines = body.splitlines()
    assert lines[0] == "agent: alpha" and lines[1].startswith("time:  ") and lines[2] == ""
    assert lines[3:] == ["blocked (permission): approve Bash: touch x"] and body.endswith("\n")
    assert marker(state, "alpha") == T1
    for _ in range(5):
        feed.step(v)
    assert reports(inbox) == ["alpha-1765489031"]  # the same episode: never again


def test_report_without_kind_and_with_a_long_quoted_message(tmp_path):
    state, inbox, feed = setup(tmp_path)
    msg = 'answer: "Which one?" ' + "x" * 3000
    feed.step(view(state, ship("alpha", "blocked", kind=None, msg=msg)))
    (f,) = reports(inbox)
    assert (inbox / f).read_text().splitlines()[3] == "blocked: " + msg


def test_a_new_updated_at_is_reported_again_even_with_the_same_question(tmp_path):
    state, inbox, feed = setup(tmp_path)
    feed.step(view(state, ship("alpha", "blocked", at=T1)))
    feed.clock = lambda: 1765489400.0
    feed.step(view(state, ship("alpha", "blocked", at=T2)))
    assert reports(inbox) == ["alpha-1765489031", "alpha-1765489400"]
    assert marker(state, "alpha") == T2


def test_unblocked_ends_the_episode_and_removes_the_marker(tmp_path):
    state, inbox, feed = setup(tmp_path)
    feed.step(view(state, ship("alpha", "blocked")))
    assert feed.step(view(state, ship("alpha", "working"))) == []
    assert marker(state, "alpha") is None
    feed.clock = lambda: 1765489500.0
    feed.step(view(state, ship("alpha", "blocked")))  # the same stamp after a real unblock: reported again
    assert len(reports(inbox)) == 2


def test_a_closed_agent_is_not_blocked(tmp_path):
    state, inbox, feed = setup(tmp_path)
    assert feed.step(view(state, ship("alpha", "blocked", open_=False))) == []
    assert reports(inbox) == []


def test_restart_with_markers_reports_nothing_again(tmp_path):
    state, inbox, feed = setup(tmp_path)
    feed.step(view(state, ship("alpha", "blocked")))
    again = BlockFeed(inbox, pid=4243, clock=lambda: 1765489999.0)
    again.step(view(state, ship("alpha", "blocked")))
    assert reports(inbox) == ["alpha-1765489031"]


def test_a_block_that_began_while_no_feed_ran_is_reported(tmp_path):
    """Not the panel's quiet baseline: the controller must hear of a block it missed."""
    state, inbox, feed = setup(tmp_path)
    feed.step(view(state, ship("alpha", "blocked"), ship("beta", "idle")))
    assert reports(inbox) == ["alpha-1765489031"]


def test_a_marker_the_follower_wrote_meanwhile_is_adopted_not_repeated(tmp_path):
    state, inbox, feed = setup(tmp_path)
    feed.step(view(state, ship("alpha", "idle")))  # the feed has loaded (no markers yet)
    (state / "blocked").mkdir(parents=True)
    (state / "blocked" / "alpha").write_text(T1 + "\n")  # the follower's poll reported it while the feed was blind
    feed.step(view(state, ship("alpha", "blocked")))
    assert reports(inbox) == []


def test_a_ship_missing_from_one_listing_keeps_its_marker(tmp_path):
    """The absent-listing fix: a failed worktree listing no longer repeats the report."""
    state, inbox, feed = setup(tmp_path)
    feed.step(view(state, ship("alpha", "blocked")))
    feed.step(view(state))  # one snapshot without alpha
    assert marker(state, "alpha") == T1
    feed.step(view(state, ship("alpha", "blocked")))
    assert reports(inbox) == ["alpha-1765489031"]


def test_a_missing_ship_never_loses_its_marker_to_absence(tmp_path):
    """Markers are removed only when a read shows the agent unblocked (or by `done`): no absence count, however many
    snapshots miss the ship, so a ship back with the same episode is never reported again."""
    state, inbox, feed = setup(tmp_path)
    feed.step(view(state, ship("alpha", "blocked")))
    for _ in range(FORGET_AFTER * 3):
        feed.step(view(state))
    assert marker(state, "alpha") == T1
    feed.step(view(state, ship("alpha", "blocked")))
    assert reports(inbox) == ["alpha-1765489031"]


# ---- two writers (the feed and a --once pass) on the same markers ----------------------------------------

def test_a_marker_records_its_episode_and_when(tmp_path):
    state, inbox, feed = setup(tmp_path)
    feed.step(view(state, ship("alpha", "blocked")))
    lines = (state / "blocked" / "alpha").read_text().splitlines()
    assert lines[0] == T1 and float(lines[1]) == 1765489031.0


def test_an_older_view_cannot_remove_a_newer_marker(tmp_path):
    """The feed reported from a newer read; a --once pass whose read was taken before then shows alpha idle: its
    removal is refused, so the next read doesn't report the episode again."""
    state, inbox, feed = setup(tmp_path)
    feed.step(view(state, ship("alpha", "blocked")))  # marker written at 1765489031
    poll = BlockFeed(inbox, pid=5555, clock=lambda: 1765489040.0)
    poll.step(view(state, ship("alpha", "idle")), at=1765489030.0)  # read before the marker was written
    assert marker(state, "alpha") == T1
    poll.step(view(state, ship("alpha", "blocked")), at=1765489041.0)
    assert reports(inbox) == ["alpha-1765489031"]
    poll.step(view(state, ship("alpha", "idle")), at=1765489042.0)  # a newer read: the episode is over
    assert marker(state, "alpha") is None
    assert not list((state / "blocked" / "claims").iterdir())  # its claims go with it


def test_two_writers_seeing_a_new_block_report_it_once(tmp_path):
    state, inbox, a = setup(tmp_path)
    b = BlockFeed(inbox, pid=os.getpid(), clock=lambda: 1765489032.0)
    a.step(view(state, ship("alpha", "idle")))
    b.step(view(state, ship("alpha", "idle")))
    a.pid = os.getpid()  # both alive: a's claim holds
    assert a.claim("alpha", T1) is True
    assert b.claim("alpha", T1) is False  # created exclusively: only one
    a._unclaim("alpha", T1)
    a.step(view(state, ship("alpha", "blocked")))
    b.step(view(state, ship("alpha", "blocked")))
    assert len(reports(inbox)) == 1


def test_a_claim_whose_writer_died_before_the_marker_is_taken_over(tmp_path):
    """A writer killed between its claim and its report must not lose the report."""
    state, inbox, feed = setup(tmp_path)
    feed.step(view(state, ship("alpha", "idle")))
    dead = subprocess.Popen(["true"])
    dead.wait()
    claims = state / "blocked" / "claims"
    claims.mkdir(parents=True)
    (claims / f"alpha@{blockfeed._safe(T1)}").write_text(f"{dead.pid}\n")
    feed.step(view(state, ship("alpha", "blocked")))
    assert reports(inbox) == ["alpha-1765489031"]


def test_a_live_writers_claim_is_respected(tmp_path):
    state, inbox, feed = setup(tmp_path)
    feed.step(view(state, ship("alpha", "idle")))
    claims = state / "blocked" / "claims"
    claims.mkdir(parents=True)
    (claims / f"alpha@{blockfeed._safe(T1)}").write_text(f"{os.getppid()}\n")  # alive: it is reporting
    feed.step(view(state, ship("alpha", "blocked")))
    assert reports(inbox) == []


def test_an_empty_fresh_claim_is_a_writer_filling_it(tmp_path):
    state, inbox, feed = setup(tmp_path)
    feed.step(view(state, ship("alpha", "idle")))
    claims = state / "blocked" / "claims"
    claims.mkdir(parents=True)
    (claims / f"alpha@{blockfeed._safe(T1)}").write_text("")
    feed.step(view(state, ship("alpha", "blocked")))
    assert reports(inbox) == []


def test_a_new_state_dir_starts_a_fresh_rule(tmp_path):
    state, inbox, feed = setup(tmp_path)
    feed.step(view(state, ship("alpha", "blocked")))
    other = tmp_path / "other-state"
    feed.step(view(other, ship("alpha", "blocked")))  # another repo's ships: its own markers, its own episodes
    assert len(reports(inbox)) == 2 and marker(other, "alpha") == T1


def test_valid_name_rejects_a_trailing_newline():
    assert blockfeed.valid_name("alpha") and not blockfeed.valid_name("alpha\n") and not blockfeed.valid_name("Alpha")


def test_reported_is_bounded(tmp_path):
    state, inbox, feed = setup(tmp_path)
    for i in range(blockfeed.REPORTED_MAX + 20):
        feed.reported.append(f"n{i}")
    assert len(feed.reported) == blockfeed.REPORTED_MAX


def test_invalid_names_and_undated_records_are_never_reported(tmp_path):
    state, inbox, feed = setup(tmp_path)
    lines = feed.step(view(state, ship("Bad_Name", "blocked"), ship("beta", "blocked", at=None)))
    assert reports(inbox) == []
    assert lines == ["blocked sid-Bad_Name", "blocked sid-beta"]  # still blocked sessions: never folded away


def test_an_earlier_schemes_key_file_is_removed(tmp_path):
    state, inbox, feed = setup(tmp_path)
    (state / "blocked").mkdir(parents=True)
    (state / "blocked" / "alpha.key").write_text('["question","x"]\n')
    feed.step(view(state, ship("alpha", "idle")))
    assert not (state / "blocked" / "alpha.key").exists()


def test_a_report_that_cannot_be_written_is_tried_again(tmp_path):
    state, inbox, feed = setup(tmp_path)
    inbox.parent.mkdir(parents=True, exist_ok=True)
    inbox.write_text("not a directory")
    feed.step(view(state, ship("alpha", "blocked")))
    assert marker(state, "alpha") is None  # report first, marker second: nothing recorded
    inbox.unlink()
    feed.step(view(state, ship("alpha", "blocked")))
    assert reports(inbox) == ["alpha-1765489031"] and marker(state, "alpha") == T1


def test_report_never_overwrites_a_report_with_the_same_name(tmp_path):
    state, inbox, feed = setup(tmp_path)
    inbox.mkdir(parents=True)
    (inbox / "alpha-1765489031").write_text("the Stop hook's\n")
    feed.step(view(state, ship("alpha", "blocked")))
    assert (inbox / "alpha-1765489031").read_text() == "the Stop hook's\n"
    assert "alpha-1765489031.4242" in reports(inbox)


def test_no_usable_view_gives_nothing(tmp_path):
    state, inbox, feed = setup(tmp_path)
    assert feed.step(None) is None
    assert feed.step({"state": "relative", "ships": []}) is None
    assert feed.step({"state": str(state)}) is None


# ---- the loop, on a fake Rex stream ----

def args_for(tmp_path):
    return argparse.Namespace(inbox=tmp_path / "inbox", launcher=EXE, root=tmp_path / "repo",
                              beat=tmp_path / "feed.beat", now=tmp_path / "blocked.now", interval=2.0)


def ships_out(state, *ships):
    return json.dumps(view(state, *ships))


class Probe:
    """A RexLive whose loop reads are counted and whose beat and now files are captured as each loop ends."""
    def __init__(self, live, args, on_loop=None):
        self.live, self.args, self.on_loop, self.beats, self.nows, self.n = live, args, on_loop, [], [], 0

    def __getattr__(self, k):
        return getattr(self.live, k)

    def read(self, root, every=2.0):
        if self.n:  # the files from the loop before
            self.beats.append(self.args.beat.read_text() if self.args.beat.exists() else None)
            self.nows.append(self.args.now.read_text() if self.args.now.exists() else None)
        if self.on_loop:
            self.on_loop(self.n)
        self.n += 1
        return self.live.read(root, every)


def test_run_reports_from_stream_lines_and_writes_beat_and_now(tmp_path):
    args = args_for(tmp_path)
    state = tmp_path / "state"
    run = FakeRunner(ships_out(state, ship("alpha", "idle")))
    live = RexLive(RexStatus(runner=run, exe=EXE, background=False, clock=Clock()), rex="/x/rex",
                   stream=FakeStream, clock=Clock())

    def on_loop(n):
        (stream,) = FakeStream.made or (None,)
        if n == 1:
            stream.push({"t": "hello", "v": 1})
        if n == 3:  # alpha blocks, seen only through the stream (no new __ships call)
            line = record_line("alpha", "blocked", T1, kind="question", msg="Which one?")
            stream.push(line)

    probe = Probe(live, args, on_loop)
    blockfeed.run(args, live=probe, loop_s=0, loops=6)
    assert sum(1 for a, _ in run.calls if a[1:2] == ["__ships"]) == 1
    assert reports(args.inbox) and len(reports(args.inbox)) == 1
    assert (args.inbox / reports(args.inbox)[0]).read_text().splitlines()[3] == "blocked (question): Which one?"
    assert probe.nows[-1] == "unfurl sid-alpha\nblocked sid-alpha\n"
    beat = dict(line.split("=", 1) for line in probe.beats[-1].splitlines())
    assert beat["pid"] == str(os.getpid()) and beat["mode"] == "stream" and beat["view"] == "ok"
    assert int(beat["at"]) > 0
    assert not args.beat.exists() and not args.now.exists()  # removed when the feed ends
    assert FakeStream.made[0].stopped


def test_run_before_any_read_beats_view_none(tmp_path):
    args = args_for(tmp_path)
    run = FakeRunner("", code=1)  # no Rex
    live = RexLive(RexStatus(runner=run, exe=EXE, background=False, clock=Clock()), rex=None, clock=Clock())
    probe = Probe(live, args)
    blockfeed.run(args, live=probe, loop_s=0, loops=3)
    assert all("view=none" in b for b in probe.beats) and all(n is None for n in probe.nows)
    assert reports(args.inbox) == []


def test_run_stops_when_its_parent_changes(tmp_path, monkeypatch):
    args = args_for(tmp_path)
    live = RexLive(RexStatus(runner=FakeRunner("", code=1), exe=EXE, background=False, clock=Clock()), rex=None,
                   clock=Clock())
    ppids = iter([100, 100, 1])
    monkeypatch.setattr(blockfeed.os, "getppid", lambda: next(ppids, 1))
    probe = Probe(live, args)
    blockfeed.run(args, live=probe, loop_s=0)  # no loop bound: ends on its own
    assert probe.n == 1


def test_agent_panel_cli_runs_the_feed(monkeypatch):
    from agent_panel import cli
    got = []
    monkeypatch.setattr(blockfeed, "main", lambda argv: got.append(argv) or 0)
    assert cli.main(["__blockfeed", "--inbox", "/i"]) == 0
    assert got == [["--inbox", "/i"]]


class StillLive:
    """A RexLive stand-in serving one view at a fixed age."""
    def __init__(self, view, age):
        self.view, self._age, self.mode, self.stopped = view, age, "poll", False

    def read(self, root, every=2.0):
        return self.view

    def age(self, root):
        return self._age

    def serial(self, root):
        return 1

    def stop(self):
        self.stopped = True


def test_an_old_view_decides_nothing(tmp_path):
    """While Rex is down the last view stands in for up to a minute: past VIEW_MAX_S its "not blocked" must not clear
    the marker the follower's poll just wrote, or the poll would report again every pass."""
    args = args_for(tmp_path)
    state = tmp_path / "state"
    (state / "blocked").mkdir(parents=True)
    (state / "blocked" / "alpha").write_text(T1 + "\n")
    live = StillLive(view(state, ship("alpha", "idle")), age=blockfeed.VIEW_MAX_S + 2)
    probe = Probe(live, args)
    blockfeed.run(args, live=probe, loop_s=0, loops=3)
    assert marker(state, "alpha") == T1
    beat = dict(line.split("=", 1) for line in probe.beats[-1].splitlines())
    assert beat["view"] == "stale" and float(beat["age"]) > blockfeed.VIEW_MAX_S
    assert all(n is None for n in probe.nows)


def test_a_fresh_view_does_decide(tmp_path):
    args = args_for(tmp_path)
    state = tmp_path / "state"
    (state / "blocked").mkdir(parents=True)
    (state / "blocked" / "alpha").write_text(T1 + "\n")
    probe = Probe(StillLive(view(state, ship("alpha", "idle")), age=1.0), args)
    blockfeed.run(args, live=probe, loop_s=0, loops=3)
    assert marker(state, "alpha") is None  # listed, not blocked: the episode is over
    assert "view=ok" in probe.beats[-1]


def test_an_unchanged_view_is_not_stepped(tmp_path, monkeypatch):
    args = args_for(tmp_path)
    state = tmp_path / "state"
    steps = []
    real = BlockFeed.step
    monkeypatch.setattr(BlockFeed, "step", lambda self, v, at=None: steps.append(1) or real(self, v, at))
    live = StillLive(view(state, ship("alpha", "idle"), ship("beta", "working")), age=1.0)
    blockfeed.run(args, live=Probe(live, args), loop_s=0, loops=10)
    assert len(steps) == 1  # idle: one step, then comparisons only
    live.view = view(state, ship("alpha", "blocked"), ship("beta", "working"))
    blockfeed.run(args, live=Probe(live, args), loop_s=0, loops=3)
    assert len(steps) == 2 and len(reports(args.inbox)) == 1


def test_a_failed_report_is_retried_on_an_unchanged_view(tmp_path):
    args = args_for(tmp_path)
    state = tmp_path / "state"
    args.inbox.parent.mkdir(parents=True, exist_ok=True)
    args.inbox.write_text("not a directory")
    live = StillLive(view(state, ship("alpha", "blocked")), age=1.0)

    def on_loop(n):
        if n == 3:
            args.inbox.unlink()  # the inbox can be written again
    blockfeed.run(args, live=Probe(live, args, on_loop), loop_s=0, loops=6)
    assert len(reports(args.inbox)) == 1 and marker(state, "alpha") == T1


def test_once_checks_and_writes_now(tmp_path):
    args = args_for(tmp_path)
    args.once = True
    state = tmp_path / "state"
    assert blockfeed.once(args, fetch=lambda root: view(state, ship("alpha", "blocked"))) == 0
    assert len(reports(args.inbox)) == 1
    assert args.now.read_text() == "unfurl sid-alpha\nblocked sid-alpha\n"
    assert blockfeed.once(args, fetch=lambda root: view(state, ship("alpha", "blocked"))) == 0
    assert len(reports(args.inbox)) == 1  # a later pass: the marker holds it
    assert blockfeed.once(args, fetch=lambda root: None) == 3  # no read: nothing decided, no --now


def test_probe_answers(capsys):
    assert blockfeed.main(["--probe"]) == 0
    assert capsys.readouterr().out.strip() == blockfeed.PROBE_REPLY


RACER = """
import json, sys, time
from pathlib import Path
from agent_panel.blockfeed import BlockFeed
state, inbox, go, episode = sys.argv[1:5]
v = {"state": state, "ships": [{"name": "alpha", "role": "agent", "session_id": "sid-alpha", "open": True,
     "status": {"state": "blocked", "kind": "question", "msg": "Race?", "updated_at": episode}}]}
while not Path(go).exists():
    time.sleep(0.001)
BlockFeed(Path(inbox)).step(v)
"""


def test_writers_racing_on_one_new_block_report_it_once(tmp_path):
    """Eight writers (a feed and --once passes, say) see the same new episode at the same moment: one report."""
    import sys
    state, inbox = tmp_path / "state", tmp_path / "inbox"
    root = Path(blockfeed.__file__).resolve().parent.parent
    for round_ in range(5):
        go = tmp_path / f"go-{round_}"
        episode = f"2026-12-11T10:00:0{round_}.000000-07:00"
        procs = [subprocess.Popen([sys.executable, "-c", RACER, str(state), str(inbox), str(go), episode],
                                  env={**os.environ, "PYTHONPATH": str(root)}) for _ in range(8)]
        time.sleep(0.5)  # all started and waiting on the go file
        go.write_text("")
        assert all(p.wait(timeout=30) == 0 for p in procs)
        assert len(reports(inbox)) == round_ + 1, (round_, reports(inbox))


def test_new_code_reads_an_old_one_line_marker(tmp_path):
    """Markers written before follow-up 1 hold the episode alone: still the same episode (no report again), and
    counted as written long ago, so a read showing the agent unblocked removes it."""
    state, inbox, feed = setup(tmp_path)
    (state / "blocked").mkdir(parents=True)
    (state / "blocked" / "alpha").write_text(T1 + "\n")
    feed.step(view(state, ship("alpha", "blocked")))
    assert reports(inbox) == []
    assert BlockFeed(inbox).step(view(state, ship("alpha", "blocked"))) is not None and reports(inbox) == []
    feed.step(view(state, ship("alpha", "idle")))
    assert marker(state, "alpha") is None
