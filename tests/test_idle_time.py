"""An idle agent ship's row ends with how long it has been idle (`idle 12m`): from the newer of its transcript's last
entry and, when Rex decides the row, Rex's record time. First to go when the row is short of room."""
from datetime import datetime, timezone

from agent_panel.tree import idle_for, render_tree
from tests.helpers import assistant, write_jsonl
from tests.test_tree import ag

NOW = 1_796_668_800.0


def iso(seconds_ago):
    return datetime.fromtimestamp(NOW - seconds_ago, timezone.utc).isoformat().replace("+00:00", "Z")


def ship(**kw):
    d = dict(ship="a1", status="idle", last_entry_at=iso(12 * 60))
    d.update(kw)
    return ag("a1/main", None, 0, "a1", **d)


def row(a, width=80):
    return render_tree([ag("main", None, 0, "main"), a], width, 0, None, now=NOW).plain.split("\n")[1]


def test_an_idle_ship_ends_with_its_idle_time():
    assert row(ship()).endswith(" · idle 12m")


def test_rex_time_counts_only_when_rex_decides_the_row_and_the_newer_wins():
    assert idle_for(ship(rex_since=iso(60), state_from="rex"), NOW) == 60
    assert idle_for(ship(rex_since=iso(60), state_from="transcript"), NOW) == 12 * 60
    assert idle_for(ship(last_entry_at=iso(30), rex_since=iso(60), state_from="rex"), NOW) == 30
    assert idle_for(ship(last_entry_at=None, rex_since=iso(120), state_from="rex", has_transcript=False), NOW) == 120


def test_no_idle_time_without_a_source_or_off_an_idle_agent_ship():
    assert idle_for(ship(last_entry_at=None), NOW) is None
    assert idle_for(ship(status="running"), NOW) is None
    assert idle_for(ship(status="blocked"), NOW) is None
    assert idle_for(ship(controller=True), NOW) is None  # the controller's row, on an agent's panel
    assert idle_for(ag("main", None, 0, "main", status="idle", last_entry_at=iso(60)), NOW) is None  # the flagship
    assert idle_for(ag("a1/x", "a1/main", 1, "sub", ship="a1", status="idle", last_entry_at=iso(60)), NOW) is None
    assert "idle" not in row(ship(last_entry_at=None))
    assert idle_for(ship(rex_state="error", state_from="rex"), NOW) is None  # its row says ✗, not idle


def test_no_now_no_idle_time():
    assert "idle" not in render_tree([ship()], 80, 0, None).plain


def test_it_goes_first_when_the_row_is_short():
    full = row(ship(), 80)
    assert full.endswith(" · idle 12m")
    width = len(full) - 2  # the label would have to be cut to keep it
    cut = row(ship(), width)
    assert "idle" not in cut and " · a1 " in cut  # the label whole, the effort and bar still there
    assert "medium" in cut


def test_the_watcher_carries_the_last_entry_onto_the_root(tmp_path):
    from agent_panel.session import Watcher
    write_jsonl(tmp_path / "s1.jsonl", [assistant("m1", "claude-opus-5-5", {"output_tokens": 1}, ts="2026-12-07T18:28:00Z")])
    snap = Watcher(tmp_path).poll(NOW)
    assert snap.agents[0].last_entry_at == "2026-12-07T18:28:00Z"


def test_with_a_short_label_it_still_goes_before_the_effort_and_bar():
    a = ship()
    full = row(a, 80)
    without = full.replace(" · idle 12m", "")
    # At its own width the label "a1" leaves less than MIN_LABEL of room, so something must go: the idle time first.
    cut = row(a, len(full))
    assert cut == without and "medium" in cut and "▯" in cut
