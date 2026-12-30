"""Up next: the controller's full-width row above the band (fleet queue design, seam 2). Pure renderers and the row
budget; the app's placement is in tests/test_app.py. Made-up names only."""
from datetime import datetime, timezone

from agent_panel.band import MIN_HARBOR_ROWS, band_rows, band_split
from agent_panel.labels import ship_labels
from agent_panel.queuedata import UNREAD
from agent_panel.shipslog import log_min_rows, log_rows
from agent_panel.band import your_turn_min_rows, your_turn_rows
from agent_panel.upnext import (MAX_LINES, STALE_AFTER_S, TITLE_MAX, TWO_UP_W, WHY, available, budget, feed_hint,
                                nudge, off_list, open_items, render_up_next, roots, stale, title_note, unstarted,
                                up_next_lines)
from tests.upnexthelp import NOW, ROADMAP, flagship, inferred, item, ship, view


def at(days):
    return datetime.fromtimestamp(NOW - days * 86400, timezone.utc).isoformat()


def lines_of(v, rts, width, n, idle=0, names=None):
    return render_up_next(v, rts, width, n, NOW, ship_labels(rts) if names is None else names, idle=idle).plain.split("\n")


def test_constants():
    assert (MAX_LINES, TITLE_MAX, TWO_UP_W, STALE_AFTER_S) == (8, 30, 100, 5 * 86400)


def test_items_one_per_line_below_100_columns():
    v = view(source=ROADMAP, items=(item("feat-23", "CSV export", agent="feat-23-csv", state="working"),
                                    item("def-41", "Login redirect loop", agent="def-41", state="blocked"),
                                    item("feat-27", "Dark mode", after=["feat-23"], state="waiting")))
    rts = [ship("feat-23-csv", "running"), ship("def-41", "blocked", blocked_kind="question")]
    out = lines_of(v, rts, 80, 3)
    assert out[0].startswith("─ Up next · from ROADMAP.md · edited 2h ago ─") and len(out[0]) == 80
    assert out[1:] == ["1 feat-23: CSV export ◐ feat-23", "2 def-41: Login redirect loop ⚑ def-41",
                       "3 feat-27: Dark mode · after feat-23"]


def test_two_per_line_at_100_columns_and_more_past_the_cap():
    v = view(items=tuple(item(f"feat-{n}", "A title long enough to need cutting here") for n in range(1, 8)))
    out = lines_of(v, [], 100, 3)
    slot = (100 - 3) // 2
    assert slot == 48
    first = "1 feat-1: " + "A title long enough to need c…"
    assert out[1] == first + " " * (slot - len(first)) + "   " + "2 feat-2: A title long enough to need c…"
    assert out[3].endswith("   +2 more") and out[3].startswith("5 feat-5: ")
    assert all(len(line) <= 100 for line in out)


def test_no_ship_two_ships_and_merged_items():
    v = view(items=(item("a-1", "A"), item("b-2", "B", matches=["b-2-x", "b-2-y"]),
                    item("c-3", "C", agent="c-3", state="merged", merged=True)))
    out = lines_of(v, [], 80, 2, names={})[1:]
    assert out == ["1 a-1: A", "2 b-2: B 2 ships"]  # a merged item has left Up next


def test_an_item_with_no_ship_shows_no_ship_mark_and_its_title_takes_the_room():
    v = view(items=(item("a-1", "x" * 30),))
    assert lines_of(v, [], 20, 1, names={})[1] == "1 a-1: " + "x" * 12 + "…"  # 20 cells, no trailing space
    rts = [ship("a-1", "running")]
    linked = view(items=(item("a-1", "A", agent="a-1", state="working"),))
    assert lines_of(linked, rts, 80, 1)[1] == "1 a-1: A ◐ a-1"  # a linked ship keeps its mark


def test_finished_deployed_done_hidden_and_inferred_items_leave_up_next():
    v = view(items=(item("a", finished=True, state="finished"), item("b", state="deployed", deployed=True),
                    item("c", state="done"), item("d", hidden=True), item("e", inferred=True, state="open"),
                    item("f"), item("g", state="next"), item("h", state="waiting"), item("i", state="working")))
    assert [i["id"] for i in open_items(v)] == ["f", "g", "h", "i"]
    assert unstarted(v) == 3


