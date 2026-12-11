"""Who rings, and with what (spec decision 6). Only a panel whose flagship is the controller (the main checkout)
plays fleet sounds: thunder when another ship turns blocked (and the deep cannon, as before, when the controller's
own turn ends), the cannon when another ship checks in, and "Ahoy, matey" when an agent's merged worktree goes away."""
import subprocess
from pathlib import Path

import pytest

from agent_panel.cli import parse_args
from agent_panel.fleet import Fleet
from agent_panel.session import Snapshot, slug_dir
from agent_panel.sound import (AHOY_GAP_S, AHOY_WAV, ATTENTION_GAP_S, ATTENTION_WAV, CANNON_GAP_S, THUNDER_GAP_S,
                               THUNDER_WAV, WAV, Attention, FleetCalls, LoudClock, players)
from tests.test_fleet import git
from tests.test_session import make_session
from tests.helpers import fed
from tests.test_tree import ag


def fleet_snap(controller=True, turn_ended=False, landed=(), rex_age=0.0, **ships):
    """A flagship plus one root per ship; each ship's value is (status, turn_ended[, blocked_at[, blocked_msg]]).
    rex_age: as Fleet sets it, None before the panel's first Rex read."""
    agents = [ag("main", None, 0, status="idle")]
    for key, spec in ships.items():
        status, ended, *rest = spec
        agents.append(ag(f"{key}/main", None, 0, status=status, ship=key, turn_ended=ended,
                         blocked_kind="question" if status == "blocked" else None,
                         blocked_at=(rest[0] if rest else "t1") if status == "blocked" else None,
                         blocked_msg=rest[1] if len(rest) > 1 and status == "blocked" else None))
    return Snapshot("ctrl", agents, 0, None, turn_ended, controller=controller, landed=tuple(landed),
                    rex_age=rex_age, rex_expected=rex_age is not None)


def calls(fc, *snaps):
    """Each snapshot's calls, with every thunder sounding as asked."""
    out = []
    for s in snaps:
        out.append(fc.update(s))
        if "blocked" in out[-1]:
            fc.blocked_rang()
    return out


def test_a_blocked_call_held_by_the_gap_is_asked_again_not_dropped():
    fc = fed(FleetCalls())
    fc.update(fleet_snap(a=("running", False), b=("running", False)))
    assert fc.update(fleet_snap(a=("blocked", False), b=("running", False))) == {"blocked"}  # the gap holds it
    assert fc.update(fleet_snap(a=("blocked", False), b=("running", False))) == {"blocked"}  # asked again
    fc.blocked_rang()
    assert fc.update(fleet_snap(a=("blocked", False), b=("running", False))) == set()
    # b blocks while the gap holds it, then is answered before it could sound: nothing left to announce.
    assert fc.update(fleet_snap(a=("blocked", False), b=("blocked", False, "t9"))) == {"blocked"}
    assert fc.update(fleet_snap(a=("blocked", False), b=("running", False))) == set()


def test_a_blocked_ring_makes_the_attention_call_wait_out_the_gap():
    from agent_panel.sound import SETTLE_S
    clock = LoudClock()
    a, out = Attention(clock=clock), []
    clock.mark(0.0)  # thunder just sounded for a blocked ship
    t = 0.0
    for sn in [fleet_snap(turn_ended=False)] + [fleet_snap(turn_ended=True)] * 100:
        if a.update(sn, t):
            out.append(t)
        t += 0.5
    assert out == [ATTENTION_GAP_S]  # delayed past the gap, not dropped (it would have rung at 0.5 + SETTLE_S)
    assert 0.5 + SETTLE_S < ATTENTION_GAP_S


def test_controller_panel_thunder_when_another_ship_blocks():
    fc = fed(FleetCalls())
    got = calls(fc, fleet_snap(a=("running", False)), fleet_snap(a=("blocked", False)), fleet_snap(a=("blocked", False)))
    assert got == [set(), {"blocked"}, set()]  # once per episode


def test_a_new_blocked_episode_rings_again_but_the_same_updated_at_does_not():
    fc = fed(FleetCalls())
    got = calls(fc, fleet_snap(a=("running", False)), fleet_snap(a=("blocked", False, "t1")),
                fleet_snap(a=("blocked", False, "t1")),  # the same updated_at read again: the same episode
                fleet_snap(a=("blocked", False, "t2", "Another?")))  # a new updated_at: a new report
    assert got == [set(), {"blocked"}, set(), {"blocked"}]


def test_a_new_updated_at_with_the_same_question_is_a_new_episode():
    """Claude reporting blocked again (Rex's updated_at moved) rings again, even with the same kind and msg."""
    fc = fed(FleetCalls())
    got = calls(fc, fleet_snap(a=("running", False)), fleet_snap(a=("blocked", False, "t1", "Same?")),
                fleet_snap(a=("blocked", False, "t1", "Same?")),
                fleet_snap(a=("blocked", False, "t2", "Same?")),
                fleet_snap(a=("running", False)),  # a gap in the Rex read: a new report has a new updated_at
                fleet_snap(a=("blocked", False, "t2", "Same?")))  # so t2 back is t2 resumed, not a new episode
    assert got == [set(), {"blocked"}, set(), {"blocked"}, set(), set()]


