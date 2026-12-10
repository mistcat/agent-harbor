"""PR lookups (`MERGE_CHECK=gh`) and the metadata providers (`QUEUE_META=project:... pr`), through the fake `gh`
only. Sampled 2026-12-08: `reviewDecision` is "" with no review, `statusCheckRollup` is [] with no checks,
`state` is an uppercase enum. Check-run entries and open PRs are assumed (tests/fixtures/gh/README.md)."""
import json
from pathlib import Path

from tests import fakegh
from tests.queuehelp import conf, q, qjson, refresh_settled, setup_done, state_file  # noqa: F401  (autouse fixture)
from tests.test_outcomes import git, new
from tests.test_queue_source import CARDS, source, two_pages
from tests.test_queue_state import commit, merge

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "gh"
PASSING = json.loads((FIXTURES / "pr-list.json").read_text())[0]["statusCheckRollup"]
FAILING = json.loads((FIXTURES / "pr-list.json").read_text())[1]["statusCheckRollup"]
CARDS_WITH_KIND = [fakegh.card("PVTI_test_1", "DEF-127 : Loop", fields={"List": "Focus", "Kind": "Defect"}),
                   *[fakegh.card(c["id"], c["content"]["title"],
                                 fields={**{v["field"]["name"]: v["name"] for v in c["fieldValues"]["nodes"]
                                            if v["__typename"] == "ProjectV2ItemFieldSingleSelectValue"},
                                         "Kind": "Feature"},
                                 archived=c["isArchived"]) for c in CARDS[1:]]]


def squash_onto_origin(world, name):
    """One commit off origin/trunk holding agent/<name>'s tree, pushed as origin's trunk (moving the local
    origin/trunk ref without a fetch). Returns its SHA."""
    tree = git(world.repo, "rev-parse", f"agent/{name}^{{tree}}")
    parent = git(world.repo, "rev-parse", "origin/trunk")
    sha = git(world.repo, "commit-tree", tree, "-p", parent, "-m", "squash")
    git(world.repo, "push", "-q", "origin", f"{sha}:refs/heads/trunk")
    assert git(world.repo, "rev-parse", "origin/trunk") == sha
    return sha


def pr_calls(world, branch=None):
    return [c for c in fakegh.calls(world) if c[:2] == ["pr", "list"] and (branch is None or branch in c)]


def backdate_pr(world, branch, seconds):
    f = state_file(world, "queue-meta.json")
    data = json.loads(f.read_text())
    data["pr"][branch]["fetched_at"] -= seconds
    f.write_text(json.dumps(data))


def test_squash_merged_branch_shows_merged(world):
    conf(world, "MERGE_TARGET=origin\nMERGE_CHECK=gh\nDEPLOY_REF=origin/trunk\n")
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    qjson(world)
    refresh_settled(world)                                    # the refresh that read started, with the refusing gh
    tip = git(world.wt("a1"), "rev-parse", "HEAD")
    squash = squash_onto_origin(world, "a1")
    fakegh.install(world, prs={"agent/a1": [fakegh.pr(414, "MERGED", tip, mergeCommit={"oid": squash})]})
    r = q(world, "sync")
    assert (r.returncode, r.stdout, r.stderr) == (0, "pr: 1 branches checked\n", "")
    item = qjson(world)["items"][0]
    assert (item["state"], item["meta"]["pr"]["number"]) == ("deployed", 414)
    call = pr_calls(world)[0]
    assert call[call.index("--head") + 1] == "agent/a1" and "--json" in call and fakegh.PR_FIELDS in call


def test_old_merged_pr_for_reused_branch_is_ignored(world):
    conf(world, "MERGE_CHECK=gh\n")
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    qjson(world)
    refresh_settled(world)
    fakegh.install(world, prs={"agent/a1": [fakegh.pr(7, "MERGED", "0" * 40)]})
    q(world, "sync")
    assert qjson(world)["items"][0]["merged"] is False


def test_merged_pr_is_final_while_its_head_is_the_tip_and_open_ones_recheck_every_five_minutes(world):
    conf(world, "MERGE_CHECK=gh\n")
    new(world, "a1")
    new(world, "a2")
    q(world, "add", "One", "--agent", "a1")
    q(world, "add", "Two", "--agent", "a2")
    commit(world, "a1")
    commit(world, "a2")
    qjson(world)
    refresh_settled(world)
    (world.fakes.dir / "gh.log").unlink(missing_ok=True)      # count only the calls the syncs make
    tip = git(world.wt("a1"), "rev-parse", "HEAD")
    fakegh.install(world, prs={"agent/a1": [fakegh.pr(1, "MERGED", tip)],
                               "agent/a2": [fakegh.pr(2, "OPEN", "0" * 40)]})
    assert q(world, "sync").stdout == "pr: 2 branches checked\n"
    for _ in range(3):
        q(world, "sync")
    assert (len(pr_calls(world, "agent/a1")), len(pr_calls(world, "agent/a2"))) == (1, 1)
    backdate_pr(world, "agent/a1", 301)
    backdate_pr(world, "agent/a2", 301)
    assert q(world, "sync").stdout == "pr: 1 branches checked\n"   # a1's merged PR has its tip: final
    assert (len(pr_calls(world, "agent/a1")), len(pr_calls(world, "agent/a2"))) == (1, 2)


