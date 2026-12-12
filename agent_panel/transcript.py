"""Incremental JSONL transcript reader.

Field paths verified against real transcripts on 2026-11-13. Notes: an Agent
tool_use's input.model is optional, and a subagent .meta.json may lack `finished`.
"""
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

TOOL_STALE_S = 30 * 60  # an open tool call (or a background command) with no write for this long is stale
LAST_MESSAGE_MAX = 200  # the ship's log's check-in line keeps at most this many characters of it


class Tail:
    """Reads only the bytes appended since the last poll."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.offset = 0
        self._buf = b""
        self.was_reset = False
        self._ino: tuple[int, int] | None = None

    def poll(self) -> list[dict]:
        self.was_reset = False
        try:
            st = self.path.stat()
            ino = (st.st_dev, st.st_ino)
            # Shorter, or another file in its place (even a larger one): read it again from the start.
            if st.st_size < self.offset or self._ino is not None and ino != self._ino:
                self.offset, self._buf, self.was_reset = 0, b"", True
            self._ino = ino
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                data = f.read()
        except OSError:
            return []
        self.offset += len(data)
        data = self._buf + data
        *lines, self._buf = data.split(b"\n")
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out


@dataclass
class FileStats:
    model: str | None = None
    effort: str | None = None
    advisor_model: str | None = None
    burn: int = 0
    cache_read: int = 0
    advisor_calls: int = 0
    last_advisor_at: str | None = None
    agent_calls: dict[str, dict] = field(default_factory=dict)
    seen_ids: set[str] = field(default_factory=set)
    last_entry_at: str | None = None
    turn_ended: bool = False  # the last assistant message ended the turn and no prompt has come since
    open_tools: set[str] = field(default_factory=set)  # client tool calls with no tool_result yet
    tools: dict[str, str] = field(default_factory=dict)  # each open call's id -> tool_text, oldest first
    context: int = 0  # the last assistant message's prompt size: input + cache read + cache creation tokens
    awaiting_reply: bool = False  # a tool result or a prompt came in: the model speaks next
    watches: dict[str, float | None] = field(default_factory=dict)  # background task id -> deadline (epoch), if any
    # The ship's log: the first line of the message that ended the turn (None until one ends, or when it had no
    # text), cleared by the next prompt. A message's text can sit in an earlier entry than its end_turn.
    last_message: str | None = None
    text_line: tuple[str, str] | None = None  # (message id, first line) of the latest assistant text seen
    # The format canary (see `unrecognised`): streaks that a normal transcript keeps short, whatever its pace.
    version: str | None = None  # the Claude Code version the latest entry carried
    since_reply: int = 0  # entries since the last assistant entry that folded (a message with a content list)
    replies_no_usage: int = 0  # assistant entries in a row with no usage
    replies_no_model: int = 0  # assistant entries in a row with no model
    replies_no_stop: int = 0  # assistant entries in a row with no stop_reason key (turn end)
    replies_no_time: int = 0  # assistant entries in a row with no timestamp
    fold_errors: int = 0  # entries that raised since an assistant entry last folded whole
    calls_unanswered: int = 0  # tool calls opened since a tool_result last closed one


def _count(v) -> int:
    """A token count, or 0 for anything that isn't a plain int."""
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


TOOL_TEXT_MAX = 32
TOOL_TARGET_KEYS = ("file_path", "command", "pattern", "description", "url")


def tool_text(name: str, inp: dict) -> str:
    """A tool call in a few words: its name and its target, the first of TOOL_TARGET_KEYS that is a string (a path as
    its file name), on one line, cut to TOOL_TEXT_MAX characters with `…`."""
    target = next((inp[k] for k in TOOL_TARGET_KEYS if isinstance(inp, dict) and isinstance(inp.get(k), str)), None)
    if target is not None and target is inp.get("file_path"):
        target = target.rstrip("/").rsplit("/", 1)[-1]
    text = " ".join(f"{name} {target}".split()) if target else str(name)
    return text if len(text) <= TOOL_TEXT_MAX else text[:TOOL_TEXT_MAX - 1] + "…"


def _close_all(stats: FileStats) -> None:
    stats.open_tools.clear()
    stats.tools.clear()


# Entry types Claude Code writes in bursts that say nothing about a turn (a request's blobs, file history, session
# settings). The canary doesn't count them: a resume can write a hundred request blobs before the first reply.
BOOKKEEPING = frozenset({
    "api-request", "api-request-blob", "api-request-shape", "file-history-snapshot", "file-history-delta",
    "data-flow-records", "queue-operation", "last-prompt", "mode", "permission-mode", "atis-latch", "ai-title",
    "agent-name", "session-owner", "bridge-session", "pr-link", "tools-used", "cost-state", "continued-in",
    "derived-from",
})


