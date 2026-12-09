"""`agent-session todo`: the controller's asks that wait on the user, in `<state>/todo.json`, listed after the
blocked agents. Through the real launcher, against a private Rex server only."""
import base64
import json
import sys

from tests.test_outcomes import new
from tests.test_ships import BLOCKED_CLAUDE, QUESTION, wait_status


def store(world):
    return world.state / "agent-session" / "proj" / "todo.json"


def todo(world, *args):
    return world.session("todo", *args)


def test_an_empty_list(world):
    r = todo(world)
    assert r.returncode == 0, r.stderr
    first, *rest = r.stdout.splitlines()
    assert first == "Your turn in proj (this repo only)"
    assert "nothing waits on you" in rest
    assert not store(world).exists()  # listing never writes
    r = todo(world, "--json")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {"repo": "proj", "blocked": [], "blocked_read": True, "items": [],
                                              "items_read": True, "stale": []}


def test_add_list_and_done(world, tmp_path):
    r = todo(world, "add", "approve merge: label-clash", "--detail", "It merges the label fix.\nI recommend yes.",
             "--where", "controller chat")
    assert (r.returncode, r.stdout, r.stderr) == (0, "t1\n", "")
    detail = tmp_path / "detail.txt"
    detail.write_text("Pick a port.\n")
    r = todo(world, "add", "answer: which port?", "--detail-file", str(detail))
    assert (r.returncode, r.stdout) == (0, "t2\n")

    data = json.loads(store(world).read_text())
    assert data["next_id"] == 3
    assert [(i["id"], i["line"], i.get("detail"), i.get("where")) for i in data["items"]] == [
        ("t1", "approve merge: label-clash", "It merges the label fix.\nI recommend yes.", "controller chat"),
        ("t2", "answer: which port?", "Pick a port.\n", None)]
    assert all(i["added_at"].endswith("Z") for i in data["items"])

    out = todo(world).stdout
    assert out.index("t1 ") < out.index("t2 ")  # oldest first
    assert "approve merge: label-clash" in out and "where: controller chat" in out
    assert "    It merges the label fix.\n    I recommend yes.\n" in out

    listed = json.loads(todo(world, "--json").stdout)
    assert [i["id"] for i in listed["items"]] == ["t1", "t2"]
    assert listed["items"][0]["detail"] == "It merges the label fix.\nI recommend yes."

    r = todo(world, "done", "t1")
    assert r.returncode == 0, r.stderr
    assert [i["id"] for i in json.loads(store(world).read_text())["items"]] == ["t2"]
    assert todo(world, "add", "next").stdout == "t3\n"  # ids are never reused
    assert [i["id"] for i in json.loads(store(world).read_text())["items"]] == ["t2", "t3"]
    assert list(store(world).parent.glob("todo.json.tmp*")) == []  # the atomic write cleans up


def test_done_with_an_unknown_id_is_an_error(world):
    todo(world, "add", "one")
    before = store(world).read_text()
    r = todo(world, "done", "t9")
    assert r.returncode == 1
    assert r.stderr == "agent-session: no todo item t9 (see agent-session todo)\n"
    assert store(world).read_text() == before


def test_agents_never_write_items(world):
    todo(world, "add", "one")
    before = store(world).read_text()
    world.env["AGENT_SESSION_NAME"] = "a1"
    for args in (("add", "two"), ("done", "t1")):
        r = todo(world, *args)
        assert r.returncode == 1
        assert "agents don't write todo items" in r.stderr
    assert store(world).read_text() == before
    assert todo(world).returncode == 0  # reading is fine


def test_a_store_that_cant_be_parsed_is_left_alone(world):
    store(world).parent.mkdir(parents=True)
    store(world).write_text("{not json")
    r = todo(world)
    assert r.returncode == 1
    assert "can't be read as a todo list" in r.stderr and str(store(world)) in r.stderr
    r = todo(world, "add", "one")
    assert r.returncode == 1 and "refusing to overwrite" in r.stderr
    assert todo(world, "done", "t1").returncode == 1
    assert store(world).read_text() == "{not json"


def test_bad_arguments(world, tmp_path):
    for args in (("add",), ("add", " \n "), ("add", "x", "--detail"), ("add", "x", "--bogus", "y"),
                 ("add", "x", "--detail", "a", "--detail-file", str(tmp_path / "f")),
                 ("done",), ("done", "t1", "t2"), ("bogus",), ("--json", "x")):
        r = todo(world, *args)
        assert r.returncode == 1, args
    r = todo(world, "add", "x", "--detail-file", str(tmp_path / "missing"))
    assert r.returncode == 1 and "can't read" in r.stderr
    assert not store(world).exists()


