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
    assert json.loads(r.stdout) == {"repo": "proj", "blocked": [], "items": []}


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
    from agent_panel.rexstatus import read_todo
    from agent_panel.session import _epoch
    r = todo(world, "add", "approve merge: café ⚓")
    assert r.returncode == 0, r.stderr
    item = json.loads(store(world).read_text())["items"][0]
    assert item["line"] == "approve merge: café ⚓"
    assert abs(_epoch(item["added_at"]) - time.time()) < 60
    assert read_todo(store(world)) == ({"id": "t1", "line": "approve merge: café ⚓", "added_at": item["added_at"]},)