def test_off_list_line_with_states_and_stale_worktrees():
    rts = [ship("label-clash", "running"), ship("follower-heartbeat", "idle"),
           ship("deps-gems", "idle", last_entry_at=at(6), rex_since=at(6))]
    v = view(items=(item("a-1", "A"),))
    assert off_list(v, rts) == rts
    out = lines_of(v, rts, 80, 2)
    assert out[2] == "off-list: label-clash ◐ · follower-heartbeat · · deps-gems review & delete"
    assert lines_of(v, rts, 40, 2)[2].endswith("…") and len(lines_of(v, rts, 40, 2)[2]) == 40
    assert lines_of(v, rts, 80, 1)[1:] == ["1 a-1: A"]


def test_one_item_slot_shows_the_item_not_the_more_line():
    v = view(items=tuple(item(f"feat-{n}", "T") for n in range(1, 4)))
    assert lines_of(v, [ship("x", "idle")], 80, 2)[1:] == ["1 feat-1: T", "off-list: x ·"]
    assert lines_of(v, [], 80, 2, names={})[1:] == ["1 feat-1: T", "+2 more"]


def test_stale_is_more_than_five_days_and_needs_an_activity_time():
    assert stale(ship("x", "idle", last_entry_at=at(6)), NOW) is not None
    assert stale(ship("x", "idle", last_entry_at=at(4.9)), NOW) is None
    assert stale(ship("x", "idle", last_entry_at=None, rex_since=None), NOW) is None
    assert stale(ship("x", "running", last_entry_at=at(9)), NOW) is None


def test_a_linked_or_matched_worktree_is_not_off_list():
    v = view(items=(item("a-1", "A", agent="a-1-x", finished=True, state="finished"),
                    item("b-2", "B", matches=["b-2-y", "b-2-z"])))
    rts = [ship("a-1-x", "idle"), ship("b-2-y", "idle"), ship("other", "idle")]
    assert [a.worktree for a in off_list(v, rts)] == ["other"]


def test_roots_are_seam_5s_structural_filter():
    agents = [flagship(), ship("a1", "idle"), ship("repo:a7", "idle"), ship("a8", "idle", other_repo=True),
              ship("sub", "idle", parent_id="a1/main"), ship("", "idle")]
    assert [a.ship for a in roots(agents)] == ["a1"]


def test_available_is_seam_5s_rule():
    agents = [ship("", "idle", controller=True), ship("a1", "idle"), ship("a2", "idle", rex_open=False),
              ship("a3", "running"), ship("a4", "idle", rex_open=None), ship("a5", "idle", state_from="none"),
              ship("a6", "idle", rex_state="error"), ship("repo:a7", "idle"), ship("", "idle")]
    assert available(agents) == 1


def test_a_ship_whose_claude_exited_is_not_available():
    """def-10: an open, idle session whose Claude has exited can't take new work."""
    assert available([ship("a1", "idle"), ship("a2", "idle", claude_gone=True)]) == 1


def test_nudge_and_feed_hint_per_source():
    gh = {"type": "gh-project", "name": "GitHub Project acme/7", "project": "acme/7", "filter": "List=Focus"}
    assert nudge(view(source=ROADMAP), 2) == ("Up next is empty while 2 agents are idle · add a row near the top of "
                                              "ROADMAP.md's table")
    assert nudge(view(items=(item("a", "A"),)), 1) == ('Up next has 1 item left while 1 agent is idle · '
                                                       'agent-session queue add "<title>"')
    assert nudge(view(source=gh), 1).endswith(" · move a card into List=Focus in acme/7")
    assert nudge(view(items=(item("a", "A"), item("b", "B"))), 1) is None  # 2 left, QUEUE_LOW 1
    assert nudge(view(items=(item("a", "A"), item("b", "B")), low=2), 1).startswith("Up next has 2 items left")
    assert nudge(view(), 0) is None and nudge(view(nudge=False), 2) is None and nudge(UNREAD, 2) is None
    assert feed_hint(view(exists=False, setup_done=False)) == "agent-session queue setup"
    assert feed_hint(view()) == 'agent-session queue add "<title>"'


def test_nothing_set_up_says_how_to_feed_it():
    out = lines_of(view(exists=False, setup_done=False), [], 100, 1, names={})
    assert out[1] == "Feed Up next: a GitHub Project, ROADMAP.md, or queue add · agent-session queue setup"
    assert lines_of(view(source=ROADMAP), [], 100, 1, names={})[1] == (
        "Up next is empty · add a row near the top of ROADMAP.md's table")