def test_todo_is_in_usage(world):
    r = world.session("bogus")
    assert "agent-session todo" in r.stdout


def test_blocked_agents_come_first(world):
    fake = world.fakes.dir / "claude"
    fake.write_text(BLOCKED_CLAUDE.format(python=sys.executable, log=str(world.fakes.dir / "claude.log"),
                                          msg=base64.b64encode(QUESTION.encode()).decode()))
    new(world, "a1")
    new(world, "a2")
    wait_status(world, "blocked")
    todo(world, "add", "approve merge: a1")

    out = todo(world).stdout
    assert out.index("⚑ a2") < out.index("t1 ")
    assert QUESTION in out and "a1 ·" not in out.split("t1 ")[0]

    data = json.loads(todo(world, "--json").stdout)
    assert [(b["name"], b["kind"], b["question"]) for b in data["blocked"]] == [("a2", "question", QUESTION)]
    assert data["blocked"][0]["since"]
    assert isinstance(data["blocked"][0]["waited_s"], int) and 0 <= data["blocked"][0]["waited_s"] < 120
    assert "⚑ a2 · question · waited " in out
    assert [i["id"] for i in data["items"]] == ["t1"]


def test_added_at_is_utc_now_and_the_panel_reads_the_store(world):
    import time
    from agent_panel.statefiles import read_todo
    from agent_panel.session import _epoch
    r = todo(world, "add", "approve merge: café ⚓")
    assert r.returncode == 0, r.stderr
    item = json.loads(store(world).read_text())["items"][0]
    assert item["line"] == "approve merge: café ⚓"
    assert abs(_epoch(item["added_at"]) - time.time()) < 60
    assert read_todo(store(world)) == ({"id": "t1", "line": "approve merge: café ⚓", "added_at": item["added_at"]},)


# ---- review round 1 ----

def lock(world):
    return store(world).parent / "todo.json.lock"


