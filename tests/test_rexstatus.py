"""Panel status from Rex (spec decision 5): `agent-session __ships --json`, read through a fake runner so no
test ever reaches a Rex server. Rex `blocked` always shows; a fresh record from Claude also decides running and idle,
and a ship with no transcript takes its status from Rex alone. Otherwise the transcript decides."""
import json
import subprocess
import time
from pathlib import Path

import pytest

from dataclasses import replace

from agent_panel.fleet import Fleet
from agent_panel.queuedata import UNREAD
from agent_panel.rexstatus import BACKOFF_S, REFRESH_S, STALE_S, TIMEOUT_S, RexStatus
from agent_panel.sound import FleetCalls
from tests.helpers import fed
from tests.test_fleet import flotilla, git, repo_with_worktrees

EXE = "/opt/bin/agent-session"


def ships_json(root: Path, worktrees: dict[str, Path], statuses: dict[str, dict | None]) -> str:
    """`__ships --json` as ships.lua prints it (see tests/test_ships.py)."""
    def ship(name, role, path):
        st = statuses.get(name)
        return {"name": name, "role": role, "path": str(path), "session_id": "sid-" + name, "open": True,
                "claude_block": "blk-" + name,
                "status": None if st is None else {"state": None, "kind": None, "msg": None, "updated_at": None, **st}}
    ships = [ship("controller", "controller", root)] + [ship(n, "agent", p) for n, p in worktrees.items()]
    return json.dumps({"state": "/s", "inbox": "/s/inbox", "worktrees": "/w", "prefix": "repo-", "ships": ships})


class FakeRunner:
    def __init__(self, out="", code=0, exc=None):
        self.out, self.code, self.exc = out, code, exc
        self.calls = []

    def __call__(self, argv, **kw):
        if argv[1:2] == ["queue"]:  # a controller's queue read (tests/test_queue_read.py): answered apart, failing
            return subprocess.CompletedProcess(argv, 1, "", None)
        self.calls.append((argv, kw))
        if self.exc:
            raise self.exc
        return subprocess.CompletedProcess(argv, self.code, self.out, None)


def statuses(rex, root):
    """{ship path: root status record} from a RexStatus read, or None: what these tests compare."""
    data = rex.read(root)
    return None if data is None else {s["path"]: s["status"] for s in data["ships"] if isinstance(s.get("status"), dict)}


def blocked(kind="question", msg="Which branch?", at="2026-12-03T10:00:00Z"):
    return {"state": "blocked", "kind": kind, "msg": msg, "updated_at": at}


# ---- RexStatus ----

def test_runs_ships_json_without_autostart_bounded_and_quiet(tmp_path):
    run = FakeRunner(ships_json(tmp_path, {}, {"controller": blocked()}))
    rex = RexStatus(runner=run, exe=EXE, background=False)
    got = statuses(rex, tmp_path)
    assert got == {str(tmp_path): blocked()}
    (argv, kw), = run.calls
    assert argv == [EXE, "__ships", "--json", "--wide"]
    assert kw["env"]["AGENT_SESSION_NO_AUTOSTART"] == "1"
    assert kw["cwd"] == str(tmp_path)
    assert kw["stderr"] == subprocess.DEVNULL and kw["stdin"] == subprocess.DEVNULL
    assert 0 < kw["timeout"] == TIMEOUT_S <= 2


def test_one_call_per_refresh_interval(tmp_path):
    run = FakeRunner(ships_json(tmp_path, {}, {}))
    clock = [100.0]
    rex = RexStatus(runner=run, exe=EXE, background=False, clock=lambda: clock[0])
    for _ in range(5):
        statuses(rex, tmp_path)
    assert len(run.calls) == 1  # polls in between read the cached result
    clock[0] += 5
    statuses(rex, tmp_path)
    assert len(run.calls) == 2


def test_any_failure_is_none(tmp_path):
    for run in (FakeRunner(code=1), FakeRunner("not json"), FakeRunner('{"ships": 3}'),
                FakeRunner(exc=subprocess.TimeoutExpired(["x"], 2)), FakeRunner(exc=OSError("gone"))):
        assert RexStatus(runner=run, exe=EXE, background=False).read(tmp_path) is None
    assert RexStatus(runner=FakeRunner(), exe=None, background=False).read(tmp_path) is None


@pytest.mark.load_sensitive
def test_background_refresh_never_blocks_the_caller(tmp_path):
    def slow(argv, **kw):
        time.sleep(0.3)
        return subprocess.CompletedProcess(argv, 0, ships_json(tmp_path, {}, {"controller": blocked()}), None)

    rex = RexStatus(runner=slow, exe=EXE)
    t = time.monotonic()
    assert rex.read(tmp_path) is None  # nothing fetched yet: transcript-only for now
    assert time.monotonic() - t < 0.1
    deadline = time.monotonic() + 3
    while rex.read(tmp_path) is None and time.monotonic() < deadline:
        time.sleep(0.02)
    assert statuses(rex, tmp_path) == {str(tmp_path): blocked()}


# ---- The fleet's statuses ----

def fleet_with(tmp_path, statuses, runner=None):
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa"), (beta, "sb")):
        flotilla(cfg, p, sid)
    run = runner or FakeRunner(ships_json(root, {"alpha": alpha, "beta": beta}, statuses))
    return Fleet(root, cfg, rex=RexStatus(runner=run, exe=EXE, background=False)), root, alpha


def roots(snap):
    return {a.label: a for a in snap.agents if a.parent_id is None}


def test_blocked_overrides_transcript_status(tmp_path):
    fleet, _, _ = fleet_with(tmp_path, {"alpha": blocked("permission", "Run rm -rf build?"), "controller": blocked()})
    r = roots(fleet.poll())
    assert (r["alpha"].status, r["alpha"].blocked_kind, r["alpha"].blocked_msg) == ("blocked", "permission", "Run rm -rf build?")
    assert r["alpha"].blocked_at == "2026-12-03T10:00:00Z"
    assert r["main"].status == "blocked" and r["main"].blocked_kind == "question"
    assert r["beta"].status == "running" and r["beta"].blocked_kind is None
    assert all(a.status != "blocked" for a in fleet.poll().agents if a.parent_id is not None)  # only the ship's root


def test_rex_unavailable_keeps_transcript_status(tmp_path):
    fleet, root, _ = fleet_with(tmp_path, {}, runner=FakeRunner(code=1))
    plain = Fleet(root, tmp_path / "cfg")
    # The queue read failed too: Up next says "queue not read" (fleet queue Phase B); all else is the transcripts'.
    snap = fleet.poll()
    assert snap.queue is UNREAD and replace(snap, queue=None) == plain.poll()


