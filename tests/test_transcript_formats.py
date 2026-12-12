"""The transcript-format canary (feat-8): one fixture set per Claude Code version, cut from this repo's own sessions by
scripts/sanitize-transcript.py (shape kept, content replaced), and the panel's view of each.

Add the next version: run the sanitiser on a session of that version (see tests/fixtures/transcripts/README.md),
then add its row to VIEWS. A failing row means Claude Code changed a field the panel reads."""
import asyncio
import importlib.util
import json
import os
import re
import shutil
import time
from pathlib import Path

import pytest

from agent_panel.session import Watcher
from agent_panel.transcript import (NO_REPLY_AFTER, NO_FIELD_AFTER, UNANSWERED_AFTER, FileStats, fold, format_cue,
                                    unrecognised)

FIXTURES = Path(__file__).parent / "fixtures" / "transcripts"
VERSIONS = sorted(p.name for p in FIXTURES.iterdir() if p.is_dir())

# What the panel shows for each fixture: the main row's model and burn (input + cache creation + output tokens, each
# message counted once), the subagent row's model, and whether that subagent is linked to its Agent call.
VIEWS = {
    "2.1.311": {"model": "opus 5.5", "burn": 967, "sub_model": "opus 5.5", "linked": False},
    "2.1.323": {"model": "opus 5.5", "burn": 30626, "sub_model": "opus 5.5", "linked": True},
    "2.1.326": {"model": "opus 5.5", "burn": 4048, "sub_model": "opus 5.5", "linked": True},
    "2.1.332": {"model": "opus 5.5", "burn": 34678, "sub_model": "haiku 5.5", "linked": False},
}


