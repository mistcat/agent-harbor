"""The ship's log: the band's right half on a controller's panel, the last fleet events newest first, with times.
The tracker (ShipsLog) is fed snapshots; the renderer is pure. Made-up ships and questions only."""
import time
from datetime import datetime, timezone

from agent_panel.session import Snapshot
from agent_panel.shipslog import LOG_CAP, LOG_KEEP, ShipsLog, log_min_rows, log_rows, render_log
from tests.helpers import fed, polled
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
    got = feed(fed(ShipsLog()), snap(ship("a1")), snap(ship("a1", ended=True, last="Built the parser.")))
    assert got == [[], ["a1 checked in: Built the parser."]]


def test_a_turn_end_without_text_checks_in_plainly():
    assert feed(fed(ShipsLog()), snap(ship("a1")), snap(ship("a1", ended=True)))[1] == ["a1 checked in"]


def test_rex_done_and_the_transcript_make_one_line_and_the_late_text_fills_it():
    log = fed(ShipsLog())
    got = feed(log, snap(ship("a1", rex="working")),
               snap(ship("a1", rex="done")),  # Rex first: the transcript hasn't caught up
               snap(ship("a1", rex="done", ended=True, last="All green.")))
    assert got == [[], ["a1 checked in"], []]
    assert [e.line for e in log.newest()] == ["a1 checked in: All green."]


def test_the_transcript_first_then_rex_done_is_still_one_line():
    got = feed(fed(ShipsLog()), snap(ship("a1", rex="working")),
               snap(ship("a1", rex="working", ended=True, last="x")),
               snap(ship("a1", rex="done", ended=True, last="x")))
    assert got == [[], ["a1 checked in: x"], []]


def test_each_new_turn_checks_in_again():
    got = feed(fed(ShipsLog()), snap(ship("a1")),
               snap(ship("a1", ended=True, last="one")),
               snap(ship("a1", rex="working")),  # a new turn: Rex says working, the transcript's turn is open
               snap(ship("a1", rex="done", ended=True, last="two")),
               snap(ship("a1", rex="working")),
               snap(ship("a1", rex="done")))  # Rex alone this time (its transcript stays open)
    assert got == [[], ["a1 checked in: one"], [], ["a1 checked in: two"], [], ["a1 checked in"]]


def test_blocked_logs_the_question_once_per_episode():
    log = fed(ShipsLog())
    got = feed(log, snap(ship("a2")),
               snap(ship("a2", "blocked", blocked_at=iso(NOW), msg="Which\nbranch?")),
               snap(ship("a2", "blocked", blocked_at=iso(NOW), msg="Which\nbranch?")),
               snap(ship("a2")),  # answered
               snap(ship("a2", "blocked", blocked_at=iso(NOW + 9), msg="And now?")))
    assert got == [[], ["a2 blocked: Which branch?"], [], [], ["a2 blocked: And now?"]]


def test_a_gap_in_the_rex_read_does_not_log_an_episode_twice():
    b = ship("a2", "blocked", blocked_at=iso(NOW), msg="q")
    got = feed(fed(ShipsLog()), snap(ship("a2")), snap(b), snap(ship("a2")), snap(b))
    assert got == [[], ["a2 blocked: q"], [], []]


def test_a_blocked_ship_without_a_question_says_its_kind():
    s = ship("a2", "blocked", blocked_at=iso(NOW))
    assert feed(fed(ShipsLog()), snap(ship("a2")), snap(s))[1] == ["a2 blocked: question"]