def test_ships_match_by_path_through_symlinks(tmp_path):
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa")):
        flotilla(cfg, p, sid)
    link = tmp_path / "link"
    link.symlink_to(alpha.parent)
    run = FakeRunner(ships_json(root, {"alpha": link / "alpha", "beta": beta}, {"alpha": blocked()}))
    snap = Fleet(root, cfg, rex=RexStatus(runner=run, exe=EXE, background=False)).poll()
    assert roots(snap)["alpha"].status == "blocked"


def test_agent_panel_sees_its_own_flagship_blocked(tmp_path):
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    flotilla(cfg, alpha, "sa")
    run = FakeRunner(ships_json(root, {"alpha": alpha, "beta": beta}, {"alpha": blocked("permission")}))
    snap = Fleet(alpha, cfg, rex=RexStatus(runner=run, exe=EXE, background=False)).poll()
    assert snap.agents[0].status == "blocked" and snap.agents[0].blocked_kind == "permission"
    assert run.calls[0][1]["cwd"] == str(root)  # asked from the main checkout


@pytest.mark.load_sensitive
def test_run_bounded_stops_the_whole_group_on_timeout(tmp_path):
    from agent_panel.launcher import run_bounded
    marker = tmp_path / "child-survived"
    # The child (as `rex do` under the launcher) must stop with its parent: it would write the marker after 1.5 s.
    script = f"(sleep 1.5; touch {marker}) & wait"
    t = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run_bounded(["sh", "-c", script], timeout=0.3, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert time.monotonic() - t < 1.5
    time.sleep(1.6)
    assert not marker.exists()
    assert run_bounded(["sh", "-c", "echo hi"], timeout=2).stdout == "hi\n"


def test_agent_session_is_found_beside_the_panel_when_not_on_path(tmp_path, monkeypatch):
    from agent_panel import launcher as launcher_mod
    bin_dir = tmp_path / "venv" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "agent-panel").write_text("")
    launcher = bin_dir / "agent-session"
    launcher.write_text("#!/bin/sh\n")
    launcher.chmod(0o755)
    monkeypatch.setattr(launcher_mod.shutil, "which", lambda name: None)
    monkeypatch.setattr(launcher_mod.sys, "argv", [str(bin_dir / "agent-panel")])
    assert RexStatus().exe == str(launcher)
    monkeypatch.setattr(launcher_mod.sys, "argv", [str(tmp_path / "elsewhere" / "agent-panel")])
    monkeypatch.setattr(launcher_mod.sys, "executable", str(tmp_path / "nowhere" / "python"))
    assert RexStatus().exe is None


def test_only_the_controllers_panel_reads_rex_every_2_s(tmp_path):
    """Every agent has a panel, so only the controller's (which plays the fleet sounds) reads __ships every
    REFRESH_S; a panel beside an agent only shows flags and reads every AGENT_REFRESH_S."""
    from agent_panel.rexstatus import AGENT_REFRESH_S, REFRESH_S
    assert (REFRESH_S, AGENT_REFRESH_S) == (2.0, 10.0)
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa"), (beta, "sb")):
        flotilla(cfg, p, sid)
    out = ships_json(root, {"alpha": alpha, "beta": beta}, {"alpha": blocked()})
    clock = [100.0]

    def panel(cwd):
        run = FakeRunner(out)
        return Fleet(cwd, cfg, rex=RexStatus(runner=run, exe=EXE, background=False, clock=lambda: clock[0])), run

    (ctrl, ctrl_run), (agent, agent_run) = panel(root), panel(alpha)
    for _ in range(11):  # 10 seconds of 1-second polls
        assert roots(ctrl.poll())["alpha"].status == "blocked"
        assert agent.poll().agents[0].status == "blocked"  # read at once, then held
        clock[0] += 1
    assert len(ctrl_run.calls) == 6  # t = 0, 2, 4, 6, 8, 10
    assert len(agent_run.calls) == 2  # t = 0, 10


# ---- A failed read keeps the last good one ----

class SeqRunner:
    """Each call's answer in turn: a str is ships JSON (exit 0); None fails (exit 1); an exception is raised."""
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    def __call__(self, argv, **kw):
        if argv[1:2] == ["queue"]:  # a controller's queue read (tests/test_queue_read.py): answered apart, failing
            return subprocess.CompletedProcess(argv, 1, "", None)
        a = self.answers[min(self.calls, len(self.answers) - 1)]
        self.calls += 1
        if isinstance(a, BaseException):
            raise a
        return subprocess.CompletedProcess(argv, 1 if a is None else 0, a or "", None)


def test_failed_read_keeps_the_last_good_result_until_stale(tmp_path):
    good = ships_json(tmp_path, {}, {"controller": blocked()})
    run = SeqRunner(good, None, subprocess.TimeoutExpired(["x"], 2), None)
    clock = [100.0]
    rex = RexStatus(runner=run, exe=EXE, background=False, clock=lambda: clock[0])
    assert statuses(rex, tmp_path) == {str(tmp_path): blocked()}
    clock[0] += REFRESH_S
    assert statuses(rex, tmp_path) == {str(tmp_path): blocked()}  # failed: the last good one stands
    assert rex.age(tmp_path) == REFRESH_S
    clock[0] += BACKOFF_S - 0.1
    statuses(rex, tmp_path)
    assert run.calls == 2  # the backoff still holds the next call off
    clock[0] += 0.1
    assert statuses(rex, tmp_path) == {str(tmp_path): blocked()}  # timed out: still the last good one
    assert run.calls == 3
    clock[0] = 100.0 + STALE_S + 0.1
    assert rex.read(tmp_path) is None  # too old to trust: transcript-only again
    assert rex.age(tmp_path) > STALE_S


def test_a_failed_read_mid_episode_neither_drops_the_flag_nor_rings_again(tmp_path):
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa"), (beta, "sb")):
        flotilla(cfg, p, sid)
    wts = {"alpha": alpha, "beta": beta}
    calm = ships_json(root, wts, {})
    first = ships_json(root, wts, {"alpha": blocked(at="2026-12-03T10:00:00Z")})
    clock = [100.0]
    rex = RexStatus(runner=SeqRunner(calm, first, None, first), exe=EXE, background=False, clock=lambda: clock[0])
    fleet = Fleet(root, cfg, rex=rex)
    calls = fed(FleetCalls())
    calls.update(fleet.poll())  # the first snapshot with a Rex read: the baseline
    clock[0] += REFRESH_S
    rang = []
    for step in range(3):  # good, failed, good
        snap = fleet.poll()
        assert roots(snap)["alpha"].status == "blocked", step  # no gap in the flag
        if "blocked" in calls.update(snap):
            rang.append(step)
            calls.blocked_rang()
        clock[0] += BACKOFF_S
    assert rang == [0]  # one thunder for the one episode


