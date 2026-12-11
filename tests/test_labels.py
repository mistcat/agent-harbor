"""Ship labels when worktree names clash: the next word is added, so a boat reads like its Rex session."""
from pathlib import Path

import pytest

from agent_panel.harbor import render_harbor
from agent_panel.sailing import layout, step
from agent_panel.labels import CLASH_LABEL_MAX, LABEL_MAX, TICKET, ship_labels
from tests.test_harbor import hits, rect, ships


def test_clashing_names_add_the_next_word_cutting_only_the_last():
    assert ship_labels(ships("deps-gems", "deps-playwright", "deps-rails")) == {
        "": "Captain", "deps-gems": "deps-gems", "deps-playwright": "deps-playwr", "deps-rails": "deps-rails"}


def test_a_mixed_harbor_widens_only_the_clashing_labels():
    assert ship_labels(ships("deps-gems", "harbor-ahoy", "deps-playwright", "def-127-grading", "monitoring-queries")) == {
        "": "Captain", "deps-gems": "deps-gems", "harbor-ahoy": "harbor", "deps-playwright": "deps-playwr",
        "def-127-grading": "def-127", "monitoring-queries": "agent"}


def test_a_lone_ship_keeps_its_short_label():
    assert ship_labels(ships("deps-gems"))["deps-gems"] == "deps"


def test_clashing_ticket_ids_stay_whole_and_add_the_next_word():
    assert ship_labels(ships("def-127-a", "DEF-127-b")) == {"": "Captain", "def-127-a": "def-127-a", "DEF-127-b": "DEF-127-b"}
    assert ship_labels(ships("def-127-grading", "def-127-fixes")) == {
        "": "Captain", "def-127-grading": "def-127-gra", "def-127-fixes": "def-127-fix"}


def test_first_words_too_long_for_the_short_label_read_whole_when_they_clash():
    # Both would read "agent"; with the clash cap each first word fits whole, with no room for a cut next word.
    assert ship_labels(ships("monitoring-queries", "analytics-docs")) == {
        "": "Captain", "monitoring-queries": "monitoring", "analytics-docs": "analytics"}


@pytest.mark.parametrize("names,want", [
    (("harbor-prune", "a:harbor-prune"), ("harbor-prun-1", "harbor-prun-2")),  # the same worktree name in two repos
    (("feat-255-a", "a:feat-255-a"), ("feat-255-a-1", "feat-255-a-2")),
    (("deps-Playwright", "deps-playwrights"), ("deps-Playwr-1", "deps-playwr-2")),  # equal after the cut, ignoring case
    (("harbor-", "harbor"), ("harbor-1", "harbor-2")),  # no next word
    (("integration-a", "integration-b"), ("integration-1", "integration-2")),  # no room for any of the next word
    (("abcdefg-hijk", "abcdefg-hijl"), ("abcdefg-hij-1", "abcdefg-hij-2")),  # the number never cuts a word shorter
    (("monitoring-a", "a:monitoring-a"), ("monitoring-1", "monitoring-2")),
    (("crew",), ("crew-1",)),  # a reserved word with nothing to add
])
def test_labels_that_cannot_be_told_apart_are_numbered(names, want):
    labels = ship_labels(ships(*names))
    assert tuple(labels[n] for n in names) == want


def test_a_label_is_the_shortest_run_of_words_that_is_unique():
    assert ship_labels(ships("harbor", "harbor-prune")) == {"": "Captain", "harbor": "harbor", "harbor-prune": "harbor-prun"}
    assert ship_labels(ships("deps-ab-ci", "deps-ab-ui", "deps-x")) == {
        "": "Captain", "deps-ab-ci": "deps-ab-ci", "deps-ab-ui": "deps-ab-ui", "deps-x": "deps-x"}


def test_a_reserved_word_widens_the_same_with_or_without_siblings():
    assert ship_labels(ships("review-fixes"))["review-fixes"] == "review-fixe"
    assert ship_labels(ships("review-fixes", "review-docs"))["review-fixes"] == "review-fixe"
    assert ship_labels(ships("crew-x"))["crew-x"] == "crew-x"


def test_a_numbered_label_never_reads_like_another_ships_name():
    labels = ship_labels(ships("deps-1", "deps-gems", "a:deps-gems"))
    assert labels["deps-1"] == "deps-1"
    assert (labels["deps-gems"], labels["a:deps-gems"]) == ("deps-gems-1", "deps-gems-2")
    assert len({v.lower() for v in labels.values()}) == len(labels), labels
    names = ("deps-gems", "a:deps-gems", "deps-gems-1", "a:deps-gems-1")
    labels = ship_labels(ships(*names))
    assert len({v.lower() for v in labels.values()}) == len(labels), labels
    assert not {labels["deps-gems"], labels["a:deps-gems"]} & {"deps-gems-1"}, labels  # another worktree's name


def test_widened_labels_keep_the_clash_cap_and_stay_unique():
    names = ("deps-gems", "deps-playwright", "deps-rails", "harbor-prune", "harbor-labels", "crew-x", "crew-y",
             "review-fixes", "default-ui", "def-x")
    labels = ship_labels(ships(*names))
    assert len({v.lower() for v in labels.values()}) == len(labels), labels
    assert all(0 < len(v) <= CLASH_LABEL_MAX for v in labels.values()), labels
    assert not {v.lower() for k, v in labels.items() if k} & {"captain", "crew", "review", "plan", "fix", "test",
                                                               "explore", "docs", "build"}
    assert labels["crew-x"] == "crew-x" and labels["harbor-labels"] == "harbor-labe"
    assert len(labels["def-x"]) <= LABEL_MAX and labels["default-ui"] == "default"  # unique: today's short label


