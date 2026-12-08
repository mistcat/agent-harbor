"""The fleet queue's live state: merged, deployed and stacking from git, open agents from Rex, and the inferred rows
for agents linked to nothing. Through the real launcher, against a private Rex server only."""
import base64
import json
import os
import sys
import time

from tests.queuehelp import conf, q, qjson, setup_done, state_file  # noqa: F401  (autouse fixture)
from tests.test_outcomes import controller, git, new
from tests.test_ships import BLOCKED_CLAUDE, QUESTION, snapshot, wait_status


def commit(world, name, word="work"):
    wt = world.wt(name)
    (wt / f"{word}.txt").write_text(f"{word} {time.time()}\n")
    git(wt, "add", ".")
    git(wt, "commit", "-qm", word)


def merge(world, name):
    git(world.repo, "merge", "-q", "--ff-only", f"agent/{name}")


def stack(world, name, on):
    git(world.wt(name), "reset", "-q", "--hard", f"agent/{on}")
    commit(world, name, f"{name}-on-{on}")


def test_fresh_branch_is_not_merged(world):
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    item = qjson(world)["items"][0]
    assert (item["state"], item["merged"], item["open"]) == ("open", False, True)


def test_merged_follows_the_local_base(world):
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    assert qjson(world)["items"][0]["merged"] is False
    merge(world, "a1")
    item = qjson(world)["items"][0]
    assert (item["state"], item["merged"]) == ("merged", True) and item["merged_at"]


def test_merged_follows_origin_with_merge_target_origin(world):
    conf(world, "MERGE_TARGET=origin\n")
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    merge(world, "a1")
    assert qjson(world)["items"][0]["merged"] is False      # only the local base has it
    git(world.repo, "push", "-q", "origin", "trunk")
    assert qjson(world)["items"][0]["merged"] is True


def test_merged_survives_the_branch_being_deleted(world):
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    qjson(world)
    merge(world, "a1")
    git(world.repo, "worktree", "remove", "--force", str(world.wt("a1")))
    git(world.repo, "branch", "-D", "agent/a1")
    assert qjson(world)["items"][0]["state"] == "merged"     # from the recorded tip


def test_a_deleted_branch_that_never_moved_is_not_merged(world):
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    qjson(world)                                             # records the tip, which is trunk's
    git(world.repo, "worktree", "remove", "--force", str(world.wt("a1")))
    git(world.repo, "branch", "-D", "agent/a1")
    assert qjson(world)["items"][0]["merged"] is False


def test_deployed_by_ref_or_tag(world):
    conf(world, "DEPLOY_REF=production\n")
    git(world.repo, "branch", "production", "trunk")
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    merge(world, "a1")
    assert qjson(world)["items"][0]["state"] == "merged"
    git(world.repo, "branch", "-f", "production", "trunk")
    assert qjson(world)["items"][0]["state"] == "deployed"

    conf(world, "DEPLOY_TAG_PATTERN=v*\n")
    new(world, "a2")
    q(world, "add", "Two", "--agent", "a2")
    commit(world, "a2")
    merge(world, "a2")
    two = lambda: next(i for i in qjson(world)["items"] if i["id"] == "two")  # noqa: E731
    assert two()["state"] == "merged"
    git(world.repo, "tag", "x1", "trunk")                    # not the pattern
    assert two()["state"] == "merged"
    git(world.repo, "tag", "v1", "trunk")
    assert two()["state"] == "deployed"

    conf(world, "DEPLOY_REF=production\nDEPLOY_TAG_PATTERN=v*\n")  # both set: either one counts
    new(world, "a3")
    q(world, "add", "Three", "--agent", "a3")
    commit(world, "a3")
    merge(world, "a3")
    three = lambda: next(i for i in qjson(world)["items"] if i["id"] == "three")  # noqa: E731
    assert three()["state"] == "merged"
    git(world.repo, "tag", "v2", "trunk")
    assert three()["state"] == "deployed"


