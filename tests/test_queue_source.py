"""The `gh-project` queue source: the order from a GitHub Project, read by a refresh outside the read (detached),
through the fake `gh` only. Shapes nobody has sampled are assumed (tests/fixtures/gh/README.md)."""
import json
import os
import shutil
import time
from pathlib import Path

import pytest

from tests import fakegh
from tests.queuehelp import conf, q, qjson, setup_done, state_file  # noqa: F401  (autouse fixture)
from tests.test_outcomes import git, new, tool_links
from tests.test_queue_state import commit, merge
from tests.helpers import wait_until

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "gh"
EM = "—"


def source(world, extra=""):
    conf(world, "QUEUE_SOURCE=gh-project acme/7 List=Focus\n" + extra)


CARDS = [fakegh.card("PVTI_test_1", "DEF-127 : Loop", fields={"List": "Focus"}),
         fakegh.card("PVTI_test_2", "FEAT-255 : Panel", fields={"List": "Focus", "Status": "Todo"}),
         fakegh.card("PVTI_test_3", "Loose card", fields={"List": "Focus"}),
         fakegh.card("PVTI_test_4", "Later", fields={"List": "Backlog"}),
         fakegh.card("PVTI_test_5", "Gone", fields={"List": "Focus"}, archived=True)]


def two_pages(cards):
    half = (len(cards) + 1) // 2
    return [fakegh.page(cards[:half], has_next=True, cursor="c1"), fakegh.page(cards[half:])]


def backdate(world, name, key, seconds):
    f = state_file(world, name)
    data = json.loads(f.read_text())
    data[key] = data[key] - seconds
    f.write_text(json.dumps(data))


def backdate_both(world, seconds):
    backdate(world, "queue-source.json", "fetched_at", seconds)
    backdate(world, "queue-refresh.json", "attempted_at", seconds)


def backdate_seen(world, key, field, seconds):
    f = state_file(world, "queue-seen.json")
    data = json.loads(f.read_text())
    data["items"][key][field] -= seconds
    f.write_text(json.dumps(data))


def no_gh_env(world):
    env = dict(world.env)
    env["PATH"] = str(world.server.bin) + ":" + tool_links(world.tmp / "nogh")
    return env


def ids(world):
    return [i["id"] for i in qjson(world)["items"] if not i["inferred"]]