# ---- Every ship __ships lists has a row (Task 4) ----

def ships_with(root: Path, worktrees: dict[str, Path], statuses: dict[str, dict | None],
               closed: tuple[str, ...] = ()) -> str:
    """ships_json, with the ships named in `closed` closed (no session, block or status)."""
    data = json.loads(ships_json(root, worktrees, statuses))
    for s in data["ships"]:
        if s["name"] in closed:
            s.update(session_id=None, open=False, claude_block=None, status=None)
    return json.dumps(data)


def fleet_of(tmp_path, statuses, transcripts=("root", "alpha"), closed=(), listed=("alpha", "beta"), runner=None,
             cwd="root", **kw):
    """A repo with worktrees alpha and beta; only the checkouts named in `transcripts` have a session."""
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    paths = {"root": root, "alpha": alpha, "beta": beta}
    for name in transcripts:
        flotilla(cfg, paths[name], "s-" + name)
    run = runner or FakeRunner(ships_with(root, {n: paths[n] for n in listed}, statuses, closed))
    rex = RexStatus(runner=run, exe=EXE, background=False)
    return Fleet(paths[cwd], cfg, rex=rex, **kw), paths, cfg


def working(msg="Writing …/probe.txt", at="2026-12-03T10:05:00Z"):
    return {"state": "working", "msg": msg, "updated_at": at}


def test_read_keeps_the_whole_ship(tmp_path):
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    rex = RexStatus(runner=FakeRunner(ships_json(root, {"alpha": alpha, "beta": beta}, {})), exe=EXE,
                    background=False)
    got = rex.read(root)
    assert got["inbox"] == "/s/inbox"
    ship = got["ships"][1]
    assert (ship["name"], ship["open"], ship["claude_block"], ship["session_id"]) == ("alpha", True, "blk-alpha",
                                                                                      "sid-alpha")


def test_read_and_statuses_fail_alike(tmp_path):
    for run in (FakeRunner(code=1), FakeRunner("not json"), FakeRunner('{"ships": 3}'), FakeRunner('{"ships": [3]}'),
                FakeRunner(exc=OSError("gone"))):
        assert RexStatus(runner=run, exe=EXE, background=False).read(tmp_path) is None


def test_every_rex_field_reaches_the_root(tmp_path):
    fleet, _, _ = fleet_of(tmp_path, {"alpha": working()})
    a = roots(fleet.poll())["alpha"]
    assert (a.rex_state, a.rex_msg, a.rex_since, a.rex_open) == ("working", "Writing …/probe.txt",
                                                                 "2026-12-03T10:05:00Z", True)
    assert a.status == "running" and a.has_transcript


def test_ship_without_transcript_gets_a_row(tmp_path):
    fleet, _, _ = fleet_of(tmp_path, {"beta": {"state": "idle", "updated_at": "t"}})
    snap = fleet.poll()
    assert [a.id for a in snap.agents if a.parent_id is None] == ["main", "alpha/main", "beta/main"]
    b = roots(snap)["beta"]
    assert (b.has_transcript, b.model, b.status, b.state_from) == (False, "?", "idle", "rex")
    assert (b.depth, b.agent_type, b.burn, b.ship, b.worktree) == (0, "main", 0, "beta", "beta")


def test_ship_without_transcript_or_record_is_unknown(tmp_path):
    fleet, _, _ = fleet_of(tmp_path, {})
    b = roots(fleet.poll())["beta"]
    assert (b.status, b.state_from, b.rex_open) == ("idle", "none", True)


def test_ship_without_transcript_working_is_running(tmp_path):
    fleet, _, _ = fleet_of(tmp_path, {"beta": working()})
    assert roots(fleet.poll())["beta"].status == "running"


def test_ship_without_transcript_first_seen_blocked_has_row_and_flag(tmp_path):
    from agent_panel.tree import BLOCKED_FLAG, render_tree
    fleet, _, _ = fleet_of(tmp_path, {"beta": blocked("question", "Trust this folder?")})
    snap = fleet.poll()
    b = roots(snap)["beta"]
    assert (b.status, b.blocked_kind, b.blocked_msg) == ("blocked", "question", "Trust this folder?")
    row = next(line for line in render_tree(snap.agents, 60, 0, None).plain.split("\n") if "beta" in line)
    assert BLOCKED_FLAG in row
    assert fed(FleetCalls()).update(snap) == set()  # the panel's first snapshot is the baseline


def test_closed_ship_without_transcript_gets_a_row(tmp_path):
    fleet, _, _ = fleet_of(tmp_path, {}, closed=("beta",))
    b = roots(fleet.poll())["beta"]
    assert b.rex_open is False and not b.has_transcript and b.state_from == "none"


def test_hand_made_worktree_keeps_its_row(tmp_path):
    fleet, _, _ = fleet_of(tmp_path, {}, transcripts=("root", "alpha", "beta"), listed=("alpha",))
    b = roots(fleet.poll())["beta"]
    assert b.has_transcript and b.rex_open is None


def test_hand_made_worktree_without_transcript_has_no_row(tmp_path):
    fleet, _, _ = fleet_of(tmp_path, {}, listed=("alpha",))
    assert "beta" not in roots(fleet.poll())


def test_a_listed_path_outside_git_worktrees_gets_a_row(tmp_path):
    root, _ = repo_with_worktrees(tmp_path, names=())
    cfg = tmp_path / "cfg"
    flotilla(cfg, root, "ctrl")
    stray = tmp_path / "elsewhere" / "a1"
    stray.mkdir(parents=True)
    gone = tmp_path / "gone" / "a2"  # not a directory: no row
    run = FakeRunner(ships_json(root, {"a1": stray, "a2": gone}, {"a1": blocked()}))
    snap = Fleet(root, cfg, rex=RexStatus(runner=run, exe=EXE, background=False)).poll()
    r = roots(snap)
    assert r["a1"].status == "blocked" and not r["a1"].has_transcript and "a2" not in r