def test_a_merged_pr_with_another_head_is_rechecked_hourly_until_the_tip_moves(world):
    conf(world, "MERGE_CHECK=gh\n")
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    qjson(world)
    refresh_settled(world)
    (world.fakes.dir / "gh.log").unlink(missing_ok=True)
    fakegh.install(world, prs={"agent/a1": [fakegh.pr(7, "MERGED", "9" * 40)]})
    assert q(world, "sync").stdout == "pr: 1 branches checked\n"
    for _ in range(3):
        backdate_pr(world, "agent/a1", 301)
        assert q(world, "sync").stdout == "pr: 0 branches checked\n"
    assert len(pr_calls(world, "agent/a1")) == 1
    backdate_pr(world, "agent/a1", 3600)                       # past the hour: checked again
    assert q(world, "sync").stdout == "pr: 1 branches checked\n"
    assert q(world, "sync").stdout == "pr: 0 branches checked\n"
    commit(world, "a1")                                        # the tip moves to new work: the 300 s rule again
    backdate_pr(world, "agent/a1", 301)
    assert q(world, "sync").stdout == "pr: 1 branches checked\n"
    assert len(pr_calls(world, "agent/a1")) == 3


def test_a_reused_branch_gets_its_new_pr_looked_up(world):
    conf(world, "MERGE_TARGET=origin\nMERGE_CHECK=gh\n")
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    qjson(world)
    refresh_settled(world)
    fakegh.install(world, prs={"agent/a1": [fakegh.pr(7, "MERGED", "0" * 40)]})   # an old PR for the branch name
    q(world, "sync")
    assert qjson(world)["items"][0]["merged"] is False
    tip = git(world.wt("a1"), "rev-parse", "HEAD")
    squash = squash_onto_origin(world, "a1")
    fakegh.install(world, prs={"agent/a1": [fakegh.pr(7, "MERGED", "0" * 40),
                                            fakegh.pr(8, "MERGED", tip, mergeCommit={"oid": squash})]})
    backdate_pr(world, "agent/a1", 3601)   # an old merged PR, the tip unchanged: the hourly recheck
    assert q(world, "sync").stdout == "pr: 1 branches checked\n"
    item = qjson(world)["items"][0]
    assert (item["merged"], item["meta"]["pr"]["number"]) == (True, 8)   # the PR whose head is the tip wins


def test_a_closed_pr_then_a_new_open_one_is_seen(world):
    conf(world, "QUEUE_META=pr\n")
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    qjson(world)
    refresh_settled(world)
    tip = git(world.wt("a1"), "rev-parse", "HEAD")
    fakegh.install(world, prs={"agent/a1": [fakegh.pr(7, "CLOSED", tip)]})     # real gh always sends the head
    q(world, "sync")
    fakegh.install(world, prs={"agent/a1": [fakegh.pr(7, "CLOSED", tip), fakegh.pr(9, "OPEN", tip)]})
    backdate_pr(world, "agent/a1", 3600)                       # a closed PR, the tip unchanged: the hourly recheck
    assert q(world, "sync").stdout == "pr: 1 branches checked\n"
    assert qjson(world)["items"][0]["meta"]["pr"]["number"] == 9


def test_a_closed_pr_at_the_tip_is_never_final_so_its_merge_after_a_reopen_is_seen(world):
    conf(world, "MERGE_TARGET=origin\nMERGE_CHECK=gh\n")
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    qjson(world)
    refresh_settled(world)
    tip = git(world.wt("a1"), "rev-parse", "HEAD")
    fakegh.install(world, prs={"agent/a1": [fakegh.pr(7, "CLOSED", tip)]})
    q(world, "sync")
    squash = squash_onto_origin(world, "a1")
    fakegh.install(world, prs={"agent/a1": [fakegh.pr(7, "MERGED", tip, mergeCommit={"oid": squash})]})
    backdate_pr(world, "agent/a1", 3600)                       # a closed PR, the tip unchanged: the hourly recheck
    assert q(world, "sync").stdout == "pr: 1 branches checked\n"
    item = qjson(world)["items"][0]
    assert (item["merged"], item["meta"]["pr"]["state"]) == (True, "merged")


