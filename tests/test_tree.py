import re

from agent_panel.colors import FAMILIES, model_color
from agent_panel.model import Agent
from agent_panel.tree import fmt_burn, render_tree


def ag(id, parent, depth, label="task", model="sonnet 5.5", status="running", burn=10_288, **kw):
    d = dict(id=id, parent_id=parent, depth=depth, label=label, agent_type="x", model=model, effort="medium",
             status=status, burn=burn, cache_read=0, advisor_calls=0, last_advisor_at=None, linked=True)
    d.update(kw)
    return Agent(**d)


def lines(agents, width=80, frame=0, advisor_model=None):
    return render_tree(agents, width, frame, advisor_model).plain.split("\n")


def line_for(ls, needle):
    return next(l for l in ls if needle in l)


def start(line):
    return re.search(r"[a-z]", line).start()


def test_fmt_burn():
    assert fmt_burn(10_288) == "10k"
    assert fmt_burn(1_250_000) == "1.2M"
    assert fmt_burn(950) == "950"


def test_model_colors_distinct():
    assert FAMILIES == ("opus", "sonnet", "haiku", "other")
    cols = {model_color(m) for m in ("opus 5.5", "sonnet 5.5", "haiku 5.5", "fable 5.1")}
    assert len(cols) == 4
    assert model_color("mystery") == model_color("fable 5.1")


def test_tree_nests_children_under_parent():
    ls = lines([ag("main", None, 0, "main", "opus 5.5"), ag("a1", "main", 1, "one"), ag("a2", "a1", 2, "two")])
    assert start(line_for(ls, "two")) > start(line_for(ls, "one")) > start(line_for(ls, "main"))


def test_tree_shows_model_burn_and_status():
    ls = lines([ag("main", None, 0, "main", "opus 5.5"), ag("a1", "main", 1, "work", status="done"), ag("a2", "main", 1, "busy")])
    done, busy = line_for(ls, "work"), line_for(ls, "busy")
    assert "sonnet 5.5" in done and "10k" in done and "✓" in done
    assert "✓" not in busy and busy.rstrip()[-1] in "◐◓◑◒"


def test_tree_marks_unlinked_with_question_mark():
    ls = lines([ag("main", None, 0, "main"), ag("a1", "main", 1, "lost", linked=False), ag("a2", "main", 1, "ok")])
    assert "?" in line_for(ls, "lost") and "?" not in line_for(ls, "ok")


def test_tree_advisor_line():
    ls = lines([ag("main", None, 0, "main", "opus 5.5", advisor_calls=2, last_advisor_at="2026-11-13T14:02:00Z")], advisor_model="fable 5.1")
    l = line_for(ls, "advisor")
    assert "2 calls" in l and "fable 5.1" in l


def test_tree_no_advisor_line_without_calls():
    assert not any("advisor" in l for l in lines([ag("main", None, 0, "main")]))


def test_tree_truncates_at_50_cols():
    ls = lines([ag("main", None, 0, "main", "opus 5.5"), ag("a1", "main", 1, "x" * 200, burn=2_000_000)], width=50)
    assert all(len(l) <= 50 for l in ls)
    l = line_for(ls, "xxx")
    assert "sonnet 5.5" in l and "2.0M" in l and "…" in l


def test_tree_survives_tiny_width():
    ls = lines([ag("main", None, 0, "main", "opus 5.5"), ag("a1", "main", 1, "y" * 50)], width=8)
    assert ls


def test_tree_pulse_moves_with_frame():
    running = [ag("main", None, 0, "main"), ag("a1", "main", 1, "run")]
    assert line_for(lines(running, frame=0), "run") != line_for(lines(running, frame=1), "run")
    done = [ag("main", None, 0, "main"), ag("a1", "main", 1, "fin", status="done")]
    assert line_for(lines(done, frame=0), "fin") == line_for(lines(done, frame=1), "fin")


