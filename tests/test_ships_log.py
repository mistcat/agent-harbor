"""The ship's log: the band's right half on a controller's panel, the last fleet events newest first, with times.
The tracker (ShipsLog) is fed snapshots; the renderer is pure. Made-up ships and questions only."""
import time
from datetime import datetime, timezone

from agent_panel.session import Snapshot
from agent_panel.shipslog import LOG_CAP, LOG_KEEP, ShipsLog, log_min_rows, log_rows, render_log
from tests.test_tree import ag

NOW = 1_796_668_800.0  # 2026-12-07T18:40:00Z


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def ship(key, status="idle", ended=False, rex=None, blocked_at=None, msg=None, last=None, **kw):
    return ag(f"{key}/main", None, 0, key, status=status, ship=key, turn_ended=ended, rex_state=rex,
              blocked_kind="question" if status == "blocked" else None, blocked_msg=msg,
              blocked_at=blocked_at, last_message=last, **kw)


def snap(*ships, rex=True, controller=True, landed=(), shots=0):
    return Snapshot("ctrl", [ag("main", None, 0, "main", status="idle"), *ships], shots, None,
                    controller=controller, landed=tuple(landed), rex_age=0.0 if rex else None)


def feed(log, *snaps, start=NOW, step=1.0):
    """Each snapshot's new events' lines."""
    out = []
    for i, s in enumerate(snaps):
        out.append([e.line for e in log.update(s, start + i * step)])
    return out


# ---- the events ----

def test_a_turn_end_checks_in_with_its_first_line():
    got = feed(ShipsLog(), snap(ship("a1")), snap(ship("a1", ended=True, last="Built the parser.")))
    assert got == [[], ["a1 checked in: Built the parser."]]


def test_a_turn_end_without_text_checks_in_plainly():
    assert feed(ShipsLog(), snap(ship("a1")), snap(ship("a1", ended=True)))[1] == ["a1 checked in"]


def test_rex_done_and_the_transcript_make_one_line_and_the_late_text_fills_it():
    log = ShipsLog()
    got = feed(log, snap(ship("a1", rex="working")),
               snap(ship("a1", rex="done")),  # Rex first: the transcript hasn't caught up
               snap(ship("a1", rex="done", ended=True, last="All green.")))
    assert got == [[], ["a1 checked in"], []]
    assert [e.line for e in log.newest()] == ["a1 checked in: All green."]


def test_the_transcript_first_then_rex_done_is_still_one_line():
    got = feed(ShipsLog(), snap(ship("a1", rex="working")),
               snap(ship("a1", rex="working", ended=True, last="x")),
               snap(ship("a1", rex="done", ended=True, last="x")))
    assert got == [[], ["a1 checked in: x"], []]


def test_each_new_turn_checks_in_again():
    got = feed(ShipsLog(), snap(ship("a1")),
               snap(ship("a1", ended=True, last="one")),
               snap(ship("a1", rex="working")),  # a new turn: Rex says working, the transcript's turn is open
               snap(ship("a1", rex="done", ended=True, last="two")),
               snap(ship("a1", rex="working")),
               snap(ship("a1", rex="done")))  # Rex alone this time (its transcript stays open)
    assert got == [[], ["a1 checked in: one"], [], ["a1 checked in: two"], [], ["a1 checked in"]]


def test_blocked_logs_the_question_once_per_episode():
    log = ShipsLog()
    got = feed(log, snap(ship("a2")),
               snap(ship("a2", "blocked", blocked_at=iso(NOW), msg="Which\nbranch?")),
               snap(ship("a2", "blocked", blocked_at=iso(NOW), msg="Which\nbranch?")),
               snap(ship("a2")),  # answered
               snap(ship("a2", "blocked", blocked_at=iso(NOW + 9), msg="And now?")))
    assert got == [[], ["a2 blocked: Which branch?"], [], [], ["a2 blocked: And now?"]]


def test_a_gap_in_the_rex_read_does_not_log_an_episode_twice():
    b = ship("a2", "blocked", blocked_at=iso(NOW), msg="q")
    got = feed(ShipsLog(), snap(ship("a2")), snap(b), snap(ship("a2")), snap(b))
    assert got == [[], ["a2 blocked: q"], [], []]


def test_a_blocked_ship_without_a_question_says_its_kind():
    s = ship("a2", "blocked", blocked_at=iso(NOW))
    assert feed(ShipsLog(), snap(ship("a2")), snap(s))[1] == ["a2 blocked: question"]


def test_merged_launched_and_advisor_calls():
    got = feed(ShipsLog(), snap(ship("a1")),
               snap(ship("a1"), ship("a3")),  # a worktree that appears
               snap(ship("a3"), landed=("a1",)),
               snap(ship("a3"), shots=1),
               snap(ship("a3"), shots=3))
    assert got == [[], ["a3 launched"], ["a1 merged"], ["advisor call"], ["advisor call ×3"]]


def test_the_flagship_and_the_controller_are_not_logged():
    flag = ag("main", None, 0, "main", status="blocked", blocked_at=iso(NOW), turn_ended=True)
    ctl = ship("ctl", "blocked", blocked_at=iso(NOW), controller=True)
    first = Snapshot("ctrl", [ag("main", None, 0, "main"), ship("ctl", controller=True)], 0, None,
                     controller=True, rex_age=0.0)
    later = Snapshot("ctrl", [flag, ctl], 0, None, turn_ended=True, controller=True, rex_age=0.0)
    log = ShipsLog()
    assert feed(log, first, later) == [[], []]