def test_a_closed_pr_at_the_tip_is_rechecked_hourly_until_the_tip_moves(world):
    conf(world, "QUEUE_META=pr\n")
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    qjson(world)
    refresh_settled(world)
    (world.fakes.dir / "gh.log").unlink(missing_ok=True)
    tip = git(world.wt("a1"), "rev-parse", "HEAD")
    fakegh.install(world, prs={"agent/a1": [fakegh.pr(7, "CLOSED", tip)]})
    assert q(world, "sync").stdout == "pr: 1 branches checked\n"
    for _ in range(3):
        backdate_pr(world, "agent/a1", 301)                    # 301 s, then 602, then 903: not yet the hour
        assert q(world, "sync").stdout == "pr: 0 branches checked\n"
    assert len(pr_calls(world, "agent/a1")) == 1
    backdate_pr(world, "agent/a1", 3600)                       # past the hour: checked again
    assert q(world, "sync").stdout == "pr: 1 branches checked\n"
    assert q(world, "sync").stdout == "pr: 0 branches checked\n"
    commit(world, "a1")                                        # the tip moves: the 300 s rule again
    backdate_pr(world, "agent/a1", 301)
    assert q(world, "sync").stdout == "pr: 1 branches checked\n"
    assert len(pr_calls(world, "agent/a1")) == 3
    backdate_pr(world, "agent/a1", 301)                        # closed off the tip (rework, a new PR due): 300 s
    assert q(world, "sync").stdout == "pr: 1 branches checked\n"
    assert len(pr_calls(world, "agent/a1")) == 4


def test_on_a_reused_branch_an_open_pr_beats_an_old_merged_one(world):
    conf(world, "QUEUE_META=pr\n")
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    qjson(world)
    refresh_settled(world)
    pushed = git(world.wt("a1"), "rev-parse", "HEAD")
    commit(world, "a1", "more")                               # local work since the push: no PR has the tip
    fakegh.install(world, prs={"agent/a1": [fakegh.pr(7, "MERGED", "9" * 40), fakegh.pr(8, "OPEN", pushed)]})
    q(world, "sync")
    assert qjson(world)["items"][0]["meta"]["pr"]["number"] == 8
    tip = git(world.wt("a1"), "rev-parse", "HEAD")             # both at the tip: still the open one
    fakegh.install(world, prs={"agent/a1": [fakegh.pr(8, "OPEN", tip), fakegh.pr(9, "MERGED", tip)]})
    backdate_pr(world, "agent/a1", 301)
    q(world, "sync")
    pr = qjson(world)["items"][0]["meta"]["pr"]
    assert (pr["number"], pr["state"]) == (8, "open")


def test_a_branch_agent_after_done_still_gets_its_pr_looked_up(world):
    conf(world, "MERGE_TARGET=origin\nMERGE_CHECK=gh\n")
    git(world.repo, "branch", "topic")
    new(world, "a1", "--branch", "topic")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    qjson(world)
    refresh_settled(world)
    tip = git(world.wt("a1"), "rev-parse", "HEAD")
    fakegh.install(world, prs={"topic": [fakegh.pr(5, "OPEN", tip)]})
    assert q(world, "sync").stdout == "pr: 1 branches checked\n"
    git(world.repo, "push", "-q", "origin", "topic")
    assert world.session("done", "a1", "--force").returncode == 0
    tree = git(world.repo, "rev-parse", "topic^{tree}")
    squash = git(world.repo, "commit-tree", tree, "-p", git(world.repo, "rev-parse", "origin/trunk"), "-m", "squash")
    git(world.repo, "push", "-q", "origin", f"{squash}:refs/heads/trunk")
    fakegh.install(world, prs={"topic": [fakegh.pr(5, "MERGED", tip, mergeCommit={"oid": squash})]})
    backdate_pr(world, "topic", 301)
    assert q(world, "sync").stdout == "pr: 1 branches checked\n"
    item = qjson(world)["items"][0]
    assert (item["merged"], item["branch"], item["meta"]["pr"]["state"]) == (True, "topic", "merged")


def test_with_a_roadmap_source_reads_are_throttled_and_show_provider_errors(world):
    conf(world, "QUEUE_SOURCE=roadmap-file ROADMAP.md\nMERGE_CHECK=gh\n")
    (world.repo / "ROADMAP.md").write_text("# Roadmap\n\n| ID | Title |\n|---|---|\n| feat-1 | One |\n")
    new(world, "feat-1-x")
    commit(world, "feat-1-x")
    qjson(world)                                               # starts a refresh (the default fake gh fails)
    refresh_settled(world)
    first = json.loads(state_file(world, "queue-refresh.json").read_text())["attempted_at"]
    data = qjson(world)                                        # within 60 s: no second refresh
    refresh_settled(world)
    assert json.loads(state_file(world, "queue-refresh.json").read_text())["attempted_at"] == first
    assert data["providers"][0]["name"] == "pr" and data["providers"][0]["error"]