def test_the_nudge_takes_the_last_item_line_above_the_off_list_line():
    v = view(items=(item("a-1", "A"),))
    rts = [ship("x", "running")]
    msg = 'Up next has 1 item left while 2 agents are idle · agent-session queue add "<title>"'
    assert up_next_lines(v, rts, 90, 2) == 4  # the why line has room under the cap of 8
    assert lines_of(v, rts, 90, 4, idle=2)[1:] == ["1 a-1: A", msg, WHY, "off-list: x ◐"]
    assert lines_of(v, rts, 90, 3, idle=2)[1:] == ["1 a-1: A", msg, "off-list: x ◐"]
    assert lines_of(v, rts, 90, 2, idle=2)[1:] == [msg, "off-list: x ◐"]  # the nudge wins the last item line
    assert lines_of(v, [], 90, 3, idle=2, names={})[1:] == ["1 a-1: A", msg, WHY]
    assert WHY == "why: idle agents always know what's next, and merge order stays visible"
    assert lines_of(v, rts, 90, 1, idle=2)[1:] == ["1 a-1: A"]  # one line: the items keep it
    assert lines_of(view(), rts, 90, 1, idle=2)[1].startswith("Up next is empty while 2 agents are idle")


def test_title_note():
    assert title_note(view(), NOW) == "from agent-session queue"
    assert title_note(view(source=ROADMAP, suggestions=2), NOW) == "from ROADMAP.md · edited 2h ago · 2 suggestions"
    assert title_note(view(suggestions=1), NOW) == "from agent-session queue · 1 suggestion"
    gh = {"type": "gh-project", "name": "GitHub Project acme/7", "age": 180, "stale": False, "error": None}
    assert title_note(view(source=gh), NOW) == "from GitHub Project acme/7 · synced 3m ago"
    assert title_note(view(source={**gh, "age": 720, "stale": True}), NOW) == "from GitHub Project acme/7 · stale 12m"
    assert title_note(view(source={**ROADMAP, "error": "no table under Roadmap"}), NOW) == (
        "from ROADMAP.md · no table under Roadmap")
    assert title_note(UNREAD, NOW) == "queue not read"


def test_up_next_lines():
    assert up_next_lines(view(items=(item("a", "A"),)), [], 80, 0) == 1
    assert up_next_lines(view(items=tuple(item(f"i{n}", "T") for n in range(5))), [], 100, 0) == 3
    assert up_next_lines(view(items=tuple(item(f"i{n}", "T") for n in range(4))), [], 100, 0) == 2
    assert up_next_lines(view(items=(item("a", "A"),)), [ship("x", "idle")], 80, 0) == 2
    assert up_next_lines(view(), [], 80, 0) == 1
    assert up_next_lines(view(items=tuple(item(f"i{n}", "T") for n in range(9))), [ship("x", "idle")], 80, 1) == 8
    assert up_next_lines(view(items=tuple(item(f"i{n}", "T") for n in range(7))), [], 80, 0) == 7
    assert up_next_lines(view(items=tuple(item(f"i{n}", "T") for n in range(30))), [], 100, 0) == 8


def test_more_shows_only_past_what_fits_in_8_lines():
    eight = view(items=tuple(item(f"i{n}", "T") for n in range(1, 9)))
    out = lines_of(eight, [], 80, 8, names={})[1:]
    assert len(out) == 8 and out[-1].startswith("8 i8: T") and not any("more" in line for line in out)
    nine = view(items=tuple(item(f"i{n}", "T") for n in range(1, 10)))
    out = lines_of(nine, [], 80, 8, names={})[1:]
    assert out[6].startswith("7 i7: T") and out[7] == "+2 more"
    wide = view(items=tuple(item(f"i{n}", "T") for n in range(1, 17)))
    assert not any("more" in line for line in lines_of(wide, [], 100, 8, names={}))  # 16 items, two to a line


def test_an_unread_queue_falls_back_to_every_ship_off_list():
    rts = [ship("api", "running"), ship("ui", "idle", last_entry_at=at(9))]
    out = lines_of(UNREAD, rts, 80, 2, idle=1)
    assert out[0].startswith("─ Up next · queue not read ─") and out[-1] == "off-list: api ◐ · ui ·"
    assert lines_of(UNREAD, rts, 80, 1, idle=1)[1:] == ["off-list: api ◐ · ui ·"]


