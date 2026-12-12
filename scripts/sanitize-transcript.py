#!/usr/bin/env python3
"""Cut a small, shape-only fixture out of a real Claude Code transcript (feat-8, the transcript-format canary).

    scripts/sanitize-transcript.py SESSION.jsonl OUTDIR [--version 2.1.332] [--subagent agent-XXXX.jsonl]

It picks one finished turn of the main session (a typed prompt, a tool call and its result, an Agent call when the
turn has one, the message that ends the turn and the system entry after it) and one subagent, then writes
OUTDIR/session.jsonl, OUTDIR/session/subagents/agent-a01.jsonl and agent-a01.meta.json, the layout the panel reads.
Only a turn whose user, assistant and system entries all carry --version (or no version at all) is picked, and the
subagent's entries must too. Without --version it is the first version the session file names. OUTDIR must not
exist yet: the fixture is built in a temporary folder beside it and moved into place only once it is complete.

The fixture keeps the shape, not the content:
- every kept key, and the JSON type of every value, stays as it was;
- every string becomes a placeholder of its kind: "text"; a timestamp (2026-01-01T00:00:00.000Z plus one second
  a line); ids numbered in order of first sight, so a tool call still meets its result (toolu_01, msg_01,
  00000000-0000-4000-8000-000000000001); a model, tool name or agent type from a short allow-list; a version;
  the format's own words (type, role, stop_reason and the like) when they look like a word, else "text";
  the user-text markers the panel reads (an interrupt, a task notification, `<bash-input>`) keep the marker only;
- numbers round to two significant figures; a list keeps its first three items;
- anything it doesn't recognise goes: entry types other than user, assistant and system, content blocks of an
  unknown type, keys that aren't plain identifiers, and every key of a tool's input or result outside a short list.

Only run it on this repo's own sessions: $CLAUDE_CONFIG_DIR/projects/<this repo's project folder>*/, which
also holds its worktrees' sessions.
tests/test_transcript_formats.py checks every fixture holds placeholders only.
"""
import argparse
import json
import math
import re
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent_panel.transcript import INTERRUPT, NO_REPLY, _is_prompt, _text  # noqa: E402  (the reader's own rules)

KEEP_TYPES = {"user", "assistant", "system"}
BLOCK_TYPES = {"text", "thinking", "redacted_thinking", "tool_use", "tool_result", "server_tool_use", "image"}
MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2", "claude-fable-5-1",
          "<synthetic>", "opus", "sonnet", "haiku", "fable"}
MODEL_KEYS = {"model", "requestedModel", "advisorModel", "pickedEffortModel", "resolvedModel"}
DEFAULT_MODEL = "claude-sonnet-5-5"
TOOLS = {"Bash", "Read", "Edit", "Write", "Grep", "Glob", "Agent", "Task", "Skill", "ToolSearch", "WebFetch",
         "WebSearch", "Monitor", "TaskStop", "TodoWrite", "advisor"}
AGENT_TYPES = {"general-purpose", "Explore", "Plan", "claude", "fork"}
# Keys whose values are the format's own vocabulary, kept when they look like one word.
ENUM_KEYS = {"type", "role", "stop_reason", "subtype", "level", "userType", "entrypoint", "permissionMode", "effort",
             "perTurnEffort", "thinkingDisplay", "service_tier", "speed", "kind", "promptSource", "turnOrigin",
             "decision", "source", "status", "inference_geo", "operation", "sessionKind"}
WORD = re.compile(r"[a-z][a-z0-9_-]{0,23}")
VERSION = re.compile(r"\d+\.\d+\.\d+")
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,39}")
# Tool inputs and results are the tool's own data: only these keys stay (the panel reads the first few).
INPUT_KEYS = {"file_path", "command", "pattern", "description", "url", "prompt", "model", "subagent_type",
              "run_in_background", "timeout", "path"}
RESULT_KEYS = {"taskId", "backgroundTaskId", "timeoutMs", "persistent", "task_id", "agentId", "status", "success",
               "interrupted", "stdout", "stderr", "isAsync", "totalTokens", "totalDurationMs", "totalToolUseCount"}