def test_a_done_item_with_no_merge_is_deployed_only_by_hand(world):
    conf(world, "DEPLOY_REF=production\n")
    git(world.repo, "branch", "production", "trunk")
    q(world, "add", "One")
    q(world, "done", "one")
    assert qjson(world)["items"][0]["state"] == "done"


def test_auto_link_by_name_and_explicit_link_wins(world):
    for name in ("def-127-loop", "other", "feat-9-a", "feat-9-b"):
        new(world, name)
    q(world, "add", "DEF-127 : Loop")
    q(world, "add", "Two", "--id", "two", "--agent", "other")
    q(world, "add", "FEAT-9 : Twice")
    items = [i for i in qjson(world)["items"] if not i["inferred"]]
    assert [(i["id"], i["agent"], i["matches"]) for i in items] == [
        ("def-127", "def-127-loop", []), ("two", "other", []), ("feat-9", None, ["feat-9-a", "feat-9-b"])]
    assert "feat-9 matches 2 agents; queue link one" in q(world).stdout
    stored = json.loads(state_file(world, "queue.json").read_text())["items"]
    assert stored[0]["agent"] is None                        # an auto link is never saved


def test_a_closed_agent_still_links_and_its_checked_out_branch_counts(world):
    git(world.repo, "push", "-q", "origin", "trunk:topic")    # `new --branch` checks out an existing branch
    new(world, "feat-3-x", "--branch", "topic")
    q(world, "add", "FEAT-3 : Topic")
    world.server.kill_all()                                   # its session is gone; the worktree stays
    item = qjson(world)["items"][0]
    assert (item["agent"], item["branch"], item["open"], item["state"]) == ("feat-3-x", "topic", False, "closed")


def test_unlinked_agents_are_inferred_rows_in_ancestry_order(world):
    new(world, "ui")
    new(world, "api")
    commit(world, "api")
    stack(world, "ui", "api")
    rows = [i for i in qjson(world)["items"] if i["inferred"]]
    assert [(r["id"], r["stacks_on"], r["order"], r["title"]) for r in rows] == [
        ("api", None, None, "agent/api"), ("ui", "api", None, "agent/ui")]
    out = q(world).stdout
    assert "  -> stacks on api" in out and "(inferred)" in out


def test_controller_and_main_checkout_are_never_rows(world):
    controller(world)
    new(world, "a1")
    assert [i["id"] for i in qjson(world)["items"]] == ["a1"]
    assert "agents" not in qjson(world)                # the panel has its own roster (panel-rex Phase 1)


def test_json_read_never_rewrites_queue_json(world):
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    f = state_file(world, "queue.json")
    before = (f.stat().st_ino, f.read_bytes())
    commit(world, "a1")
    qjson(world)
    qjson(world)
    assert (f.stat().st_ino, f.read_bytes()) == before
    seen = json.loads((f.parent / "queue-seen.json").read_text())["items"]["one"]
    assert (seen["sha"], seen["moved"]) == (git(world.wt("a1"), "rev-parse", "HEAD"), True)


def test_a_read_writes_seen_only_when_it_changed(world):
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    qjson(world)
    f = state_file(world, "queue-seen.json")
    ino = f.stat().st_ino
    qjson(world)
    assert f.stat().st_ino == ino


def test_json_read_changes_nothing_in_rex(world):
    controller(world)
    new(world, "a1")
    time.sleep(1)
    before = snapshot(world)
    qjson(world)
    assert snapshot(world) == before


def test_stale_refs_reminder(world):
    conf(world, "MERGE_TARGET=origin\n")
    git(world.repo, "fetch", "-q")
    q(world, "add", "One")
    assert "git fetch" not in q(world).stdout
    old = time.time() - 2 * 86400
    os.utime(world.repo / ".git" / "FETCH_HEAD", (old, old))
    assert q(world).stdout.splitlines()[-1] == "refs may be stale (last fetch over a day ago); run: git fetch"
    assert qjson(world)["stale_refs"] is True