def test_a_status_seen_first_is_still_the_baseline():
    fc = fed(FleetCalls())
    assert calls(fc, fleet_snap(a=("blocked", False, "t1", "Q?")), fleet_snap(a=("blocked", False, "t1", "Q?"))) \
        == [set(), set()]


def test_a_ship_first_seen_blocked_or_ended_stays_quiet():
    fc = fed(FleetCalls())
    assert calls(fc, fleet_snap(a=("blocked", True)), fleet_snap(a=("blocked", True))) == [set(), set()]


def test_a_ship_that_joins_already_blocked_rings_once():
    fc = fed(FleetCalls())
    got = calls(fc, fleet_snap(), fleet_snap(a=("blocked", False, "t1")), fleet_snap(a=("blocked", False, "t1")))
    assert got == [set(), {"blocked"}, set()]


def test_a_ship_blocked_when_the_panel_starts_stays_silent():
    fc = fed(FleetCalls())
    assert calls(fc, fleet_snap(a=("blocked", False, "t1")), fleet_snap(a=("blocked", False, "t1"))) == [set(), set()]


def test_a_ship_that_joins_with_its_turn_ended_checks_in_once():
    fc = fed(FleetCalls())
    got = calls(fc, fleet_snap(), fleet_snap(a=("idle", True)), fleet_snap(a=("idle", True)))
    assert got == [set(), {"checkin"}, set()]


def test_a_ship_that_joins_running_is_quiet():
    fc = fed(FleetCalls())
    assert calls(fc, fleet_snap(), fleet_snap(a=("running", False))) == [set(), set()]


def test_a_ship_that_drops_out_and_returns_is_not_new():
    """A ship missing from one snapshot (a failed worktree listing, a stale Rex read) hasn't joined when it returns."""
    fc = fed(FleetCalls())
    got = calls(fc, fleet_snap(a=("blocked", True, "t1")), fleet_snap(), fleet_snap(a=("blocked", True, "t1")))
    assert got == [set(), set(), set()]


def test_a_ship_blocked_at_startup_stays_silent_when_rex_answers_late():
    """The first snapshot comes before the background Rex read lands: the first one with a read is the baseline."""
    fc = fed(FleetCalls())
    got = calls(fc, fleet_snap(rex_age=None, a=("running", False)), fleet_snap(a=("blocked", False, "t1")),
                fleet_snap(a=("blocked", False, "t1")))
    assert got == [set(), set(), set()]


def test_a_bare_ship_first_listed_by_the_first_read_stays_silent():
    fc = fed(FleetCalls())
    got = calls(fc, fleet_snap(rex_age=None), fleet_snap(a=("blocked", True, "t1")), fleet_snap(a=("blocked", True, "t1")))
    assert got == [set(), set(), set()]


def test_after_the_first_read_a_new_episode_rings():
    fc = fed(FleetCalls())
    got = calls(fc, fleet_snap(rex_age=None, a=("running", False)), fleet_snap(a=("running", False)),
                fleet_snap(a=("blocked", False, "t1")))
    assert got == [set(), set(), {"blocked"}]


def test_without_rex_a_known_ship_still_checks_in():
    fc = fed(FleetCalls())
    got = calls(fc, fleet_snap(rex_age=None, a=("running", False)), fleet_snap(rex_age=None, a=("idle", True)))
    assert got == [set(), {"checkin"}]


def test_a_landed_ships_name_reused_by_a_new_ship_counts_as_joined():
    fc = fed(FleetCalls())
    got = calls(fc, fleet_snap(a=("running", False)), fleet_snap(landed=("a",)), fleet_snap(a=("idle", True)))
    assert got == [set(), {"landed"}, {"checkin"}]


def test_a_ship_gone_for_a_while_counts_as_joined_when_its_name_returns():
    from agent_panel.episodes import FORGET_AFTER
    fc = fed(FleetCalls())
    snaps = [fleet_snap(a=("running", False))] + [fleet_snap()] * FORGET_AFTER + [fleet_snap(a=("blocked", False, "t9"))]
    assert calls(fc, *snaps)[-1] == {"blocked"}


def test_a_ship_gone_for_a_few_snapshots_has_not_rejoined():
    """A failed worktree listing hides a ship until the next rescan (5 s, ten polls): that is no new ship."""
    from agent_panel.episodes import FORGET_AFTER
    fc = fed(FleetCalls())
    snaps = [fleet_snap(a=("blocked", True, "t1"))] + [fleet_snap()] * (FORGET_AFTER - 1) + \
        [fleet_snap(a=("blocked", True, "t1"))]
    assert calls(fc, *snaps)[-1] == set()


def test_one_snapshot_that_isnt_a_controllers_starts_nothing_over():
    """A snapshot that isn't a controller's (a failed listing) plays nothing and resets nothing: a ship that joins
    blocked with its turn ended after it is news, as it is for the ship's log."""
    fc = fed(FleetCalls())
    got = calls(fc, fleet_snap(), fleet_snap(controller=False), fleet_snap(a=("blocked", True, "t1")))
    assert got == [set(), set(), {"blocked", "checkin"}]