# The user-text markers the panel reads (agent_panel.transcript): a fixture keeps the marker, not the text after it.
MARKERS = (INTERRUPT, "<task-notification>") + NO_REPLY
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
PREFIXED_ID = re.compile(r"([a-z]+)_(?=[A-Za-z0-9]*[0-9])[A-Za-z0-9]{16,}")  # toolu_01AbC..., msg_..., req_...
AGENT_ID = re.compile(r"a[0-9a-f]{15,17}")
BASE_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)


class Sanitiser:
    def __init__(self):
        self.ids: dict[str, str] = {}
        self.counts: dict[str, int] = {}
        self.clock = 0  # seconds after BASE_TIME of the next timestamp

    def id(self, value: str) -> str | None:
        """A numbered placeholder for an id, the same one each time it comes back; None if `value` isn't an id."""
        if value in self.ids:
            return self.ids[value]
        if UUID.fullmatch(value):
            kind, fmt = "uuid", "00000000-0000-4000-8000-{:012d}"
        elif AGENT_ID.fullmatch(value):
            kind, fmt = "agent", "a{:02d}"
        elif m := PREFIXED_ID.fullmatch(value):
            kind, fmt = m[1], m[1] + "_{:02d}"
        else:
            return None
        self.counts[kind] = self.counts.get(kind, 0) + 1
        self.ids[value] = fmt.format(self.counts[kind])
        return self.ids[value]

    def timestamp(self) -> str:
        self.clock += 1
        return (BASE_TIME + timedelta(seconds=self.clock)).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def string(self, key: str, value: str, parent_type: str | None) -> str:
        if key == "timestamp":
            return self.timestamp()
        if key == "version" and VERSION.fullmatch(value):
            return value
        if key in MODEL_KEYS:
            return value if value in MODELS else DEFAULT_MODEL
        if key == "name" and parent_type in ("tool_use", "server_tool_use"):
            return value if value in TOOLS else "mcp__tool" if value.startswith("mcp__") else "Tool"
        if key in ("agentType", "subagent_type"):
            return value if value in AGENT_TYPES else "general-purpose"
        if key in ENUM_KEYS and WORD.fullmatch(value):
            return value
        if (mapped := self.id(value)) is not None:
            return mapped
        for marker in MARKERS:
            if value.startswith(marker):
                return marker + ("]" if marker.startswith("[") else "text")
        return "text"

    def value(self, key: str, v, parent_type: str | None = None):
        if isinstance(v, bool) or v is None:
            return v
        if isinstance(v, (int, float)):
            return round_2(v)
        if isinstance(v, str):
            return self.string(key, v, parent_type)
        if isinstance(v, list):
            out = [self.value(key, x, parent_type) for x in v[:3]]
            return [x for x in out if x is not DROP]
        if isinstance(v, dict):
            return self.mapping(key, v)
        return DROP

    def mapping(self, key: str, d: dict):
        if "type" in d and key in ("content", "message") and isinstance(d.get("type"), str) \
                and d["type"] not in BLOCK_TYPES and not d["type"].endswith("_tool_result") and "role" not in d:
            return DROP  # a content block of a type we don't know
        allowed = INPUT_KEYS if key == "input" else RESULT_KEYS if key == "toolUseResult" else None
        out = {}
        for k, v in sorted(d.items(), key=lambda kv: FIRST.get(kv[0], len(FIRST))):
            if (mapped := self.id(k)) is not None:  # a map keyed by ids (wireToolInputs: tool call id -> its input)
                if isinstance(v, dict):
                    out[mapped] = self.mapping("input" if key == "wireToolInputs" else k, v)
                continue
            if not IDENT.fullmatch(k) or allowed is not None and k not in allowed:
                continue
            new = self.value(k, v, d.get("type") if isinstance(d.get("type"), str) else None)
            if new is not DROP:
                out[k] = new
        return out

    def entry(self, e: dict) -> dict:
        return self.mapping("", e)


