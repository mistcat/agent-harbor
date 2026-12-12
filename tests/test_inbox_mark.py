"""The controller's panel marks whether the inbox follower runs, from its heartbeat file (named by the `heartbeat` key
of `agent-session __ships --json --wide`, else <inbox>.heartbeat for an older agent-session). Read-only, through a fake runner: no Rex server."""
import asyncio
import json
import os
import subprocess
import time
from pathlib import Path

from agent_panel.app import AgentPanelApp, HeaderParts, fit_header, inbox_mark
from agent_panel.fleet import Fleet
from agent_panel.rexstatus import BACKOFF_S, STALE_S, RexStatus
from agent_panel.statefiles import BEAT_CAP_S, BEAT_FUTURE_S, heartbeat_path, inbox_watching, pid_alive, read_heartbeat
from agent_panel.session import Snapshot
from tests.test_fleet import flotilla, repo_with_worktrees
from tests.test_rexstatus import EXE, FakeRunner, SeqRunner, ships_json
from tests.helpers import polled


def write_beat(inbox: Path, at: float, interval: float = 2, pid: int | None = None, watched=None) -> Path:
    """A beat file at <inbox>.heartbeat; `watched` adds the inbox= line a new follower writes."""
    pid = os.getpid() if pid is None else pid
    p = Path(str(inbox) + ".heartbeat")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"pid={pid}\nat={int(at)}\ninterval={interval}\n" + (f"inbox={watched}\n" if watched else ""))
    return p


def ships_with_inbox(root: Path, worktrees: dict, inbox: Path | str | None) -> str:
    data = json.loads(ships_json(root, worktrees, {}))
    data["inbox"] = str(inbox) if inbox is not None else None
    return json.dumps(data)


# ---- the rule ----

def b(age, interval=2, alive=True, now=1_000_000.0):
    return {"pid": 1, "at": now - age, "interval": interval, "alive": alive}


def test_a_fresh_beat_from_a_live_pid_reads_watching():
    assert inbox_watching(b(5), 1_000_000.0) is True


def test_an_old_beat_reads_not_watching():
    assert inbox_watching(b(31), 1_000_000.0) is False


def test_a_killed_pid_with_a_fresh_beat_reads_not_watching():
    assert inbox_watching(b(1, alive=False), 1_000_000.0) is False
    assert inbox_watching({"pid": 1, "at": 999_999.0, "interval": 2}, 1_000_000.0) is False  # never checked


def test_a_live_pid_with_a_long_interval_reads_watching():
    # A healthy --interval 30 follower whose __ships call ran to its 90 s limit: 120 s between beats.
    assert inbox_watching(b(130, interval=30), 1_000_000.0) is True
    assert inbox_watching(b(170, interval=30), 1_000_000.0) is False


def test_a_huge_interval_cannot_stretch_the_window_past_the_cap():
    assert inbox_watching(b(BEAT_CAP_S - 1, interval=600), 1_000_000.0) is True
    assert inbox_watching(b(BEAT_CAP_S + 1, interval=600), 1_000_000.0) is False


def test_a_future_beat_is_fresh_only_within_the_tolerance():
    assert inbox_watching(None, 1_000_000.0) is False
    assert inbox_watching(b(-BEAT_FUTURE_S), 1_000_000.0) is True
    assert inbox_watching(b(-BEAT_FUTURE_S - 1), 1_000_000.0) is False


def test_pid_alive():
    assert pid_alive(os.getpid()) is True
    assert pid_alive(1) is True  # launchd/init: another user's process (PermissionError) still counts as alive
    dead = subprocess.Popen(["true"])
    dead.wait()  # reaped: its pid is gone
    assert pid_alive(dead.pid) is False
    assert pid_alive(0) is False and pid_alive(-1) is False  # never a process group