def test_controller_panel_thunder_when_the_controller_itself_blocks():
    def me(status, ended=False, at="c1"):
        s = fleet_snap(turn_ended=ended, a=("running", False))
        s.agents[0].status = status
        s.agents[0].blocked_at = at if status == "blocked" else None
        s.agents[0].turn_ended = ended
        return s

    fc = fed(FleetCalls())
    assert calls(fc, me("running"), me("blocked"), me("blocked"), me("running"), me("blocked", at="c2")) == \
        [set(), {"blocked"}, set(), set(), {"blocked"}]
    # Its turn end is the attention call's (Attention), never a check-in.
    assert calls(fed(FleetCalls()), me("running"), me("idle", ended=True)) == [set(), set()]
    assert fed(FleetCalls()).update(me("blocked")) == set()  # first sight: quiet


def test_a_ship_blocked_in_rex_does_not_hold_the_controllers_attention_call():
    from agent_panel.sound import waiting_on_user
    # Its open tool call (the prompt) used to read running and hold the call; blocked sounds its own thunder.
    assert not waiting_on_user(fleet_snap(turn_ended=True, a=("running", False)))
    assert waiting_on_user(fleet_snap(turn_ended=True, a=("blocked", False)))


def test_controller_panel_cannon_when_another_ship_checks_in():
    fc = fed(FleetCalls())
    got = calls(fc, fleet_snap(a=("running", False)), fleet_snap(a=("idle", True)), fleet_snap(a=("idle", True)),
                fleet_snap(a=("running", False)), fleet_snap(a=("idle", True)))
    assert got == [set(), {"checkin"}, set(), set(), {"checkin"}]


def test_controller_panel_ahoy_on_a_landed_ship():
    assert fed(FleetCalls()).update(fleet_snap(landed=["alpha"])) == {"landed"}


def test_agent_panel_plays_no_fleet_sounds():
    fc = fed(FleetCalls())
    got = calls(fc, fleet_snap(False, a=("running", False)), fleet_snap(False, a=("blocked", True)),
                fleet_snap(False, landed=["b"], a=("blocked", True, "t2")))
    assert got == [set(), set(), set()]


def test_controller_turn_end_still_deep_cannon_after_settle():
    from agent_panel.sound import SETTLE_S
    a, out = Attention(), []
    t = 0.0
    for sn in [fleet_snap(turn_ended=False)] + [fleet_snap(turn_ended=True)] * 20:
        if a.update(sn, t):
            out.append(t)
        t += 0.5
    assert out == [0.5 + SETTLE_S]
    assert players(True)["deep"].wav == ATTENTION_WAV  # and it plays the deep cannon


def test_each_sound_has_its_wav_and_its_gap():
    p = players(True, player="true")
    assert [p[k].wav for k in ("cannon", "deep", "thunder", "ahoy")] == [WAV, ATTENTION_WAV, THUNDER_WAV, AHOY_WAV]
    assert THUNDER_WAV.exists()
    assert [p[k].min_gap_s for k in ("cannon", "deep", "thunder", "ahoy")] == \
        [CANNON_GAP_S, ATTENTION_GAP_S, THUNDER_GAP_S, AHOY_GAP_S]


def test_each_sound_respects_its_gap():
    p = players(True, player="true")
    assert p["cannon"].boom(0) and p["deep"].boom(0) and p["ahoy"].boom(0)  # these never hold one another
    assert not p["cannon"].boom(CANNON_GAP_S - 0.1) and p["cannon"].boom(CANNON_GAP_S)
    assert not p["deep"].boom(ATTENTION_GAP_S - 0.1) and p["deep"].boom(ATTENTION_GAP_S)
    assert not p["ahoy"].boom(AHOY_GAP_S - 0.1) and p["ahoy"].boom(AHOY_GAP_S)


def test_thunder_never_waits_on_the_deep_cannon_but_never_stacks():
    p = players(True, player="true")
    assert p["deep"].boom(0) and p["thunder"].boom(1)  # a second after the deep cannon: at once
    assert not p["thunder"].boom(THUNDER_GAP_S) and p["thunder"].boom(1 + THUNDER_GAP_S)
    assert 3.0 <= THUNDER_GAP_S <= 5.0  # about one clap


def test_the_loud_clock_holds_for_its_gap_from_the_last_mark():
    c = LoudClock()
    assert not c.holds(0)
    c.mark(10)
    assert c.holds(10) and c.holds(10 + ATTENTION_GAP_S - 0.1) and not c.holds(10 + ATTENTION_GAP_S)


class Rec:
    """Wraps a real player (sound.players with `true` as the player: nothing plays) and records when it sounded."""

    def __init__(self, boomer):
        self.boomer, self.times = boomer, []

    def boom(self, now):
        ok = self.boomer.boom(now)
        if ok:
            self.times.append(now)
        return ok


