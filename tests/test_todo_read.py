"""A controller's panel reads the controller's asks from <state>/todo.json (found through the `state` key of
`agent-session __ships --json`), on the same background refresh as the Rex read. Read-only, fake runner only."""
import json
import os
import time
from pathlib import Path

from agent_panel.rexstatus import BACKOFF_S, RexStatus
from agent_panel.statefiles import TODO_MAX_BYTES, read_todo, todo_path
from tests.test_fleet import flotilla, repo_with_worktrees
from tests.test_rexstatus import EXE, FakeRunner, SeqRunner, ships_json


def ships_with_state(root: Path, worktrees: dict, state: Path | str | None) -> str:
    data = json.loads(ships_json(root, worktrees, {}))
    data["state"] = str(state) if state is not None else None
    return json.dumps(data)


def write_todo(state: Path, *items, next_id=None) -> Path:
    state.mkdir(parents=True, exist_ok=True)
    p = state / "todo.json"
    full = [{"id": f"t{i + 1}", "added_at": f"2026-12-07T1{i}:00:00Z", "line": line, "detail": "d", "where": None}
            for i, line in enumerate(items)]
    p.write_text(json.dumps({"next_id": next_id or len(items) + 1, "items": full}))
    return p


def test_the_file_sits_in_the_state_dir():
    assert todo_path("/s/agent-session/proj") == Path("/s/agent-session/proj/todo.json")
    assert todo_path("/s/agent-session/proj/") == Path("/s/agent-session/proj/todo.json")
    assert todo_path("relative") is None and todo_path(None) is None and todo_path("/") is None


def test_read_todo(tmp_path):
    state = tmp_path / "state"
    assert read_todo(state / "todo.json") == ()  # missing: an empty list
    p = write_todo(state, "approve merge: x", "answer: y")
    assert read_todo(p) == ({"id": "t1", "line": "approve merge: x", "added_at": "2026-12-07T10:00:00Z"},
                            {"id": "t2", "line": "answer: y", "added_at": "2026-12-07T11:00:00Z"})


def test_bad_files_read_as_a_failure(tmp_path):
    p = tmp_path / "todo.json"
    for bad in ("", "{not json", "[]", '{"items": 3}', '{"items": [{"id": "t1"}]}', '{"items": ["t1"]}',
                '{"items": [{"id": 1, "line": "x"}]}'):
        p.write_text(bad)
        assert read_todo(p) is None, bad
    p.unlink()
    os.mkfifo(p)
    assert read_todo(p) is None  # not a regular file: never blocks
    p.unlink()
    p.write_text(json.dumps({"items": [{"id": "t1", "line": "x", "detail": "y" * TODO_MAX_BYTES}]}))
    assert read_todo(p) is None  # past the bound


def test_an_item_without_added_at_is_kept():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "todo.json"
        p.write_text('{"items": [{"id": "t1", "line": "x", "added_at": 5}]}')
        assert read_todo(p) == ({"id": "t1", "line": "x", "added_at": None},)


def test_rexstatus_reads_the_list_through_the_state_key(tmp_path):
    state = tmp_path / "state"
    write_todo(state, "approve merge: x")
    rex = RexStatus(runner=FakeRunner(ships_with_state(tmp_path, {}, state)), exe=EXE, background=False)
    assert rex.todo(tmp_path) is None  # nothing read yet
    rex.read(tmp_path, todo=True)
    assert [i["line"] for i in rex.todo(tmp_path)] == ["approve merge: x"]


def test_rexstatus_reads_the_list_only_for_roots_that_ask(tmp_path, monkeypatch):
    import agent_panel.rexstatus as rs
    state = tmp_path / "state"
    write_todo(state, "x")
    reads = []
    monkeypatch.setattr(rs, "read_todo", lambda p: reads.append(p) or ())
    rex = RexStatus(runner=FakeRunner(ships_with_state(tmp_path, {}, state)), exe=EXE, background=False)
    rex.read(tmp_path)
    assert reads == [] and rex.todo(tmp_path) is None


def test_a_refresh_not_asked_for_the_list_keeps_the_stored_one(tmp_path):
    state = tmp_path / "state"
    write_todo(state, "x")
    clock = [100.0]
    rex = RexStatus(runner=FakeRunner(ships_with_state(tmp_path, {}, state)), exe=EXE, background=False,
                    clock=lambda: clock[0])
    rex.read(tmp_path, todo=True)
    write_todo(state, "x", "y")
    clock[0] += 10
    rex.read(tmp_path)  # an --also-repo read of the same main checkout
    assert [i["line"] for i in rex.todo(tmp_path)] == ["x"]


def test_a_failed_read_keeps_the_last_good_list_and_a_removed_file_empties_it(tmp_path):
    state = tmp_path / "state"
    p = write_todo(state, "x")
    clock = [100.0]
    rex = RexStatus(runner=FakeRunner(ships_with_state(tmp_path, {}, state)), exe=EXE, background=False,
                    clock=lambda: clock[0])
    rex.read(tmp_path, todo=True)
    p.write_text("{half written")
    clock[0] += 10
    rex.read(tmp_path, todo=True)
    assert [i["line"] for i in rex.todo(tmp_path)] == ["x"]
    p.unlink()
    clock[0] += 10
    rex.read(tmp_path, todo=True)
    assert rex.todo(tmp_path) == ()


def test_a_failed_ships_read_still_rereads_the_list(tmp_path):
    state = tmp_path / "state"
    write_todo(state, "x")
    clock = [100.0]
    rex = RexStatus(runner=SeqRunner(ships_with_state(tmp_path, {}, state), None), exe=EXE, background=False,
                    clock=lambda: clock[0])
    rex.read(tmp_path, todo=True)
    write_todo(state, "x", "y")
    clock[0] += BACKOFF_S
    rex.read(tmp_path, todo=True)
    assert [i["line"] for i in rex.todo(tmp_path)] == ["x", "y"]