def test_the_file_sits_beside_the_inbox_and_bad_files_read_as_none(tmp_path):
    assert heartbeat_path({"inbox": "/s/inbox/"}) == Path("/s/inbox.heartbeat")  # an older launcher's
    assert heartbeat_path({"inbox": "relative/inbox"}) is None and heartbeat_path(None) is None
    assert heartbeat_path({"inbox": "/s/box", "heartbeat": "/t/inbox.heartbeat"}) == Path("/t/inbox.heartbeat")
    # A key that is there but unusable names no file: no fallback to one no follower writes.
    for bad in ("rel/inbox.heartbeat", "", "/", 5, None):
        assert heartbeat_path({"inbox": "/s/box", "heartbeat": bad}) is None, bad
    p = tmp_path / "inbox.heartbeat"
    assert read_heartbeat(p) is None  # no file
    p.write_text("pid=1\nat=12\ninterval=.5\n")
    assert read_heartbeat(p) == {"pid": 1, "at": 12.0, "interval": 0.5}
    p.unlink()
    os.mkfifo(p)
    assert read_heartbeat(p) is None  # not a regular file: never blocks
    p.unlink()
    for bad in ("", "garbage", "pid=1\nat=x\ninterval=2\n", "pid=1\nat=12\ninterval=0\n", "pid=1\nat=12\n"):
        p.write_text(bad)
        assert read_heartbeat(p) is None, bad


# ---- RexStatus reads it on its refresh ----

def test_rexstatus_reads_the_beat_through_the_inbox_key(tmp_path):
    inbox = tmp_path / "state" / "inbox"
    write_beat(inbox, 1000, interval=30)
    rex = RexStatus(runner=FakeRunner(ships_with_inbox(tmp_path, {}, inbox)), exe=EXE, background=False)
    rex.read(tmp_path, heartbeat=True)
    assert rex.inbox(tmp_path) == str(inbox)
    assert rex.heartbeat(tmp_path) == {"pid": os.getpid(), "at": 1000.0, "interval": 30.0, "alive": True}


def test_rexstatus_reads_the_beat_where_ships_names_it(tmp_path):
    """agent-session names the heartbeat path itself (__ships --wide's `heartbeat` key, def-4): the panel reads
    that file, not the one beside the inbox."""
    inbox = tmp_path / "repo" / "box"
    named = write_beat(tmp_path / "state" / "inbox", 1000, interval=7)
    write_beat(inbox, 2000)  # a stale file beside the inbox, from an older follower
    data = json.loads(ships_with_inbox(tmp_path, {}, inbox))
    data["heartbeat"] = str(named)
    rex = RexStatus(runner=FakeRunner(json.dumps(data)), exe=EXE, background=False)
    rex.read(tmp_path, heartbeat=True)
    assert rex.heartbeat(tmp_path)["at"] == 1000.0 and rex.heartbeat(tmp_path)["interval"] == 7.0
    assert rex.inbox(tmp_path) == str(inbox)


def test_an_older_launcher_without_the_key_falls_back_to_beside_the_inbox(tmp_path):
    inbox = tmp_path / "state" / "inbox"
    write_beat(inbox, 1000)
    rex = RexStatus(runner=FakeRunner(ships_with_inbox(tmp_path, {}, inbox)), exe=EXE, background=False)
    rex.read(tmp_path, heartbeat=True)
    assert rex.heartbeat(tmp_path)["at"] == 1000.0


def test_an_unusable_heartbeat_key_reads_no_beat(tmp_path):
    inbox = tmp_path / "state" / "inbox"
    write_beat(inbox, 1000)  # beside the inbox: no new follower writes here
    data = json.loads(ships_with_inbox(tmp_path, {}, inbox))
    data["heartbeat"] = "relative/inbox.heartbeat"
    rex = RexStatus(runner=FakeRunner(json.dumps(data)), exe=EXE, background=False)
    rex.read(tmp_path, heartbeat=True)
    assert rex.heartbeat(tmp_path) is None and rex.inbox(tmp_path) is None


def test_a_beat_for_another_inbox_reads_no_beat(tmp_path):
    """The beat names the inbox its follower watches (def-4): a follower on another inbox (a scratch one, say) is not
    watching this panel's inbox. Trailing slashes don't count; a beat with no inbox= line (an older follower) does."""
    inbox = tmp_path / "state" / "inbox"
    cases = [(str(inbox), True), (str(inbox) + "/", True), (None, True), (str(tmp_path / "scratch"), False)]
    for watched, matches in cases:
        write_beat(inbox, 1000, watched=watched)
        rex = RexStatus(runner=FakeRunner(ships_with_inbox(tmp_path, {}, str(inbox) + "/")), exe=EXE,
                        background=False)
        rex.read(tmp_path, heartbeat=True)
        assert (rex.heartbeat(tmp_path) is not None) == matches, watched
        if matches:
            assert "inbox" not in rex.heartbeat(tmp_path) or rex.heartbeat(tmp_path)["inbox"] == watched