def entries(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def copy(version: str, tmp_path: Path, age: float) -> Path:
    """The fixture in a project dir of its own, every file last written `age` seconds ago."""
    proj = tmp_path / version
    shutil.copytree(FIXTURES / version, proj)
    t = time.time() - age
    for p in proj.rglob("*"):
        os.utime(p, (t, t))
    return proj


def test_every_version_has_a_view():
    assert VERSIONS and sorted(VIEWS) == VERSIONS


@pytest.mark.parametrize("version", VERSIONS)
def test_fixture_is_one_version_throughout(version):
    for path in (FIXTURES / version).rglob("*.jsonl"):
        assert {e.get("version") for e in entries(path)} == {version}, path


@pytest.mark.parametrize("version", VERSIONS)
def test_quiet_fixture_folds_to_an_idle_ship_with_its_last_message(version, tmp_path):
    snap = Watcher(copy(version, tmp_path, 3600), pinned="session").poll()
    view = VIEWS[version]
    main, sub = snap.agents
    assert (main.status, main.model, main.burn, main.last_message) == ("idle", view["model"], view["burn"], "text")
    assert snap.turn_ended and main.tool is None and main.format_cue is None
    assert (sub.status, sub.model, sub.parent_id, sub.linked) == ("done", view["sub_model"], "main", view["linked"])
    assert sub.burn > 0 and sub.format_cue is None


@pytest.mark.parametrize("version", VERSIONS)
def test_fresh_fixture_shows_a_running_ship(version, tmp_path):
    snap = Watcher(copy(version, tmp_path, 0), pinned="session").poll()
    assert snap.agents[0].status == "running"


# --- the canary on real shapes: recognised however long the session, not recognised once a field the panel reads goes


def folded(rows: list[dict], times: int) -> FileStats:
    s = FileStats()
    for _ in range(times):
        fold(s, json.loads(json.dumps(rows)), skip_sidechain=True)
    return s


@pytest.mark.parametrize("version", VERSIONS)
def test_a_long_session_of_known_entries_stays_recognised(version):
    s = folded(entries(FIXTURES / version / "session.jsonl"), 200)
    assert unrecognised(s) is None and format_cue(s) is None
    assert s.version == version


def rename(rows: list[dict], fn) -> list[dict]:
    rows = json.loads(json.dumps(rows))
    for e in rows:
        fn(e)
    return rows


def _type(e):  # the entry type renamed: no assistant message folds
    if e.get("type") == "assistant":
        e["type"] = "model_turn"


def _usage(e):  # usage moved out of the message: burn would freeze
    if isinstance(e.get("message"), dict):
        e["usage_v2"] = e["message"].pop("usage", None)


def _model(e):
    if isinstance(e.get("message"), dict):
        e["message"].pop("model", None)


def _result(e):  # tool_result blocks renamed: every call would stay open
    for b in (e.get("message") or {}).get("content") or []:
        if isinstance(b, dict) and b.get("type") == "tool_result":
            b["type"] = "tool_output"


def _stop(e):  # stop_reason renamed: turn end would never show
    if isinstance(e.get("message"), dict) and "stop_reason" in e["message"]:
        e["message"]["finish_reason"] = e["message"].pop("stop_reason")


def _time(e):  # timestamp renamed: idle time would freeze
    if "timestamp" in e:
        e["ts"] = e.pop("timestamp")


def _message(e):  # message renamed on every entry
    if "message" in e:
        e["msg"] = e.pop("message")


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("change,reason", [(_type, "no assistant messages"), (_message, "no assistant messages"),
                                           (_usage, "no usage"), (_model, "no model"), (_stop, "no stop_reason"),
                                           (_time, "no timestamp"), (_result, "no tool results")])
def test_a_renamed_field_is_not_recognised(version, change, reason):
    rows = rename(entries(FIXTURES / version / "session.jsonl"), change)
    s = folded(rows, 200)
    assert unrecognised(s) == reason
    assert format_cue(s) == f"transcript format not recognised ({version})"


def test_watcher_puts_the_cue_on_the_ship(tmp_path):
    """The seam: a session in a changed format reaches the panel as the root agent's format_cue."""
    version = VERSIONS[-1]
    proj = tmp_path / "proj"
    proj.mkdir()
    rows = rename(entries(FIXTURES / version / "session.jsonl"), _usage)
    (proj / "session.jsonl").write_text("".join(json.dumps(e) + "\n" for e in rows * 20))
    snap = Watcher(proj, pinned="session").poll()
    assert snap.agents[0].format_cue == f"transcript format not recognised ({version})"


def test_thresholds_take_more_than_a_few_turns():
    """One fixture's worth of a broken format is not enough: the canary waits for a streak no real session builds."""
    rows = rename(entries(FIXTURES / VERSIONS[-1] / "session.jsonl"), _type)
    assert unrecognised(folded(rows, 1)) is None
    assert NO_REPLY_AFTER > 40 and NO_FIELD_AFTER > 10 and UNANSWERED_AFTER > 20


# --- the fixtures hold placeholders only (the repo is public)

def _sanitiser():
    spec = importlib.util.spec_from_file_location("sanitize_transcript",
                                                  Path(__file__).parents[1] / "scripts" / "sanitize-transcript.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PLACEHOLDER = re.compile(r"text|2026-01-01T00:00:\d\d\.000Z|00000000-0000-4000-8000-\d{12}|[a-z]+_\d\d|a\d\d"
                         r"|\d+\.\d+\.\d+|\[Request interrupted by user\]|<[a-z-]+>text")


# Every key the fixtures hold (besides ids used as keys). A new version's fixture with a key not listed here fails the
# leak test: read where it came from, then add it.
KNOWN_KEYS = frozenset({
    "advisorModel", "agentId", "agentType", "apiBlockIndex", "attributionAgent", "attributionSkill", "branch",
    "cache_creation", "cache_creation_input_tokens", "cache_read_input_tokens", "caller", "classifierBoundary",
    "clean", "command", "container", "content", "context", "context_management", "counts", "cwd", "dataFlowOn",
    "decision", "default_branch", "description", "diagnostics", "durationMs", "effort", "entrypoint",
    "ephemeral_1h_input_tokens", "ephemeral_5m_input_tokens", "error", "failedHookErrorIndexes", "fallback_credit",
    "file_path", "finished", "gitBranch", "git_state", "hasOutput", "hookAdditionalContext", "hookCount",
    "hookErrors", "hookInfos", "host", "id", "inference_geo", "input", "input_tokens", "input_transformations",
    "interrupted", "isAsync", "isBuiltIn", "isMeta", "isSidechain", "is_error", "iterations", "kind",
    "launchedWithDefaults", "level", "live_cwd", "madeBy", "message", "model", "modified", "name", "origin",
    "output_tokens", "output_tokens_details", "parentUuid", "perTurnEffort", "permissionDecision", "permissionMode",
    "pickedEffortModel", "platform", "porcelain", "preventedContinuation", "prompt", "promptCacheRequested",
    "promptId", "promptIndex", "promptSource", "push_remote", "reasonType", "remote", "remotes", "request",
    "requestId", "requestNonInteractive", "requestRef", "requestShape", "requestedModel", "role", "root",
    "rowSource", "sandboxed", "serverClassifierContext", "serverClassifierRequest", "server_tool_use",
    "service_tier", "sessionId", "session_id", "signature", "source", "sourceToolAssistantUUID", "spawnDepth",
    "speed", "staged", "status", "stderr", "stdout", "stopReason", "stop_details", "stop_reason", "stop_sequence",
    "subagent_type", "subtype", "success", "text", "thinking", "thinkingDisplay", "thinkingDurationMs",
    "thinking_tokens", "timestamp", "toolEndsTurn", "toolInputStreamMs", "toolUseID", "toolUseId", "toolUseResult",
    "tool_use_id", "truncated", "turnIndex", "turnOrigin", "turnPosition", "turnPromptId", "type", "untracked",
    "untracked_normal", "usage", "userType", "uuid", "version", "visibility", "visibility_cache",
    "web_fetch_requests", "web_search_requests", "wireIngestContext", "wireToolInputs",
})


def _strings_and_keys(v, key="", out=None):
    out = out if out is not None else []
    if isinstance(v, dict):
        for k, x in v.items():
            out.append(("<key>", k))
            _strings_and_keys(x, k, out)
    elif isinstance(v, list):
        for x in v:
            _strings_and_keys(x, key, out)
    elif isinstance(v, str):
        out.append((key, v))
    return out


@pytest.mark.parametrize("version", VERSIONS)
def test_fixture_holds_placeholders_only(version):
    san = _sanitiser()
    vocab = san.MODELS | san.TOOLS | san.AGENT_TYPES | {"mcp__tool", "Tool"}
    for path in sorted((FIXTURES / version).rglob("*.json*")):
        docs = entries(path) if path.suffix == ".jsonl" else [json.loads(path.read_text())]
        for key, s in _strings_and_keys(docs):
            if key == "<key>":
                assert s in KNOWN_KEYS or PLACEHOLDER.fullmatch(s), (path.name, s)
            else:
                assert PLACEHOLDER.fullmatch(s) or s in vocab or key in san.ENUM_KEYS and san.WORD.fullmatch(s), \
                    (path.name, key, s)


def test_sanitiser_keeps_shape_and_links_ids():
    san = _sanitiser()
    s = san.Sanitiser()
    real = {"type": "assistant", "timestamp": "2025-06-01T09:30:00.000Z", "cwd": "/home/someone/project",
            "message": {"id": "msg_01AbCdEfGhIjKlMnOpQrStUv", "model": "claude-secret-9", "role": "assistant",
                        "content": [{"type": "tool_use", "id": "toolu_01AbCdEfGhIjKlMnOpQrStUv", "name": "mcp__x__y",
                                     "input": {"command": "rm -rf /tmp/x", "token": "hunter2"}},
                                    {"type": "unknown_block", "data": "x"}],
                        "usage": {"input_tokens": 12345, "output_tokens": 7}},
            "/path/as/key": 1}
    out = s.entry(real)
    assert out == {"type": "assistant", "timestamp": "2026-01-01T00:00:01.000Z", "cwd": "text",
                   "message": {"role": "assistant", "id": "msg_01", "model": "claude-sonnet-5-5",
                               "content": [{"type": "tool_use", "id": "toolu_01", "name": "mcp__tool",
                                            "input": {"command": "text"}}],
                               "usage": {"input_tokens": 12000, "output_tokens": 7}}}
    result = s.entry({"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_01AbCdEfGhIjKlMnOpQrStUv", "content": "secret output"}]}})
    assert result["message"]["content"][0]["tool_use_id"] == "toolu_01"
    assert s.entry({"type": "user", "message": {"content": "[Request interrupted by user for tool use]"}}
                   )["message"]["content"] == "[Request interrupted by user]"
    assert s.entry({"type": "mode", "mode": "x"}) == {"type": "mode", "mode": "text"}  # main() drops such entries