def panel_calls(timeline):
    """Drive a controller's panel's sounds through AgentPanelApp.play_calls, polled every half second between
    the (time, snapshot) pairs given, with the real deep-cannon and thunder players. Returns when each sounded."""
    from agent_panel.app import AgentPanelApp
    from tests.test_effects import CountingBoomer
    p = players(True, player="true")
    deep, thunder = Rec(p["deep"]), Rec(p["thunder"])
    app = AgentPanelApp(None, Path("/p/demo"), boomer=CountingBoomer(), attention=deep, thunder=thunder,
                        ahoy=CountingBoomer())
    t, i, snap = 0.0, 0, None
    while t <= timeline[-1][0] + 60:
        while i < len(timeline) and timeline[i][0] <= t:
            snap, i = timeline[i][1], i + 1
        app.play_calls(snap, t, app.fleet_events.update(snap))  # as poll does: one FleetEvents
        t += 0.5
    return deep.times, thunder.times


def test_on_the_panel_thunder_right_after_the_attention_call_rings_at_once():
    from agent_panel.sound import SETTLE_S
    deep, thunder = panel_calls([(0, fleet_snap(a=("idle", False))),
                                 (0.5, fleet_snap(turn_ended=True, a=("idle", False))),
                                 (7.5, fleet_snap(turn_ended=True, a=("blocked", False, "t1")))])
    assert deep == [0.5 + SETTLE_S] and thunder == [7.5]  # one second after the deep cannon, not held for its gap


def test_on_the_panel_an_attention_call_right_after_thunder_waits_then_sounds():
    deep, thunder = panel_calls([(0, fleet_snap(a=("idle", False))), (0.5, fleet_snap(a=("blocked", False, "t1"))),
                                 (1.0, fleet_snap(turn_ended=True, a=("blocked", False, "t1")))])
    assert thunder == [0.5]
    assert deep == [0.5 + ATTENTION_GAP_S]  # held past its settle (1.0 + 6), then sounded: delayed, not dropped


def test_on_the_panel_each_blocked_episode_thunders_once_and_the_attention_call_still_sounds():
    from agent_panel.sound import SETTLE_S
    ended = dict(turn_ended=True)
    deep, thunder = panel_calls([(0, fleet_snap(a=("idle", False), b=("idle", False))),
                                 (0.5, fleet_snap(**ended, a=("blocked", False, "t1"), b=("idle", False))),
                                 (5.0, fleet_snap(**ended, a=("blocked", False, "t1"), b=("blocked", False, "t2"))),
                                 (40.0, fleet_snap(**ended, a=("blocked", False, "t3"), b=("blocked", False, "t2")))])
    assert thunder == [0.5, 5.0, 40.0]  # one per episode, each at once
    assert deep == [5.0 + ATTENTION_GAP_S]  # behind the second thunder, then once (one call per ended turn)
    assert 0.5 + SETTLE_S < 5.0 + ATTENTION_GAP_S


def test_on_the_panel_two_blocks_half_a_second_apart_thunder_once():
    deep, thunder = panel_calls([(0, fleet_snap(a=("idle", False), b=("idle", False))),
                                 (0.5, fleet_snap(a=("blocked", False, "t1"), b=("idle", False))),
                                 (1.0, fleet_snap(a=("blocked", False, "t1"), b=("blocked", False, "t2")))])
    assert thunder == [0.5]  # b's clap would stack on a's: dropped, not retried later
    assert deep == []


def test_no_sound_silences_all():
    assert not any(b.enabled for b in players(False).values())
    assert all(b.enabled for b in players(True).values())


def test_attention_sound_flag_removed(capsys):
    with pytest.raises(SystemExit) as e:
        parse_args(["--attention-sound", "ahoy"])
    assert e.value.code == 2
    err = capsys.readouterr().err
    assert "--attention-sound" in err and "removed" in err and "--no-sound" in err
    with pytest.raises(SystemExit):
        parse_args(["--attention-sound=off"])
    assert not hasattr(parse_args([]), "attention_sound")


# ---- Task complete: a merged worktree leaves ----

def harbor_repo(tmp_path: Path):
    root = tmp_path / "repo"
    root.mkdir()
    git("init", "-q", "-b", "master", cwd=root)
    git("commit", "-q", "--allow-empty", "-m", "init", cwd=root)
    wts = {}
    for n in ("alpha", "beta"):
        wt = tmp_path / "repo-worktrees" / n
        git("worktree", "add", "-q", "-b", f"agent/{n}", str(wt), cwd=root)
        git("commit", "-q", "--allow-empty", "-m", f"work on {n}", cwd=wt)
        wts[n] = wt.resolve()
    cfg = tmp_path / "cfg"
    for p, sid in ((root, "ctrl"), *((wt, f"s-{n}") for n, wt in wts.items())):
        make_session(slug_dir(p.resolve(), cfg), sid)
    return root.resolve(), wts, cfg


def test_controller_panel_ahoy_when_merged_worktree_disappears(tmp_path):
    root, wts, cfg = harbor_repo(tmp_path)
    fleet = Fleet(root, cfg)
    assert fleet.poll(now=100).landed == ()
    git("merge", "-q", "--ff-only", "agent/alpha", cwd=root)
    # What `agent-session done alpha` does after a merge: remove, prune, delete the merged branch.
    git("worktree", "remove", "--force", str(wts["alpha"]), cwd=root)
    git("worktree", "prune", cwd=root)
    git("branch", "-D", "agent/alpha", cwd=root)
    snap = fleet.poll(now=110)
    assert snap.controller and snap.landed == ("alpha",)
    assert fed(FleetCalls()).update(snap) == {"landed"}
    assert fleet.poll(now=120).landed == ()  # once