def test_no_stale_refs_reminder_for_a_local_repo(world):
    git(world.repo, "fetch", "-q")
    old = time.time() - 2 * 86400
    os.utime(world.repo / ".git" / "FETCH_HEAD", (old, old))
    q(world, "add", "One")
    assert "git fetch" not in q(world).stdout and qjson(world)["stale_refs"] is False


def test_the_plain_list_reads_rex_state_and_json_does_not(world):
    fake = world.fakes.dir / "claude"
    fake.write_text(BLOCKED_CLAUDE.format(python=sys.executable, log=str(world.fakes.dir / "claude.log"),
                                          msg=base64.b64encode(QUESTION.encode()).decode()))
    new(world, "a1")
    new(world, "a2")
    wait_status(world, "blocked")
    q(world, "add", "One", "--agent", "a2")
    assert q(world).stdout.splitlines()[0] == "1  one  One  a2  blocked"
    assert qjson(world)["items"][0]["state"] == "open"       # the panel takes Rex's state from its own roots


def test_done_marks_the_linked_item_merged(world):
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    sha = git(world.wt("a1"), "rev-parse", "HEAD")
    merge(world, "a1")
    r = world.session("done", "a1")
    assert r.stdout.splitlines()[-1] == "== Deleted merged branch agent/a1" and r.stderr == ""
    assert json.loads(state_file(world, "queue.json").read_text())["items"][0]["merged_sha"] == sha
    assert qjson(world)["items"][0]["state"] == "merged"


def test_done_marks_an_auto_linked_item_merged(world):
    new(world, "def-127-loop")
    q(world, "add", "DEF-127 : Loop")
    commit(world, "def-127-loop")
    sha = git(world.wt("def-127-loop"), "rev-parse", "HEAD")
    merge(world, "def-127-loop")
    assert world.session("done", "def-127-loop").returncode == 0
    item = json.loads(state_file(world, "queue.json").read_text())["items"][0]
    assert (item["merged_sha"], item["agent"]) == (sha, None)


def test_done_on_a_branch_that_never_moved_marks_nothing(world):
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    r = world.session("done", "a1")
    assert r.stdout.splitlines()[-1] == "== Deleted merged branch agent/a1"
    assert json.loads(state_file(world, "queue.json").read_text())["items"][0]["merged_sha"] is None


def test_done_with_no_queue_or_a_broken_one_is_unchanged(world):
    new(world, "a1")
    r = world.session("done", "a1")
    assert r.returncode == 0 and not state_file(world, "queue.json").exists()
    new(world, "a2")
    commit(world, "a2")
    merge(world, "a2")
    f = state_file(world, "queue.json")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("{nope")
    r = world.session("done", "a2")
    assert (r.returncode, r.stderr) == (0, "") and f.read_text() == "{nope"


# Review 3 (slice 3). Finding 1: a branch has work of its own only when its reflog has a commit made on it and its tip
# is not an ancestor of where it was created.

def base_moves(world):
    (world.repo / "base.txt").write_text(f"x {time.time()}\n")
    git(world.repo, "add", ".")
    git(world.repo, "commit", "-qm", "base moves")


def test_updating_from_the_base_is_not_work(world):
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    base_moves(world)
    git(world.wt("a1"), "merge", "-q", "--ff-only", "trunk")   # the agent updates from the base, no work yet
    item = qjson(world)["items"][0]
    assert (item["merged"], item["state"]) == (False, "open")
    r = world.session("done", "a1")
    assert r.stdout.splitlines()[-1] == "== Deleted merged branch agent/a1"
    assert json.loads(state_file(world, "queue.json").read_text())["items"][0]["merged_sha"] is None


def test_work_reset_away_is_not_merged(world):
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    git(world.wt("a1"), "reset", "-q", "--hard", "HEAD~1")   # work abandoned; nothing of it is on trunk
    assert qjson(world)["items"][0]["merged"] is False
    world.session("done", "a1")
    assert json.loads(state_file(world, "queue.json").read_text())["items"][0]["merged_sha"] is None