def test_rexstatus_reads_the_beat_only_for_roots_that_ask(tmp_path, monkeypatch):
    import agent_panel.rexstatus as rs
    inbox = tmp_path / "state" / "inbox"
    write_beat(inbox, 1000)
    reads = []
    monkeypatch.setattr(rs, "read_heartbeat", lambda p: reads.append(p) or None)
    rex = RexStatus(runner=FakeRunner(ships_with_inbox(tmp_path, {}, inbox)), exe=EXE, background=False)
    rex.read(tmp_path)
    assert reads == [] and rex.heartbeat(tmp_path) is None
    assert rex.inbox(tmp_path) == str(inbox)  # the path is known all the same


def test_a_dead_pid_in_the_file_reads_not_alive(tmp_path):
    inbox = tmp_path / "state" / "inbox"
    dead = subprocess.Popen(["true"])
    dead.wait()
    write_beat(inbox, time.time(), pid=dead.pid)
    rex = RexStatus(runner=FakeRunner(ships_with_inbox(tmp_path, {}, inbox)), exe=EXE, background=False)
    rex.read(tmp_path, heartbeat=True)
    assert rex.heartbeat(tmp_path)["alive"] is False
    assert inbox_watching(rex.heartbeat(tmp_path), time.time()) is False


def test_a_failed_ships_read_still_rereads_the_beat(tmp_path):
    inbox = tmp_path / "state" / "inbox"
    write_beat(inbox, 1000)
    clock = [100.0]
    good = ships_with_inbox(tmp_path, {}, inbox)
    rex = RexStatus(runner=SeqRunner(good, None, None), exe=EXE, background=False, clock=lambda: clock[0])
    rex.read(tmp_path, heartbeat=True)
    write_beat(inbox, 2000)  # the follower beats on while Rex is down
    clock[0] += STALE_S + BACKOFF_S  # past the read's staleness too
    assert rex.read(tmp_path, heartbeat=True) is None
    assert rex.inbox(tmp_path) == str(inbox)  # the last good read's path
    assert rex.heartbeat(tmp_path)["at"] == 2000.0


def test_no_agent_session_reads_nothing(tmp_path):
    rex = RexStatus(runner=FakeRunner("{}"), exe=None, background=False)
    assert rex.read(tmp_path) is None
    assert rex.inbox(tmp_path) is None and rex.heartbeat(tmp_path) is None


# ---- the snapshot ----

def fleet_at(tmp_path, cwd="root", inbox="default", exe=EXE):
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    paths = {"root": root, "alpha": alpha}
    for name, p in paths.items():
        flotilla(cfg, p, "s-" + name)
    box = tmp_path / "state" / "inbox" if inbox == "default" else inbox
    run = FakeRunner(ships_with_inbox(root, {"alpha": alpha, "beta": beta}, box))
    return Fleet(paths[cwd], cfg, rex=RexStatus(runner=run, exe=exe, background=False)), box


def test_a_controllers_snapshot_with_a_fresh_beat_reads_watching(tmp_path):
    fleet, box = fleet_at(tmp_path)
    write_beat(box, time.time())
    assert fleet.poll().inbox_watching is True


def test_a_controllers_snapshot_with_an_old_beat_reads_not_watching(tmp_path):
    fleet, box = fleet_at(tmp_path)
    write_beat(box, time.time() - 600)
    assert fleet.poll().inbox_watching is False


def test_a_controllers_snapshot_with_no_file_reads_not_watching(tmp_path):
    fleet, _ = fleet_at(tmp_path)
    assert fleet.poll().inbox_watching is False


def test_an_agents_snapshot_has_no_mark(tmp_path):
    fleet, box = fleet_at(tmp_path, cwd="alpha")
    write_beat(box, time.time())
    assert fleet.poll().inbox_watching is None


def test_no_agent_session_or_no_inbox_path_has_no_mark(tmp_path):
    fleet, _ = fleet_at(tmp_path, exe=None)
    assert fleet.poll().inbox_watching is None
    other = tmp_path / "other"
    other.mkdir()
    fleet, _ = fleet_at(other, inbox=None)
    assert fleet.poll().inbox_watching is None


# ---- the header ----

def snap(watching):
    return Snapshot("abcdef12", [], 0, None, controller=True, inbox_watching=watching)


def test_the_mark_text_and_styles():
    on, off = inbox_mark(snap(True)), inbox_mark(snap(False))
    assert on.plain == " · inbox ● watching" and off.plain == " · inbox ○ not watching"
    styles = {on.plain[s.start:s.end]: str(s.style) for s in on.spans}
    assert styles["●"] == "green" and styles[" watching"] == "dim"
    assert {off.plain[s.start:s.end]: str(s.style) for s in off.spans}["○"] == "red"
    assert inbox_mark(snap(None)).plain == ""


