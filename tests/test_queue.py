"""`agent-session queue`: the store, the write commands and the list. Through the real launcher, against a
private Rex server only."""
import json
import os
import subprocess

from tests.queuehelp import QUEUE_USAGE_FIRST, q, qjson, setup_done  # noqa: F401  (autouse fixture)
from tests.test_outcomes import SESSION


def test_empty_queue_lists_the_command_and_writes_nothing(world):
    assert qjson(world)["exists"] is False
    assert not (world.state / "agent-session" / "proj").exists()      # a read makes no directory
    r = q(world)
    assert (r.returncode, r.stdout) == (0, 'queue is empty; add work with: agent-session queue add "<title>"\n')


def test_add_order_link_after_done_rm(world):
    assert q(world, "add", "Fix login", "--id", "def-128").stdout == "Added def-128 at 1.\n"
    assert q(world, "add", "FEAT-255 : Queue panel").stdout == "Added feat-255 at 2.\n"
    assert q(world, "add", "Urgent", "--at", "1").stdout == "Added urgent at 1.\n"
    assert q(world, "order", "feat-255", "1").stdout == "Moved feat-255 to 1.\n"
    assert q(world, "link", "def-128", "a1").stdout == "Linked def-128 to agent a1.\n"
    assert q(world, "after", "def-128", "urgent").stdout == "def-128 now waits for urgent.\n"
    assert [(i["order"], i["id"], i["agent"], i["after"]) for i in qjson(world)["items"]] == [
        (1, "feat-255", None, []), (2, "urgent", None, []), (3, "def-128", "a1", ["urgent"])]
    assert q(world, "done", "urgent", "--deployed").stdout == "Marked urgent done and deployed.\n"
    assert q(world, "rm", "feat-255").stdout == "Removed feat-255.\n"
    assert q(world).stdout.splitlines() == [
        "1  urgent  Urgent  -  deployed",
        "2  def-128  Fix login  a1  next"]              # no agent a1 exists yet, so it is unstarted


def test_done_without_deployed_says_done(world):
    q(world, "add", "One")
    assert q(world, "done", "one").stdout == "Marked one done.\n"


def test_refusals_are_one_line(world):
    for args, msg in ((("order", "nope", "1"), "no queue item 'nope'"),
                      (("add",), None), (("bogus",), None), (("order", "x", "two"), None)):
        r = q(world, *args)
        assert r.returncode == 1
        assert (r.stderr == f"agent-session: {msg}\n") if msg else r.stdout.startswith(QUEUE_USAGE_FIRST)


def test_help_prints_the_queue_usage(world):
    r = q(world, "help")
    assert (r.returncode, r.stderr) == (1, "") and r.stdout.startswith(QUEUE_USAGE_FIRST)
    assert "agent-session queue sync\n" in r.stdout


def test_queue_file_is_valid_json_written_atomically(world):
    q(world, "add", 'Quote " and \\ slash')
    data = json.loads((world.state / "agent-session" / "proj" / "queue.json").read_text())
    assert data["items"][0]["title"] == 'Quote " and \\ slash'
    assert list((world.state / "agent-session" / "proj").glob("queue.json.tmp.*")) == []


def test_broken_queue_file_is_one_line_not_a_trace(world):
    d = world.state / "agent-session" / "proj"
    d.mkdir(parents=True)
    (d / "queue.json").write_text("{nope")
    r = q(world, "--json")
    assert r.returncode == 1 and r.stdout == ""
    assert r.stderr == f"agent-session: {d / 'queue.json'} is not valid JSON; fix or remove it\n"
    r = q(world, "add", "One")
    assert r.returncode == 1 and (d / "queue.json").read_text() == "{nope"    # a write never replaces it