def _run_sanitiser(*args) -> "subprocess.CompletedProcess":
    import subprocess
    import sys
    script = Path(__file__).parents[1] / "scripts" / "sanitize-transcript.py"
    return subprocess.run([sys.executable, str(script), *map(str, args)], capture_output=True, text=True)


def _tiny_session(path: Path, version: str | None = "1.2.3") -> None:
    """A finished turn: a prompt, a tool call, its result, the reply that ends the turn."""
    v = {"version": version} if version else {}
    rows = [{"type": "user", **v, "message": {"role": "user", "content": "go"}},
            {"type": "assistant", **v, "message": {"id": "msg_01AbCdEfGhIjKlMnOpQrSt", "role": "assistant",
             "stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "toolu_01AbCdEfGhIjKlMnOpQrSt",
                                                     "name": "Bash", "input": {"command": "ls"}}]}},
            {"type": "user", **v, "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "toolu_01AbCdEfGhIjKlMnOpQrSt", "content": "x"}]}},
            {"type": "assistant", **v, "message": {"id": "msg_02AbCdEfGhIjKlMnOpQrSt", "role": "assistant",
             "stop_reason": "end_turn", "content": [{"type": "text", "text": "done"}]}}]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_sanitiser_writes_a_whole_fixture_or_nothing(tmp_path):
    src = tmp_path / "src" / "s1.jsonl"
    src.parent.mkdir()
    _tiny_session(src)
    out = tmp_path / "out" / "1.2.3"
    done = _run_sanitiser(src, out)
    assert done.returncode == 0, done.stderr
    assert [e["type"] for e in entries(out / "session.jsonl")] == ["user", "assistant", "user", "assistant"]
    again = _run_sanitiser(src, out)  # never over an existing fixture
    assert again.returncode != 0 and "already exists" in again.stderr

    sub = tmp_path / "src" / "agent-a0123456789abcdef.jsonl"
    _tiny_session(sub)
    sub.with_suffix(".meta.json").write_text("[1, 2]")  # a meta file that isn't an object
    bad = _run_sanitiser(src, tmp_path / "out" / "bad", "--subagent", sub)
    assert bad.returncode != 0 and "not an object" in bad.stderr
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["1.2.3"]  # no half-written or temp folder