def test_an_unstarted_item_costs_no_gh_call(world):
    conf(world, "MERGE_CHECK=gh\n")
    q(world, "add", "One", "--agent", "a1")                    # no worktree, no branch, no recorded tip
    q(world, "add", "DEF-5 : Two")
    fakegh.install(world, prs={})
    assert q(world, "sync").stdout == "pr: 0 branches checked\n"
    assert pr_calls(world) == []


def test_gh_signed_out_falls_back_to_ancestry_silently(world):
    conf(world, "MERGE_CHECK=gh\n")
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    merge(world, "a1")
    r = q(world)                                              # the default fake gh exits 97
    assert r.returncode == 0 and r.stderr == "" and "merged" in r.stdout


def test_meta_tags_in_list_and_json(world):
    source(world, extra="QUEUE_META=project:Kind,Status pr\n")
    fakegh.install(world, pages=two_pages(CARDS_WITH_KIND), prs={"agent/def-127": [fakegh.pr(
        42, "OPEN", None, reviewDecision="APPROVED", statusCheckRollup=PASSING)]})
    new(world, "def-127")
    r = q(world, "sync")
    assert (r.returncode, r.stdout) == (0, "source: 3 cards from gh-project acme/7\npr: 1 branches checked\n")
    item = qjson(world)["items"][0]
    assert item["meta"] == {"project": {"Kind": "Defect", "Status": None},
                            "pr": {"number": 42, "state": "open", "review": "approved", "checks": "passing"}}
    assert q(world).stdout.splitlines()[1].startswith(
        "1  def-127  DEF-127 : Loop [Defect] PR #42 checks passing, approved  def-127  ")   # the state word is Rex's
    assert item["state"] == "open"
    assert len(pr_calls(world)) == 1                          # one call serves both
    providers = qjson(world)["providers"]
    assert [(p["name"], p["error"]) for p in providers] == [("project", None), ("pr", None)]
    assert all(isinstance(p["fetched_at"], int) for p in providers)


def test_pr_shapes_map_to_words(world):
    conf(world, "QUEUE_META=pr\n")
    for name in ("a1", "a2", "a3"):
        new(world, name)
        q(world, "add", name.upper(), "--agent", name)
    fakegh.install(world, prs={
        "agent/a1": [fakegh.pr(3, "OPEN", None, isDraft=True, statusCheckRollup=[
            {"__typename": "CheckRun", "name": "t", "status": "IN_PROGRESS", "conclusion": None}])],
        "agent/a2": [fakegh.pr(4, "CLOSED", None, reviewDecision="CHANGES_REQUESTED", statusCheckRollup=FAILING),
                     fakegh.pr(9, "MERGED", None), fakegh.pr(5, "OPEN", None)],      # an open one wins
        "agent/a3": [fakegh.pr(6, "CLOSED", None), fakegh.pr(8, "CLOSED", None,
                                                             reviewDecision="CHANGES_REQUESTED",
                                                             statusCheckRollup=FAILING)]})   # else the newest
    q(world, "sync")
    pr = [i["meta"]["pr"] for i in qjson(world)["items"]]
    assert pr == [{"number": 3, "state": "draft", "review": None, "checks": "pending"},
                  {"number": 5, "state": "open", "review": None, "checks": None},
                  {"number": 8, "state": "closed", "review": "changes requested", "checks": "failing"}]
    assert "A1 PR #3 draft checks pending  a1" in q(world).stdout
    assert qjson(world)["items"][0]["meta"]["project"] is None


def test_meta_project_without_a_source_matches_by_id(world):
    conf(world, "QUEUE_META=project:Kind\nQUEUE_META_PROJECT=acme/7\n")
    q(world, "add", "DEF-127 : Loop")
    q(world, "add", "No card here", "--id", "other")
    fakegh.install(world, pages=two_pages(CARDS_WITH_KIND))
    assert q(world, "sync").stdout == "project: 4 cards\n"
    items = qjson(world)["items"]
    assert items[0]["meta"]["project"] == {"Kind": "Defect"}
    assert items[1]["meta"]["project"] is None
    assert "[Defect]" in q(world).stdout


def test_a_failing_provider_adds_nothing_and_says_so_only_in_sync(world):
    conf(world, "QUEUE_META=pr\n")
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")                    # the default fake gh: every call exits 97
    r = q(world)
    assert r.returncode == 0 and r.stderr == "" and "PR #" not in r.stdout
    r = q(world, "sync")
    assert r.returncode == 1 and r.stderr.startswith("agent-session: pr: ")
    providers = qjson(world)["providers"]
    assert providers[0]["name"] == "pr" and providers[0]["error"]
    assert qjson(world)["items"][0]["meta"]["pr"] is None
