"""The `roadmap-file` queue source: a Markdown table in the main checkout, read fresh on every call (no cache, no
refresh, never stale). Through the real launcher, against a private Rex server only."""
import json

from tests.queuehelp import conf, q, qjson, setup_done, state_file  # noqa: F401  (autouse fixture)
from tests.test_outcomes import git, new
from tests.test_queue_state import commit, merge

EXAMPLE = """# Roadmap

| ID      | Title               | Status    | Epic | After   | Description               |
|---------|---------------------|-----------|------|---------|---------------------------|
| feat-23 | CSV export          |           | csv  |         | Export the report as CSV. |
| def-41  | Login redirect loop |           |      |         | See docs/def-41.md.       |
| feat-19 | Bulk import         | done      | csv  |         | Waiting on the release.   |
| feat-27 | Dark mode           |           | ui   | feat-23 | Needs the new tokens.     |

## Done

| ID      | Title       | Status          | Done in |
|---------|-------------|-----------------|---------|
| feat-12 | Saved views | done 2026-12-01 | #312    |
"""

ROW_23 = "| feat-23 | CSV export          |           | csv  |         | Export the report as CSV. |\n"
ROW_41 = "| def-41  | Login redirect loop |           |      |         | See docs/def-41.md.       |\n"
EXAMPLE_WITH_DEF_41_FIRST = EXAMPLE.replace(ROW_23 + ROW_41, ROW_41 + ROW_23)
EXAMPLE_WITH_FEAT_23_IN_DONE = EXAMPLE.replace(ROW_23, "").replace(
    "| feat-12 | Saved views | done 2026-12-01 | #312    |\n",
    "| feat-12 | Saved views | done 2026-12-01 | #312    |\n| feat-23 | CSV export | done 2026-12-07 | #9 |\n")


def roadmap(world, text):
    (world.repo / "ROADMAP.md").write_text(text)
    conf(world, "QUEUE_SOURCE=roadmap-file ROADMAP.md\n")


def listed(world):
    return [i["id"] for i in qjson(world)["items"] if not i["inferred"]]


def test_the_table_is_the_queue_in_file_order(world):
    roadmap(world, EXAMPLE)
    data = qjson(world)
    assert [(i["order"], i["id"], i["state"]) for i in data["items"] if not i["inferred"]] == [
        (1, "feat-23", "next"), (2, "def-41", "queued"), (3, "feat-19", "finished"), (4, "feat-27", "waiting")]
    assert data["source"]["type"] == "roadmap-file" and data["source"]["name"] == "ROADMAP.md"
    assert (data["source"]["file"], data["source"]["heading"], data["source"]["error"]) == ("ROADMAP.md", "Roadmap", None)
    assert data["source"]["stale"] is False and data["epics"] == {"csv": False, "ui": False}
    assert isinstance(data["source"]["fetched_at"], int) and data["source"]["age"] >= 0
    assert not state_file(world, "queue-source.json").exists()       # no cache for a local file
    assert q(world).stdout.splitlines()[0].startswith("source: ROADMAP.md, edited ")
    assert "3  feat-19  Bulk import  -  finished" in q(world).stdout


def test_every_read_sees_the_file_as_it_is_now(world):
    roadmap(world, "# Roadmap\n| ID | Title | Status |\n|---|---|---|\n| a-1 | A |  |\n")
    assert qjson(world)["items"][0]["finished"] is False
    roadmap(world, "# Roadmap\n| ID | Title | Status |\n|---|---|---|\n| a-1 | A | Done. |\n")
    assert qjson(world)["items"][0]["finished"] is True


def test_an_edit_on_an_agent_branch_does_not_count(world):
    roadmap(world, EXAMPLE)
    new(world, "a1")
    (world.wt("a1") / "ROADMAP.md").write_text("# Roadmap\n| ID | Title |\n|---|---|\n| z-1 | Z |\n")
    r = q(world, "--json", env=None)
    assert json.loads(r.stdout)["items"][0]["id"] == "feat-23"
    assert json.loads(world.session("queue", "--json", cwd=world.wt("a1")).stdout)["items"][0]["id"] == "feat-23"


def test_order_commands_refuse_and_link_survives_a_move(world):
    roadmap(world, EXAMPLE)
    for args in (("add", "X"), ("order", "def-41", "1"), ("rm", "def-41"), ("after", "def-41", "feat-23")):
        r = q(world, *args)
        assert (r.returncode, r.stderr) == (
            1, "agent-session: this repo's order comes from ROADMAP.md; change it there\n")
    r = q(world, "done", "def-41")
    assert (r.returncode, r.stderr) == (1, "agent-session: mark it done in ROADMAP.md\n")
    assert q(world, "link", "def-41", "a1").returncode == 0
    roadmap(world, EXAMPLE_WITH_DEF_41_FIRST)                           # the row moved up
    first = qjson(world)["items"][0]
    assert (first["id"], first["order"], first["agent"]) == ("def-41", 1, "a1")
    overlay = json.loads(state_file(world, "queue.json").read_text())["items"]
    assert [(o["key"], o["agent"], o["after"]) for o in overlay] == [("def-41", "a1", [])]


