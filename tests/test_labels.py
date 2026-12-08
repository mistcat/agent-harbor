"""Ship labels when worktree names clash: the next word is added, so a boat reads like its Rex session."""
import pytest

from agent_panel.harbor import layout, render_harbor, step
from agent_panel.labels import CLASH_LABEL_MAX, LABEL_MAX, ship_labels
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


def test_wide_labels_take_only_the_columns_they_need():
    # Eleven-wide labels in a 100-wide lane: each boat needs 11 columns and a gap of 2, so 7 fit, not 5 slots of 20.
    from tests.test_tree import ag
    names = [f"deps-{c}bcdefghij" for c in "abcdefghijkl"]
    ags = [ag("main", None, 0, "main", status="running")] + [ag(f"{n}/main", None, 0, n, ship=n) for n in names]
    assert {len(v) for k, v in ship_labels(ags).items() if k} == {CLASH_LABEL_MAX}
    boats, _ = layout(ags, 100, 17, {})
    assert sum(b.lane == 1 for b in boats.values()) == 7
    no_overlap(ags, boats, 100, 17, 0)


@pytest.mark.parametrize("a_x,b_x,slides", [(12.0, 19.0, True), (20.0, 13.0, True), (0.0, 7.0, False)])
def test_a_parked_boat_whose_label_widens_slides_within_its_gap(a_x, b_x, slides):
    # Two parked ships side by side in lane 2. A sibling launches, "deps" widens to "deps-gems" and no longer clears
    # its neighbour: the widened boat yields, sliding within the water around its old place when that is enough,
    # never past the neighbour, and else is placed as any boat is. The neighbour, unchanged, stays put.
    from agent_panel.boats import tier
    from agent_panel.harbor import Boat
    from tests.test_tree import ag
    ags = [ag("main", None, 0, "main", status="running"),
           ag("deps-gems/main", None, 0, "deps-gems", status="idle", ship="deps-gems"),
           ag("tools-x/main", None, 0, "tools-x", status="idle", ship="tools-x")]
    t = tier(ags[1].burn)
    prev = {"main": Boat("main", 0.0, 0, 1, tier(ags[0].burn), True, "Captain", True),
            "deps-gems/main": Boat("deps-gems/main", a_x, 2, 1, t, False, "deps", True),
            "tools-x/main": Boat("tools-x/main", b_x, 2, 1, t, False, "tools", True)}
    boats, _ = layout(ags, 100, 30, prev)
    assert (boats["deps-gems/main"].x, boats["tools-x/main"].x) == (a_x, b_x)  # nothing changed yet
    joined = ags + [ag("deps-rails/main", None, 0, "deps-rails", status="running", ship="deps-rails")]
    boats, over = layout(joined, 100, 30, boats)
    a, b = boats["deps-gems/main"], boats["tools-x/main"]
    where = {k: (v.x, v.lane) for k, v in boats.items()}
    assert a.label == "deps-gems" and over == 0 and (b.x, b.lane) == (b_x, 2), where
    if slides:
        assert a.lane == 2 and abs(a.x - a_x) <= 5 and (a.x < b.x) == (a_x < b_x), where
    else:  # no room on its side of the neighbour: placed afresh (lane 1 has room), not slid past it
        assert a.lane == 1, where
    no_overlap(joined, boats, 100, 30, 0)


def test_a_slide_never_passes_another_boat():
    from agent_panel.harbor import Boat, _slide
    lane = [Boat(k, x, 1, 1, "rowboat", False, "", True) for k, x in (("aa", 0.0), ("cc", 10.0), ("dd", 22.0))]
    bb = Boat("bb", 16.0, 1, 1, "rowboat", False, "deps-gems", True)  # 9 wide now: no longer fits between 10 and 22
    x = _slide(bb, lane, 100)
    assert x is None or 10 < x < 22, x


def test_rendering_does_not_work_the_ship_labels_out_again(monkeypatch):
    # layout() names the ships once a frame; the dock names its subagents by role and needs no ship labels.
    import agent_panel.harbor as harbor
    from tests.test_tree import ag
    ags = ships("harbor-prune") + [ag(f"d{i}", "main", 1, "Review the diff", status="done") for i in range(2)]
    boats, _ = layout(ags, 100, 17, {})
    calls = []
    monkeypatch.setattr(harbor, "ship_labels", lambda agents: calls.append(1) or {})
    lines = render_harbor(ags, boats, 100, 17, 0).plain.split("\n")
    assert not calls
    assert lines[-2][harbor.dock_x(100):].split("║")[0].strip() == "review"


def test_short_labels_keep_the_slots():
    # Packing tighter than a slot is for wide boats only: narrow ones keep 10 columns apiece, room to sail.
    from agent_panel.harbor import SLOT_W
    from tests.test_tree import ag
    names = [f"w{i}-x" for i in range(9)]
    ags = [ag("main", None, 0, "main", status="running")] + [ag(f"{n}/main", None, 0, n, ship=n) for n in names]
    boats, _ = layout(ags, 100, 30, {})
    assert all(b.x % SLOT_W == 0 for k, b in boats.items() if k != "main"), {k: b.x for k, b in boats.items()}


def test_only_a_parked_boat_whose_footprint_grew_slides():
    # A running boat that a tier upgrade widened past its neighbour is seated again as before (on a slot), not
    # shoved along a crowded lane; an idle boat displaced by a running newcomer leaves rather than sliding.
    from agent_panel.boats import TIER_SLOOP, tier
    from agent_panel.harbor import SLOT_W, Boat
    from tests.test_tree import ag
    ags = [ag("main", None, 0, "main", status="running"),
           ag("bb/main", None, 0, "bb", status="running", ship="bb"),
           ag("aa/main", None, 0, "aa", status="running", ship="aa"),
           ag("rr/main", None, 0, "rr", status="running", ship="rr", burn=TIER_SLOOP)]
    small = tier(1000)
    prev = {"main": Boat("main", 0.0, 0, 1, small, True, "Captain", True),
            "aa/main": Boat("aa/main", 0.0, 1, 1, small, False, "aa", True),
            "rr/main": Boat("rr/main", 10.0, 1, 1, small, False, "rr", True),
            "bb/main": Boat("bb/main", 17.0, 1, 1, small, False, "bb", True)}
    boats, _ = layout(ags, 100, 30, prev)
    assert boats["rr/main"].x % SLOT_W == 0, {k: (b.x, b.lane) for k, b in boats.items()}
    no_overlap(ags, boats, 100, 30, 0)


def test_wide_ships_with_narrow_subagents_fit_as_many_as_short_labels():
    # The reviewer's probe: eight clashing ships (11-wide labels), each with a narrow subagent, at 100x17, hide no
    # more boats than eight ships with short labels.
    clash = ships(*[f"deps-{c}bcdefgh" for c in "abcdefgh"])
    short = ships(*[f"d{c}-x" for c in "abcdefgh"])
    assert {len(v) for k, v in ship_labels(clash).items() if k} == {CLASH_LABEL_MAX}
    (boats, over), (_, over_short) = layout(clash, 100, 17, {}), layout(short, 100, 17, {})
    assert over <= over_short, (over, over_short)
    no_overlap(clash, boats, 100, 17, 0)