def test_ids_do_not_shift_when_the_transcript_appears(tmp_path):
    from agent_panel.fleet import RESCAN_S
    fleet, paths, cfg = fleet_of(tmp_path, {})
    now = time.time()
    assert roots(fleet.poll(now))["beta"].id == "beta/main"
    flotilla(cfg, paths["beta"], "s-beta")
    later = roots(fleet.poll(now + RESCAN_S + 1))["beta"]
    assert later.id == "beta/main" and later.has_transcript


def test_flagship_without_transcript_shows_when_rex_lists_it(tmp_path):
    fleet, _, _ = fleet_of(tmp_path, {"controller": blocked()}, transcripts=("alpha",))
    snap = fleet.poll()
    assert snap is not None and snap.session_id == ""
    flag = [a for a in snap.agents if a.parent_id is None and not a.ship]
    assert len(flag) == 1 and flag[0].id == "main" and not flag[0].has_transcript
    assert flag[0].status == "blocked" and snap.agents[0] is flag[0]
    assert "alpha" in roots(snap)
    down, _, _ = fleet_of(tmp_path / "down", {}, transcripts=("alpha",), runner=FakeRunner(code=1))
    assert down.poll() is None
    pinned, _, _ = fleet_of(tmp_path / "pinned", {}, transcripts=("alpha",), pinned="nope")
    assert pinned.poll() is None


def test_closed_flagship_without_transcript_still_waits(tmp_path):
    """__ships always lists the controller, closed too: that alone is no session to show."""
    fleet, _, _ = fleet_of(tmp_path, {}, transcripts=("alpha",), closed=("controller",))
    assert fleet.poll() is None


# ---- The header's Rex mark (Task 5) ----

def test_fleet_reports_how_old_its_rex_read_is(tmp_path):
    clock = [100.0]
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    flotilla(cfg, root, "ctrl")
    run = SeqRunner(ships_json(root, {"alpha": alpha, "beta": beta}, {}), None)
    fleet = Fleet(root, cfg, rex=RexStatus(runner=run, exe=EXE, background=False, clock=lambda: clock[0]))
    first = fleet.poll()
    assert (first.rex_age, first.rex_expected) == (0.0, True)
    clock[0] += 40
    later = fleet.poll()  # this read fails: the last good one is 40 s old
    assert (later.rex_age, later.rex_expected) == (40.0, True)


def test_rex_is_expected_inside_rex_before_any_read(tmp_path):
    root, _ = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    flotilla(cfg, root, "ctrl")

    def fleet(**kw):
        return Fleet(root, cfg, rex=RexStatus(runner=FakeRunner(code=1), exe=EXE, background=False), **kw)

    assert (fleet().poll().rex_age, fleet().poll().rex_expected) == (None, False)
    assert fleet(in_rex=True).poll().rex_expected is True
    no_rex = Fleet(root, cfg, in_rex=True).poll()
    assert (no_rex.rex_age, no_rex.rex_expected) == (None, False)


def test_cli_says_whether_the_panel_runs_inside_rex(monkeypatch):
    from agent_panel import cli
    seen = {}

    class App:
        def __init__(self, watcher, *a, **kw):
            seen["in_rex"] = watcher.in_rex

        def run(self):
            pass

    monkeypatch.setattr("agent_panel.app.AgentPanelApp", App)
    monkeypatch.setenv("REX_BLOCK", "block:1")
    cli.main(["--no-sound"])
    assert seen["in_rex"] is True
    monkeypatch.delenv("REX_BLOCK")
    cli.main(["--no-sound"])
    assert seen["in_rex"] is False


# ---- --also-repo ships get their Rex status (Task 8) ----

class CwdRunner:
    """Answers `__ships` by the repo it runs in: `answers` maps a main checkout to ships JSON, or None to fail."""
    def __init__(self, answers):
        self.answers = {str(k): v for k, v in answers.items()}
        self.calls = []

    def __call__(self, argv, **kw):
        if argv[1:2] == ["queue"]:  # a controller's queue read (tests/test_queue_read.py): answered apart, failing
            return subprocess.CompletedProcess(argv, 1, "", None)
        self.calls.append(kw["cwd"])
        out = self.answers.get(kw["cwd"])
        return subprocess.CompletedProcess(argv, 1 if out is None else 0, out or "", None)


def also_fleet(tmp_path, a_statuses, b_statuses, b_ok=True, clock=None, b_extra=()):
    from tests.test_fleet import two_repos
    cfg, a_root, b_root = two_repos(tmp_path)
    b_wts = {"alpha": b_root.parent / "harbor-worktrees" / "alpha", "prune": b_root.parent / "harbor-worktrees" / "prune"}
    for name in b_extra:  # a worktree of harbor with no session yet
        git("worktree", "add", "-q", "-b", f"agent/{name}", str(b_root.parent / "harbor-worktrees" / name), cwd=b_root)
        b_wts[name] = b_root.parent / "harbor-worktrees" / name
    run = CwdRunner({a_root: ships_json(a_root, {"alpha": a_root.parent / "repo-worktrees" / "alpha"}, a_statuses),
                     b_root: ships_json(b_root, b_wts, b_statuses) if b_ok else None})
    kw = {"clock": clock} if clock else {}
    rex = RexStatus(runner=run, exe=EXE, background=False, **kw)
    return Fleet(a_root, cfg, also_repos=[b_root], rex=rex), run, a_root, b_root


def test_also_repo_ship_shows_blocked_from_its_own_repo(tmp_path):
    fleet, _, _, _ = also_fleet(tmp_path, {"alpha": working()}, {"alpha": blocked("permission", "Run it?")})
    r = roots(fleet.poll())
    assert (r["harbor:alpha"].status, r["harbor:alpha"].blocked_msg) == ("blocked", "Run it?")
    assert r["harbor:alpha"].rex_open is True
    assert r["alpha"].status == "running" and r["alpha"].rex_state == "working"  # same name, its own repo's record
    assert r["harbor:prune"].rex_open is True and r["harbor:prune"].status != "blocked"


def test_also_repo_ship_without_transcript_gets_a_row(tmp_path):
    fleet, _, _, _ = also_fleet(tmp_path, {}, {"new1": blocked()}, b_extra=("new1",))
    r = roots(fleet.poll())
    assert r["harbor:new1"].status == "blocked" and not r["harbor:new1"].has_transcript
    assert "harbor" not in r  # never that repo's controller