def test_forced_unmerged_teardown_is_silent(tmp_path):
    root, wts, cfg = harbor_repo(tmp_path)
    fleet = Fleet(root, cfg)
    fleet.poll(now=100)
    # `agent-session done beta --force` on unmerged work: the worktree goes, the branch is kept.
    git("worktree", "remove", "--force", str(wts["beta"]), cwd=root)
    git("worktree", "prune", cwd=root)
    assert fleet.poll(now=110).landed == ()


def test_an_agent_panel_never_reports_a_landing(tmp_path):
    root, wts, cfg = harbor_repo(tmp_path)
    fleet = Fleet(wts["beta"], cfg)
    assert fleet.poll(now=100).controller is False
    git("merge", "-q", "--ff-only", "agent/alpha", cwd=root)
    git("worktree", "remove", "--force", str(wts["alpha"]), cwd=root)
    assert fleet.poll(now=110).landed == ()


def test_the_controller_is_known_with_no_other_ship(tmp_path):
    root = tmp_path / "solo"
    root.mkdir()
    git("init", "-q", "-b", "master", cwd=root)
    git("commit", "-q", "--allow-empty", "-m", "init", cwd=root)
    make_session(slug_dir(root.resolve(), tmp_path / "cfg"), "ctrl")
    assert Fleet(root, tmp_path / "cfg").poll().controller is True
    plain = tmp_path / "plain"
    plain.mkdir()
    make_session(slug_dir(plain.resolve(), tmp_path / "cfg"), "x")
    assert Fleet(plain, tmp_path / "cfg").poll().controller is False


def test_fleet_carries_each_ships_turn_end(tmp_path):
    from tests.helpers import assistant, write_jsonl
    root, wts, cfg = harbor_repo(tmp_path)
    end = assistant("m2", "claude-opus-5-5", {"output_tokens": 1})
    end["message"]["stop_reason"] = "end_turn"
    write_jsonl(slug_dir(wts["alpha"], cfg) / "s-alpha.jsonl", [end])
    r = {a.label: a for a in Fleet(root, cfg).poll().agents if a.parent_id is None}
    assert r["alpha"].turn_ended is True and r["beta"].turn_ended is False


def test_the_controller_panel_plays_each_fleet_sound_on_its_player():
    import asyncio

    from agent_panel.app import AgentPanelApp
    from tests.test_effects import CountingBoomer, Stub

    def run(controller):
        cannon, deep, thunder, ahoy = CountingBoomer(), CountingBoomer(), CountingBoomer(), CountingBoomer()
        watcher = Stub(fleet_snap(controller, a=("running", False), b=("running", False)),
                       fleet_snap(controller, a=("blocked", False), b=("running", False)),
                       fleet_snap(controller, a=("blocked", False), b=("idle", True)),
                       fleet_snap(controller, landed=["c"], a=("blocked", False), b=("idle", True)),
                       fleet_snap(controller, a=("blocked", False), b=("idle", True)))

        async def go():
            app = AgentPanelApp(watcher, Path("/p/demo"), boomer=cannon, attention=deep, ahoy=ahoy, thunder=thunder)
            async with app.run_test(size=(60, 20)) as pilot:
                while watcher.n < 6:
                    await pilot.pause(0.1)
        asyncio.run(go())
        return cannon.calls, deep.calls, thunder.calls, ahoy.calls

    assert run(True) == (1, 0, 1, 1)  # the blocked ship thunders; the deep cannon stays the attention call's
    assert run(False) == (0, 0, 0, 0)  # beside an agent: its own flagship only


def test_one_worktree_listing_per_rescan(tmp_path, monkeypatch):
    import agent_panel.fleet as fleet_mod
    root, wts, cfg = harbor_repo(tmp_path)
    real, listings = fleet_mod.subprocess.run, []

    def counting(argv, *a, **kw):
        if "worktree" in argv:
            listings.append(argv)
        return real(argv, *a, **kw)

    monkeypatch.setattr(fleet_mod.subprocess, "run", counting)
    fleet = Fleet(root, cfg)
    fleet.poll(now=100)
    fleet.poll(now=110)
    assert len(listings) == 2  # one per rescan: paths and heads from the same `git worktree list --porcelain`


def test_landing_checks_origin_base_without_a_local_copy(tmp_path):
    from agent_panel.fleet import git_landed
    origin = tmp_path / "origin"
    origin.mkdir()
    git("init", "-q", "-b", "main", cwd=origin)
    git("commit", "-q", "--allow-empty", "-m", "init", cwd=origin)
    git("checkout", "-q", "-b", "agent/x", cwd=origin)
    git("commit", "-q", "--allow-empty", "-m", "work", cwd=origin)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=origin, capture_output=True, text=True).stdout.strip()
    git("checkout", "-q", "main", cwd=origin)
    git("merge", "-q", "--ff-only", "agent/x", cwd=origin)
    clone = tmp_path / "clone"
    git("clone", "-q", str(origin), str(clone), cwd=tmp_path)
    git("checkout", "-q", "-b", "trunk", cwd=clone)
    git("branch", "-q", "-D", "main", cwd=clone)  # no local copy of base: origin/main is the base
    assert git_landed(clone, None, sha)
    git("commit", "-q", "--allow-empty", "-m", "unmerged", cwd=clone)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=clone, capture_output=True, text=True).stdout.strip()
    assert not git_landed(clone, None, head)