def test_two_part_model_keeps_family_color():
    assert model_color("opus 5") == model_color("opus 5.5") != model_color("fable 5.1")


def test_blocked_row_shows_the_flag_and_the_kind():
    from agent_panel.tree import BLOCKED_FLAG
    ags = [ag("main", None, 0, "main", status="blocked", blocked_kind="permission"),
           ag("w/main", None, 0, "alpha", status="blocked", ship="w")]
    ls = lines(ags, width=60)
    assert ls[0].rstrip().endswith(f"{BLOCKED_FLAG} permission")
    assert ls[1].rstrip().endswith(f"{BLOCKED_FLAG} blocked")  # no kind given
    for w in (60, 30, 25):  # (24 columns is the narrowest a plain row fits)
        assert all(len(l) <= w for l in lines(ags, width=w))
    assert lines(ags, width=25)[0].rstrip().endswith(BLOCKED_FLAG)  # the kind goes last
    assert BLOCKED_FLAG not in "\n".join(lines([ag("main", None, 0, "main", status="idle")]))


# ---- The second line under a ship's root (Task 5) ----

NOW = 1_800_000_000.0


def iso(epoch):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace("+00:00", "Z")


def tree(agents, width=60, now=NOW, max_lines=None):
    return render_tree(agents, width, 0, None, now=now, max_lines=max_lines).plain.split("\n")


def test_fmt_age():
    from agent_panel.tree import fmt_age
    assert fmt_age(45) == "45s"
    assert fmt_age(185) == "3m"
    assert fmt_age(7300) == "2h"
    assert fmt_age(4 * 86400 + 5) == "4d"
    assert fmt_age(59.9) == "59s" and fmt_age(-3) == "0s"


def test_working_ship_shows_its_activity():
    ls = tree([ag("main", None, 0, "main", rex_state="working", rex_msg="Writing …/probe.txt")])
    assert ls[1] == "   ↳ Writing …/probe.txt"


def test_blocked_ship_shows_the_question_and_the_wait():
    a = ag("main", None, 0, "main", status="blocked", blocked_kind="question", blocked_msg="Which branch?",
           rex_state="blocked", rex_msg="Which branch?", rex_since=iso(NOW - 185))
    assert tree([a])[1] == "   ↳ Which branch? · waited 3m"


def test_blocked_ship_without_a_message_or_a_time():
    a = ag("main", None, 0, "main", status="blocked", rex_state="blocked", rex_since=iso(NOW - 185))
    assert tree([a])[1] == "   ↳ waited 3m"
    b = ag("main", None, 0, "main", status="blocked", blocked_msg="Q?", rex_state="blocked", rex_since="soon")
    assert tree([b])[1] == "   ↳ Q?"


def test_closed_ship_says_so():
    a = ag("x/main", None, 0, "x", ship="x", status="idle", rex_open=False)
    assert tree([ag("main", None, 0, "main"), a])[2] == "   ↳ session closed"


def test_subagents_and_roots_with_nothing_to_say_get_no_second_line():
    agents = [ag("main", None, 0, "main", rex_open=True, rex_state="idle"),
              ag("a1", "main", 1, rex_state="working", rex_msg="not a root"),
              ag("x/main", None, 0, "x", ship="x", rex_state="working")]  # working, but no message
    assert len(tree(agents)) == 3 and not any("↳" in l for l in tree(agents))


def test_detail_lines_drop_when_narrow_or_short():
    agents = [ag("main", None, 0, "main", rex_state="working", rex_msg="busy"), ag("a1", "main", 1),
              ag("x/main", None, 0, "x", ship="x", rex_open=False)]
    assert len(tree(agents)) == 5
    assert len(tree(agents, width=39)) == 3
    short = tree(agents, max_lines=4)  # one detail line too many: the last one goes, the first stays
    assert len(short) == 4 and short[1] == "   ↳ busy" and "session closed" not in "\n".join(short)
    assert len(tree(agents, max_lines=3)) == 3 and not any("↳" in l for l in tree(agents, max_lines=3))
    assert len(tree(agents, max_lines=2)) == 3  # the rows themselves are never dropped
    assert len(tree(agents, max_lines=5)) == 5
    assert len(render_tree(agents, 60, 0, None).plain.split("\n")) == 3  # no `now`: no detail lines