def test_sync_reads_all_pages_in_board_order(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    r = q(world, "sync")
    assert (r.returncode, r.stdout, r.stderr) == (0, "source: 3 cards from gh-project acme/7\n", "")
    assert [(i["order"], i["id"], i["title"]) for i in qjson(world)["items"]] == [
        (1, "def-127", "DEF-127 : Loop"), (2, "feat-255", "FEAT-255 : Panel"), (3, "loose-card", "Loose card")]
    graphql = [c for c in fakegh.calls(world) if c[:2] == ["api", "graphql"]]
    assert len(graphql) == 2 and "c=c1" in graphql[1]
    assert not any("mutation" in a for c in fakegh.calls(world) for a in c)


def test_the_query_sent_is_the_sampled_one(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    first = next(c for c in fakegh.calls(world) if c[:2] == ["api", "graphql"])
    assert "query=" + fakegh.GRAPHQL_QUERY in first
    assert "login=acme" in first and "number=7" in first
    assert first[first.index("number=7") - 1] == "-F"            # an integer variable


def test_fixture_pages_parse_into_cards(world):
    conf(world, "QUEUE_SOURCE=gh-project acme/7\n")
    pages = [json.loads((FIXTURES / f"project-page-{n}.json").read_text()) for n in (1, 2)]
    fakegh.install(world, pages=pages)
    assert q(world, "sync").stdout == "source: 6 cards from gh-project acme/7\n"
    cards = json.loads(state_file(world, "queue-source.json").read_text())["cards"]
    assert [(c["key"], c["title"], c["fields"].get("List")) for c in cards] == [
        ("PVTI_test_1", f"FEAT-23 {EM} Sample feature", "Focus"),
        ("PVTI_test_2", f"DEF-41 {EM} Sample defect", "Focus"),
        ("PVTI_test_3", "Sample card with no key", "Focus"), ("PVTI_test_4", "Same title", "Focus"),
        ("PVTI_test_5", "Same title", "Focus"), ("PVTI_test_7", "Backlog sample", "Backlog")]
    assert all("Title" not in c["fields"] for c in cards)        # the title's own field value is not metadata
    assert cards[0]["fields"]["Status"] == "Todo" and cards[1]["fields"]["Status"] == "In Progress"
    assert cards[2]["assignees"] == ["octo"]
    assert ids(world) == ["feat-23", "def-41", "#23", "same-title", "#24", "backlog-sample"]


def test_local_order_commands_refuse_with_a_source(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    for args in (("add", "X"), ("order", "def-127", "2"), ("rm", "def-127")):
        r = q(world, *args)
        assert (r.returncode, r.stderr) == (
            1, "agent-session: this repo's order comes from gh-project acme/7; change it there\n")
    assert q(world, "link", "def-127", "a1").returncode == 0
    assert q(world, "done", "feat-255").returncode == 0
    assert q(world, "after", "loose-card", "def-127").returncode == 0
    items = qjson(world)["items"]
    assert [(i["id"], i["agent"], i["state"]) for i in items] == [
        ("def-127", "a1", "next"), ("feat-255", None, "done"), ("loose-card", None, "waiting")]
    overlay = json.loads(state_file(world, "queue.json").read_text())["items"]
    assert sorted(o["key"] for o in overlay) == ["PVTI_test_1", "PVTI_test_2", "PVTI_test_3"]


def test_read_answers_from_cache_and_refreshes_in_the_background(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    fakegh.install(world, pages=two_pages(CARDS[:1]))
    backdate(world, "queue-source.json", "fetched_at", 61)
    backdate(world, "queue-refresh.json", "attempted_at", 61)
    assert len(qjson(world)["items"]) == 3                   # the old cache, at once
    wait_until(lambda: len(qjson(world)["items"]) == 1)    # the refresh landed on its own


def test_fresh_cache_starts_no_refresh(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    n = len(fakegh.calls(world))
    for _ in range(3):
        qjson(world)
    time.sleep(1)
    assert len(fakegh.calls(world)) == n


@pytest.mark.load_sensitive
def test_hung_gh_never_delays_queue_json(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    fakegh.install(world, pages=two_pages(CARDS), delay=30)
    backdate_both(world, 300)
    t = time.monotonic()
    data = qjson(world)
    assert time.monotonic() - t < 3 and len(data["items"]) == 3
    assert data["source"]["stale"] is True
    assert q(world).stdout.splitlines()[0] == "source: stale, 5 min old"
    wait_until(lambda: "timed out" in (json.loads(state_file(world, "queue-refresh.json").read_text())
                                      ["errors"]["source"] or ""))


def test_partial_pages_write_nothing(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    before = state_file(world, "queue-source.json").read_bytes()
    fakegh.install(world, pages=two_pages(CARDS), fail_page=1)
    r = q(world, "sync")
    assert r.returncode == 1 and r.stderr.startswith("agent-session: source: ")
    assert state_file(world, "queue-source.json").read_bytes() == before
    assert len(qjson(world)["items"]) == 3                   # a failed read is not cards leaving


def test_an_org_owned_project_is_an_error_not_an_empty_board(world):
    source(world)
    fakegh.install(world, pages=[{"data": {"user": None}}])
    r = q(world, "sync")
    assert r.returncode == 1 and "user" in r.stderr
    assert not state_file(world, "queue-source.json").exists()


def test_stale_lock_is_retaken(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    lock = state_file(world, "queue-refresh.lock")
    lock.mkdir(parents=True)
    assert q(world, "sync").stderr == "agent-session: a refresh is already running\n"
    old = time.time() - 121
    os.utime(lock, (old, old))
    assert q(world, "sync").returncode == 0 and not lock.exists()


def test_no_gh_and_no_cache_says_why(world):
    source(world)
    env = no_gh_env(world)
    assert shutil.which("gh", path=env["PATH"]) is None
    data = qjson(world, env=env)
    assert data["items"] == [] and data["source"]["error"] == "gh not found"
    assert q(world, env=env).stdout.splitlines()[0] == "source: gh-project acme/7 unavailable (gh not found)"
    assert not state_file(world, "queue-seen.json").exists()


def test_json_source_shape(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    s = qjson(world)["source"]
    assert list(s) == ["type", "spec", "name", "project", "filter", "file", "heading", "fetched_at", "age", "stale",
                       "error", "warnings", "cached"]  # cached: added last (final review, finding 2)
    assert (s["type"], s["spec"], s["name"], s["project"], s["filter"], s["file"], s["heading"], s["stale"],
            s["error"], s["warnings"]) == ("gh-project", "gh-project acme/7 List=Focus", "GitHub Project acme/7",
                                           "acme/7", "List=Focus", None, None, False, None, [])
    assert q(world).stdout.splitlines()[0] == "source: gh-project acme/7 List=Focus"


def test_retitled_card_keeps_its_link(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    q(world, "link", "def-127", "a1")
    renamed = [fakegh.card(CARDS[0]["id"], "DEF-127 : Renamed loop", fields={"List": "Focus"}), *CARDS[1:]]
    fakegh.install(world, pages=two_pages(renamed))
    q(world, "sync")
    first = qjson(world)["items"][0]
    assert (first["id"], first["title"], first["agent"]) == ("def-127", "DEF-127 : Renamed loop", "a1")


def test_card_leaving_focus_keeps_its_overlay_for_seven_days(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    q(world, "link", "def-127", "a1")
    without = CARDS[1:]
    fakegh.install(world, pages=two_pages(without))
    q(world, "sync")
    assert ids(world) == ["feat-255", "loose-card"]          # this read finds it gone
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    assert qjson(world)["items"][0]["agent"] == "a1"
    fakegh.install(world, pages=two_pages(without))
    q(world, "sync")
    qjson(world)
    backdate_seen(world, "PVTI_test_1", "missing_since", 8 * 86400)
    qjson(world)                                              # gone over 7 days: the overlay expires
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    assert qjson(world)["items"][0]["agent"] is None


def test_departed_card_stays_while_merged_and_not_deployed(world):
    source(world, "DEPLOY_REF=production\n")
    git(world.repo, "branch", "production", "trunk")
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    new(world, "a1")
    q(world, "link", "def-127", "a1")
    commit(world, "a1")
    merge(world, "a1")
    q(world, "link", "loose-card", "a2")                       # no merge
    fakegh.install(world, pages=two_pages([CARDS[1]]))
    q(world, "sync")
    items = {i["id"]: i for i in qjson(world)["items"] if not i["inferred"]}
    assert sorted(items) == ["def-127", "feat-255"]           # the unmerged card that left is not listed
    assert (items["def-127"]["state"], items["def-127"]["hidden"]) == ("merged", False)
    assert "def-127" in q(world).stdout
    git(world.repo, "branch", "-f", "production", "trunk")
    assert next(i for i in qjson(world)["items"] if i["id"] == "def-127")["state"] == "deployed"
    backdate_seen(world, "PVTI_test_1", "merged_at", 25 * 3600)
    assert next(i for i in qjson(world)["items"] if i["id"] == "def-127")["hidden"] is True
    assert "def-127" not in q(world).stdout


def test_apply_of_an_order_suggestion_only_says_where(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    q(world, "suggest", "order", "feat-255", "1")
    assert q(world, "apply", "s1").stdout == "move FEAT-255 : Panel in gh-project acme/7\n"
    assert ids(world)[0] == "def-127" and qjson(world)["suggestions"] == []
    q(world, "suggest", "link", "feat-255", "a1")
    assert q(world, "apply", "s2").returncode == 0
    assert qjson(world)["items"][1]["agent"] == "a1"


def test_issue_and_pr_cards_get_number_ids_unless_titled_with_a_key(world):
    source(world)
    cards = [fakegh.card("PVTI_test_7", "CSV export", fields={"List": "Focus"}, kind="Issue", number=23),
             fakegh.card("PVTI_test_8", "DEF-41 : Loop", fields={"List": "Focus"}, kind="PullRequest", number=99),
             fakegh.card("PVTI_test_9", "Draft idea", fields={"List": "Focus"}),
             fakegh.card("PVTI_test_10", f"FEAT-8 {EM} Em dash", fields={"List": "Focus"}, kind="Issue", number=5)]
    fakegh.install(world, pages=two_pages(cards))
    q(world, "sync")
    new(world, "feat-23-csv-export")
    items = qjson(world)["items"]
    assert [i["id"] for i in items if not i["inferred"]] == ["#23", "def-41", "draft-idea", "feat-8"]
    assert items[0]["agent"] == "feat-23-csv-export"                     # `#23` follows a word token


def test_done_marks_a_source_item_merged(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    new(world, "def-127-loop")                                 # auto-links to the card's id
    commit(world, "def-127-loop")
    sha = git(world.wt("def-127-loop"), "rev-parse", "HEAD")
    merge(world, "def-127-loop")
    assert world.session("done", "def-127-loop").returncode == 0
    overlay = json.loads(state_file(world, "queue.json").read_text())["items"]
    assert [(o["key"], o["merged_sha"]) for o in overlay] == [("PVTI_test_1", sha)]
    assert qjson(world)["items"][0]["state"] == "merged"


def test_sync_without_a_source_says_so(world):
    r = q(world, "sync")
    assert (r.returncode, r.stdout) == (0, "no source; the queue's order is its own\n")


# Review of Tasks 9 and 10.

def test_an_auto_linked_card_that_leaves_after_its_merge_stays_while_merged(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    new(world, "def-127-loop")                                 # linked by name only, never `queue link`
    commit(world, "def-127-loop")
    merge(world, "def-127-loop")
    assert qjson(world)["items"][0]["state"] == "merged"
    fakegh.install(world, pages=two_pages(CARDS[1:]))          # the card is moved off the board once it landed
    q(world, "sync")
    items = {i["id"]: i for i in qjson(world)["items"] if not i["inferred"]}
    assert (items["def-127"]["state"], items["def-127"]["hidden"]) == ("merged", False)
    assert "def-127-loop" not in [i["id"] for i in qjson(world)["items"] if i["inferred"]]


def test_done_after_an_auto_linked_card_left_still_marks_it(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    new(world, "def-127-loop")
    qjson(world)                                               # a read while the card is on the board
    commit(world, "def-127-loop")
    sha = git(world.wt("def-127-loop"), "rev-parse", "HEAD")
    merge(world, "def-127-loop")
    fakegh.install(world, pages=two_pages(CARDS[1:]))
    q(world, "sync")
    assert world.session("done", "def-127-loop").returncode == 0
    overlay = json.loads(state_file(world, "queue.json").read_text())["items"]
    assert [(o["key"], o["id"], o["merged_sha"]) for o in overlay] == [("PVTI_test_1", "def-127", sha)]
    assert next(i for i in qjson(world)["items"] if i["id"] == "def-127")["state"] == "merged"


def test_a_card_with_no_readable_content_is_skipped_not_a_failed_read(world):
    source(world)
    redacted = {"id": "PVTI_test_9", "isArchived": False, "content": None, "fieldValues": {"nodes": []}}
    fakegh.install(world, pages=two_pages([*CARDS, redacted]))
    r = q(world, "sync")
    assert (r.returncode, r.stdout) == (0, "source: 3 cards from gh-project acme/7 (1 unreadable card skipped)\n")
    assert ids(world) == ["def-127", "feat-255", "loose-card"]
    broken = {"isArchived": False, "content": {"__typename": "DraftIssue", "title": "No id"}}
    fakegh.install(world, pages=two_pages([*CARDS, broken]))
    assert q(world, "sync").returncode == 1                   # an unknown shape still fails the read


# Phase A whole-branch review.

def test_a_write_never_brings_back_an_expired_departed_card(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    new(world, "def-127-loop")
    commit(world, "def-127-loop")
    merge(world, "def-127-loop")
    assert qjson(world)["items"][0]["state"] == "merged"
    fakegh.install(world, pages=two_pages(CARDS[1:]))
    q(world, "sync")
    qjson(world)
    backdate_seen(world, "PVTI_test_1", "missing_since", 8 * 86400)
    assert ids(world) == ["feat-255", "loose-card"]          # expired
    assert q(world, "link", "feat-255", "zz").returncode == 0
    assert ids(world) == ["feat-255", "loose-card"]          # still gone after a write
    rec = json.loads(state_file(world, "queue-seen.json").read_text())["items"]["PVTI_test_1"]
    assert rec.get("overlay_expired") is True


def test_a_returned_expired_card_can_be_linked_again(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    q(world, "link", "def-127", "a1")
    fakegh.install(world, pages=two_pages(CARDS[1:]))
    q(world, "sync")
    qjson(world)
    backdate_seen(world, "PVTI_test_1", "missing_since", 8 * 86400)
    qjson(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    assert qjson(world)["items"][0]["agent"] is None
    q(world, "link", "def-127", "a2")
    assert qjson(world)["items"][0]["agent"] == "a2"


def test_setup_with_the_same_source_keeps_the_overlay(world):
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    q(world, "after", "feat-255", "def-127")
    q(world, "link", "loose-card", "a9")
    q(world, "done", "def-127")
    before = json.loads(state_file(world, "queue.json").read_text())["items"]
    r = q(world, "setup", "--manual", "--source", "gh-project acme/7 List=Focus")
    assert r.returncode == 0 and "dropped" not in r.stdout
    assert json.loads(state_file(world, "queue.json").read_text())["items"] == before


def departed_done_card(world):
    """def-127 linked and done, then gone from the board. Returns queue.json's items."""
    source(world)
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    q(world, "link", "def-127", "a9")
    q(world, "done", "def-127")
    fakegh.install(world, pages=two_pages(CARDS[1:]))
    q(world, "sync")
    qjson(world)
    return json.loads(state_file(world, "queue.json").read_text())["items"]


@pytest.mark.parametrize("spec", ["gh-project Acme/7 List=Focus", "gh-project acme/7  List=Focus",
                                  "gh-project acme/7 List = Focus"])
def test_setup_with_the_same_board_written_differently_keeps_the_overlay(world, spec):
    before = departed_done_card(world)
    assert any(o["key"] == "PVTI_test_1" for o in before)
    r = q(world, "setup", "--manual", "--source", spec)
    assert r.returncode == 0 and "dropped" not in r.stdout, r.stdout + r.stderr
    assert json.loads(state_file(world, "queue.json").read_text())["items"] == before


def test_setup_with_the_same_board_written_differently_and_gh_failing_only_warns(world):
    before = departed_done_card(world)
    shown = [(i["id"], i["agent"]) for i in qjson(world)["items"]]
    fakegh.install(world)                                                # exits 97
    r = q(world, "setup", "--manual", "--source", "gh-project Acme/7 List=Focus")
    assert r.returncode == 0 and "dropped" not in r.stdout, r.stdout + r.stderr
    assert json.loads(state_file(world, "queue.json").read_text())["items"] == before
    assert [(i["id"], i["agent"]) for i in qjson(world)["items"]] == shown     # the cards still show
    assert q(world, "link", "loose-card", "a8").returncode == 0                # a write before the next refresh
    fakegh.install(world, pages=two_pages(CARDS[1:]))
    assert q(world, "sync").returncode == 0
    qjson(world)
    after = json.loads(state_file(world, "queue.json").read_text())["items"]
    assert [o for o in after if o["key"] == "PVTI_test_1"] == [o for o in before if o["key"] == "PVTI_test_1"]


def test_setup_with_the_same_roadmap_and_its_default_heading_written_out_keeps_the_overlay(world):
    conf(world, "QUEUE_SOURCE=roadmap-file ROADMAP.md\n")
    (world.repo / "ROADMAP.md").write_text("# Roadmap\n\n| ID | Title |\n|---|---|\n| feat-1 | One |\n"
                                           "| feat-2 | Two |\n")
    qjson(world)
    q(world, "link", "feat-1", "a1")
    (world.repo / "ROADMAP.md").write_text("# Roadmap\n\n| ID | Title |\n|---|---|\n| feat-2 | Two |\n")
    qjson(world)
    before = json.loads(state_file(world, "queue.json").read_text())["items"]
    assert before
    r = q(world, "setup", "--manual", "--source", 'roadmap-file ROADMAP.md "Roadmap"')
    assert r.returncode == 0 and "dropped" not in r.stdout, r.stdout + r.stderr
    assert json.loads(state_file(world, "queue.json").read_text())["items"] == before


def test_setup_carries_after_links_over_to_a_source(world):
    conf(world, "")
    (world.repo / ".agent-session" / "config").write_text("DEPLOY_MODE=manual\n")
    q(world, "add", "DEF-127 : Loop")
    q(world, "add", "FEAT-255 : Panel", "--after", "def-127")
    q(world, "add", "Only local", "--id", "local-1")
    q(world, "after", "def-127", "local-1")
    fakegh.install(world, pages=two_pages(CARDS))
    r = q(world, "setup", "--manual", "--source", "gh-project acme/7 List=Focus")
    assert r.returncode == 0 and "dropped local item 'local-1' (no matching card)\n" in r.stdout
    items = {i["id"]: i for i in qjson(world)["items"] if not i["inferred"]}
    assert (items["feat-255"]["after"], items["def-127"]["after"]) == (["def-127"], [])   # local-1 isn't a card


def test_json_cached_is_false_before_the_first_read(world):
    """Final review, finding 2: a gh-project source with no cache yet has no real items."""
    source(world)
    env = no_gh_env(world)
    assert qjson(world, env=env)["source"]["cached"] is False
    fakegh.install(world, pages=two_pages(CARDS))
    q(world, "sync")
    assert qjson(world)["source"]["cached"] is True