def no_overlap(ags, boats, width, height, frame):
    rects = {k: rect(b, height, frame) for k, b in boats.items()}
    ids = sorted(rects)
    bad = [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:] if hits(rects[a], rects[b])]
    assert not bad, (frame, bad, {k: (b.x, b.lane, b.label) for k, b in boats.items()})
    lines = render_harbor(ags, boats, width, height, frame).plain.split("\n")
    for b in boats.values():  # every label drawn whole under its hull
        x0, _, _, row = rect(b, height, frame)
        assert lines[row][x0:x0 + len(b.label)] == b.label, (frame, b.label)


@pytest.mark.parametrize("width", [100, 60])
def test_wide_labels_never_overlap_even_when_a_sibling_joins(width):
    # Twelve-wide labels (a ticket id with its number) and labels that widen when a clashing sibling joins.
    height = 30
    first = ships("feat-25519-x", "a:feat-25519-x", "deps-gems", "harbor-ahoy", "tools-x", "docs2-x")
    assert {len(v) for v in ship_labels(first).values()} >= {12}
    boats = {}
    for frame in range(60):
        boats, _ = layout(first, width, height, boats)
        step(boats, first, 0.1, width)
        no_overlap(first, boats, width, height, frame)
    joined = first + ships("deps-playwright", "harbor-labels")[2:]  # the siblings: deps-gems and harbor-ahoy widen
    assert ship_labels(joined)["deps-gems"] == "deps-gems"
    for frame in range(60, 160):
        boats, _ = layout(joined, width, height, boats)
        step(boats, joined, 0.1, width)
        no_overlap(joined, boats, width, height, frame)
    left = first  # and the siblings leave again: labels shorten
    for frame in range(160, 220):
        boats, _ = layout(left, width, height, boats)
        step(boats, left, 0.1, width)
        no_overlap(left, boats, width, height, frame)


def test_rendering_does_not_work_the_ship_labels_out_again(monkeypatch):
    # layout() names the ships once a frame; the dock names its subagents by role and needs no ship labels.
    import agent_panel.lanes as lanes
    import agent_panel.sailing as sailing
    from tests.test_tree import ag
    ags = ships("harbor-prune") + [ag(f"d{i}", "main", 1, "Review the diff", status="done") for i in range(2)]
    boats, _ = layout(ags, 100, 17, {})
    calls = []
    monkeypatch.setattr(sailing, "ship_labels", lambda agents: calls.append(1) or {})
    lines = render_harbor(ags, boats, 100, 17, 0).plain.split("\n")
    assert not calls
    assert lines[-2][lanes.dock_x(100):].split("║")[0].strip() == "review"


def test_ticket_ids_match_the_shared_cases():
    # tests/fixtures/ticket-tokens.txt is shared with the queue's Lua link rule (tests/lua/test_queue_model.lua):
    # "<agent name> <token> <token> ..." or "<agent name> -". A name that starts with its first token labels as it.
    lines = (Path(__file__).parent / "fixtures" / "ticket-tokens.txt").read_text().splitlines()
    assert len(lines) >= 10
    for line in lines:
        name, *tokens = line.split()
        m = TICKET.match(name)
        first = tokens[0] if tokens != ["-"] and name.lower().startswith(tokens[0]) else None
        assert (m.group(0).lower() if m else None) == first, name


def test_any_ticket_id_labels_a_ship():
    assert ship_labels(ships("abc-123-x", "phase-2-tests")) == {
        "": "Captain", "abc-123-x": "abc-123", "phase-2-tests": "phase-2"}   # was "agent"/"phase" (design seam 1)


def test_a_ticket_id_wider_than_the_clash_cap_is_not_a_label():
    # implementation-2 is a ticket id for linking (tests/fixtures/ticket-tokens.txt), but at 16 columns it is too wide
    # for a boat, so the name falls back to the first-word rule, as before TICKET was widened
    assert ship_labels(ships("implementation-2-cleanup"))["implementation-2-cleanup"] == "agent"
    labels = ship_labels(ships("implementation-2-cleanup", "implementation-2-docs"))
    assert all(len(v) <= CLASH_LABEL_MAX for v in labels.values()), labels
    assert len(set(labels.values())) == len(labels), labels
    assert ship_labels(ships("feat-12345678-x"))["feat-12345678-x"] == "feat"   # 13 > 11: the first word


def test_a_name_that_is_another_ships_cut_label_reads_whole():
    # def-3: deps-playwr's own name is unique; only deps-playwright's cut reads like it, so only that one is numbered
    assert ship_labels(ships("deps-playwr", "deps-playwright")) == {
        "": "Captain", "deps-playwr": "deps-playwr", "deps-playwright": "deps-playwr-1"}
    assert ship_labels(ships("deps-gems", "deps-playwr", "deps-playwright")) == {
        "": "Captain", "deps-gems": "deps-gems", "deps-playwr": "deps-playwr", "deps-playwright": "deps-playwr-1"}


def test_a_real_agent_worktree_keeps_its_name_beside_a_long_one_word_name():
    # def-3: an over-long one-word name reads the fixed "agent"; beside a worktree really named "agent", that one keeps
    # its name and only the over-long one is numbered (two over-long names stay agent-1 and agent-2, test_harbor)
    assert ship_labels(ships("observability"))["observability"] == "agent"
    assert ship_labels(ships("agent", "observability")) == {"": "Captain", "agent": "agent", "observability": "agent-1"}
    assert ship_labels(ships("agent", "observability", "orchestration")) == {
        "": "Captain", "agent": "agent", "observability": "agent-1", "orchestration": "agent-2"}