def test_concurrent_adds_keep_every_item_with_its_own_id(world):
    import subprocess
    from tests.test_outcomes import SESSION
    todo(world, "add", "first")  # the state dir exists, so every add races on the store itself
    procs = [subprocess.Popen([str(SESSION), "todo", "add", f"ask {i}"], cwd=world.repo, env=world.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(5)]
    outs = [p.communicate(timeout=60) for p in procs]
    assert [p.returncode for p in procs] == [0] * 5, [o[1] for o in outs]
    ids = sorted(o[0].strip() for o in outs)
    assert ids == ["t2", "t3", "t4", "t5", "t6"]
    items = json.loads(store(world).read_text())["items"]
    assert sorted(i["line"] for i in items) == ["ask 0", "ask 1", "ask 2", "ask 3", "ask 4", "first"]
    assert not lock(world).exists()


def test_a_stale_lock_is_cleared(world):
    import os
    import time
    lock(world).mkdir(parents=True)
    old = time.time() - 3600
    os.utime(lock(world), (old, old))
    r = todo(world, "add", "one")
    assert (r.returncode, r.stdout) == (0, "t1\n"), r.stderr
    assert not lock(world).exists()


def test_a_held_lock_makes_a_write_wait_then_fail(world):
    todo(world, "add", "one")
    before = store(world).read_text()
    lock(world).mkdir()
    r = todo(world, "done", "t1")
    assert r.returncode == 1 and "locked" in r.stderr and str(lock(world)) in r.stderr
    assert store(world).read_text() == before
    assert lock(world).exists()  # someone else's: left alone
    lock(world).rmdir()


def test_a_failed_write_releases_the_lock(world):
    store(world).parent.mkdir(parents=True)
    store(world).write_text("{not json")
    assert todo(world, "add", "one").returncode == 1
    assert not lock(world).exists()


def test_an_item_without_a_good_added_at_lists_last(world):
    store(world).parent.mkdir(parents=True)
    store(world).write_text(json.dumps({"next_id": 4, "items": [
        {"id": "t1", "line": "undated"}, {"id": "t2", "line": "bad date", "added_at": "soon"},
        {"id": "t3", "line": "dated", "added_at": "2026-12-07T10:00:00Z"}]}))
    out = todo(world).stdout
    assert out.index("t3 ") < out.index("t1 ") < out.index("t2 ")
    assert [i["id"] for i in json.loads(todo(world, "--json").stdout)["items"]] == ["t3", "t1", "t2"]


# ---- review round 2 ----

def age(path, seconds):
    import os
    import time
    t = time.time() - seconds
    os.utime(path, (t, t))


def test_a_stale_lock_with_its_owners_token_is_cleared(world):
    lock(world).mkdir(parents=True)
    (lock(world) / "owner.dead").write_text("")
    age(lock(world), 3600)
    r = todo(world, "add", "one")
    assert (r.returncode, r.stdout) == (0, "t1\n"), r.stderr
    assert not lock(world).exists()
    assert not (lock(world).parent / "todo.json.lock.break").exists()


def test_a_fresh_lock_is_never_taken_over_while_another_waiter_breaks(world):
    todo(world, "add", "one")
    before = store(world).read_text()
    lock(world).mkdir()
    (lock(world) / "owner.live").write_text("")
    breaker = lock(world).parent / "todo.json.lock.break"
    breaker.mkdir()  # another waiter is checking the lock: this one must not remove anything
    r = todo(world, "done", "t1")
    assert r.returncode == 1 and "locked" in r.stderr
    assert (lock(world) / "owner.live").exists() and breaker.exists()
    assert store(world).read_text() == before


def test_a_stale_breaker_is_cleared(world):
    lock(world).mkdir(parents=True)
    age(lock(world), 3600)
    breaker = lock(world).parent / "todo.json.lock.break"
    breaker.mkdir()
    age(breaker, 3600)
    r = todo(world, "add", "one")
    assert r.returncode == 0, r.stderr
    assert not lock(world).exists() and not breaker.exists()


def test_a_write_leaves_no_token_behind(world):
    todo(world, "add", "one")
    todo(world, "done", "t1")
    assert sorted(p.name for p in store(world).parent.iterdir()) == ["todo.json"]


def test_todo_says_when_rex_couldnt_be_read_in_json_too(world):
    data = json.loads(todo(world, "--json").stdout)
    assert data["blocked_read"] is True


# ---- final round ----

def test_a_restored_agent_without_its_variables_is_still_refused(world):
    from tests.test_outcomes import git
    wt = world.worktrees / "r1"
    git(world.repo, "worktree", "add", "-q", "-b", "agent/r1", str(wt))
    for args in (("add", "two"), ("done", "t1")):
        r = world.session("todo", *args, cwd=wt)
        assert r.returncode == 1 and "agents don't write todo items" in r.stderr, r.stderr
    assert not store(world).exists()
    assert world.session("todo", cwd=wt).returncode == 0  # reading is fine
    r = todo(world, "add", "from the main checkout")  # the controller is not affected
    assert r.returncode == 0, r.stderr


def test_a_detail_file_that_isnt_utf8_is_stored_readably(world, tmp_path):
    from agent_panel.statefiles import read_todo
    f = tmp_path / "detail.bin"
    f.write_bytes(b"ok \xff\xfe end \xe2\x82 caf\xc3\xa9")
    assert todo(world, "add", "x", "--detail-file", str(f)).returncode == 0
    item = json.loads(store(world).read_text(encoding="utf-8"))["items"][0]
    assert item["detail"] == "ok �� end �� café"
    assert read_todo(store(world)) is not None


def test_a_huge_detail_is_cut_with_a_note(world, tmp_path):
    from agent_panel.statefiles import TODO_MAX_BYTES, read_todo
    f = tmp_path / "detail.txt"
    f.write_text("y" * (3 * TODO_MAX_BYTES))
    assert todo(world, "add", "x", "--detail-file", str(f)).returncode == 0
    detail = json.loads(store(world).read_text())["items"][0]["detail"]
    assert detail.startswith("y" * 1000) and len(detail.encode()) < 70 * 1024
    assert detail.endswith(f"[cut: the detail was {3 * TODO_MAX_BYTES} bytes; the first 65536 are kept]")
    assert read_todo(store(world)) is not None


def test_json_says_when_the_store_couldnt_be_read(world):
    assert json.loads(todo(world, "--json").stdout)["items_read"] is True
    store(world).parent.mkdir(parents=True)
    store(world).write_text("{not json")
    r = todo(world, "--json")
    assert r.returncode == 1 and json.loads(r.stdout)["items_read"] is False


def test_where_keeps_to_one_line(world):
    todo(world, "add", "x", "--where", "pane 2\nthen\tchat")
    assert json.loads(store(world).read_text())["items"][0]["where"] == "pane 2 then chat"
    assert "    where: pane 2 then chat\n" in todo(world).stdout


# ---- stale off-list worktrees (fleet queue Phase B, Task 17; the user's decisions 8 and 9) ----

def transcript(world, name, days):
    """A transcript in the worktree's Claude project dir (the panel's mapping, session.py), its mtime `days` old."""
    import os
    import re
    import time
    wts = json.loads(world.session("__ships", "--json").stdout)["worktrees"]
    d = world.tmp / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", f"{wts}/{name}")
    d.mkdir(parents=True, exist_ok=True)
    f = d / "s-1.jsonl"
    f.write_text("{}\n")
    at = time.time() - days * 86400
    os.utime(f, (at, at))


def closed_agent(world, name):
    new(world, name)
    assert world.server.rex("kill", world.sid_of(f"proj-{name}")).returncode == 0


def test_a_stale_off_list_worktree_is_listed_last(world):
    closed_agent(world, "deps-gems")
    transcript(world, "deps-gems", 6)
    r = todo(world)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[-1] == "▸ review & delete: deps-gems (idle 6d)"
    assert "nothing waits on you" not in r.stdout
    data = json.loads(todo(world, "--json").stdout)
    assert list(data)[-1] == "stale" and [s["name"] for s in data["stale"]] == ["deps-gems"]
    assert 6 * 86400 - 60 <= data["stale"][0]["idle_s"] <= 6 * 86400 + 60


def test_a_linked_worktree_is_not_stale(world):
    closed_agent(world, "deps-gems")
    transcript(world, "deps-gems", 6)
    from tests.queuehelp import conf, q
    conf(world)
    assert q(world, "add", "Gems", "--agent", "deps-gems").returncode == 0
    r = todo(world)
    assert "review & delete" not in r.stdout and json.loads(todo(world, "--json").stdout)["stale"] == []


def test_four_days_idle_is_not_stale(world):
    closed_agent(world, "deps-gems")
    transcript(world, "deps-gems", 4)
    assert "review & delete" not in todo(world).stdout


def test_a_broken_queue_leaves_the_stale_list_out_with_one_warning(world):
    closed_agent(world, "deps-gems")
    transcript(world, "deps-gems", 6)
    from tests.queuehelp import state_file
    state_file(world, "queue.json").parent.mkdir(parents=True, exist_ok=True)
    state_file(world, "queue.json").write_text("{broken")
    r = todo(world)
    assert r.returncode == 0 and "review & delete" not in r.stdout
    assert r.stderr.count("stale worktrees") == 1


def test_a_blocked_agent_with_an_old_transcript_is_not_stale(world):
    """Final review, finding 1: an agent whose open session's Claude is blocked (or working) is never stale, however
    old its transcript, as the panel's idle_for says; only an idle or done record (or no record) counts."""
    fake = world.fakes.dir / "claude"
    fake.write_text(BLOCKED_CLAUDE.format(python=sys.executable, log=str(world.fakes.dir / "claude.log"),
                                          msg=base64.b64encode(QUESTION.encode()).decode()))
    new(world, "a1")
    new(world, "a2")
    wait_status(world, "blocked")
    transcript(world, "a2", 6)
    data = json.loads(todo(world, "--json").stdout)
    assert [b["name"] for b in data["blocked"]] == ["a2"]
    assert "a2" not in [s["name"] for s in data["stale"]]
    assert "review & delete: a2" not in todo(world).stdout


def test_an_unreadable_roadmap_lists_no_stale_worktree(world):
    """Final review, finding 2: with a source whose rows couldn't be read, nobody knows which ships have a row."""
    from tests.queuehelp import conf
    closed_agent(world, "feat-23-csv")
    transcript(world, "feat-23-csv", 6)
    (world.repo / "ROADMAP.md").write_text("# Plans\n\n| ID | Title |\n|---|---|\n| feat-23 | CSV export |\n")
    conf(world, "QUEUE_SOURCE=roadmap-file ROADMAP.md\n")
    assert json.loads(todo(world, "--json").stdout)["stale"] == []
    (world.repo / "ROADMAP.md").write_text("# Roadmap\n\n| ID | Title |\n|---|---|\n| feat-9 | Other |\n")
    assert [s["name"] for s in json.loads(todo(world, "--json").stdout)["stale"]] == ["feat-23-csv"]