# ---- def-2: one check-in detector for the cannon, the log and the gulls; an --also-repo ship's own first read ----

def rex_snap(*roots, rex_age=0.0, controller=True):
    """A flagship plus the given roots (made with `root`), as Fleet sets a snapshot."""
    return Snapshot("ctrl", [ag("main", None, 0, status="idle"), *roots], 0, None, controller=controller,
                    rex_age=rex_age, rex_expected=rex_age is not None)


def root(key, status="idle", ended=False, rex=None, blocked_at=None, **kw):
    """A ship's root. rex: its Rex state (None: no Rex read lists it yet); blocked is Rex's too."""
    if status == "blocked":
        rex = "blocked"
    return ag(f"{key}/main", None, 0, status=status, ship=key, turn_ended=ended, rex_state=rex,
              rex_open=True if rex is not None else None, blocked_kind="question" if status == "blocked" else None,
              blocked_at=blocked_at if status == "blocked" else None, **kw)


def both(*snaps, start=1_796_668_800.0):
    """Each snapshot's check-ins, as the cannon (FleetCalls) and the ship's log (whose check-ins launch the gulls)
    see them, fed the same snapshots at the same times."""
    got = wired(*snaps, start=start)
    return [g[0] for g in got], [any(" checked in" in line for line in g[2]) for g in got]


def test_a_check_in_seen_only_through_rex_done_rings_the_cannon_and_the_log_agrees():
    cannon, logged = both(rex_snap(root("a", rex="working")), rex_snap(root("a", rex="done")))
    assert cannon == logged == [False, True]


def test_a_bare_ships_rex_done_rings_the_cannon():
    cannon, logged = both(rex_snap(root("a", rex="working", has_transcript=False)),
                          rex_snap(root("a", rex="done", has_transcript=False)))
    assert cannon == logged == [False, True]


@pytest.mark.parametrize("snaps", [
    # A turn that ends while the ship is missing from a snapshot (a failed listing): it checks in when it's back.
    [rex_snap(root("a")), rex_snap(), rex_snap(root("a", ended=True))],
    # A known ship's turn end on the first snapshot with a Rex read (the baseline): quiet.
    [rex_snap(root("a"), rex_age=None), rex_snap(root("a", ended=True))],
    # A ship that joins with its turn ended after the first poll, before any Rex read: it checks in.
    [rex_snap(rex_age=None), rex_snap(root("a", ended=True), rex_age=None)],
    # A keyed root that is the controller: its turn end is no check-in.
    [rex_snap(root("a", controller=True)), rex_snap(root("a", ended=True, controller=True))],
    # A snapshot that isn't a controller's (a failed listing): nothing starts over.
    [rex_snap(root("a")), rex_snap(root("a"), controller=False), rex_snap(root("a", ended=True))],
    # A late Rex done of a turn already checked in, after the next prompt: no second check-in.
    [rex_snap(root("a", rex="working")), rex_snap(root("a", ended=True, rex="working")),
     rex_snap(root("a", rex="working")), rex_snap(root("a", rex="done", rex_since="2026-12-07T18:40:01.500Z"))],
])
def test_the_cannon_and_the_log_agree_on_every_check_in(snaps):
    cannon, logged = both(*snaps)
    assert cannon == logged


def test_an_also_repo_ship_blocked_at_its_own_first_read_stays_quiet():
    """Each --also-repo is read in its own checkout: its read can land after the fleet's first one (rex_age). A ship
    already blocked when its own repo's first read lands is no new episode: no thunder, no lightning."""
    unread = root("x", status="running", other_repo=True)  # its repo not read yet: no Rex fields
    got = wired(rex_snap(unread, rex_age=None), rex_snap(unread),  # the fleet's first read: not its repo's
                rex_snap(root("x", "blocked", blocked_at="t1", other_repo=True)),  # its repo's first read
                rex_snap(root("x", "blocked", blocked_at="t1", other_repo=True)),
                rex_snap(root("x", "blocked", blocked_at="t2", other_repo=True)))  # a new episode, watched
    assert [g[1] for g in got] == [False, False, False, False, True]  # thunder
    assert [g[3] for g in got] == [False, False, False, False, True]  # lightning


def test_an_also_repo_ship_that_joins_later_blocked_still_rings():
    from agent_panel.episodes import FIRST_READ_WAIT
    quiet = [rex_snap()] * 1 + [rex_snap() for _ in range(FIRST_READ_WAIT)]  # past its repo's first-read window
    got = calls(fed(FleetCalls()), *quiet, rex_snap(root("x", "blocked", blocked_at="t1", other_repo=True)))
    assert got[-1] == {"blocked"}