def test_one_read_per_repo_main_per_interval(tmp_path):
    clock = [100.0]
    fleet, run, a_root, b_root = also_fleet(tmp_path, {}, {}, clock=lambda: clock[0])
    for _ in range(3):
        fleet.poll()
    assert sorted(run.calls) == sorted([str(a_root), str(b_root)])
    clock[0] += REFRESH_S
    fleet.poll()
    assert len(run.calls) == 4


def test_a_failed_also_repo_read_leaves_the_flagship_repo_alone(tmp_path):
    fleet, _, _, _ = also_fleet(tmp_path, {"alpha": blocked()}, {}, b_ok=False, clock=lambda: 100.0)
    snap = fleet.poll()
    r = roots(snap)
    assert r["alpha"].status == "blocked" and r["alpha"].rex_open is True
    assert r["harbor:alpha"].rex_open is None and r["harbor:alpha"].status != "blocked"
    assert snap.rex_age == 0.0  # the header's mark speaks for the flagship repo's read


# ---- A fresh Rex record from Claude decides running and idle (Task 7) ----
# The live check (2026-12-07, Rex 1.0.2-preview.1) saw Claude report `working` through a whole turn, a
# foreground subagent, a long tool call and a Monitor wait, and `done` once the turn was over.

def claude(state, msg=None, at="2026-12-03T10:05:00Z", **kw):
    return {"state": state, "msg": msg, "updated_at": at, "app": "claude-code", "effective_app": "claude-code", **kw}


def test_rex_working_runs_a_ship_the_transcript_calls_idle(tmp_path):
    fleet, _, _ = fleet_with(tmp_path, {"beta": claude("working")})
    b = roots(fleet.poll(now=time.time() + 3600))["beta"]  # an hour of quiet: the transcript says idle
    assert (b.status, b.state_from) == ("running", "rex")


def test_rex_done_stops_a_ship_the_transcript_calls_running(tmp_path):
    for state in ("done", "idle"):
        fleet, _, _ = fleet_with(tmp_path / state, {"alpha": claude(state)})
        a = roots(fleet.poll())["alpha"]  # its transcript has an open Agent call: running
        assert (a.status, a.state_from) == ("idle", "rex"), state


def test_a_ship_on_watch_stays_watching_under_rex_done(tmp_path):
    from agent_panel.session import slug_dir
    from tests.test_session import T0, monitor, session_file
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    flotilla(cfg, root, "ctrl")
    session_file(slug_dir(alpha, cfg), monitor(), mtime=T0)
    run = FakeRunner(ships_json(root, {"alpha": alpha, "beta": beta}, {"alpha": claude("done")}))
    a = roots(Fleet(root, cfg, rex=RexStatus(runner=run, exe=EXE, background=False)).poll(now=T0 + 300))["alpha"]
    assert (a.status, a.watching, a.state_from) == ("running", True, "rex")


def test_stale_read_falls_back_to_transcript_state(tmp_path):
    from agent_panel.rexstatus import state_fresh_s
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa"), (beta, "sb")):
        flotilla(cfg, p, sid)
    good = ships_json(root, {"alpha": alpha, "beta": beta}, {"alpha": blocked(), "beta": claude("done")})
    clock = [100.0]
    fleet = Fleet(root, cfg, rex=RexStatus(runner=SeqRunner(good, None), exe=EXE, background=False,
                                           clock=lambda: clock[0]))
    assert roots(fleet.poll())["beta"].state_from == "rex"
    clock[0] += state_fresh_s(REFRESH_S) + 1  # the next read fails: the last good one is too old
    r = roots(fleet.poll())
    assert (r["beta"].status, r["beta"].state_from) == ("running", "transcript")
    assert r["alpha"].status == "blocked"  # blocked holds up to STALE_S, as before


def test_record_not_from_claude_is_ignored(tmp_path):
    fleet, _, _ = fleet_with(tmp_path, {"alpha": claude("done", effective_app="cargo")})
    a = roots(fleet.poll())["alpha"]
    assert (a.status, a.state_from, a.rex_state) == ("running", "transcript", None)


def test_unknown_state_is_ignored(tmp_path):
    fleet, _, _ = fleet_with(tmp_path, {"alpha": claude("paused")})
    a = roots(fleet.poll())["alpha"]
    assert (a.status, a.state_from) == ("running", "transcript")


def test_error_gets_its_own_mark(tmp_path):
    from agent_panel.tree import render_tree
    fleet, _, _ = fleet_with(tmp_path, {"alpha": claude("error", msg="boom")})
    snap = fleet.poll()
    ls = render_tree(snap.agents, 60, 0, None, now=time.time()).plain.split("\n")
    i = next(i for i, line in enumerate(ls) if "alpha" in line)
    assert ls[i].endswith("✗") and ls[i + 1].split(" · ")[0] == "   ↳ error: boom"  # first; `ctx N` ends the line


def test_claude_record():
    from agent_panel.rexrecord import CLAUDE_APPS, CLAUDE_OWNER, claude_record
    assert CLAUDE_APPS == ("claude-code",) and CLAUDE_OWNER == "claude"
    assert claude_record({"status": claude("working")})["state"] == "working"
    assert claude_record({"status": {"state": "done"}}) == {"state": "done"}  # a server that sends neither key
    assert claude_record({"status": {"state": "done", "app": "claude-code"}})  # app when effective_app is absent
    assert claude_record({"status": {"state": "done", "app": "claude-code", "effective_app": "cargo"}}) is None
    assert claude_record({"status": claude("paused")}) is None
    assert claude_record({"status": None}) is None and claude_record({}) is None


def test_child_records_do_not_drive_state(tmp_path):
    """A subagent or Monitor adds a record with an id; only the root record (status) is the ship's state."""
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa"), (beta, "sb")):
        flotilla(cfg, p, sid)
    data = json.loads(ships_json(root, {"alpha": alpha, "beta": beta}, {"alpha": claude("done")}))
    data["ships"][1]["records"] = [{"id": None, **claude("done")}, {"id": "m1", **claude("working", title="Run x")}]
    snap = Fleet(root, cfg, rex=RexStatus(runner=FakeRunner(json.dumps(data)), exe=EXE, background=False)).poll()
    assert roots(snap)["alpha"].status == "idle"