def test_a_list_read_that_raises_never_stops_the_refreshes(tmp_path):
    clock = [100.0]
    run = FakeRunner(ships_with_state(tmp_path, {}, "/s/st\x00ate"))  # a NUL in the path: os.open raises
    rex = RexStatus(runner=run, exe=EXE, background=False, clock=lambda: clock[0])
    assert rex.read(tmp_path, todo=True) is not None
    assert rex.todo(tmp_path) is None  # no list
    clock[0] += 10
    rex.read(tmp_path, todo=True)
    assert len(run.calls) == 2  # the next refresh still started


def test_a_controllers_snapshot_carries_the_list_and_an_agents_does_not(tmp_path):
    from agent_panel.fleet import Fleet
    root, (alpha, beta) = repo_with_worktrees(tmp_path)
    cfg = tmp_path / "cfg"
    for name, p in {"root": root, "alpha": alpha}.items():
        flotilla(cfg, p, "s-" + name)
    state = tmp_path / "state"
    write_todo(state, "approve merge: x")
    out = ships_with_state(root, {"alpha": alpha, "beta": beta}, state)

    def fleet(cwd):
        return Fleet(cwd, cfg, rex=RexStatus(runner=FakeRunner(out), exe=EXE, background=False))

    snap = fleet(root).poll()
    assert snap.controller and [i["line"] for i in snap.todo] == ["approve merge: x"]
    assert fleet(alpha).poll().todo is None


def test_a_controller_with_no_agent_worktrees_still_gets_its_list(tmp_path):
    from agent_panel.fleet import Fleet
    root, _ = repo_with_worktrees(tmp_path, names=())
    cfg = tmp_path / "cfg"
    flotilla(cfg, root, "s-solo")
    state = tmp_path / "state"
    write_todo(state, "answer: x")
    rex = RexStatus(runner=FakeRunner(ships_with_state(root, {}, state)), exe=EXE, background=False)
    snap = Fleet(root, cfg, rex=rex).poll(now=time.time())
    assert snap.controller and [i["line"] for i in snap.todo] == ["answer: x"]


# ---- final round ----

def test_a_failed_read_after_a_good_one_is_marked_stale(tmp_path):
    state = tmp_path / "state"
    p = write_todo(state, "x")
    clock = [100.0]
    rex = RexStatus(runner=FakeRunner(ships_with_state(tmp_path, {}, state)), exe=EXE, background=False,
                    clock=lambda: clock[0])
    rex.read(tmp_path, todo=True)
    assert rex.todo_stale(tmp_path) is False
    p.write_bytes(b'{"items": [{"id": "t1", "line": "\xff"}]}')  # not UTF-8: can't be read
    clock[0] += 10
    rex.read(tmp_path, todo=True)
    assert rex.todo_stale(tmp_path) is True and [i["line"] for i in rex.todo(tmp_path)] == ["x"]
    write_todo(state, "x", "y")
    clock[0] += 10
    rex.read(tmp_path, todo=True)
    assert rex.todo_stale(tmp_path) is False
    p.unlink()  # a missing file is a good read: an empty list
    clock[0] += 10
    rex.read(tmp_path, todo=True)
    assert rex.todo_stale(tmp_path) is False and rex.todo(tmp_path) == ()


def test_a_list_never_read_is_not_stale(tmp_path):
    rex = RexStatus(runner=FakeRunner(ships_with_state(tmp_path, {}, tmp_path / "s")), exe=EXE, background=False)
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "todo.json").write_text("{bad")
    rex.read(tmp_path, todo=True)
    assert rex.todo(tmp_path) is None and rex.todo_stale(tmp_path) is False


def test_an_unchanged_file_is_not_parsed_again(tmp_path, monkeypatch):
    import agent_panel.rexstatus as rs
    state = tmp_path / "state"
    p = write_todo(state, "x")
    reads = []
    real = rs.read_todo
    monkeypatch.setattr(rs, "read_todo", lambda path: reads.append(path) or real(path))
    clock = [100.0]
    rex = RexStatus(runner=FakeRunner(ships_with_state(tmp_path, {}, state)), exe=EXE, background=False,
                    clock=lambda: clock[0])
    for _ in range(3):
        rex.read(tmp_path, todo=True)
        clock[0] += 10
    assert len(reads) == 1 and [i["line"] for i in rex.todo(tmp_path)] == ["x"]
    write_todo(state, "x", "longer list")  # a new size
    rex.read(tmp_path, todo=True)
    assert len(reads) == 2 and len(rex.todo(tmp_path)) == 2
    st = p.stat()
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))  # same size, a new mtime
    clock[0] += 10
    rex.read(tmp_path, todo=True)
    assert len(reads) == 3


def test_the_snapshot_carries_stale(tmp_path):
    from agent_panel.fleet import Fleet
    root, _ = repo_with_worktrees(tmp_path, names=())
    cfg = tmp_path / "cfg"
    flotilla(cfg, root, "s-solo")
    state = tmp_path / "state"
    p = write_todo(state, "x")
    rex = RexStatus(runner=FakeRunner(ships_with_state(root, {}, state)), exe=EXE, background=False)
    fleet = Fleet(root, cfg, rex=rex)
    assert fleet.poll(now=time.time()).todo_stale is False
    p.write_text("{bad")
    rex._due[root] = 0  # refresh now
    snap = fleet.poll(now=time.time())
    assert snap.todo_stale is True and [i["line"] for i in snap.todo] == ["x"]