def test_a_controllers_header_shows_the_mark(tmp_path):
    from tests.test_app import OneSnapshot

    async def run(watching):
        app = AgentPanelApp(OneSnapshot(snap(watching)), tmp_path / "proj")
        async with app.run_test(size=(80, 20)) as pilot:
            await polled(pilot)
            return app.query_one("#header").content

    on = asyncio.run(run(True))
    assert on.plain.endswith(" · inbox ● watching")
    assert any(on.plain[s.start:s.end] == "●" and str(s.style) == "green" for s in on.spans)
    assert asyncio.run(run(False)).plain.endswith(" · inbox ○ not watching")
    assert "inbox" not in asyncio.run(run(None)).plain


P = HeaderParts(sid="1a2b3c4d", repo="agent-harbor", ships="5 ships")
FULL = "agent-panel · 1a2b3c4d · agent-harbor · 5 ships"  # 47 columns


def test_a_narrow_header_keeps_the_mark_in_view():
    assert fit_header(P, snap(True), 80).plain == FULL + " · inbox ● watching"
    cut = fit_header(P, snap(False), 58)  # whole parts drop first (fleet queue seam 3); the mark stays whole
    assert cut.plain == "agent-panel · agent-harbor · inbox ○ not watching"
    tight = fit_header(P, snap(True), 12)  # no room beside the whole mark: the short one
    assert tight.plain == "a… · inbox ●"
    assert fit_header(P, snap(None), 20).plain == "agent-harbor"  # no mark: parts drop the same way
    assert fit_header(P, snap(True), 0).plain.endswith(" · inbox ● watching")  # width unknown yet


def test_a_controllers_header_at_50_columns_shows_the_mark(tmp_path):
    from tests.test_app import OneSnapshot
    from tests.test_tree import ag
    agents = [ag("main", None, 0, "main"), *[ag(f"s{i}/main", None, 0, f"s{i}", ship=f"s{i}") for i in range(4)]]
    s = Snapshot("1a2b3c4d5e", agents, 0, None, controller=True, inbox_watching=False)

    async def go():
        app = AgentPanelApp(OneSnapshot(s), tmp_path / "agent-harbor")
        async with app.run_test(size=(50, 20)) as pilot:
            await polled(pilot)
            h = app.query_one("#header")
            return h.content.plain, h.size.width

    plain, width = asyncio.run(go())
    assert len(plain) <= width and plain.endswith(" · inbox ○ not watching")


def rex_snap(watching, age=40.0):
    return Snapshot("1a2b3c4d5e", [], 0, None, controller=True, inbox_watching=watching, rex_age=age,
                    rex_expected=True, rex_fresh_s=16.0)


def test_a_50_column_header_keeps_rex_stale_and_the_inbox_mark():
    from rich.text import Text
    out = fit_header(P, rex_snap(True), 48)  # a 50-column pane's header (padding 1 each side)
    assert out.plain == "agent-harbor · rex stale 40s · inbox ● watching"


def test_a_narrower_header_keeps_the_rex_warning_and_the_dot():
    from rich.text import Text
    left = P
    for width in (20, 25, 30):
        out = fit_header(left, rex_snap(True), width)
        assert out.cell_len <= width, (width, out.plain)
        assert "rex stale 40s" in out.plain and "●" in out.plain, (width, out.plain)
    no_rex = rex_snap(True, age=None)
    out = fit_header(left, no_rex, 12)
    assert out.plain == "no rex ●"  # the repo has no room for a character and its …
    # Narrower still: the healthy dot goes before the warning does.
    out = fit_header(left, rex_snap(True), 15)
    assert "rex stale" in out.plain and out.cell_len <= 15
    assert fit_header(left, rex_snap(True), 8).plain.startswith("rex sta")


def test_a_header_narrower_than_the_short_mark_shows_only_what_fits():
    from rich.text import Text
    base = HeaderParts(sid="1a2b3c4d", repo="agent-harbor")
    for width in range(1, 12):
        out = fit_header(base, snap(True), width)
        assert out.cell_len <= width, width
        assert "●" in out.plain, width  # with no Rex warning, the dot always shows
    assert fit_header(base, snap(False), 1).plain == "○"