def test_a_ship_blocked_when_the_panel_starts_stays_silent_through_a_late_read(tmp_path):
    """Startup as in the real panel: the first poll has no Rex read yet, the next one finds alpha blocked and beta
    (no transcript) blocked at its trust prompt. Both were blocked before the panel started: no thunder."""
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa")):
        flotilla(cfg, p, sid)
    out = ships_json(root, {"alpha": alpha, "beta": beta}, {"alpha": blocked(), "beta": blocked("permission")})
    clock = [100.0]
    rex = RexStatus(runner=SeqRunner(None, out), exe=EXE, background=False, clock=lambda: clock[0])
    fleet, fc = Fleet(root, cfg, rex=rex), fed(FleetCalls())
    assert fc.update(fleet.poll()) == set()
    clock[0] += BACKOFF_S
    snap = fleet.poll()
    assert roots(snap)["alpha"].status == "blocked" and roots(snap)["beta"].status == "blocked"
    assert fc.update(snap) == set()


def test_no_rex_mark_without_agent_session(tmp_path):
    """Inside Rex but with no agent-session to ask, the panel shows transcripts alone, with no "no rex" mark."""
    root, _ = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    flotilla(cfg, root, "ctrl")
    snap = Fleet(root, cfg, rex=RexStatus(runner=FakeRunner(), exe=None, background=False), in_rex=True).poll()
    assert (snap.rex_age, snap.rex_expected) == (None, False)



def test_state_freshness_rides_out_one_missed_refresh():
    """One failed or slow __ships call (a timeout, then a back-off) must not hand a ship back to the transcript."""
    from agent_panel.rexstatus import AGENT_REFRESH_S, state_fresh_s
    for every in (REFRESH_S, AGENT_REFRESH_S):
        assert state_fresh_s(every) >= every + TIMEOUT_S + BACKOFF_S + TIMEOUT_S


def test_an_agents_panel_keeps_rex_state_through_one_missed_refresh(tmp_path):
    from agent_panel.rexstatus import AGENT_REFRESH_S
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa"), (beta, "sb")):
        flotilla(cfg, p, sid)
    good = ships_json(root, {"alpha": alpha, "beta": beta}, {"beta": claude("working")})
    clock = [100.0]
    rex = RexStatus(runner=SeqRunner(good, None), exe=EXE, background=False, clock=lambda: clock[0])
    fleet = Fleet(alpha, cfg, rex=rex)  # an agent's panel: reads every AGENT_REFRESH_S
    later = time.time() + 3600  # beta's transcript says idle
    assert roots(fleet.poll(later))["beta"].state_from == "rex"
    clock[0] += AGENT_REFRESH_S + TIMEOUT_S  # the refresh times out and fails
    fleet.poll(later)
    clock[0] += BACKOFF_S + TIMEOUT_S  # the read after the back-off hasn't answered yet: 24 s old
    snap = fleet.poll(later)
    b = roots(snap)["beta"]
    assert (b.status, b.state_from) == ("running", "rex")
    from agent_panel.app import rex_mark
    assert rex_mark(snap) == ""  # not stale yet either



def test_the_app_decides_and_the_owner_is_the_fallback():
    """effective_app (else app) decides. The owner (the foreground process when the report arrived) is only asked when
    neither app key is there: other installs run Claude Code as `node`, or behind a LAUNCH_WRAPPER process."""
    from agent_panel.rexrecord import claude_record
    node = {"pid": 7, "name": "node"}
    assert claude_record({"status": claude("done", owner=node)})  # claude-code, run by node
    assert claude_record({"status": claude("done", effective_app="cargo", owner={"pid": 7, "name": "claude"})}) is None
    assert claude_record({"status": {"state": "done", "app": "cargo", "owner": node}}) is None
    assert claude_record({"status": {"state": "done", "owner": {"pid": 7, "name": "claude"}}})
    assert claude_record({"status": {"state": "done", "owner": node}}) is None
    assert claude_record({"status": {"state": "done"}})  # neither app keys nor owner: a server that sends none


def test_a_record_another_program_left_doesnt_drive_the_ship(tmp_path):
    fleet, _, _ = fleet_with(tmp_path, {"alpha": {"state": "done", "owner": {"pid": 9, "name": "cargo"}}})
    a = roots(fleet.poll())["alpha"]
    assert (a.status, a.state_from, a.rex_state) == ("running", "transcript", None)


# ---- A Rex `working` record that outlived its Claude (review 2, item 1) ----

def ended_fleet(tmp_path, record, cwd="root", transcript_entries=None, who=None):
    """Alpha's (or root's) transcript ended its turn at T0 and has been quiet since; Rex says `record`."""
    from agent_panel.session import slug_dir
    from tests.test_session import T0, session_file
    from tests.test_transcript import ended
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    paths = {"root": root, "alpha": alpha}
    for name, p in paths.items():
        session_file(slug_dir(p, cfg), transcript_entries or [ended()], mtime=T0, sid="s-" + name)
    who = who or ("controller" if cwd == "root" else "alpha")
    run = FakeRunner(ships_json(root, {"alpha": alpha, "beta": beta}, {who: record}))
    return Fleet(paths[cwd], cfg, rex=RexStatus(runner=run, exe=EXE, background=False)), T0


def iso(epoch):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace("+00:00", "Z")


def test_an_old_working_record_yields_to_an_ended_quiet_transcript(tmp_path):
    """Claude was killed mid-turn and its hook never ran: Rex still says working, with an old updated_at."""
    from tests.test_session import T0
    fleet, _ = ended_fleet(tmp_path, claude("working", at=iso(T0 - 60)), cwd="alpha")
    a = fleet.poll(now=T0 + 3600).agents[0]  # the flagship of alpha's panel
    assert (a.status, a.state_from) == ("idle", "transcript")


def test_an_old_working_record_yields_on_another_ship_too(tmp_path):
    from tests.test_session import T0
    fleet, _ = ended_fleet(tmp_path, claude("working", at=iso(T0 - 60)), cwd="root", who="alpha")
    a = roots(fleet.poll(now=T0 + 3600))["alpha"]  # alpha, seen from the controller's panel
    assert (a.status, a.state_from) == ("idle", "transcript")
    fleet, _ = ended_fleet(tmp_path / "c", claude("working", at=iso(T0 - 60)), cwd="root")
    assert fleet.poll(now=T0 + 3600).agents[0].status == "idle"  # the controller's own flagship


def test_a_recent_working_record_still_runs_the_ship(tmp_path):
    from tests.test_session import T0
    now = T0 + 3600
    fleet, _ = ended_fleet(tmp_path, claude("working", at=iso(now - 2)), cwd="alpha")
    a = fleet.poll(now=now).agents[0]
    assert (a.status, a.state_from) == ("running", "rex")