def test_an_also_repo_ships_done_at_its_own_first_read_is_no_check_in():
    unread = root("x", status="running", other_repo=True)
    cannon, logged = both(rex_snap(unread, rex_age=None), rex_snap(unread),
                          rex_snap(root("x", rex="done", other_repo=True)))
    assert cannon == logged == [False, False, False]


# ---- def-2 review round 1: one FleetEvents, fed once a poll, read by the cannon, thunder, the log and the sky ----

def wired(*snaps, start=1_796_668_800.0):
    """As the app wires them: one FleetEvents fed each poll's snapshot (the same object again: a failed poll's kept
    view), its result handed to FleetCalls, the ship's log and the lightning. Per snapshot: (cannon, thunder, the
    log's new lines, a fresh flash due now)."""
    from agent_panel.fleetevents import FleetEvents
    from agent_panel.shipslog import ShipsLog
    from agent_panel.weather import Lightning
    ev, fc, log, sky, out, last = FleetEvents(), FleetCalls(), ShipsLog(), Lightning(), [], None
    for i, s in enumerate(snaps):
        t = start + i
        events = ev.update(s, t)
        heard = fc.update(s, events)
        if "blocked" in heard:
            fc.blocked_rang()
        lines = [e.line for e in log.update(s, t, events)] if s is not last else []
        sky.update(t, events)
        out.append(("checkin" in heard, "blocked" in heard, lines, sky.busy(t)))
        last = s
    return out


def test_one_non_controller_snapshot_keeps_every_check_in_and_its_late_text():
    from agent_panel.shipslog import ShipsLog
    from agent_panel.fleetevents import FleetEvents
    snaps = [rex_snap(root("a", rex="working")), rex_snap(root("a", rex="done")),  # Rex tells it first
             rex_snap(root("a", rex="done"), controller=False),  # a failed listing
             rex_snap(root("a", rex="done", ended=True, last_message="All green."))]  # the transcript catches up
    got = wired(*snaps)
    assert [g[0] for g in got] == [False, True, False, False]
    ev, log = FleetEvents(), ShipsLog()
    for i, s in enumerate(snaps):
        log.update(s, float(i), ev.update(s, float(i)))
    assert [e.line for e in log.newest()] == ["a checked in: All green."]
    # A turn that ends right after such a snapshot rings and logs.
    got = wired(rex_snap(root("a")), rex_snap(root("a"), controller=False), rex_snap(root("a", ended=True)))
    assert got[-1][:3] == (True, False, ["a checked in"])


def test_after_a_non_controller_snapshot_a_block_is_new_for_all_of_them():
    got = wired(rex_snap(root("a")), rex_snap(root("a"), controller=False), rex_snap(root("a", "blocked", blocked_at="t1")))
    assert got[-1] == (False, True, ["a blocked: question"], True)


def test_an_episode_resumed_after_a_rex_gap_is_the_same_one_for_all_of_them():
    blocked = rex_snap(root("a", "blocked", blocked_at="t1"))
    got = wired(rex_snap(root("a")), blocked, rex_snap(root("a")), rex_snap(root("a", "blocked", blocked_at="t1")),
                rex_snap(root("a", "blocked", blocked_at="t2")))
    assert got[1] == (False, True, ["a blocked: question"], True)
    assert got[3] == (False, False, [], False)  # back after the gap: no thunder, no line, no fresh flash
    assert got[4] == (False, True, ["a blocked: question"], True)  # a new report


def test_a_resumed_episode_storms_on_without_a_fresh_flash():
    from agent_panel.fleetevents import FleetEvents
    from agent_panel.weather import Lightning
    ev, sky = FleetEvents(), Lightning(every=15.0)
    for t, s in [(0.0, rex_snap(root("a"))), (1.0, rex_snap(root("a", "blocked", blocked_at="t1"))),
                 (2.0, rex_snap(root("a"))), (3.0, rex_snap(root("a", "blocked", blocked_at="t1")))]:
        sky.update(t, ev.update(s))
    assert not sky.busy(3.0) and sky.busy(18.0)


def test_an_also_repo_ships_transcript_turn_end_at_its_first_read_still_checks_in():
    unread = root("x", status="running", other_repo=True)
    got = wired(rex_snap(unread, rex_age=None), rex_snap(unread),
                rex_snap(root("x", ended=True, rex="done", other_repo=True)))  # its first read, and its turn's end
    assert got[-1][:3] == (True, False, ["x checked in"])


def test_a_stop_hook_done_just_after_the_transcripts_turn_end_is_that_turns():
    """The panel sees the transcript's turn end, the Stop hook writes Rex's `done` 0.3 s later, and the next prompt
    starts before Rex is read: that `done` is the old turn's, not a second check-in."""
    from tests.test_ships_log import iso
    t0 = 1_796_668_800.0
    end = iso(t0 + 0.5)  # the transcript's last entry
    got = wired(rex_snap(root("a", rex="working")),
                rex_snap(root("a", ended=True, rex="working", last_entry_at=end)),  # seen at t0 + 1
                rex_snap(root("a", rex="working", last_entry_at=end)),  # the next prompt
                rex_snap(root("a", rex="done", rex_since=iso(t0 + 1.3), last_entry_at=end)),  # the hook's done
                rex_snap(root("a", rex="working", rex_since=iso(t0 + 12))),
                rex_snap(root("a", rex="done", rex_since=iso(t0 + 14))), start=t0)  # a later turn, Rex alone
    assert [g[0] for g in got] == [False, True, False, False, False, True]


