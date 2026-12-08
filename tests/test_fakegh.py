"""The fake `gh` every test sees (tests/rexserver.py's `fakes` fixture) and the answering one tests/fakegh.py
installs. No test may reach the real GitHub. The fixtures' shapes are UNVERIFIED (tests/fixtures/gh/README.md)."""
import json
import shutil
import time
from pathlib import Path

from tests import fakegh
from tests.test_outcomes import run

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "gh"


def items_of(response):
    return response["data"]["user"]["projectV2"]["items"]


def test_no_test_can_reach_the_real_gh(world):
    assert shutil.which("gh", path=world.env["PATH"]) == str(world.fakes.dir / "gh")


def test_default_fake_gh_refuses_and_records(world):
    r = run(["gh", "pr", "list"], world.repo, world.env)
    assert r.returncode == 97 and "fake gh: unexpected call" in r.stderr
    assert fakegh.calls(world) == [["pr", "list"]]


def test_fake_gh_pages_follow_the_cursor(world):
    fakegh.install(world, pages=[fakegh.page([fakegh.card("PVTI_test_1", "A")], has_next=True, cursor="c1"),
                                 fakegh.page([fakegh.card("PVTI_test_2", "B")])])
    one = json.loads(run(["gh", "api", "graphql", "-f", "query=q"], world.repo, world.env).stdout)
    two = json.loads(run(["gh", "api", "graphql", "-f", "query=q", "-f", "c=c1"], world.repo, world.env).stdout)
    real = json.loads((FIXTURES / "project-page-1.json").read_text())
    assert set(items_of(one)) == set(items_of(real))
    assert set(items_of(one)["nodes"][0]) == set(items_of(real)["nodes"][0])
    assert items_of(two)["pageInfo"]["hasNextPage"] is False
    assert items_of(two)["nodes"][0]["content"]["title"] == "B"


def test_fixture_pages_parse_as_fake_pages():
    for name in ("project-page-1.json", "project-page-2.json"):
        nodes = items_of(json.loads((FIXTURES / name).read_text()))["nodes"]
        assert all({"id", "isArchived", "content", "fieldValues"} <= set(n) for n in nodes)


def test_fixture_pages_chain_by_cursor():
    one = items_of(json.loads((FIXTURES / "project-page-1.json").read_text()))
    two = items_of(json.loads((FIXTURES / "project-page-2.json").read_text()))
    assert one["pageInfo"]["hasNextPage"] is True and two["pageInfo"]["hasNextPage"] is False
    assert one["pageInfo"]["endCursor"]


def test_fake_card_matches_the_fixture_shape():
    real = items_of(json.loads((FIXTURES / "project-page-1.json").read_text()))["nodes"]
    issue = next(n for n in real if n["content"]["__typename"] == "Issue")
    fake = fakegh.card("PVTI_test_9", "T", fields={"List": "Focus"}, kind="Issue", number=23)
    assert set(fake["content"]) == set(issue["content"])
    real_select = next(v for n in real for v in n["fieldValues"]["nodes"]
                       if v["__typename"] == "ProjectV2ItemFieldSingleSelectValue")
    assert set(fake["fieldValues"]["nodes"][0]) == set(real_select)


def test_fixtures_carry_what_the_real_samples_showed():
    """Sampled 2026-12-08: every card's title also comes back as a `Title` text value, the values' order varies
    from card to card, and real titles read `KEY-n — Title`."""
    nodes = [n for f in ("project-page-1.json", "project-page-2.json")
             for n in items_of(json.loads((FIXTURES / f).read_text()))["nodes"]]
    fake = fakegh.card("PVTI_test_9", "FEAT-23 \u2014 T", fields={"List": "Focus"})
    for n in [*nodes, fake]:
        titles = [v for v in n["fieldValues"]["nodes"] if v["field"]["name"] == "Title"]
        assert [(t["__typename"], t["text"]) for t in titles] == [("ProjectV2ItemFieldTextValue", n["content"]["title"])]
    names = [[v["field"]["name"] for v in n["fieldValues"]["nodes"]] for n in nodes]
    assert any("Status" in x and x.index("Status") < x.index("List") for x in names)
    assert any("Status" in x and x.index("Status") > x.index("List") for x in names)
    assert sum(" \u2014 " in n["content"]["title"] for n in nodes) >= 2


def test_fake_pr_matches_the_fixture_shape():
    real = json.loads((FIXTURES / "pr-list.json").read_text())
    assert all(set(fakegh.pr(1, "OPEN", "0" * 40)) == set(p) for p in real)
    assert set(fakegh.PR_FIELDS.split(",")) == set(real[0])


def test_fail_page_counts_from_zero(world):
    fakegh.install(world, pages=[fakegh.page([], has_next=True, cursor="c1"), fakegh.page([])], fail_page=1)
    assert run(["gh", "api", "graphql", "-f", "query=q"], world.repo, world.env).returncode == 0
    assert run(["gh", "api", "graphql", "-f", "query=q", "-f", "c=c1"], world.repo, world.env).returncode == 1
    fakegh.install(world, pages=[fakegh.page([])], fail_page=0)
    assert run(["gh", "api", "graphql", "-f", "query=q"], world.repo, world.env).returncode == 1


def test_auth_status_exit_code(world):
    fakegh.install(world)
    assert run(["gh", "auth", "status"], world.repo, world.env).returncode == 0
    fakegh.install(world, auth=1)
    assert run(["gh", "auth", "status"], world.repo, world.env).returncode == 1


def test_pr_list_answers_by_head_branch(world):
    fakegh.install(world, prs={"agent/a1": [fakegh.pr(7, "MERGED", "1" * 40)]})
    r = run(["gh", "pr", "list", "--head", "agent/a1", "--state", "all", "--json", fakegh.PR_FIELDS],
            world.repo, world.env)
    got = json.loads(r.stdout)
    assert (r.returncode, got[0]["number"], got[0]["headRefName"]) == (0, 7, "agent/a1")
    assert json.loads(run(["gh", "pr", "list", "--head", "agent/zz"], world.repo, world.env).stdout) == []


def test_installed_fake_still_refuses_other_calls_and_logs_all(world):
    fakegh.install(world)
    r = run(["gh", "repo", "view"], world.repo, world.env)
    assert r.returncode == 97 and "fake gh: unexpected call" in r.stderr
    run(["gh", "auth", "status"], world.repo, world.env)
    assert fakegh.calls(world) == [["repo", "view"], ["auth", "status"]]


def test_delay_sleeps_before_answering(world):
    fakegh.install(world, delay=1.0)
    t = time.monotonic()
    assert run(["gh", "auth", "status"], world.repo, world.env).returncode == 0
    assert time.monotonic() - t >= 1.0