def test_an_old_working_record_runs_a_ship_whose_turn_is_open(tmp_path):
    """A 40-minute tool call: the transcript has gone quiet past its bounds, but the turn isn't over."""
    from tests.test_session import T0
    from tests.test_transcript import tool_use
    fleet, _ = ended_fleet(tmp_path, claude("working", at=iso(T0 - 60)), cwd="alpha",
                           transcript_entries=[tool_use("t1")])
    a = fleet.poll(now=T0 + 40 * 60).agents[0]
    assert (a.status, a.state_from) == ("running", "rex")


def test_no_rex_mark_before_the_first_read_is_tried(tmp_path):
    """The first paints come before the background read has finished: that isn't Rex being gone."""
    import threading
    root, _ = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    flotilla(cfg, root, "ctrl")
    go = threading.Event()

    def slow_fail(argv, **kw):
        go.wait(5)
        return subprocess.CompletedProcess(argv, 1, "", None)

    rex = RexStatus(runner=slow_fail, exe=EXE)
    fleet = Fleet(root, cfg, rex=rex, in_rex=True)
    assert fleet.poll().rex_expected is False  # the read is still under way
    go.set()
    deadline = time.monotonic() + 3
    while not rex.tried(root) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert fleet.poll().rex_expected is True  # tried and failed: now "no rex" is true


# ---- Stray ships keep their place (review 2, item 6) ----

def test_the_panels_own_worktree_is_never_a_stray(tmp_path):
    """git doesn't list the panel's own checkout (a lister that leaves it out), but __ships does: one flagship."""
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa")):
        flotilla(cfg, p, sid)
    run = FakeRunner(ships_json(root, {"alpha": alpha, "beta": beta}, {"alpha": blocked()}))
    fleet = Fleet(alpha, cfg, rex=RexStatus(runner=run, exe=EXE, background=False),
                  list_worktrees=lambda cwd: [root, beta])
    snap = fleet.poll()
    labels = [a.label for a in snap.agents if a.parent_id is None]
    assert labels.count("alpha") == 0 and labels[0] == "main" and len(labels) == len(set(labels))
    assert snap.agents[0].status == "blocked"  # the flagship itself carries alpha's record


def test_a_stray_that_is_an_also_repo_worktree_keeps_its_repo(tmp_path):
    """The flagship repo's __ships lists a worktree of an --also-repo: it stays that repo's ship, read there."""
    from tests.test_fleet import two_repos
    cfg, a_root, b_root = two_repos(tmp_path)
    b_alpha = b_root.parent / "harbor-worktrees" / "alpha"
    a_out = ships_json(a_root, {"alpha": a_root.parent / "repo-worktrees" / "alpha", "odd": b_alpha}, {"odd": blocked()})
    b_out = ships_json(b_root, {"alpha": b_alpha, "prune": b_root.parent / "harbor-worktrees" / "prune"}, {})
    run = CwdRunner({a_root: a_out, b_root: b_out})
    fleet = Fleet(a_root, cfg, also_repos=[b_root], rex=RexStatus(runner=run, exe=EXE, background=False))
    snap = fleet.poll()
    labels = [a.label for a in snap.agents if a.parent_id is None]
    assert labels == ["main", "alpha", "harbor:alpha", "harbor:prune"]
    assert roots(snap)["harbor:alpha"].status != "blocked"  # read against its own repo, not the flagship's


def test_a_working_child_keeps_an_old_working_root_running(tmp_path):
    """The live check: the turn ended while a background subagent still ran. The root record stayed working with an
    old updated_at, and the subagent's own child record was working too. The ship is not idle."""
    from tests.test_session import T0
    fleet, _ = ended_fleet(tmp_path, claude("working", at=iso(T0 - 60)), cwd="alpha")
    data = json.loads(fleet.rex.runner.out)
    alpha = next(s for s in data["ships"] if s["name"] == "alpha")
    alpha["records"] = [{"id": None, **alpha["status"]},
                        {"id": "sub-1", **claude("working", at=iso(T0 - 60), title="Run the review")}]
    fleet.rex.runner.out = json.dumps(data)
    a = fleet.poll(now=T0 + 3600).agents[0]
    assert (a.status, a.state_from) == ("running", "rex")


# ---- __ships --wide (Task 11) ----

class WideRefused(FakeRunner):
    """An older agent-session: `--wide` is a usage error (exit 1, its usage on stdout), plain `--json` works."""
    def __call__(self, argv, **kw):
        if argv[1:2] == ["queue"]:
            return subprocess.CompletedProcess(argv, 1, "", None)
        self.calls.append((argv, kw))
        if "--wide" in argv:
            return subprocess.CompletedProcess(argv, 1, "usage: agent-session <command> ...\n", None)
        return subprocess.CompletedProcess(argv, 0, self.out, None)


def test_an_older_launcher_that_rejects_wide_is_asked_again_without_it(tmp_path):
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa"), (beta, "sb")):
        flotilla(cfg, p, sid)
    run = WideRefused(ships_json(root, {"alpha": alpha, "beta": beta}, {"alpha": blocked()}))
    clock = [100.0]
    rex = RexStatus(runner=run, exe=EXE, background=False, clock=lambda: clock[0])
    fleet = Fleet(root, cfg, rex=rex)
    roots = {a.label: a for a in fleet.poll().agents if a.parent_id is None}
    assert roots["alpha"].status == "blocked"  # the same refresh asked again, without --wide
    assert [c[0][-1] for c in run.calls] == ["--wide", "--json"]
    clock[0] += REFRESH_S
    fleet.poll()
    assert [c[0][-1] for c in run.calls] == ["--wide", "--json", "--json"]  # and stops asking for --wide


def test_a_failed_wide_read_without_usage_is_one_call(tmp_path):
    """No Rex (the launcher's error goes to stderr, which is discarded): one call per refresh, as before."""
    run = FakeRunner("", code=1)
    rex = RexStatus(runner=run, exe=EXE, background=False)
    assert rex.read(tmp_path) is None
    assert [c[0][-1] for c in run.calls] == ["--wide"]