def test_a_wide_character_repo_name_cannot_push_the_mark_off():
    from rich.text import Text
    base = HeaderParts(sid="1a2b3c4d", repo="港口港口港口港口", ships="5 ships")  # each 港/口 takes two cells
    for width in (20, 30, 40, 50, 60):
        out = fit_header(base, snap(True), width)
        assert out.cell_len <= width, (width, out.plain)
        assert "●" in out.plain, width
    assert fit_header(base, snap(True), 80).plain.endswith(" · inbox ● watching")


def test_a_heartbeat_read_that_raises_never_stops_the_refreshes(tmp_path):
    clock = [100.0]
    run = FakeRunner(ships_with_inbox(tmp_path, {}, "/s/in\x00box"))  # a NUL in the path: os.open raises ValueError
    rex = RexStatus(runner=run, exe=EXE, background=False, clock=lambda: clock[0])
    assert rex.read(tmp_path, heartbeat=True) is not None
    assert rex.heartbeat(tmp_path) is None  # counts as no beat
    clock[0] += 10
    rex.read(tmp_path, heartbeat=True)
    assert len(run.calls) == 2  # the next refresh still started


def test_a_failing_fetch_still_frees_the_root_for_the_next_refresh(tmp_path):
    import pytest
    clock = [100.0]
    rex = RexStatus(runner=FakeRunner("{}"), exe=EXE, background=False, clock=lambda: clock[0])
    rex.fetch = lambda root: (_ for _ in ()).throw(RuntimeError("boom"))
    with pytest.raises(RuntimeError):
        rex.read(tmp_path)
    rex.fetch = lambda root: None
    clock[0] += BACKOFF_S
    calls = []
    rex.fetch = lambda root: calls.append(root)
    rex.read(tmp_path)
    assert calls == [tmp_path]


def test_a_refresh_not_asked_for_the_beat_keeps_the_stored_one(tmp_path):
    inbox = tmp_path / "state" / "inbox"
    write_beat(inbox, 1000)
    clock = [100.0]
    rex = RexStatus(runner=FakeRunner(ships_with_inbox(tmp_path, {}, inbox)), exe=EXE, background=False,
                    clock=lambda: clock[0])
    rex.read(tmp_path, heartbeat=True)
    clock[0] += 10
    rex.read(tmp_path)  # an --also-repo read of the same main checkout
    assert rex.heartbeat(tmp_path)["at"] == 1000.0


def test_not_watching_is_red_and_watching_stays_dim():
    on, off = inbox_mark(snap(True)), inbox_mark(snap(False))
    assert {off.plain[s.start:s.end]: str(s.style) for s in off.spans}[" not watching"] == "red"
    assert {on.plain[s.start:s.end]: str(s.style) for s in on.spans}[" watching"] == "dim"


# ---- the header's drop order (fleet queue Phase B, Task 16; the user's seam 3 and decision 10) ----

def test_parts_drop_in_nates_order():
    w = lambda width: fit_header(P, snap(True), width).plain
    assert w(80) == "agent-panel · 1a2b3c4d · agent-harbor · 5 ships · inbox ● watching"
    assert w(58) == "agent-panel · agent-harbor · 5 ships · inbox ● watching"  # the session id first
    assert w(48) == "agent-panel · agent-harbor · inbox ● watching"  # then N ships
    assert w(40) == "agent-harbor · inbox ● watching"  # then the word agent-panel
    assert w(30) == "agent-harbor · inbox ●"  # then the healthy mark shortens
    assert w(20) == "agent-har… · inbox ●"  # the repo name is cut, then goes
    assert w(11) == "inbox ●" and w(5) == "●"


def test_done_goes_after_the_session_id():
    p = HeaderParts(sid="1a2b3c4d", repo="demo", ships="3 ships", done="2 done")
    assert fit_header(p, snap(None), 0).plain == "agent-panel · 1a2b3c4d · demo · 3 ships · 2 done"  # 48 cells
    assert fit_header(p, snap(None), 40).plain == "agent-panel · demo · 3 ships · 2 done"
    assert fit_header(p, snap(None), 30).plain == "agent-panel · demo · 3 ships"