def test_apply_of_an_order_suggestion_only_says_where(world):
    roadmap(world, EXAMPLE)
    q(world, "suggest", "order", "feat-27", "1")
    assert q(world, "apply", "s1").stdout == "move feat-27 in ROADMAP.md\n"
    assert listed(world)[0] == "feat-23"


def test_a_merged_open_row_says_mark_it_done(world):
    roadmap(world, EXAMPLE)
    new(world, "feat-23-csv")
    commit(world, "feat-23-csv")
    merge(world, "feat-23-csv")
    item = qjson(world)["items"][0]
    assert (item["state"], item["finished"]) == ("merged", False)
    assert "feat-23 merged; mark it done in ROADMAP.md" in q(world).stdout


def test_done_marks_a_roadmap_row_merged(world):
    roadmap(world, EXAMPLE)
    new(world, "feat-23-csv")
    commit(world, "feat-23-csv")
    sha = git(world.wt("feat-23-csv"), "rev-parse", "HEAD")
    merge(world, "feat-23-csv")
    assert world.session("done", "feat-23-csv").returncode == 0
    overlay = json.loads(state_file(world, "queue.json").read_text())["items"]
    assert [(o["key"], o["merged_sha"]) for o in overlay] == [("feat-23", sha)]
    assert qjson(world)["items"][0]["state"] == "merged"


def test_problems_are_one_line_and_never_fail_the_read(world):
    conf(world, "QUEUE_SOURCE=roadmap-file ROADMAP.md\n")
    assert qjson(world)["source"]["error"] == "file not found"
    (world.repo / "ROADMAP.md").write_text("# Notes\n")
    assert qjson(world)["source"]["error"] == 'no "Roadmap" heading'
    assert q(world).stdout.splitlines()[0] == 'source: ROADMAP.md, no "Roadmap" heading (agent-session queue setup)'


def test_a_broken_file_never_starts_an_overlay_clock(world):
    roadmap(world, EXAMPLE)
    q(world, "link", "def-41", "a1")
    (world.repo / "ROADMAP.md").write_text("# Notes\n")
    qjson(world)
    seen = json.loads(state_file(world, "queue-seen.json").read_text())["items"]
    assert "missing_since" not in seen.get("def-41", {})


def test_skipped_rows_are_named(world):
    roadmap(world, "# Roadmap\n| ID | Title |\n|---|---|\n|  | No id |\n| a-1 | A |\n")
    assert qjson(world)["source"]["warnings"] == [{"line": 4, "reason": "no ID"}]
    assert "ROADMAP.md:4: skipped (no ID)" in q(world).stdout


def test_a_row_moved_to_the_done_table_leaves_the_list(world):
    roadmap(world, EXAMPLE)
    new(world, "feat-23-csv")
    commit(world, "feat-23-csv")
    merge(world, "feat-23-csv")
    roadmap(world, EXAMPLE_WITH_FEAT_23_IN_DONE)
    assert "feat-23" not in listed(world)
    assert "mark it done" not in q(world).stdout


def test_an_after_id_not_in_the_table_is_dropped(world):
    roadmap(world, "# Roadmap\n| ID | Title | After |\n|---|---|---|\n| a-1 | A | zz-9 |\n")
    item = qjson(world)["items"][0]
    assert (item["after"], item["state"]) == ([], "next")


def test_row_fields_reach_the_json(world):
    roadmap(world, "# Roadmap\n| ID | Title | Status | Done in | Description |\n|---|---|---|---|---|\n"
                   "| a-1 | A | done 2026-12-01 | #312 | Export it. |\n")
    i = qjson(world)["items"][0]
    assert (i["finished"], i["done_in"], i["description"]) == (True, "#312", "Export it.")


def test_sync_with_a_roadmap_is_a_no_op_that_writes_nothing(world):
    roadmap(world, EXAMPLE)
    r = q(world, "sync")
    assert (r.returncode, r.stdout, r.stderr) == (
        0, "source: ROADMAP.md is read fresh on every call; nothing to sync\n", "")
    assert not (world.state / "agent-session" / "proj").exists()


def test_a_write_with_an_unreadable_roadmap_points_at_setup(world):
    conf(world, "QUEUE_SOURCE=roadmap-file ROADMAP.md\n")
    r = q(world, "link", "feat-23", "a1")
    assert (r.returncode, r.stderr) == (
        1, "agent-session: source: ROADMAP.md, file not found (agent-session queue setup)\n")


def test_json_says_whether_the_sources_rows_were_read(world):
    """Final review, finding 2: `source.cached` is true only when the source's items are real (a field added to
    version 1), so a reader can tell "no rows" from "couldn't read the rows"."""
    roadmap(world, EXAMPLE)
    src = qjson(world)["source"]
    assert src["cached"] is True and src["error"] is None
    (world.repo / "ROADMAP.md").write_text(EXAMPLE.replace("# Roadmap", "# Plans"))
    src = qjson(world)["source"]
    assert src["cached"] is False and src["error"] == 'no "Roadmap" heading'


def test_no_source_has_no_cached_field_to_read(world):
    assert qjson(world)["source"] is None