def test_the_launcher_beside_the_panel_beats_the_one_on_path(tmp_path, monkeypatch):
    """A panel and a launcher from two installs disagree about __ships: the panel's own install comes first."""
    from agent_panel import launcher as launcher_mod
    bin_dir = tmp_path / "venv" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "agent-panel").write_text("")
    launcher = bin_dir / "agent-session"
    launcher.write_text("#!/bin/sh\n")
    launcher.chmod(0o755)
    monkeypatch.setattr(launcher_mod.shutil, "which", lambda name: "/elsewhere/bin/agent-session")
    monkeypatch.setattr(launcher_mod.sys, "argv", [str(bin_dir / "agent-panel")])
    assert RexStatus().exe == str(launcher)
    monkeypatch.setattr(launcher_mod.sys, "argv", [str(tmp_path / "other" / "agent-panel")])
    monkeypatch.setattr(launcher_mod.sys, "executable", str(tmp_path / "nowhere" / "python"))
    assert RexStatus().exe == "/elsewhere/bin/agent-session"


def test_each_good_read_has_a_new_serial(tmp_path):
    run = FakeRunner(ships_json(tmp_path, {}, {}))
    clock = [100.0]
    rex = RexStatus(runner=run, exe=EXE, background=False, clock=lambda: clock[0])
    assert rex.serial(tmp_path) == 0
    rex.read(tmp_path)
    rex.read(tmp_path)  # not due: the same read
    assert rex.serial(tmp_path) == 1
    clock[0] += REFRESH_S
    run.code = 1  # a failed read keeps the last good one, and its serial
    rex.read(tmp_path)
    assert rex.serial(tmp_path) == 1
    clock[0] += BACKOFF_S
    run.code = 0
    rex.read(tmp_path)
    assert rex.serial(tmp_path) == 2


def gone_json(root, worktrees, gone=(), **extra):
    data = json.loads(ships_json(root, worktrees, {}))
    for s in data["ships"]:
        if s["name"] in gone:
            s["claude_block"], s["status"] = None, None
        s.update(extra.get(s["name"], {}))
    return json.dumps(data)


def test_claude_gone_needs_two_reads_then_shows_on_the_second_line(tmp_path):
    """One read with the session open and no Claude block can be a session caught mid-close; two in a row mean
    Claude exited. Polls between reads don't count."""
    from agent_panel.tree import detail_parts
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa"), (beta, "sb")):
        flotilla(cfg, p, sid)
    run = FakeRunner(gone_json(root, {"alpha": alpha, "beta": beta}, gone=("alpha",)))
    clock = [100.0]
    rex = RexStatus(runner=run, exe=EXE, background=False, clock=lambda: clock[0])
    fleet = Fleet(root, cfg, rex=rex)

    def alpha_root():
        return next(a for a in fleet.poll().agents if a.label == "alpha")
    assert alpha_root().claude_gone is False
    assert alpha_root().claude_gone is False  # a poll, not a read
    clock[0] += REFRESH_S
    a = alpha_root()
    assert a.claude_gone is True
    assert detail_parts(a, time.time())[0] == "Claude exited"
    run.out = gone_json(root, {"alpha": alpha, "beta": beta})  # Claude is back (controller resumed it, say)
    clock[0] += REFRESH_S
    assert alpha_root().claude_gone is False


def test_tabs_and_values_reach_the_root(tmp_path):
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa"), (beta, "sb")):
        flotilla(cfg, p, sid)
    tabs = {"tests": {"running": True, "exit": None}, "server": None}
    out = gone_json(root, {"alpha": alpha, "beta": beta},
                    alpha={"tabs": tabs, "values": [{"label": "port", "value": "3001"}, {"label": "db", "value": None}]},
                    beta={"tabs": "odd", "values": "odd"})
    rex = RexStatus(runner=FakeRunner(out), exe=EXE, background=False)
    roots = {a.label: a for a in Fleet(root, cfg, rex=rex).poll().agents if a.parent_id is None}
    assert (roots["alpha"].tabs, roots["alpha"].values) == (tabs, (("port", "3001"),))
    assert (roots["beta"].tabs, roots["beta"].values) == (None, ())


def test_a_session_that_could_not_be_read_is_not_claude_gone(tmp_path):
    """`__ships` gives a null claude_block both when Claude's block has gone and when the view read failed. A --wide
    read tells them apart: a read view always gives a tabs object, a failed one tabs null."""
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa"), (beta, "sb")):
        flotilla(cfg, p, sid)
    unread = gone_json(root, {"alpha": alpha, "beta": beta}, gone=("alpha",), alpha={"tabs": None})
    run = FakeRunner(unread)
    clock = [100.0]
    rex = RexStatus(runner=run, exe=EXE, background=False, clock=lambda: clock[0])
    fleet = Fleet(root, cfg, rex=rex)
    for _ in range(3):
        assert next(a for a in fleet.poll().agents if a.label == "alpha").claude_gone is False
        clock[0] += REFRESH_S
    run.out = gone_json(root, {"alpha": alpha, "beta": beta}, gone=("alpha",),
                        alpha={"tabs": {"tests": None, "server": None}})
    fleet.poll()
    clock[0] += REFRESH_S
    assert next(a for a in fleet.poll().agents if a.label == "alpha").claude_gone is True


# ---- git progress and last check-in per ship (Task 12) ----

def test_fleet_gives_each_agent_ship_its_git_progress_and_checkin(tmp_path):
    from agent_panel.progress import Progress
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa"), (beta, "sb")):
        flotilla(cfg, p, sid)
    inbox = tmp_path / "inbox"
    (inbox / "read").mkdir(parents=True)
    (inbox / "read" / "alpha-1700000600").write_text("x")
    (inbox / "controller-1700000900").write_text("x")
    data = json.loads(ships_json(root, {"alpha": alpha, "beta": beta}, {}))
    data["inbox"] = str(inbox)
    (alpha / "dirty.txt").write_text("x")
    rex = RexStatus(runner=FakeRunner(json.dumps(data)), exe=EXE, background=False)
    fleet = Fleet(root, cfg, rex=rex, progress=Progress(background=False))
    fleet.poll()
    roots = {a.label: a for a in fleet.poll().agents if a.parent_id is None}
    assert roots["alpha"].git.dirty == 1 and roots["alpha"].git.commit_at is not None
    assert roots["alpha"].checkin_at == 1700000600.0
    assert roots["beta"].checkin_at is None and roots["beta"].git is not None
    assert roots["main"].git is None and roots["main"].checkin_at is None  # the controller's row: neither


def test_fleet_without_progress_reads_no_git(tmp_path):
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), (alpha, "sa"), (beta, "sb")):
        flotilla(cfg, p, sid)
    roots = [a for a in Fleet(root, cfg).poll().agents if a.parent_id is None]
    assert all(a.git is None and a.checkin_at is None for a in roots)