DROP = object()
# The keys the panel reads come first on each line, so a fixture reads top-down; the rest keep their order.
FIRST = {k: i for i, k in enumerate(("type", "subtype", "timestamp", "isSidechain", "isMeta", "version", "message",
                                     "role", "id", "model", "stop_reason", "content", "usage", "toolUseResult",
                                     "tool_use_id", "name", "input", "text"))}


def round_2(v):
    """Two significant figures, keeping the type: 12345 -> 12000, 0.123 -> 0.12."""
    if v == 0:
        return v
    digits = 1 - int(math.floor(math.log10(abs(v))))
    r = round(v, digits)
    return int(r) if isinstance(v, int) else r


def load(path: Path) -> list[dict]:
    out = []
    for line in path.read_text().splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict):
            out.append(e)
    return out


def content(e: dict):
    m = e.get("message")
    return m.get("content") if isinstance(m, dict) else None


def blocks(e: dict, kind: str) -> list[dict]:
    c = content(e)
    return [b for b in c if isinstance(b, dict) and b.get("type") == kind] if isinstance(c, list) else []


def is_prompt(e: dict) -> bool:
    """A prompt the person typed: what the panel calls a prompt (transcript._is_prompt), minus meta entries,
    compaction summaries, sidechains and marked text (an interrupt, a `!` command, a task notification)."""
    if e.get("type") != "user" or e.get("isMeta") or e.get("isCompactSummary") or e.get("isSidechain"):
        return False
    c = content(e)
    return _is_prompt(c) and not _text(c).lstrip().startswith(MARKERS)


def ends_turn(e: dict) -> bool:
    m = e.get("message")
    return e.get("type") == "assistant" and isinstance(m, dict) and m.get("stop_reason") == "end_turn"


def result_index(entries: list[dict], start: int, stop: int, tool_id: str) -> int | None:
    for i in range(start, stop):
        if any(b.get("tool_use_id") == tool_id for b in blocks(entries[i], "tool_result")):
            return i
    return None


def pick_turn(entries: list[dict], version: str, agent_ids: set[str]) -> list[int] | None:
    """The indices to keep from the shortest finished turn of `version` with a tool call and its result; a turn whose
    Agent call spawned one of `agent_ids` wins."""
    prompts = [i for i, e in enumerate(entries) if is_prompt(e)] + [len(entries)]
    best = None
    for start, nxt in zip(prompts, prompts[1:]):
        end = next((i for i in range(start, nxt) if ends_turn(entries[i])), None)
        if end is None or any(entries[i].get("version") not in (None, version) for i in range(start, end + 1)
                              if entries[i].get("type") in KEEP_TYPES):
            continue
        first_call = first_result = agent_call = agent_result = None
        for i in range(start, end):
            for b in blocks(entries[i], "tool_use"):
                r = result_index(entries, i + 1, end, b.get("id"))
                if r is None:
                    continue
                if b.get("name") in ("Agent", "Task"):
                    spawned = entries[r].get("toolUseResult")
                    if agent_call is None and isinstance(spawned, dict) and spawned.get("agentId") in agent_ids:
                        agent_call, agent_result = i, r
                elif first_call is None:
                    first_call, first_result = i, r
        if first_call is None:
            continue
        keep = {start, end, first_call, first_result}
        keep |= {i for i in range(start + 1, min(first_result, start + 6)) if entries[i].get("type") in KEEP_TYPES}
        if agent_call is not None:
            keep |= {agent_call, agent_result}
        mid = entries[end]["message"].get("id")
        keep |= {i for i in range(max(start, end - 3), end) if entries[i].get("type") == "assistant"
                 and isinstance(entries[i].get("message"), dict) and entries[i]["message"].get("id") == mid}
        after = next((i for i in range(end + 1, min(nxt, end + 4)) if entries[i].get("type") == "system"), None)
        if after is not None:
            keep.add(after)
        keep = sorted(i for i in keep if entries[i].get("type") in KEEP_TYPES and not entries[i].get("isSidechain"))
        said = any(blocks(entries[i], "text") for i in keep if entries[i].get("type") == "assistant"
                   and entries[i]["message"].get("id") == mid)  # the turn ends on a message with text: a last message
        score = (agent_call is None, not said, len(keep))
        if best is None or score < best[0]:
            best = (score, keep)
    return best[1] if best else None