def fold(stats: FileStats, entries: list[dict], skip_sidechain: bool) -> int:
    """Fold entries into stats; return the number of new advisor calls."""
    new_advisor = 0
    for e in entries:
        if not isinstance(e, dict) or skip_sidechain and e.get("isSidechain"):
            continue
        if isinstance(e.get("version"), str):
            stats.version = e["version"]
        if e.get("type") not in BOOKKEEPING:
            stats.since_reply += 1
        try:
            new_advisor += _fold_entry(stats, e)
            if e.get("type") == "assistant":
                stats.fold_errors = 0
        except Exception:  # an entry of a shape we didn't expect: it doesn't fold, and the canary counts it
            stats.fold_errors += 1
    return new_advisor


def _fold_entry(stats: FileStats, e: dict) -> int:
    """One entry into stats; return its new advisor calls."""
    new_advisor = 0
    ts = e.get("timestamp")
    if ts:
        stats.last_entry_at = ts
    msg = e.get("message")
    if e.get("type") == "user" and isinstance(msg, dict):
        _fold_user(stats, e, msg.get("content"), ts)
    if e.get("type") != "assistant" or not isinstance(msg, dict):
        return 0
    if isinstance(msg.get("content"), list):
        stats.since_reply = 0
    stats.replies_no_usage = 0 if isinstance(msg.get("usage"), dict) else stats.replies_no_usage + 1
    stats.replies_no_model = 0 if isinstance(msg.get("model"), str) else stats.replies_no_model + 1
    stats.replies_no_stop = 0 if "stop_reason" in msg else stats.replies_no_stop + 1
    stats.replies_no_time = 0 if isinstance(ts, str) else stats.replies_no_time + 1
    stats.turn_ended = msg.get("stop_reason") == "end_turn"
    stats.awaiting_reply = False
    mid = msg.get("id")
    line = _first_line(msg.get("content"))
    if line and (stats.text_line is None or stats.text_line[0] != mid):
        stats.text_line = (mid, line)
    if stats.turn_ended:
        stats.last_message = stats.text_line[1] if stats.text_line and stats.text_line[0] == mid else None
    if stats.turn_ended:  # an ended turn has no client call open, even if a result never got written
        _close_all(stats)
    if msg.get("model"):
        stats.model = msg["model"]
    if e.get("effort"):
        stats.effort = e["effort"]
    if e.get("advisorModel"):
        stats.advisor_model = e["advisorModel"]
    usage = msg.get("usage")
    if isinstance(usage, dict):
        size = sum(_count(usage.get(k)) for k in ("input_tokens", "cache_read_input_tokens",
                                                  "cache_creation_input_tokens"))
        if size > 0:  # a synthetic message (an API error, "No response requested.") counts nothing: keep the last
            stats.context = size
    if mid and mid not in stats.seen_ids and isinstance(usage, dict):
        stats.seen_ids.add(mid)
        stats.burn += sum(_count(usage.get(k)) for k in ("input_tokens", "cache_creation_input_tokens", "output_tokens"))
        stats.cache_read += _count(usage.get("cache_read_input_tokens"))
    content = msg.get("content")
    for b in content if isinstance(content, list) else []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "tool_use" and b.get("id"):
            stats.open_tools.add(b["id"])
            stats.calls_unanswered += 1
            if not stats.turn_ended and b.get("name") != "Agent":  # a subagent has a row of its own
                stats.tools[b["id"]] = tool_text(str(b.get("name") or "?"), b.get("input") or {})
        if b.get("type") == "tool_use" and b.get("name") == "Agent" and b.get("id"):
            inp = b.get("input") if isinstance(b.get("input"), dict) else {}
            stats.agent_calls[b["id"]] = {
                "description": inp.get("description"),
                "model": inp.get("model"),
                "subagent_type": inp.get("subagent_type"),
            }
        elif b.get("type") == "server_tool_use" and b.get("name") == "advisor":
            stats.advisor_calls += 1
            new_advisor += 1
            stats.last_advisor_at = ts or stats.last_advisor_at
    return new_advisor


INTERRUPT = "[Request interrupted by user"
NO_REPLY = ("<bash-input>", "<bash-stdout>", "<bash-stderr>", "<local-command-", "<command-name>", "<command-message>")
TASK_ID = re.compile(r"<task-id>([^<]+)</task-id>")
TASK_ENDED = re.compile(r"<status>[^<]+</status>|\[Monitor expired")


def _epoch(ts) -> float | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError, TypeError):
        return None


def _text(content) -> str:
    if isinstance(content, str):
        return content
    return "".join(t for b in content if isinstance(b, dict) and b.get("type") == "text"
                   and isinstance(t := b.get("text"), str)) \
        if isinstance(content, list) else ""


