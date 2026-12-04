"""examples/rex/harbor-actions.lua: the opt-in palette action "Agents: Jump to Blocked Agent…".

Loaded the way a user loads it (an init.lua that dofile's it) into a PRIVATE Rex server of its own.
That server has no Rex app, so rex.ui.pick answers `no_client` and the action returns the items it
would have shown; the pick itself and the switch to the chosen session are manual checks.
"""
import base64
import json
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from tests.rexserver import RexServer, find_rex

ROOT = Path(__file__).resolve().parent.parent
ACTIONS = ROOT / "examples" / "rex" / "harbor-actions.lua"
NONE_ID = "harbor:none"

# Each block runs this: print every OSC 7501 report given as an argument, then sleep.
EMIT = 'for p in "$@"; do printf "\\033]7501;%s\\033\\\\" "$p"; done; exec /bin/sleep 600'

MAKE_SESSION = r'''
local spec = rex.json.decode([==[%s]==])
local function block(b)
  local argv = { "/bin/sh", "-c", spec.emit, "sh" }
  for _, p in ipairs(b.reports or {}) do argv[#argv + 1] = p end
  return { block = { flavor = "com.superlogical.terminal.shell", label = b.label,
                     options = { command = argv, shell = "none" } } }
end
local wins = {}
for _, w in ipairs(spec.windows) do
  local layout = block(w.blocks[1])
  if w.blocks[2] then
    layout = { split = { direction = "horizontal", ratio = 0.5, before = layout, after = block(w.blocks[2]) } }
  end
  wins[#wins + 1] = { window_label = w.label, layout = layout }
end
local s, err = rex.call("session.create", { label = spec.label, initial_windows = wins })
if not s then error(err, 0) end
return s
'''


def b64(text):
    return base64.b64encode(text.encode()).decode()


def report(state, kind=None, msg=None, rid=None):
    pairs = [f"state={state}"]
    if kind:
        pairs.append(f"kind={kind}")
    pairs.append("app=claude-code")
    if msg is not None:
        pairs.append(f"msg={b64(msg)}")
    if rid:
        pairs.append(f"id={rid}")
    return ":".join(pairs)


@pytest.fixture(scope="module")
def harbor():
    """A private Rex server whose init.lua dofile's the example, as a user would."""
    real = find_rex()
    if real is None:
        pytest.skip("Rex binary not found (set AGENT_HARBOR_REX)")
    root = Path(tempfile.mkdtemp(prefix="rx.", dir="/tmp"))
    (root / "init.lua").write_text(f"dofile({json.dumps(str(ACTIONS))})\n")
    log = open(root / "server.log", "w")
    proc = subprocess.Popen(
        [str(real), "server", "run", "--listen", str(root / "s"), "--state-dir", str(root / "state"),
         "--restore=false", "--config", str(root / "init.lua")],
        stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    server = RexServer(real, root, proc)
    try:
        deadline = time.monotonic() + 5
        while server.rex("ls", "--json").returncode != 0:
            if time.monotonic() > deadline or proc.poll() is not None:
                raise RuntimeError(f"private Rex server did not come up: {(root / 'server.log').read_text()}")
            time.sleep(0.1)
        yield server
    finally:
        server.kill_all()
        server.stop()
        log.close()


@pytest.fixture
def server(harbor):
    yield harbor
    harbor.kill_all()


def make_session(server, label, windows):
    """windows: [(window_label, [(block_label or None, [report, ...]), ...]), ...]"""
    spec = {"label": label, "emit": EMIT, "windows": [
        {"label": wl, "blocks": [{"label": bl, "reports": reps} for bl, reps in blocks]} for wl, blocks in windows]}
    r = server.rex("do", "-e", MAKE_SESSION % json.dumps(spec))
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["session_id"]


def jump(server):
    r = server.rex("do", "harbor_jump_blocked", "--json")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def wait_items(server, count, timeout=10):
    deadline = time.monotonic() + timeout
    while True:
        res = jump(server)
        items = [i for i in res["items"] if i["id"] != NONE_ID]
        if len(items) >= count or time.monotonic() > deadline:
            return res
        time.sleep(0.3)


def test_action_is_listed(server):
    r = server.rex("actions", "--json")
    assert r.returncode == 0, r.stderr
    found = [a for a in json.loads(r.stdout)["actions"] if a.get("name") == "harbor_jump_blocked"]
    assert len(found) == 1
    assert found[0]["title"] == "Agents: Jump to Blocked Agent…"


def test_lists_only_sessions_whose_claude_is_blocked(server):
    long_msg = "é" * 150  # 300 bytes: the cut must land on a character boundary
    alpha = make_session(server, "alpha", [("Agent", [("Claude", [report("blocked", "question", "Which branch?")])])])
    # The panel reports blocked, Claude (the first other block) doesn't: not listed.
    make_session(server, "beta", [("Agent", [("Agents", [report("blocked", "question", "panel")]),
                                             (None, [report("working")])])])
    # No Claude label: the first block not labelled Agents is Claude's.
    gamma = make_session(server, "gamma", [("Agent", [("Agents", []),
                                                      (None, [report("blocked", "permission", "trust this folder")])])])
    # Blocked, but not in the Agent window.
    make_session(server, "delta", [("Tests", [("Claude", [report("blocked", "question", "x")])])])
    # The Claude label wins over an earlier block.
    make_session(server, "zeta", [("Agent", [("Shell", [report("blocked", "question", "shell")]),
                                             ("Claude", [report("working")])])])
    # Only a child record is blocked; the root record is what counts.
    make_session(server, "epsilon", [("Agent", [("Claude", [report("working"),
                                                            report("blocked", "question", "child", rid="sub")])])])
    eta = make_session(server, "eta", [("Agent", [("Claude", [report("blocked", "permission")])])])
    theta = make_session(server, "theta", [("Agent", [("Claude", [report("blocked", None, long_msg)])])])

    res = wait_items(server, 4)
    assert res["unanswered"] == "no_client"
    items = {i["id"]: i for i in res["items"]}
    assert set(items) == {alpha, gamma, eta, theta}
    assert [i["id"] for i in res["items"]] == [alpha, gamma, eta, theta]  # session order
    assert (items[alpha]["title"], items[alpha]["subtitle"]) == ("alpha", "question: Which branch?")
    assert (items[gamma]["title"], items[gamma]["subtitle"]) == ("gamma", "permission: trust this folder")
    assert items[eta]["subtitle"] == "permission"
    sub = items[theta]["subtitle"]
    assert sub.endswith("…") and set(sub[:-1]) == {"é"} and len(sub[:-1].encode()) <= 120


def test_no_blocked_agent_is_a_notice_not_an_error(server):
    make_session(server, "quiet", [("Agent", [("Claude", [report("working")])])])
    time.sleep(1)
    res = jump(server)
    assert res["unanswered"] == "no_client"
    assert [i["id"] for i in res["items"]] == [NONE_ID]
    assert res["items"][0]["title"] == "No agent is blocked"


def test_module_lookup_from_a_script(server):
    sid = make_session(server, "solo", [("Agent", [("Claude", [report("blocked", "question", "Go?")])])])
    code = f"local M = dofile({json.dumps(str(ACTIONS))}); return M.blocked()"
    deadline = time.monotonic() + 10
    while True:
        r = server.rex("do", "-e", code)
        assert r.returncode == 0, r.stderr
        found = json.loads(r.stdout)
        if found or time.monotonic() > deadline:
            break
        time.sleep(0.3)
    assert found == [{"session_id": sid, "label": "solo", "kind": "question", "msg": "Go?"}]