def pick_subagent(entries: list[dict]) -> list[int]:
    """Its first prompt, up to its first tool result (at most 6 entries), and the message that ends its turn (or the
    turn-ending tool call and its result)."""
    kept = [i for i, e in enumerate(entries) if e.get("type") in KEEP_TYPES]
    head = []
    for i in kept[:6]:
        head.append(i)
        if blocks(entries[i], "tool_result"):
            break
    end = next((i for i in reversed(kept) if ends_turn(entries[i])), kept[-1] if kept else None)
    keep = set(head) | ({end} if end is not None else set())
    if end is not None:  # a run that ends on a tool's result (toolEndsTurn): keep the call that result answers
        ids = {b.get("tool_use_id") for b in blocks(entries[end], "tool_result")}
        keep |= {i for i in kept if i < end and any(b.get("id") in ids for b in blocks(entries[i], "tool_use"))}
    return sorted(keep)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("session", type=Path)
    ap.add_argument("outdir", type=Path)
    ap.add_argument("--version", help="the Claude Code version to cut (default: the first the session file names)")
    ap.add_argument("--subagent", type=Path, help="the subagent file to use (default: the turn's own, if any)")
    args = ap.parse_args()
    out_dir = args.outdir
    if out_dir.exists():
        raise SystemExit(f"{out_dir} already exists: remove it first")
    entries = load(args.session)
    version = args.version or next((e["version"] for e in entries if isinstance(e.get("version"), str)), None)
    if version is None:
        raise SystemExit(f"no entry in {args.session} names a Claude Code version: pass --version")
    sub_dir = args.session.with_suffix("") / "subagents"
    sub_path = args.subagent
    candidates = {sub_path.stem.removeprefix("agent-")} if sub_path else \
        {p.stem.removeprefix("agent-") for p in sub_dir.glob("agent-*.jsonl")} if sub_dir.is_dir() else set()
    keep = pick_turn(entries, version, candidates)
    if keep is None:
        raise SystemExit(f"no finished {version} turn with a tool call and its result in {args.session}")
    spawned = next((r["agentId"] for i in keep if isinstance(r := entries[i].get("toolUseResult"), dict)
                    and r.get("agentId") in candidates), None)
    if sub_path is None and spawned:
        sub_path = sub_dir / f"agent-{spawned}.jsonl"
    sub_entries, meta = [], {}
    if sub_path is not None:  # read and check everything before writing anything
        sub_entries = load(sub_path)
        bad = {e.get("version") for e in sub_entries if e.get("type") in KEEP_TYPES} - {None, version}
        if bad:
            raise SystemExit(f"{sub_path.name} mixes versions {sorted(bad)} with {version}")
        meta_path = sub_path.with_suffix(".meta.json")
        try:
            meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
        except ValueError as err:
            raise SystemExit(f"{meta_path} is not JSON: {err}")
        if not isinstance(meta, dict):
            raise SystemExit(f"{meta_path} holds a {type(meta).__name__}, not an object")

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{out_dir.name}-", dir=out_dir.parent))
    try:
        s = Sanitiser()
        write(tmp / "session.jsonl", [s.entry(entries[i]) for i in keep])
        if sub_path is not None:
            aid = s.id(sub_path.stem.removeprefix("agent-")) or "a01"
            agents = tmp / "session" / "subagents"
            agents.mkdir(parents=True)
            write(agents / f"agent-{aid}.jsonl", [s.entry(sub_entries[i]) for i in pick_subagent(sub_entries)])
            if meta.get("toolUseId") not in s.ids:
                meta.pop("toolUseId", None)  # its Agent call isn't in the slice: don't point at nothing
            (agents / f"agent-{aid}.meta.json").write_text(json.dumps(s.entry(meta), indent=1) + "\n")
        tmp.rename(out_dir)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    print(f"{version}: {len(keep)} main entries -> {out_dir}")


def write(path: Path, entries: list[dict]) -> None:
    path.write_text("".join(json.dumps(e, separators=(", ", ": ")) + "\n" for e in entries))


if __name__ == "__main__":
    main()