def test_a_replayed_snapshot_never_counts_a_missing_ship_twice():
    """A failed poll hands every consumer the kept snapshot again: it is no news, and no snapshot a ship missed."""
    from agent_panel.episodes import FORGET_AFTER
    blocked = rex_snap(root("a", "blocked", blocked_at="t1"))
    without = rex_snap()  # a failed listing: a is missing once...
    got = wired(rex_snap(root("a")), blocked, without, *[without] * FORGET_AFTER,  # ...then failed polls replay it
                rex_snap(root("a", "blocked", blocked_at="t1")))
    assert got[-1][:3] == (False, False, [])  # back: the same episode, not a new ship (its storm flashes on)


def test_the_app_feeds_one_fleet_events_once_a_poll():
    import asyncio

    from agent_panel.app import AgentPanelApp
    from agent_panel.episodes import FORGET_AFTER
    from tests.test_effects import CountingBoomer
    from tests.test_weather import Scripted

    without = rex_snap()
    watcher = Scripted(rex_snap(root("a")), rex_snap(root("a", "blocked", blocked_at="t1")), without,
                       *[None] * (FORGET_AFTER + 2), rex_snap(root("a", "blocked", blocked_at="t1")))
    thunder = CountingBoomer()

    async def go():
        app = AgentPanelApp(watcher, Path("/p/demo"), thunder=thunder)
        async with app.run_test(size=(60, 20)):
            app.set_interval = lambda *a, **k: None
            while len(watcher.snaps) > 1:
                app.poll()
            app.poll()
            return app.ships_log.newest()
    events = asyncio.run(go())
    assert thunder.calls == 1  # the block once; failed polls replaying a missing ship don't make it new
    assert [e.line for e in events if e.kind == "blocked"] == ["a blocked: question"]


# ---- def-2 review round 2 ----

def test_news_on_a_non_controller_snapshot_rings_on_the_next_controller_one():
    got = wired(rex_snap(root("a")), rex_snap(root("a")),
                rex_snap(root("a", ended=True), root("b", "blocked", blocked_at="t1"), controller=False),
                rex_snap(root("a", ended=True), root("b", "blocked", blocked_at="t1")))
    assert got[2][:3] == (False, False, [])  # a failed listing: nothing told yet (the sky flashes: it's any panel's)
    assert got[2][3] is True
    assert got[3][:3] == (True, True, ["a checked in", "b launched", "b blocked: question"])


def test_an_agents_panel_drops_what_it_held():
    from agent_panel.fleetevents import HOLD_MAX
    agent = [rex_snap(root("a"), controller=False)] + \
        [rex_snap(root("a", "blocked", blocked_at="t1"), controller=False) for _ in range(HOLD_MAX + 1)]
    got = wired(*agent, rex_snap(root("a", "blocked", blocked_at="t1")))
    assert got[-1][:3] == (False, False, [])


def test_an_also_repo_ship_its_repo_never_lists_is_news_after_the_first_read_window():
    from agent_panel.episodes import FIRST_READ_WAIT
    unread = root("x", status="running", other_repo=True)
    got = wired(rex_snap(unread, rex_age=None), *[rex_snap(unread) for _ in range(FIRST_READ_WAIT + 1)],
                rex_snap(root("x", "blocked", blocked_at="t1", other_repo=True)))
    assert got[-1] == (False, True, ["x blocked: question"], True)


def test_a_bare_also_repo_ship_shown_by_its_repos_late_first_read_is_not_news():
    from agent_panel.fleetevents import FleetEvents
    from agent_panel.shipslog import ShipsLog
    bare = root("x", "blocked", blocked_at="2026-12-07T18:30:00Z", other_repo=True, has_transcript=False)
    got = wired(rex_snap(rex_age=None), rex_snap(), rex_snap(), rex_snap(bare), rex_snap(bare))
    assert all(g == (False, False, [], False) for g in got)
    ev, log = FleetEvents(), ShipsLog()
    for i, s in enumerate([rex_snap(rex_age=None), rex_snap(), rex_snap(bare)]):
        log.update(s, float(i), ev.update(s, float(i)))
    assert [e.line for e in log.newest()] == ["x blocked: question"]  # listed as a startup entry


def test_the_same_updated_at_after_a_seen_unblock_is_a_new_episode():
    """Only a gap (no Rex read for the ship, or the ship missing) resumes an episode; a read that shows the ship
    unblocked ends it, and a block with the same updated_at after that is news."""
    got = wired(rex_snap(root("a")), rex_snap(root("a", "blocked", blocked_at="t1")),
                rex_snap(root("a", rex="working")),  # Rex says it's working again: answered
                rex_snap(root("a", "blocked", blocked_at="t1")))
    assert got[3] == (False, True, ["a blocked: question"], True)