def test_tags_follow_the_title_on_a_line_of_its_own_when_they_fit():
    meta = {"project": {"Kind": "bug"}, "pr": {"number": 12, "state": "open", "review": "approved", "checks": "passing"}}
    v = view(items=(item("a-1", "A", epic="csv", meta=meta),))
    assert lines_of(v, [], 80, 1, names={})[1] == "1 a-1: A [csv] [bug] PR #12 checks passing, approved"
    assert lines_of(v, [], 30, 1, names={})[1] == "1 a-1: A"  # they don't fit: left out
    two = view(items=(item("a-1", "A", epic="csv"), item("b-2", "B")))
    assert "[csv]" not in lines_of(two, [], 100, 1, names={})[1]  # two to a line: no tags


def test_rows_never_pass_the_width():
    rts = [ship(f"agent-number-{n}", "idle") for n in range(6)]
    v = view(source=ROADMAP, items=tuple(item(f"feat-{n}", "x" * 50, agent=f"agent-number-{n}") for n in range(8)))
    for width in range(12, 130):
        for n in range(1, MAX_LINES + 1):
            for line in render_up_next(v, rts, width, n, NOW, ship_labels(rts), idle=3).plain.split("\n"):
                assert len(line) <= width, (width, n, line)


# ---- the row budget ----

def test_budget_puts_up_next_after_your_turns_minimum():
    b = lambda h, t, want, mn, un: budget(h, t, want, mn, False, 0, 0, False, un)
    assert b(40, 10, 3, 3, 4) == (3, 3, 0, 4)
    assert b(24, 10, 3, 3, 4) == (3, 3, 0, 2)  # Up next shrinks to its first line (and title) first
    assert b(22, 10, 3, 3, 4) == (3, 3, 0, 0)  # no room for it: hidden, and the header carries the cue
    assert b(25, 10, 5, 3, 4) == (4, 4, 0, 2)  # extra rows go to Your turn first
    # The plan had (0, 0) here; under the band rule a Your turn with items takes the rows the harbor can't keep its 8
    # in, and Up next its share of them.
    assert b(20, 10, 4, 4, 4) == (4, 4, 0, 4)
    assert budget(20, 10, 2, 2, True, 0, 0, False, 4) == (0, 0, 0, 0)  # an empty Your turn hides: so does Up next


def test_budget_after_the_logs_minimum():
    # 1 table row; 6 rows for the band beside a full harbor. 4 items (wants 5, needs 3), 3 events (wants 4, needs 3).
    h = 1 + 1 + MIN_HARBOR_ROWS
    assert budget(h + 6, 1, 5, 3, False, 4, 3, False, 4) == (6, 3, 3, 0)  # the log's minimum first
    assert budget(h + 8, 1, 5, 3, False, 4, 3, False, 4) == (6, 3, 3, 2)  # then Up next's first line
    assert budget(h + 9, 1, 5, 3, False, 4, 3, False, 4) == (7, 4, 3, 2)  # then extras: Your turn first
    assert budget(h + 20, 1, 5, 3, False, 4, 3, False, 4) == (9, 5, 4, 4)
    assert budget(h + 5, 1, 5, 3, False, 4, 3, True, 4) == (3, 3, 3, 2)  # side by side, they share their rows
    assert budget(h + 8, 1, 5, 3, False, 4, 3, True, 4) == (5, 5, 4, 3)


def test_up_nexts_extra_lines_come_last():
    # Up next at its cap wants its title and 8 lines. Its first line comes after the log's minimum; its extra lines
    # only once Your turn and the log have reached their wants.
    h = 1 + 1 + MIN_HARBOR_ROWS
    full = MAX_LINES + 1
    assert budget(h + 8, 1, 5, 3, False, 4, 3, False, full) == (6, 3, 3, 2)
    assert budget(h + 10, 1, 5, 3, False, 4, 3, False, full) == (8, 5, 3, 2)  # Your turn's extras first
    assert budget(h + 11, 1, 5, 3, False, 4, 3, False, full) == (9, 5, 4, 2)  # then the log's
    assert budget(h + 12, 1, 5, 3, False, 4, 3, False, full) == (9, 5, 4, 3)  # then Up next's
    assert budget(h + 40, 1, 5, 3, False, 4, 3, False, full) == (9, 5, 4, full)
    assert budget(h + 9, 1, 5, 3, False, 4, 3, True, full) == (5, 5, 4, 4)  # side by side


def sweep():
    """Every pane height and table height, item and event count, layout and Up next want."""
    for height in range(0, 52):
        for tree_h in (0, 1, 2, 5, 12):
            for n in (0, 1, 2, 4, 9):
                for events in (0, 1, 2, 5, 50):
                    for side in (True, False):
                        args = (height, tree_h, your_turn_rows(n), your_turn_min_rows(n), n == 0, log_rows(events),
                                log_min_rows(events), side)
                        yield args, band_split(*args)