def test_detail_line_is_cut_to_the_width():
    from rich.cells import cell_len
    ls = tree([ag("main", None, 0, "main", rex_state="working", rex_msg="x" * 200)], width=50)
    assert all(cell_len(l) <= 50 for l in ls) and ls[1].endswith("…")


def test_detail_line_is_dim():
    t = render_tree([ag("main", None, 0, "main", rex_state="working", rex_msg="busy")], 60, 0, None, now=NOW)
    start = t.plain.index("↳")
    assert any(s.start <= start < s.end and "dim" in str(s.style) for s in t.spans)


def test_detail_parts_in_priority_order():
    from agent_panel.tree import detail_parts
    a = ag("main", None, 0, "main", rex_open=False, status="blocked", blocked_msg="Q?", rex_state="blocked",
           rex_since=iso(NOW - 45))
    assert detail_parts(a, NOW) == ["session closed", "Q? · waited 45s"]


def test_error_mark_only_when_rex_decides_the_row():
    """A stale error record (the transcript decides) or a subagent never shows ✗."""
    fresh = ag("main", None, 0, "main", status="idle", rex_state="error", rex_msg="boom", state_from="rex")
    stale = ag("main", None, 0, "main", status="running", rex_state="error", rex_msg="boom", state_from="transcript")
    assert tree([fresh])[0].endswith("✗")
    assert not tree([stale])[0].endswith("✗")


def test_detail_agrees_with_the_row():
    """The second line only reports a Rex state the row shows: an error only with ✗, activity only while running."""
    stale_error = ag("main", None, 0, "main", status="running", rex_state="error", rex_msg="boom",
                     state_from="transcript")
    assert len(tree([stale_error])) == 1
    idle_working = ag("main", None, 0, "main", status="idle", rex_state="working", rex_msg="Writing x",
                      state_from="transcript")
    assert len(tree([idle_working])) == 1
    fresh_error = ag("main", None, 0, "main", status="idle", rex_state="error", rex_msg="boom", state_from="rex")
    assert tree([fresh_error])[1] == "   ↳ error: boom"


# ---- __ships --wide: a Claude that exited, the Tests and Server tabs, setup values ----

def test_claude_exited_shows_first():
    a = ag("x/main", None, 0, "x", ship="x", status="idle", rex_open=True, claude_gone=True)
    assert tree([ag("main", None, 0, "main"), a])[2] == "   ↳ Claude exited"
    b = ag("x/main", None, 0, "x", ship="x", status="idle", rex_open=True, claude_gone=True, exit_code=3)
    assert tree([ag("main", None, 0, "main"), b])[2] == "   ↳ Claude exited (3)"


def test_tabs_and_values_show_on_the_second_line():
    a = ag("x/main", None, 0, "x", ship="x", rex_state="working", rex_msg="Editing fleet.py",
           tabs={"tests": {"running": True, "exit": None}, "server": {"exit": None, "ports": [3001, 9229]}},
           values=(("port", "3001"),))
    assert tree([ag("main", None, 0, "main"), a], width=120)[2] == \
        "   ↳ Editing fleet.py · tests running · server :3001 · port 3001"
    b = ag("x/main", None, 0, "x", ship="x", status="idle",
           tabs={"tests": {"running": False, "exit": 2}, "server": {"exit": 1, "ports": []}})
    assert tree([ag("main", None, 0, "main"), b], width=120)[2] == "   ↳ tests shell exited (2) · server exited (1)"