def test_concurrent_adds_keep_both(world):
    ps = [subprocess.Popen([str(SESSION), "queue", "add", f"T{i}", "--id", f"t{i}"], cwd=world.repo, env=world.env,
                           stdout=subprocess.DEVNULL)
          for i in range(4)]
    assert [p.wait(30) for p in ps] == [0, 0, 0, 0]
    assert sorted(i["id"] for i in qjson(world)["items"]) == ["t0", "t1", "t2", "t3"]
    assert sorted(i["order"] for i in qjson(world)["items"]) == [1, 2, 3, 4]


def test_a_stale_lock_is_retaken(world):
    lock = world.state / "agent-session" / "proj" / "queue.lock"
    lock.mkdir(parents=True)
    os.utime(lock, (1, 1))                           # left by a write that died long ago
    assert q(world, "add", "One").returncode == 0
    assert not lock.exists()


def test_json_shape(world):
    q(world, "add", "One")
    data = qjson(world)
    assert list(data) == ["version", "now", "exists", "setup_done", "config", "source", "items", "epics",
                          "suggestions", "providers", "stale_refs"]
    assert (data["version"], data["exists"], data["source"], data["providers"], data["epics"]) == (
        1, True, None, [], {})
    item = data["items"][0]
    assert list(item) == ["id", "key", "title", "order", "agent", "matches", "branch", "after", "status", "finished",
                          "epic", "description", "done_in", "state", "open", "merged", "deployed", "waiting", "next",
                          "inferred", "stacks_on", "merged_at", "hidden", "meta"]
    assert item["matches"] == [] and item["finished"] is False
    assert data["config"] == {"nudge": True, "low": 1, "deploy_mode": "manual", "merge_check": "git",
                              "merge_target": "local"}


def test_suggestions_change_nothing_until_applied(world):
    q(world, "add", "One", "--id", "one")
    assert q(world, "suggest", "add", "Two", "--id", "two", "--at", "1").stdout == 'Suggested s1: add "Two"\n'
    assert q(world, "suggest", "link", "one", "a1").stdout == "Suggested s2: link one a1\n"
    assert [i["id"] for i in qjson(world)["items"]] == ["one"]
    assert q(world).stdout.splitlines()[-2:] == ['?  s1  add "Two"', "?  s2  link one a1"]
    assert q(world, "suggestions").stdout == 's1  add "Two"\ns2  link one a1\n'
    assert [(s["sid"], s["op"], s["agent"], s["text"]) for s in qjson(world)["suggestions"]] == [
        ("s1", "add", None, 'add "Two"'), ("s2", "link", "a1", "link one a1")]
    assert q(world, "apply", "s1").stdout == 'Applied s1: add "Two"\n'
    assert q(world, "reject", "s2").stdout == "Rejected s2.\n"
    data = qjson(world)
    assert [(i["order"], i["id"]) for i in data["items"]] == [(1, "two"), (2, "one")] and data["suggestions"] == []
    assert q(world, "suggest", "done", "one", "--deployed").stdout == "Suggested s3: done one --deployed\n"


def test_apply_fails_loudly_and_drops_the_suggestion(world):
    q(world, "add", "One", "--id", "def-128")
    q(world, "suggest", "done", "def-128")
    q(world, "rm", "def-128")
    r = q(world, "apply", "s1")
    assert (r.returncode, r.stderr) == (1, "agent-session: item def-128 no longer exists\n")
    assert qjson(world)["suggestions"] == []
    assert q(world, "apply", "s9").stderr == "agent-session: no suggestion 's9'\n"


def test_a_malformed_suggestion_is_refused_when_made(world):
    for args in (("suggest", "order", "x", "two"), ("suggest", "add"), ("suggest", "bogus", "x")):
        r = q(world, *args)
        assert r.returncode == 1 and r.stdout.startswith(QUEUE_USAGE_FIRST)
    r = q(world, "suggest", "link", "one", "Bad Name")
    assert (r.returncode, r.stderr) == (1, "agent-session: not an agent name: 'Bad Name'\n")
    assert q(world, "suggestions").stdout == ""