def test_with_no_up_next_the_budget_is_the_bands():
    for args, want in sweep():
        assert budget(*args, 0)[:3] == want, args


def test_up_next_never_costs_the_harbor_your_turn_or_the_log():
    for args, (band0, turn0, log0) in sweep():
        height, tree_h, _, turn_min, _, _, log_min, side = args
        for un_want in range(2, MAX_LINES + 2):
            band, turn, log, un = budget(*args, un_want)
            harbor = lambda rows: height - 1 - tree_h - rows >= MIN_HARBOR_ROWS
            assert harbor(band + un) == harbor(band0), (args, un_want)  # the harbor shows exactly as before
            assert (band > 0) == (band0 > 0) and (turn >= turn_min if turn0 else turn == 0), (args, un_want)
            assert (log > 0) == (log0 > 0) and (log == 0 or log >= log_min), (args, un_want)  # the log as before
            assert un == 0 or 2 <= un <= un_want, (args, un_want)
            assert band0 == 0 or band + un <= band_rows(height, tree_h, max(height, 0), turn_min, args[4])
            assert un == 0 or band0 > 0  # never without the band
            # Up next's extra lines come last: only once Your turn and the log have their wants.
            assert un <= 2 or (turn == args[2] and log in (0, args[5])), (args, un_want)


# ---- the header's cues (Task 16): shown only while Up next is hidden ----

def test_coal_and_source_cues():
    from agent_panel.upnext import coal_cue, source_cue
    assert coal_cue(view(), 2) == "coal: empty"
    assert coal_cue(view(items=(item("a", "A"),)), 1) == "coal: low"
    assert coal_cue(view(items=(item("a", "A"), item("b", "B"))), 1) == ""  # no nudge: no cue
    assert coal_cue(view(), 0) == "" and coal_cue(view(nudge=False), 2) == "" and coal_cue(UNREAD, 2) == ""
    gh = {"type": "gh-project", "name": "GitHub Project acme/7", "project": "acme/7", "age": 720, "stale": True}
    assert source_cue(view(source=gh)) == "acme/7 stale 12m"
    assert source_cue(view(source={**gh, "stale": False})) == "" and source_cue(view(source=ROADMAP)) == ""
    assert source_cue(view()) == "" and source_cue(UNREAD) == ""


def test_an_inferred_row_does_not_link_its_own_agent():
    """`queue --json` lists every unlinked agent worktree as an inferred row whose `agent` is itself (the git
    fallback); that row is not a link, so the ship is still off-list."""
    v = view(items=(item("a-1", "A"), inferred("other")))
    assert [a.worktree for a in off_list(v, [ship("other", "idle")])] == ["other"]


# ---- a source whose rows couldn't be read (final review, finding 2) ----

BAD = {**ROADMAP, "error": 'no "Roadmap" heading', "cached": False}


def test_an_unread_source_marks_nothing_stale_and_shows_its_error():
    from agent_panel.upnext import coal_cue, source_cue, stale_off_list
    rts = [ship("deps-gems", "idle", last_entry_at=at(6))]
    v = view(source=BAD, items=(inferred("deps-gems"),))
    assert stale_off_list(v, rts, NOW) == []
    assert nudge(v, 2) is None and coal_cue(v, 2) == ""
    assert source_cue(v) == 'ROADMAP.md: no "Roadmap" heading'
    out = lines_of(v, rts, 90, 2, idle=2)
    assert out[0].startswith('─ Up next · from ROADMAP.md · no "Roadmap" heading')
    assert out[1:] == ["can't read ROADMAP.md: no \"Roadmap\" heading · agent-session queue setup", "off-list: deps-gems ·"]
    gh = {"type": "gh-project", "name": "GitHub Project acme/7", "project": "acme/7", "cached": False, "error": None}
    assert source_cue(view(source=gh)) == "acme/7: not read yet"


def test_a_read_source_or_an_older_json_behaves_as_before():
    from agent_panel.upnext import stale_off_list
    rts = [ship("deps-gems", "idle", last_entry_at=at(6))]
    for src in ({**ROADMAP, "cached": True}, ROADMAP):  # ROADMAP has no "cached": an older --json
        v = view(source=src, items=(inferred("deps-gems"),))
        assert stale_off_list(v, rts, NOW) == [("deps-gems", 6 * 86400.0)]
        assert nudge(v, 1).startswith("Up next is empty")