def _fold_user(stats: FileStats, e: dict, content, ts) -> None:
    """A user entry: tool results close calls and start background watches; a prompt or a task notification owes
    the model a reply; an interrupt hands the turn back to the person."""
    results = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"] if isinstance(content, list) else []
    for b in results:
        if b.get("tool_use_id") in stats.open_tools:
            stats.calls_unanswered = 0
        stats.open_tools.discard(b.get("tool_use_id"))
        stats.tools.pop(b.get("tool_use_id"), None)
    r = e.get("toolUseResult")
    if results and isinstance(r, dict):
        start = _epoch(ts)
        if isinstance(r.get("taskId"), str):  # a Monitor: it ends at its own timeout, unless persistent
            ms = r.get("timeoutMs")
            stats.watches[r["taskId"]] = None if r.get("persistent") or start is None or not isinstance(ms, (int, float)) \
                else start + min(ms / 1000, TOOL_STALE_S)
        elif isinstance(r.get("backgroundTaskId"), str):  # a background command: bounded like a tool call
            stats.watches[r["backgroundTaskId"]] = None if start is None else start + TOOL_STALE_S
        elif isinstance(r.get("task_id"), str):  # TaskStop
            stats.watches.pop(r["task_id"], None)
    text = _text(content)
    if text.startswith("<task-notification>") and (m := TASK_ID.search(text)) and TASK_ENDED.search(text):
        stats.watches.pop(m.group(1).strip(), None)
    if text.startswith(INTERRUPT):
        _close_all(stats)
        stats.turn_ended = stats.awaiting_reply = False  # as before: no end_turn, so no attention call
        return
    if e.get("isMeta"):
        return
    if results:
        stats.awaiting_reply = True
    elif _is_prompt(content):
        stats.turn_ended = False
        stats.last_message = None
        stats.awaiting_reply = not e.get("isCompactSummary") and not text.lstrip().startswith(NO_REPLY)


def _first_line(content) -> str | None:
    """The first non-blank line of an assistant message's text, stripped and cut to LAST_MESSAGE_MAX."""
    for line in _text(content).splitlines():
        if line.strip():
            return " ".join(line.split())[:LAST_MESSAGE_MAX]
    return None


def _is_prompt(content) -> bool:
    """A user entry the person typed, not a tool result coming back."""
    if isinstance(content, str):
        return True
    return isinstance(content, list) and not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


def short_model(model_id: str | None) -> str:
    """claude-sonnet-5-5 -> 'sonnet 5.5', claude-opus-5 -> 'opus 5'; None -> '?'; unknown shapes unchanged."""
    if not model_id:
        return "?"
    m = re.fullmatch(r"claude-([a-z]+)-(\d+)(?:-(\d+))?", model_id)
    if not m:
        return model_id
    return f"{m[1]} {m[2]}.{m[3]}" if m[3] else f"{m[1]} {m[2]}"


# The format canary's thresholds, each well past the longest streak seen when replaying every prefix of every real
# main and subagent transcript of this repo (206 files, Claude Code 2.1.311 to 2.1.332, on 2026-12-11): 31 entries
# with no reply, 0 replies missing a field or raising, 13 unanswered tool calls.
NO_REPLY_AFTER = 200  # entries with no assistant entry that folds
NO_FIELD_AFTER = 30  # assistant entries in a row without usage, a model, a stop_reason or a timestamp, or that raised
UNANSWERED_AFTER = 60  # tool calls with no tool_result closing any of them


def unrecognised(stats: FileStats) -> str | None:
    """Why this transcript's format looks unrecognised, or None. Claude Code changing its fields shows as a streak
    a normal transcript never builds: many entries and no assistant message folds; assistant messages but never a
    usage, a model, a stop_reason or a timestamp (burn, model, turn end or idle time freeze); entries that raise; tool
    calls that no tool_result ever closes (always busy). A quiet session writes nothing, so it builds no streak."""
    if stats.since_reply >= NO_REPLY_AFTER:
        return "no assistant messages"
    for streak, reason in ((stats.fold_errors, "entries that don't fold"), (stats.replies_no_usage, "no usage"),
                           (stats.replies_no_model, "no model"), (stats.replies_no_stop, "no stop_reason"),
                           (stats.replies_no_time, "no timestamp")):
        if streak >= NO_FIELD_AFTER:
            return reason
    if stats.calls_unanswered >= UNANSWERED_AFTER:
        return "no tool results"
    return None


def format_cue(stats: FileStats) -> str | None:
    """The panel's warning for an unrecognised transcript (header cue), with the Claude Code version when known."""
    if unrecognised(stats) is None:
        return None
    return f"transcript format not recognised ({stats.version})" if stats.version else "transcript format not recognised"