def test_an_agents_panel_logs_nothing():
    got = feed(ShipsLog(), snap(ship("a1"), controller=False), snap(ship("a1", ended=True), controller=False))
    assert got == [[], []]


def test_a_replayed_snapshot_logs_nothing_new():
    log = ShipsLog()
    s0, s1 = snap(ship("a1")), snap(ship("a1"), landed=("a9",), shots=2)
    assert feed(log, s0, s1, s1, s1) == [[], ["a9 merged", "advisor call ×2"], [], []]


def test_it_keeps_the_last_50_newest_first():
    log = ShipsLog()
    feed(log, snap(), *[snap(shots=1) for _ in range(LOG_KEEP + 7)])
    events = log.newest()
    assert len(events) == LOG_KEEP == 50
    assert events[0].at > events[-1].at


# ---- startup: what the snapshot already shows ----

def test_at_startup_ships_blocked_now_are_listed_without_being_new():
    blocked_at = NOW - 300
    log = ShipsLog()
    got = feed(log, snap(ship("a1"), ship("a2"), rex=False),  # the panel's first paint: no Rex read yet
               snap(ship("a1", rex="done", ended=True, last="old news"),
                    ship("a2", "blocked", blocked_at=iso(blocked_at), msg="Which port?")))  # the Rex read lands
    assert got == [[], []]  # nothing new: no sound, no "new" line
    shown = log.newest()
    assert [e.line for e in shown] == ["a2 blocked: Which port?"]
    assert shown[0].at == blocked_at  # timed from when it blocked, not from the panel's start


def test_at_startup_with_rex_at_once_the_same_holds():
    log = ShipsLog()
    got = feed(log, snap(ship("a1", ended=True), ship("a2", "blocked", blocked_at=iso(NOW - 60), msg="q")))
    assert got == [[]] and [e.line for e in log.newest()] == ["a2 blocked: q"]


def test_ships_that_only_appear_with_the_first_rex_read_are_not_launched():
    got = feed(ShipsLog(), snap(rex=False), snap(ship("bare", rex="idle", has_transcript=False)),
               snap(ship("bare", rex="idle", has_transcript=False), ship("new")))
    assert got == [[], [], ["new launched"]]


def test_after_the_baseline_a_ship_that_joins_blocked_or_ended_is_logged():
    got = feed(ShipsLog(), snap(),
               snap(ship("j1", "blocked", blocked_at=iso(NOW), msg="q"), ship("j2", ended=True, last="hi")))
    assert got == [[], ["j1 launched", "j1 blocked: q", "j2 launched", "j2 checked in: hi"]]


def test_a_ship_that_drops_out_and_returns_is_not_launched_again():
    got = feed(ShipsLog(), snap(ship("a1")), snap(), snap(ship("a1")))
    assert got == [[], [], []]


# ---- the renderer ----

def hhmm(t):
    return time.strftime("%H:%M", time.localtime(t))


def test_rows_newest_first_with_times_and_marks():
    log = ShipsLog()
    feed(log, snap(ship("a1")), snap(ship("a1"), ship("a3")), snap(ship("a1", ended=True, last="done it"), ship("a3")),
         start=NOW, step=60)
    out = render_log(log.newest(), snap(), 50, 4).plain.split("\n")
    assert out[0].startswith("─ Ship's log ") and len(out[0]) == 50
    assert out[1] == f"{hhmm(NOW + 120)} ✓ a1 checked in: done it"
    assert out[2] == f"{hhmm(NOW + 60)} ⛵ a3 launched"
    assert len(out) == 3  # only as many rows as events


def test_rows_are_cut_to_the_width_and_the_rows_given():
    log = ShipsLog()
    feed(log, snap(), *[snap(shots=1) for _ in range(9)])
    out = render_log(log.newest(), snap(), 12, 4).plain.split("\n")
    assert len(out) == 4 and all(len(l) <= 12 for l in out)
    assert out[1].endswith("…")


def test_a_blocked_line_is_red_until_unblocked():
    b = ship("a2", "blocked", blocked_at=iso(NOW), msg="q")
    log = ShipsLog()
    feed(log, snap(ship("a2")), snap(b))
    red = render_log(log.newest(), snap(b), 40, 2)
    line = red.plain.split("\n")[1]
    assert any("red" in str(s.style) and red.plain[s.start:s.end] in line and "a2 blocked" in red.plain[s.start:s.end]
               for s in red.spans)
    calm = render_log(log.newest(), snap(ship("a2")), 40, 2)
    assert not any("red" in str(s.style) for s in calm.spans)
    # A new episode of the same ship leaves the old line calm.
    again = render_log(log.newest(), snap(ship("a2", "blocked", blocked_at=iso(NOW + 5), msg="q")), 40, 2)
    assert not any("red" in str(s.style) for s in again.spans)


def test_a_startup_entry_is_red_while_still_blocked():
    b = ship("a2", "blocked", blocked_at=iso(NOW - 60), msg="q")
    log = ShipsLog()
    feed(log, snap(b))
    out = render_log(log.newest(), snap(b), 40, 2)
    assert any("red" in str(s.style) for s in out.spans)


def test_row_counts():
    assert log_rows(0) == 0 and log_min_rows(0) == 0  # no events: no log
    assert log_rows(1) == 2 and log_min_rows(1) == 2
    assert log_rows(5) == 6 and log_min_rows(5) == 3  # title and 2 events
    assert log_rows(50) == 1 + LOG_CAP == 7