def test_warnings_never_drop():
    assert fit_header(P, rex_snap(True), 48).plain == "agent-harbor · rex stale 40s · inbox ● watching"
    cues = ("coal: low", "acme/7 stale 12m")
    assert fit_header(P, rex_snap(False), 80, cues).plain == (
        "agent-har… · rex stale 40s · inbox ○ not watching · coal: low · acme/7 stale 12m")
    assert fit_header(P, rex_snap(False), 60, cues).plain == "rex stale 40s · inbox ○ · coal: low · acme/7 stale 12m"
    narrow = fit_header(P, rex_snap(False), 30, cues)
    assert narrow.cell_len == 30 and narrow.plain.startswith("rex stale 40s · ○ · coal: low") and narrow.plain.endswith("…")


def test_cues_are_warnings_in_yellow():
    out = fit_header(P, snap(True), 100, ("coal: empty",))
    assert out.plain.endswith(" · inbox ● watching · coal: empty")
    assert any(out.plain[s.start:s.end] == "coal: empty" and "yellow" in str(s.style) for s in out.spans)


def test_the_healthy_dot_goes_before_a_warning_is_cut():
    """Final review, finding 3: when the warnings fit alone, the healthy dot drops and no warning is cut."""
    assert fit_header(P, rex_snap(True), 13).plain == "rex stale 40s"
    for width in (9, 10, 11, 12):
        assert fit_header(P, snap(True), width, ("coal: low",)).plain == "coal: low", width
    for width in (30, 31, 32, 33):
        assert fit_header(P, snap(True), width, ("coal: empty", "acme/7 stale 12m")).plain == (
            "coal: empty · acme/7 stale 12m"), width
    for width in (25, 26):
        assert fit_header(P, rex_snap(True), width, ("coal: low",)).plain == "rex stale 40s · coal: low", width
    assert fit_header(P, rex_snap(True), 8).plain == "rex sta…"  # the warnings alone don't fit: cut at the right


# ---- the detector hint (feat-9): which detector the follower's last block check used ----

def test_the_beat_names_a_known_detector_only(tmp_path):
    p = tmp_path / "hb"
    p.write_text("pid=1\nat=5\ninterval=2\ninbox=/i\ndetector=stream\n")
    assert read_heartbeat(p)["detector"] == "stream"
    p.write_text("pid=1\nat=5\ninterval=2\ndetector=warp\n")
    assert "detector" not in read_heartbeat(p)
    p.write_text("pid=1\nat=5\ninterval=2\n")  # an older follower: no line
    assert "detector" not in read_heartbeat(p)


def test_a_watching_controllers_snapshot_carries_the_detector(tmp_path):
    fleet, box = fleet_at(tmp_path)
    p = write_beat(box, time.time())
    p.write_text(p.read_text() + "detector=poll\n")
    s = fleet.poll()
    assert s.inbox_watching is True and s.inbox_detector == "poll"


def test_a_stale_beat_has_no_detector(tmp_path):
    fleet, box = fleet_at(tmp_path)
    p = write_beat(box, time.time() - 600)
    p.write_text(p.read_text() + "detector=stream\n")
    s = fleet.poll()
    assert s.inbox_watching is False and s.inbox_detector is None


def hinted(detector, watching=True):
    return Snapshot("abcdef12", [], 0, None, controller=True, inbox_watching=watching, inbox_detector=detector)


def test_the_hint_text_and_style():
    t = inbox_mark(hinted("stream"), hint=True)
    assert t.plain == " · inbox ● watching (stream)"
    assert {t.plain[s.start:s.end]: str(s.style) for s in t.spans}[" (stream)"] == "dim"
    assert inbox_mark(hinted("stream")).plain == " · inbox ● watching"  # only when asked for
    assert inbox_mark(hinted(None), hint=True).plain == " · inbox ● watching"
    assert inbox_mark(hinted("bash", watching=False), hint=True).plain == " · inbox ○ not watching"


def test_the_hint_is_the_first_thing_to_drop():
    full = FULL + " · inbox ● watching (stream)"
    assert fit_header(P, hinted("stream"), 80).plain == full
    assert fit_header(P, hinted("stream"), 0).plain == full  # width unknown yet: the full form
    one_short = fit_header(P, hinted("stream"), len(full) - 1).plain
    assert one_short == FULL + " · inbox ● watching"  # the hint went; every part stayed
    assert fit_header(P, hinted("poll"), 12).plain == "a… · inbox ●"


def test_once_and_waiting_are_known_detectors(tmp_path):
    p = tmp_path / "hb"
    for d in ("once", "waiting"):
        p.write_text(f"pid=1\nat=5\ninterval=2\ndetector={d}\n")
        assert read_heartbeat(p)["detector"] == d
    assert inbox_mark(hinted("once"), hint=True).plain == " · inbox ● watching (once)"