def test_idle_tabs_and_null_tabs_say_nothing():
    """A Tests shell at its prompt, a server with no port yet, a tab that isn't there (TESTS_TAB=0) or couldn't be
    read: nothing to say, so no second line at all."""
    for tabs in ({"tests": {"running": False, "exit": None}, "server": {"exit": None, "ports": []}},
                 {"tests": None, "server": None}, None):
        a = ag("x/main", None, 0, "x", ship="x", status="idle", tabs=tabs)
        assert len(tree([ag("main", None, 0, "main"), a], width=120)) == 2, tabs


# ---- git progress and last check-in (Task 12) ----

def test_git_and_checkin_show_on_the_second_line():
    from agent_panel.progress import GitInfo
    a = ag("x/main", None, 0, "x", ship="x", git=GitInfo(3, 2, NOW - 720), checkin_at=NOW - 720)
    assert tree([ag("main", None, 0, "main"), a], width=80)[2] == "   ↳ checked in 12m ago · +3 · 2 dirty · 12m"


def test_git_parts_leave_out_what_is_unknown_and_a_clean_tree():
    from agent_panel.progress import GitInfo
    a = ag("x/main", None, 0, "x", ship="x", git=GitInfo(0, 0, NOW - 7300))
    assert tree([ag("main", None, 0, "main"), a], width=80)[2] == "   ↳ +0 · 2h"
    b = ag("x/main", None, 0, "x", ship="x", git=GitInfo(None, None, None))
    assert len(tree([ag("main", None, 0, "main"), b], width=80)) == 2


def test_checked_in_is_left_out_when_the_row_already_says_idle_since_then():
    """An idle agent ship's row says `idle 12m`; a check-in at the same moment would say it twice."""
    a = ag("x/main", None, 0, "x", ship="x", status="idle", last_entry_at=iso(NOW - 720), checkin_at=NOW - 700)
    ls = tree([ag("main", None, 0, "main"), a], width=80)
    assert "idle 12m" in ls[1] and len(ls) == 2
    b = ag("x/main", None, 0, "x", ship="x", status="idle", last_entry_at=iso(NOW - 720), checkin_at=NOW - 3600)
    assert tree([ag("main", None, 0, "main"), b], width=80)[2] == "   ↳ checked in 1h ago"


# ---- the current tool and the context size (Task 13) ----

def test_tool_and_context_show_on_the_second_line():
    a = ag("x/main", None, 0, "x", ship="x", tool="Bash pytest -q", context=84_000)
    assert tree([ag("main", None, 0, "main"), a], width=80)[2] == "   ↳ Bash pytest -q · ctx 84k"
    # Rex's activity line says what it is doing: the tool isn't repeated.
    b = ag("x/main", None, 0, "x", ship="x", tool="Edit fleet.py", rex_state="working", rex_msg="Editing fleet.py")
    assert tree([ag("main", None, 0, "main"), b], width=80)[2] == "   ↳ Editing fleet.py"
    # Only a running row has a current tool.
    c = ag("x/main", None, 0, "x", ship="x", status="idle", tool="Bash make")
    assert len(tree([ag("main", None, 0, "main"), c], width=80)) == 2


def test_subagent_row_shows_its_tool_only_when_it_fits():
    sub = ag("a1", "main", 1, "review the diff", tool="Read fleet.py")
    wide = lines([ag("main", None, 0, "main"), sub], width=80)
    assert "review the diff [Read fleet.py]" in wide[1]
    bare = lines([ag("main", None, 0, "main"), ag("a1", "main", 1, "review the diff")], width=200)[1].rstrip()
    narrow = lines([ag("main", None, 0, "main"), sub], width=len(bare) + 3)  # room for the label, not the tool
    assert "[" not in narrow[1]
    assert "review the diff" in narrow[1]
    idle = ag("a1", "main", 1, "review the diff", status="done", tool="Read fleet.py")
    assert "[" not in lines([ag("main", None, 0, "main"), idle], width=80)[1]