def test_commit_merge_then_a_first_read_is_merged(world):
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    merge(world, "a1")
    assert qjson(world)["items"][0]["state"] == "merged"     # no read before the merge


# Finding 2: the recorded tip still counts once the worktree is gone.

def test_an_auto_linked_item_stays_merged_after_its_worktree_is_removed(world):
    new(world, "feat-5-x")
    q(world, "add", "FEAT-5 : thing")
    commit(world, "feat-5-x")
    merge(world, "feat-5-x")
    assert qjson(world)["items"][0]["state"] == "merged"
    git(world.repo, "worktree", "remove", "--force", str(world.wt("feat-5-x")))
    git(world.repo, "branch", "-D", "agent/feat-5-x")
    assert qjson(world)["items"][0]["state"] == "merged"


def test_an_explicit_link_on_another_branch_stays_merged_after_removal(world):
    git(world.repo, "push", "-q", "origin", "trunk:topic")
    new(world, "a1", "--branch", "topic")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    git(world.repo, "merge", "-q", "--ff-only", "topic")
    assert qjson(world)["items"][0]["state"] == "merged"
    git(world.repo, "worktree", "remove", "--force", str(world.wt("a1")))
    git(world.repo, "branch", "-D", "topic")
    assert qjson(world)["items"][0]["state"] == "merged"


# Finding 3: a fresh agent on the base is nobody's stack.

def test_a_fresh_agent_on_the_base_is_not_stacked_on(world):
    new(world, "api")
    commit(world, "api")
    new(world, "ui")
    rows = [(r["id"], r["stacks_on"]) for r in qjson(world)["items"] if r["inferred"]]
    assert sorted(rows) == [("api", None), ("ui", None)]


# Finding 4: an inferred row never takes an item's state through a shared key.

def test_an_inferred_row_named_like_an_item_keeps_its_own_state(world):
    new(world, "foo")
    new(world, "bar")
    q(world, "add", "Foo work", "--id", "foo", "--agent", "bar")
    commit(world, "bar")
    merge(world, "bar")
    inferred = [i for i in qjson(world)["items"] if i["inferred"]]
    assert [(i["id"], i["merged"], i["hidden"]) for i in inferred] == [("foo", False, False)]
    assert "(inferred)" in q(world).stdout


# Finding 5: a removed item's record doesn't carry over to a new item with the same id.

def test_a_new_item_with_a_removed_items_id_starts_fresh(world):
    new(world, "a1")
    q(world, "add", "One", "--agent", "a1")
    commit(world, "a1")
    merge(world, "a1")
    qjson(world)
    assert world.session("done", "a1").returncode == 0
    q(world, "rm", "one")
    q(world, "add", "One", "--agent", "a1")
    item = qjson(world)["items"][0]
    assert (item["merged"], item["merged_at"]) == (False, None)


# Finding 8: done never re-stamps an item that already landed.

def test_done_keeps_the_first_landing(world):
    conf(world, "DEPLOY_REF=production\n")
    q(world, "add", "FEAT-9 : thing")
    new(world, "feat-9-a")
    commit(world, "feat-9-a")
    merge(world, "feat-9-a")
    assert world.session("done", "feat-9-a").returncode == 0
    git(world.repo, "branch", "-f", "production", "trunk")
    first = json.loads(state_file(world, "queue.json").read_text())["items"][0]["merged_sha"]
    assert first and qjson(world)["items"][0]["state"] == "deployed"
    new(world, "feat-9-b")
    commit(world, "feat-9-b", "followup")
    merge(world, "feat-9-b")
    assert world.session("done", "feat-9-b").returncode == 0
    assert json.loads(state_file(world, "queue.json").read_text())["items"][0]["merged_sha"] == first
    assert qjson(world)["items"][0]["state"] == "deployed"