def test_sanitiser_needs_a_version(tmp_path):
    src = tmp_path / "s1.jsonl"
    _tiny_session(src, version=None)
    done = _run_sanitiser(src, tmp_path / "out")
    assert done.returncode != 0 and "pass --version" in done.stderr and not (tmp_path / "out").exists()


# --- the panel shows it

def test_header_shows_the_cue():
    from agent_panel.app import AgentPanelApp
    from agent_panel.session import Snapshot
    from tests.helpers import polled
    from tests.test_app import OneSnapshot
    from tests.test_tree import ag

    root = ag("main", None, 0, "main")
    root.format_cue = "transcript format not recognised (9.9.9)"

    async def header():
        app = AgentPanelApp(OneSnapshot(Snapshot("abcdef123456", [root], 0, None)), Path("/proj/demo"))
        async with app.run_test(size=(100, 20)) as pilot:
            await polled(pilot)
            return str(app.query_one("#header").content)

    assert asyncio.run(header()) == "agent-panel · abcdef12 · demo · transcript format not recognised (9.9.9)"


def test_a_retired_subagent_takes_its_cue_with_it():
    """The header reads the rows it shows: a subagent retired from the table leaves no cue behind."""
    from agent_panel.app import AgentPanelApp
    from agent_panel.session import Snapshot
    from tests.helpers import polled
    from tests.test_app import OneSnapshot
    from tests.test_tree import ag

    old = ag("a1", "main", 1, "old task", status="done", finished_at=time.time() - 24 * 3600,
             format_cue="transcript format not recognised (9.9.9)")

    async def header():
        app = AgentPanelApp(OneSnapshot(Snapshot("abcdef123456", [ag("main", None, 0, "main"), old], 0, None)),
                            Path("/proj/demo"))
        async with app.run_test(size=(100, 20)) as pilot:
            await polled(pilot)
            return str(app.query_one("#header").content)

    assert asyncio.run(header()) == "agent-panel · abcdef12 · demo · 1 done"