def test_merged_launched_and_advisor_calls():
    got = feed(fed(ShipsLog()), snap(ship("a1")),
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
    log = fed(ShipsLog())
    assert feed(log, first, later) == [[], []]


def test_an_agents_panel_logs_nothing():
    got = feed(fed(ShipsLog()), snap(ship("a1"), controller=False), snap(ship("a1", ended=True), controller=False))
    assert got == [[], []]


def test_a_replayed_snapshot_logs_nothing_new():
    log = fed(ShipsLog())
    s0, s1 = snap(ship("a1")), snap(ship("a1"), landed=("a9",), shots=2)
    assert feed(log, s0, s1, s1, s1) == [[], ["a9 merged", "advisor call ×2"], [], []]


def test_it_keeps_the_last_50_newest_first():
    log = fed(ShipsLog())
    feed(log, snap(), *[snap(shots=1) for _ in range(LOG_KEEP + 7)])
    events = log.newest()
    assert len(events) == LOG_KEEP == 50
    assert events[0].at > events[-1].at


# ---- startup: what the snapshot already shows ----

def test_at_startup_ships_blocked_now_are_listed_without_being_new():
    blocked_at = NOW - 300
    log = fed(ShipsLog())
    got = feed(log, snap(ship("a1"), ship("a2"), rex=False),  # the panel's first paint: no Rex read yet
               snap(ship("a1", rex="done", ended=True, last="old news"),
                    ship("a2", "blocked", blocked_at=iso(blocked_at), msg="Which port?")))  # the Rex read lands
    assert got == [[], []]  # nothing new: no sound, no "new" line
    shown = log.newest()
    assert [e.line for e in shown] == ["a2 blocked: Which port?"]
    assert shown[0].at == blocked_at  # timed from when it blocked, not from the panel's start


def test_at_startup_with_rex_at_once_the_same_holds():
    log = fed(ShipsLog())
    got = feed(log, snap(ship("a1", ended=True), ship("a2", "blocked", blocked_at=iso(NOW - 60), msg="q")))
    assert got == [[]] and [e.line for e in log.newest()] == ["a2 blocked: q"]


def test_ships_that_only_appear_with_the_first_rex_read_are_not_launched():
    got = feed(fed(ShipsLog()), snap(rex=False), snap(ship("bare", rex="idle", has_transcript=False)),
               snap(ship("bare", rex="idle", has_transcript=False), ship("new")))
    assert got == [[], [], ["new launched"]]


def test_after_the_baseline_a_ship_that_joins_blocked_or_ended_is_logged():
    got = feed(fed(ShipsLog()), snap(),
               snap(ship("j1", "blocked", blocked_at=iso(NOW), msg="q"), ship("j2", ended=True, last="hi")))
    assert got == [[], ["j1 launched", "j1 blocked: q", "j2 launched", "j2 checked in: hi"]]


def test_a_ship_that_drops_out_and_returns_is_not_launched_again():
    got = feed(fed(ShipsLog()), snap(ship("a1")), snap(), snap(ship("a1")))
    assert got == [[], [], []]


# ---- the renderer ----

def hhmm(t):
    return time.strftime("%H:%M", time.localtime(t))


def test_rows_newest_first_with_times_and_marks():
    log = fed(ShipsLog())
    feed(log, snap(ship("a1")), snap(ship("a1"), ship("a3")), snap(ship("a1", ended=True, last="done it"), ship("a3")),
         start=NOW, step=60)
    out = render_log(log.newest(), snap(), 50, 4).plain.split("\n")
    assert out[0].startswith("─ Ship's log ") and len(out[0]) == 50
    assert out[1] == f"{hhmm(NOW + 120)} ✓  a1 checked in: done it"  # a 1-cell mark is padded to the 2-cell ones
    assert out[2] == f"{hhmm(NOW + 60)} ⛵ a3 launched"
    assert len(out) == 3  # only as many rows as events


def test_rows_are_cut_to_the_width_and_the_rows_given():
    log = fed(ShipsLog())
    feed(log, snap(), *[snap(shots=1) for _ in range(9)])
    out = render_log(log.newest(), snap(), 12, 4).plain.split("\n")
    assert len(out) == 4 and all(len(l) <= 12 for l in out)
    assert out[1].endswith("…")


def test_a_blocked_line_is_red_until_unblocked():
    b = ship("a2", "blocked", blocked_at=iso(NOW), msg="q")
    log = fed(ShipsLog())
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
    log = fed(ShipsLog())
    feed(log, snap(b))
    out = render_log(log.newest(), snap(b), 40, 2)
    assert any("red" in str(s.style) for s in out.spans)


def test_row_counts():
    assert log_rows(0) == 0 and log_min_rows(0) == 0  # no events: no log
    assert log_rows(1) == 2 and log_min_rows(1) == 2
    assert log_rows(5) == 6 and log_min_rows(5) == 3  # title and 2 events
    assert log_rows(50) == 1 + LOG_CAP == 7


# ---- the budget: Your turn's minimum, then the log's minimum, then extras; never the harbor's rows ----

from agent_panel.band import MIN_HARBOR_ROWS, band_rows, band_split  # noqa: E402


def h(budget, tree_h=1):
    """A pane height leaving `budget` rows for the band beside a full harbor."""
    return 1 + tree_h + MIN_HARBOR_ROWS + budget


def test_stacked_the_logs_minimum_comes_before_your_turns_extras():
    # 4 items (wants 5, needs 3) and 3 events (wants 4, needs 3).
    assert band_split(h(6), 1, 5, 3, False, 4, 3, side=False) == (6, 3, 3)
    assert band_split(h(5), 1, 5, 3, False, 4, 3, side=False) == (5, 5, 0)  # no room for the log: it gives way
    assert band_split(h(8), 1, 5, 3, False, 4, 3, side=False) == (8, 5, 3)  # extras: Your turn first
    assert band_split(h(20), 1, 5, 3, False, 4, 3, side=False) == (9, 5, 4)


def test_side_by_side_the_band_is_as_tall_as_the_taller():
    assert band_split(h(6), 1, 5, 3, False, 4, 3, side=True) == (5, 5, 4)
    assert band_split(h(6), 1, 2, 2, False, 7, 3, side=True) == (6, 2, 6)
    assert band_split(h(2), 1, 2, 2, False, 7, 3, side=True) == (2, 2, 0)  # below the log's minimum


def test_no_events_is_build_1s_band():
    for height in range(0, 40):
        for empty, want, minimum in ((True, 2, 2), (False, 5, 3), (False, 7, 3)):
            got = band_split(height, 2, want, minimum, empty, 0, 0, side=True)
            assert got[0] == got[1] == band_rows(height, 2, want, minimum, empty), (height, empty)


def test_the_log_never_takes_the_harbors_rows():
    for height in range(0, 45):
        for empty, want, minimum in ((True, 2, 2), (False, 3, 2), (False, 7, 3)):
            alone = band_rows(height, 2, want, minimum, empty)
            harbor = height - 1 - 2 - alone >= MIN_HARBOR_ROWS
            for side in (True, False):
                band, turn, log = band_split(height, 2, want, minimum, empty, 7, 3, side)
                assert (height - 1 - 2 - band >= MIN_HARBOR_ROWS) == harbor, (height, empty, side)
                assert turn >= (minimum if alone else 0)
                assert band == 0 or turn > 0  # the log never shows without Your turn


# ---- the app ----

import asyncio  # noqa: E402
from pathlib import Path  # noqa: E402

from agent_panel.app import AgentPanelApp  # noqa: E402
from agent_panel.band import render_your_turn, your_turn_items  # noqa: E402


class Seq:
    """A watcher that returns its snapshots in turn, then the last one again."""
    def __init__(self, *snaps):
        self.snaps = list(snaps)

    def poll(self, now=None):
        return self.snaps.pop(0) if len(self.snaps) > 1 else self.snaps[0]


def blocked_ship(key, ago=60):
    return ship(key, "blocked", blocked_at=iso(time.time() - ago), msg=f"question for {key}")


def fleet(*ships, todo=(), landed=()):
    return Snapshot("ctrl", [ag("main", None, 0, "main", status="idle"), *ships], 0, None, controller=True,
                    landed=tuple(landed), rex_age=0.0, todo=tuple(todo))


def read_app(app):
    q = app.query_one
    return {"band": q("#band").display, "band_h": q("#band").size.height,
            "turn": str(q("#yourturn").content), "turn_w": q("#yourturn").size.width,
            "turn_y": q("#yourturn").region.y, "log": q("#log").display, "log_y": q("#log").region.y,
            "log_text": str(q("#log").content), "log_w": q("#log").outer_size.width,
            "log_x": q("#log").region.x, "log_h": q("#log").size.height,
            "harbor": q("#harbor").display, "harbor_h": q("#harbor").size.height,
            "tree": str(q("#tree").content), "width": app.size.width}


def run_app(watcher, size, resize=None, polls=2):
    """read_app after `polls` more polls than the one on mount (a Seq's later snapshots arrive), and after one more
    once resized to `resize`."""
    async def go():
        app = AgentPanelApp(watcher, Path("/proj/demo"))
        async with app.run_test(size=size) as pilot:
            await polled(pilot, polls)
            if resize:
                await pilot.resize_terminal(*resize)
                await polled(pilot)
            return read_app(app)
    return asyncio.run(go())


def sweep_app(watcher, width, heights, polls=2):
    """read_app at each height in turn: one app, `polls` polls in, then resized to each and polled again there."""
    async def go():
        app = AgentPanelApp(watcher, Path("/proj/demo"))
        async with app.run_test(size=(width, heights[0])) as pilot:
            await polled(pilot, polls)
            out = []
            for h in heights:
                await pilot.resize_terminal(width, h)
                await polled(pilot)
                out.append(read_app(app))
            return out
    return asyncio.run(go())


def with_events(n_blocked=3, todo=()):
    """A fleet whose ships are blocked at startup: Your turn items and the log's startup entries alike."""
    return fleet(*[blocked_ship(f"s{i}", 60 + i) for i in range(n_blocked)], todo=todo)


def test_wide_the_log_sits_beside_your_turn():
    out = run_app(Seq(with_events()), (120, 40))
    assert out["band"] and out["log"]
    assert out["turn_w"] + out["log_w"] == 120 and out["log_x"] == out["turn_w"]
    assert out["turn_y"] == out["log_y"]
    lines = out["log_text"].split("\n")
    assert lines[0].startswith(" ─ Ship's log") or lines[0].startswith("─ Ship's log")
    assert len(lines) == 4 and "s0 blocked: question for s0" in lines[1]  # newest first: s0 blocked last


def test_narrow_the_log_stacks_below_your_turn():
    out = run_app(Seq(with_events()), (80, 40))
    assert out["band"] and out["log"]
    assert out["turn_w"] == out["log_w"] == 80
    assert out["log_y"] > out["turn_y"]
    assert out["band_h"] == 4 + 4  # Your turn: title and 3; the log: title and 3


def test_wide_your_turn_keeps_the_full_width_until_the_first_event():
    quiet = fleet(ship("a1"), todo=[{"id": "t1", "line": "approve merge: a1", "added_at": iso(time.time() - 60)}])
    out = run_app(Seq(quiet), (120, 40))
    assert out["band"] and not out["log"] and out["turn_w"] == 120
    later = fleet(ship("a1"), todo=quiet.todo, landed=("b7",))
    out = run_app(Seq(quiet, later), (120, 40))
    assert out["log"] and out["turn_w"] < 120 and "b7 merged" in out["log_text"]


def test_a_resize_across_90_columns_moves_the_log():
    wide_to_narrow = run_app(Seq(with_events()), (120, 40), resize=(80, 40))
    assert wide_to_narrow["turn_w"] == wide_to_narrow["log_w"] == 80 and wide_to_narrow["log_y"] > wide_to_narrow["turn_y"]
    narrow_to_wide = run_app(Seq(with_events()), (80, 40), resize=(100, 40))
    assert narrow_to_wide["turn_w"] + narrow_to_wide["log_w"] == 100 and narrow_to_wide["log_y"] == narrow_to_wide["turn_y"]


def test_an_agents_panel_has_no_log():
    s = with_events()
    s.controller = False
    out = run_app(Seq(s), (120, 40))
    assert not out["band"] and not out["log"]


def test_the_log_never_costs_the_harbor_or_the_table():
    """Nate's rule: only Your turn's items take the harbor's rows; the log never does, with events or without."""
    ticks = [{"id": f"t{i}", "line": f"ask {i}", "added_at": iso(time.time() - 100 - i)} for i in range(2)]
    heights = range(6, 24)
    for width in (80, 120):
        bares = sweep_app(Seq(fleet(ship("a1"), ship("a2"), todo=ticks)), width, heights)
        loggeds = sweep_app(Seq(fleet(ship("a1"), ship("a2"), todo=ticks),
                                fleet(ship("a1"), ship("a2"), todo=ticks, landed=("x1", "x2", "x3"))), width, heights)
        for height, bare, logged in zip(heights, bares, loggeds):
            assert logged["harbor"] == bare["harbor"], (width, height)
            assert not logged["harbor"] or logged["harbor_h"] >= MIN_HARBOR_ROWS
            assert logged["tree"] == bare["tree"], (width, height)
            assert logged["band"] == bare["band"], (width, height)
            if height == 23:
                assert logged["log"] and "x3 merged" in logged["log_text"], width  # the second poll landed
            if bare["band"]:  # two items: Your turn has no extras for the log to take, so it keeps every row
                assert logged["turn"].count("\n") == bare["turn"].count("\n"), (width, height)


# ---- Your turn at half width ----

def test_the_banner_reads_whole_at_half_of_90_columns():
    many = [{"id": f"t{i}", "line": f"ask {i}", "added_at": iso(NOW - i)} for i in range(12)]
    items = your_turn_items(Snapshot("c", [], 0, None, controller=True, todo=tuple(many)), NOW)
    for width in (44, 45):
        for kw in ({}, {"stale": True}, {"read": False}):
            first = render_your_turn(items, width, 3, **kw).plain.split("\n")[0]
            assert first.startswith(" ⚑ YOUR TURN · 12 waiting"), (width, kw, first)
            assert len(first) == width


# ---- review: a late Rex read, a failed listing ----

def test_a_rex_working_read_late_after_the_turn_end_does_not_check_in_twice():
    log = fed(ShipsLog())
    got = feed(log, snap(ship("a1", ended=True, rex="done")),
               snap(ship("a1", rex="done")),  # a new turn: the transcript reopens, Rex hasn't caught up
               snap(ship("a1", ended=True, last="short turn", rex="done")),
               snap(ship("a1", ended=True, last="short turn", rex="working")),  # Rex's late read of that turn
               snap(ship("a1", ended=True, last="short turn", rex="done")))
    assert got == [[], [], ["a1 checked in: short turn"], [], []]


def test_one_snapshot_that_isnt_a_controllers_keeps_the_log():
    log = fed(ShipsLog())
    feed(log, snap(ship("a1")), snap(ship("a1"), landed=("b2",)))
    log.update(snap(ship("a1"), controller=False), NOW + 5)
    log.update(snap(ship("a1")), NOW + 6)
    assert [e.line for e in log.newest()] == ["b2 merged"]


def test_the_marks_are_one_column_or_padded_to_two():
    from rich.cells import cell_len
    from agent_panel.shipslog import MARKS
    log = fed(ShipsLog())
    feed(log, snap(ship("a1")), snap(ship("a1"), ship("a3"), landed=("a9",), shots=1),
         snap(ship("a1", ended=True), ship("a3")))
    rows = render_log(log.newest(), snap(), 60, 5).plain.split("\n")[1:]
    # The text after each mark starts in the same column.
    cols = []
    for r, ev in zip(rows, log.newest()):
        head = r.split(ev.line)[0]
        cols.append(cell_len(head))
    assert len(set(cols)) == 1, (cols, [cell_len(m) for m in MARKS.values()])


def test_stacked_and_short_your_turn_shrinks_to_its_minimum_beside_the_logs():
    asks = [{"id": f"t{i}", "line": f"ask {i}", "added_at": iso(time.time() - 100 - i)} for i in range(4)]
    first = fleet(ship("a1"), todo=asks)
    later = fleet(ship("a1"), todo=asks, landed=("x1", "x2", "x3"))
    out = run_app(Seq(first, later), (80, 1 + 2 + MIN_HARBOR_ROWS + 6))  # 6 rows for the band
    turn, log = out["turn"].split("\n"), out["log_text"].split("\n")
    assert len(turn) == 3 and turn[2].startswith("+3 more")  # title, the oldest item, the more line
    assert len(log) == 3 and log[1].endswith("x3 merged")  # title and 2 of its 3 events
    assert out["harbor"] and out["harbor_h"] == MIN_HARBOR_ROWS


# ---- review round 1 ----

def test_a_late_rex_done_after_the_next_prompt_does_not_check_in_again():
    end_one = iso(NOW + 0.5)  # Rex's done record for turn one: written when that turn ended
    got = feed(fed(ShipsLog()), snap(ship("a1", rex="working")),
               snap(ship("a1", ended=True, last="turn one", rex="working")),
               snap(ship("a1", rex="working")),  # the next prompt reopens the transcript
               snap(ship("a1", rex="done", rex_since=end_one)),  # Rex's late read of turn one's end
               snap(ship("a1", rex="working", rex_since=iso(NOW + 4))),
               snap(ship("a1", ended=True, last="turn two", rex="working", rex_since=iso(NOW + 4))))
    assert got == [[], ["a1 checked in: turn one"], [], [], [], ["a1 checked in: turn two"]]


def test_a_later_turn_that_ends_through_rex_alone_still_checks_in():
    # Rex never shows turn one's done; turn two ends with Rex's done while the transcript stays open.
    got = feed(fed(ShipsLog()), snap(ship("a1", rex="working")),
               snap(ship("a1", ended=True, last="turn one", rex="working")),
               snap(ship("a1", rex="working")),
               snap(ship("a1", rex="done", rex_since=iso(NOW + 3.5))))
    assert got == [[], ["a1 checked in: turn one"], [], ["a1 checked in"]]


def test_the_same_done_record_never_logs_twice():
    done = iso(NOW + 1.5)
    got = feed(fed(ShipsLog()), snap(ship("a1", rex="working")),
               snap(ship("a1", rex="done", rex_since=done)),
               snap(ship("a1", rex="idle", rex_since=done)),  # a gap, or Rex calling it idle
               snap(ship("a1", rex="done", rex_since=done)))
    assert got == [[], ["a1 checked in"], [], []]


def test_a_block_without_a_time_is_logged_once_per_episode():
    log = fed(ShipsLog())
    got = feed(log, snap(ship("a1")), snap(ship("a1", "blocked", msg="q?")), snap(ship("a1", "blocked", msg="q?")),
               snap(ship("a1")), snap(ship("a1", "blocked", msg="again?")))
    assert got == [[], ["a1 blocked: q?"], [], [], ["a1 blocked: again?"]]
    startup = fed(ShipsLog())
    feed(startup, snap(ship("a2", "blocked", msg="at start")))
    assert [e.line for e in startup.newest()] == ["a2 blocked: at start"]


def test_checkin_lines_drop_simple_markdown():
    """Claude's messages are Markdown; the log is one plain line (the live check saw `Your answer: **Red**`)."""
    from agent_panel.shipslog import plain
    assert plain("Your answer: **Red**") == "Your answer: Red"
    assert plain("__Done__, see *notes* and _this_") == "Done, see notes and this"
    assert plain("Ran `pytest -q`: all green") == "Ran pytest -q: all green"
    assert plain("## Summary") == "Summary"
    assert plain("- first point") == "first point"
    assert plain("1. Built it") == "Built it"
    assert plain("> quoted") == "quoted"
    assert plain("See [the PR](https://example.com/pr/1) now") == "See the PR now"
    # Not Markdown: snake_case, a lone star, arithmetic and globs stay as they are.
    assert plain("renamed my_var_name in a*b and *.py") == "renamed my_var_name in a*b and *.py"
    assert plain("2 * 3 = 6") == "2 * 3 = 6"


def test_a_checkin_line_is_plain(tmp_path):
    from agent_panel.shipslog import _checkin
    assert _checkin("a1", "Your answer: **Red**") == "a1 checked in: Your answer: Red"
    assert _checkin("a1", "**") == "a1 checked in"  # nothing left: the bare form


# ---- def-2: an --also-repo ship's own first Rex read ----

def test_an_also_repo_ship_blocked_at_its_own_first_read_is_listed_not_new():
    """Its repo is read in its own checkout, and that read can land after the fleet's first one."""
    log = fed(ShipsLog())
    unread = ship("x", "running", other_repo=True)
    blocked = ship("x", "blocked", rex="blocked", blocked_at=iso(NOW - 120), msg="Which port?", other_repo=True)
    got = feed(log, snap(unread, rex=False), snap(unread), snap(blocked), snap(blocked))
    assert got == [[], [], [], []]
    shown = log.newest()
    assert [e.line for e in shown] == ["x blocked: Which port?"] and shown[0].at == NOW - 120
    later = ship("x", "blocked", rex="blocked", blocked_at=iso(NOW + 9), msg="And now?", other_repo=True)
    assert feed(log, snap(later), start=NOW + 9) == [["x blocked: And now?"]]


# ---- def-2 review round 2: a non-controller snapshot's news waits for the next controller one ----

def test_a_check_in_on_a_non_controller_snapshot_is_logged_on_the_next_controller_one():
    got = feed(fed(ShipsLog()), snap(ship("a1")), snap(ship("a1")),
               snap(ship("a1", ended=True, last="x"), controller=False),  # a failed listing
               snap(ship("a1", ended=True, last="x")))
    assert got == [[], [], [], ["a1 checked in: x"]]


def test_a_first_snapshot_that_isnt_a_controllers_still_lists_a_block_at_startup():
    log = fed(ShipsLog())
    blocked = ship("a1", "blocked", blocked_at=iso(NOW - 60), msg="Which db?")
    got = feed(log, snap(blocked, controller=False), snap(blocked))
    assert got == [[], []] and [e.line for e in log.newest()] == ["a1 blocked: Which db?"]
