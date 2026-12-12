import json

from agent_panel.transcript import (NO_REPLY_AFTER, NO_FIELD_AFTER, UNANSWERED_AFTER, FileStats, Tail, fold, format_cue,
                                    short_model, unrecognised)
from tests.helpers import advisor_call, agent_call, assistant, write_jsonl

U1 = {"input_tokens": 10, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 1000, "output_tokens": 5}


def test_usage_counted_once_per_message_id():
    s = FileStats()
    fold(s, [assistant("m1", "claude-sonnet-5-5", U1), assistant("m1", "claude-sonnet-5-5", U1),
             assistant("m2", "claude-sonnet-5-5", {"input_tokens": 1, "output_tokens": 2})], skip_sidechain=False)
    assert s.burn == 118
    assert s.cache_read == 1000


def test_sidechain_skipped_when_asked():
    s = FileStats()
    fold(s, [assistant("m1", "claude-sonnet-5-5", U1, sidechain=True)], skip_sidechain=True)
    assert s.burn == 0


def test_latest_model_and_effort_win():
    s = FileStats()
    fold(s, [assistant("m1", "claude-sonnet-5-5", U1, effort="low"),
             assistant("m2", "claude-opus-5-5", U1, effort="high")], skip_sidechain=False)
    assert (s.model, s.effort) == ("claude-opus-5-5", "high")


def test_agent_calls_indexed_by_tool_id():
    s = FileStats()
    fold(s, [assistant("m1", "claude-opus-5-5", U1, blocks=[agent_call("toolu_1", "grep", "haiku")])], skip_sidechain=False)
    assert s.agent_calls["toolu_1"]["description"] == "grep"
    assert s.agent_calls["toolu_1"]["model"] == "haiku"


def test_advisor_calls_counted_and_new_returned():
    s = FileStats()
    first = fold(s, [assistant("m1", "claude-opus-5-5", U1, blocks=[advisor_call("2026-11-13T12:00:01Z"), advisor_call("2026-11-13T12:00:02Z")])], False)
    later = fold(s, [assistant("m2", "claude-opus-5-5", U1, blocks=[advisor_call("2026-11-13T12:00:09Z")], ts="2026-11-13T12:00:09Z")], False)
    assert (first, later) == (2, 1)
    assert s.advisor_calls == 3
    assert s.last_advisor_at == "2026-11-13T12:00:09Z"


def test_advisor_model_tracked():
    s = FileStats()
    fold(s, [assistant("m1", "claude-opus-5-5", U1, advisor_model="claude-fable-5-1")], False)
    assert s.advisor_model == "claude-fable-5-1"


def test_tail_keeps_partial_line(tmp_path):
    p = tmp_path / "a.jsonl"
    whole = json.dumps({"n": 2})
    write_jsonl(p, [{"n": 1}], partial_tail=whole[:5])
    t = Tail(p)
    assert t.poll() == [{"n": 1}]
    with open(p, "a") as f:
        f.write(whole[5:] + "\n")
    assert t.poll() == [{"n": 2}]


def test_tail_resets_when_file_shrinks(tmp_path):
    p = tmp_path / "a.jsonl"
    write_jsonl(p, [{"n": 1}, {"n": 2}, {"n": 3}])
    t = Tail(p)
    assert len(t.poll()) == 3
    write_jsonl(p, [{"n": 9}])
    assert t.poll() == [{"n": 9}]


def test_tail_skips_bad_json(tmp_path):
    p = tmp_path / "a.jsonl"
    p.write_text('{"n": 1}\nnot json\n{"n": 2}\n')
    assert Tail(p).poll() == [{"n": 1}, {"n": 2}]


def test_tail_missing_file_is_empty(tmp_path):
    assert Tail(tmp_path / "nope.jsonl").poll() == []


def test_short_model():
    assert short_model("claude-sonnet-5-5") == "sonnet 5.5"
    assert short_model("claude-opus-5-5") == "opus 5.5"
    assert short_model("claude-fable-5-1") == "fable 5.1"
    assert short_model(None) == "?"
    assert short_model("gpt-weird") == "gpt-weird"


def test_short_model_two_part_ids():
    # Real transcripts contain ids with no minor version, e.g. claude-opus-5.
    assert short_model("claude-opus-5") == "opus 5"
    assert short_model("claude-sonnet-5") == "sonnet 5"


def test_turn_ended_follows_stop_reason_and_prompts():
    def asst(mid, reason):
        e = assistant(mid, "claude-opus-5-5", U1)
        e["message"]["stop_reason"] = reason
        return e

    def user(content, meta=False):
        return {"type": "user", "isMeta": meta, "message": {"role": "user", "content": content}}

    s = FileStats()
    fold(s, [user("hi"), asst("m1", "tool_use")], skip_sidechain=True)
    assert s.turn_ended is False
    fold(s, [user([{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]), asst("m2", "end_turn")], skip_sidechain=True)
    assert s.turn_ended is True
    fold(s, [user("ok", meta=True)], skip_sidechain=True)
    assert s.turn_ended is True  # injected meta entries are not prompts
    fold(s, [user("next question")], skip_sidechain=True)
    assert s.turn_ended is False
    fold(s, [asst("m3", "end_turn")], skip_sidechain=True)
    assert s.turn_ended is True


# ---- What a session is busy with: open tool calls, a reply owed, background watches ----
from datetime import datetime, timezone


def tool_use(tid, name="Bash", stop="tool_use", ts="2026-11-13T12:00:00.000Z"):
    e = assistant("m-" + tid, "claude-opus-5-5", U1, ts=ts, blocks=[{"type": "tool_use", "id": tid, "name": name, "input": {}}])
    e["message"]["stop_reason"] = stop
    return e


def tool_result(tid, ts="2026-11-13T12:00:01.000Z", result=None):
    e = {"type": "user", "timestamp": ts,
         "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": "ok"}]}}
    if result is not None:
        e["toolUseResult"] = result
    return e


def user_text(text, **kw):
    return {"type": "user", "timestamp": "2026-11-13T12:00:02.000Z", "message": {"role": "user", "content": text}, **kw}


def ended(text="done"):
    e = assistant("m-end-" + text, "claude-opus-5-5", U1, blocks=[{"type": "text", "text": text}])
    e["message"]["stop_reason"] = "end_turn"
    return e


def test_open_tool_calls_are_tracked_until_their_result():
    # Real transcripts write one content block per assistant entry, so parallel calls span entries.
    s = FileStats()
    fold(s, [tool_use("t1"), tool_use("t2")], skip_sidechain=False)
    assert s.open_tools == {"t1", "t2"}
    fold(s, [tool_result("t1")], skip_sidechain=False)
    assert s.open_tools == {"t2"}


def test_the_advisor_is_no_open_call():
    s = FileStats()
    e = assistant("m1", "claude-opus-5-5", U1, blocks=[advisor_call()])
    e["message"]["stop_reason"] = "tool_use"
    fold(s, [e], skip_sidechain=False)
    assert s.open_tools == set()


def test_a_tool_result_or_a_prompt_owes_the_model_a_reply():
    s = FileStats()
    fold(s, [tool_use("t1")], skip_sidechain=False)
    assert not s.awaiting_reply
    fold(s, [tool_result("t1")], skip_sidechain=False)
    assert s.awaiting_reply
    fold(s, [ended()], skip_sidechain=False)
    assert not s.awaiting_reply
    fold(s, [user_text("go on")], skip_sidechain=False)
    assert s.awaiting_reply
    fold(s, [ended(), user_text("<task-notification> <task-id>b1</task-id> </task-notification>")], skip_sidechain=False)
    assert s.awaiting_reply  # a background task waking the model


def test_local_commands_meta_entries_and_summaries_owe_no_reply():
    for e in (user_text("<bash-input>ls</bash-input>"), user_text("<bash-stdout>x</bash-stdout>"),
              user_text("<local-command-stdout>x</local-command-stdout>"), user_text("<command-name>/clear</command-name>"),
              user_text("This session is being continued from a previous conversation", isCompactSummary=True),
              user_text("Base directory for this skill", isMeta=True)):
        s = FileStats()
        fold(s, [ended(), e], skip_sidechain=False)
        assert not s.awaiting_reply, e


def test_an_interrupt_closes_the_calls_and_owes_nothing():
    for tail in ([user_text([{"type": "text", "text": "[Request interrupted by user]"}])],
                 [tool_result("t1"), user_text([{"type": "text", "text": "[Request interrupted by user for tool use]"}])]):
        s = FileStats()
        fold(s, [tool_use("t1"), *tail], skip_sidechain=False)
        assert s.open_tools == set() and not s.awaiting_reply, tail


def epoch(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def test_monitors_and_background_commands_are_watched_until_they_end():
    s = FileStats()
    fold(s, [tool_use("tm", "Monitor"), tool_result("tm", ts="2026-11-13T12:00:00.000Z",
                                                    result={"taskId": "m1", "timeoutMs": 600000, "persistent": False}),
             tool_use("tb"), tool_result("tb", ts="2026-11-13T12:01:00.000Z", result={"backgroundTaskId": "b1"})],
         skip_sidechain=False)
    start = epoch("2026-11-13T12:00:00.000Z")
    assert s.watches == {"m1": start + 600, "b1": start + 60 + 30 * 60}  # a background command: the stale bound
    fold(s, [user_text("<task-notification>\n<task-id>b1</task-id>\n<status>completed</status>\n</task-notification>")],
         skip_sidechain=False)
    assert set(s.watches) == {"m1"}
    fold(s, [user_text("<task-notification>\n<task-id>m1</task-id>\n<event>NEW REPORT: x</event>\n</task-notification>")],
         skip_sidechain=False)
    assert set(s.watches) == {"m1"}  # an event is not the end
    fold(s, [user_text("<task-notification>\n<task-id>m1</task-id>\n<event>[Monitor expired after 30m with 3 events "
                       "delivered. Re-arm it if you still need the watch.]</event>\n</task-notification>")],
         skip_sidechain=False)
    assert s.watches == {}


def test_a_persistent_monitor_and_a_stopped_task():
    s = FileStats()
    fold(s, [tool_use("tm", "Monitor"), tool_result("tm", ts="2026-11-13T12:00:00.000Z",
                                                    result={"taskId": "m1", "timeoutMs": 600000, "persistent": True})],
         skip_sidechain=False)
    assert s.watches == {"m1": None}  # no deadline of its own: only the transcript's quiet bounds it
    fold(s, [tool_use("ts", "TaskStop"), tool_result("ts", result={"task_id": "m1", "task_type": "monitor"})],
         skip_sidechain=False)
    assert s.watches == {}


def test_an_ended_turn_has_no_open_call():
    # A result that never got written (a crash mid-tool, then a resume) must not keep the session busy forever after.
    s = FileStats()
    fold(s, [tool_use("t1"), user_text("go on"), ended()], skip_sidechain=False)
    assert s.open_tools == set()


def test_a_monitor_timeout_is_capped_at_the_stale_bound():
    s = FileStats()
    fold(s, [tool_use("tm", "Monitor"), tool_result("tm", ts="2026-11-13T12:00:00.000Z",
                                                    result={"taskId": "m1", "timeoutMs": 10**12, "persistent": False})],
         skip_sidechain=False)
    assert s.watches == {"m1": epoch("2026-11-13T12:00:00.000Z") + 30 * 60}


# ---- the ship's log: the first line of the message that ended the turn ----

def test_a_turn_end_keeps_the_first_line_of_its_message():
    s = FileStats()
    fold(s, [user_text("go"), ended("\n  Built the parser.  \nMore detail here.")], skip_sidechain=True)
    assert s.turn_ended and s.last_message == "Built the parser."


def test_the_line_comes_from_an_earlier_entry_of_the_same_message():
    text = assistant("m9", "claude-opus-5-5", U1, blocks=[{"type": "text", "text": "Done: tests pass."}])
    tail = assistant("m9", "claude-opus-5-5", U1)  # the same message's last entry, with no text of its own
    tail["message"]["stop_reason"] = "end_turn"
    s = FileStats()
    fold(s, [user_text("go"), text, tail], skip_sidechain=True)
    assert s.last_message == "Done: tests pass."


def test_a_new_prompt_clears_the_line_and_a_turn_without_text_has_none():
    s = FileStats()
    fold(s, [user_text("go"), ended("First turn.")], skip_sidechain=True)
    fold(s, [user_text("again")], skip_sidechain=True)
    assert s.last_message is None
    bare = assistant("m-bare", "claude-opus-5-5", U1)
    bare["message"]["stop_reason"] = "end_turn"
    older = assistant("m-old", "claude-opus-5-5", U1, blocks=[{"type": "text", "text": "an earlier message"}])
    fold(s, [older, bare], skip_sidechain=True)
    assert s.turn_ended and s.last_message is None  # only the ending message's own text counts


def test_the_line_is_capped():
    from agent_panel.transcript import LAST_MESSAGE_MAX
    s = FileStats()
    fold(s, [user_text("go"), ended("x" * 10_000)], skip_sidechain=True)
    assert len(s.last_message) == LAST_MESSAGE_MAX


def test_a_text_block_whose_text_isnt_a_string_is_skipped():
    odd = assistant("m-odd", "claude-opus-5-5", U1, blocks=[{"type": "text", "text": None}, {"type": "text", "text": 7}])
    s = FileStats()
    fold(s, [user_text("go"), odd, ended("Still here.")], skip_sidechain=True)  # the batch after it isn't lost
    assert s.turn_ended and s.last_message == "Still here."


# ---- the current tool and the context size (Task 13) ----

def test_tool_text():
    from agent_panel.transcript import tool_text
    assert tool_text("Edit", {"file_path": "/x/fleet.py"}) == "Edit fleet.py"
    assert tool_text("Bash", {"command": "pytest -q", "description": "Run tests"}) == "Bash pytest -q"
    assert tool_text("Grep", {"pattern": "def poll"}) == "Grep def poll"
    assert tool_text("Agent", {"description": "Review it", "prompt": "x"}) == "Agent Review it"
    assert tool_text("WebFetch", {"url": "https://example.com/a"}) == "WebFetch https://example.com/a"
    assert tool_text("Yield", {}) == "Yield"
    assert tool_text("Bash", {"command": 7, "description": "d"}) == "Bash d"  # the first that is a string
    long = tool_text("Bash", {"command": "x" * 100})
    assert len(long) == 32 and long.endswith("…")
    assert tool_text("Bash", {"command": "a\nb"}) == "Bash a b"  # one line


def bash(tid, command, stop="tool_use"):
    e = tool_use(tid, "Bash", stop)
    e["message"]["content"][0]["input"] = {"command": command}
    return e


def test_open_tool_is_the_current_tool_until_its_result():
    s = FileStats()
    fold(s, [bash("t1", "make")], skip_sidechain=False)
    assert list(s.tools.values()) == ["Bash make"]
    fold(s, [bash("t2", "pytest")], skip_sidechain=False)
    assert list(s.tools.values()) == ["Bash make", "Bash pytest"]
    fold(s, [tool_result("t2")], skip_sidechain=False)
    assert list(s.tools.values()) == ["Bash make"]


def test_an_ended_turn_has_no_current_tool():
    s = FileStats()
    fold(s, [bash("t1", "make"), ended()], skip_sidechain=False)
    assert s.tools == {}
    fold(s, [bash("t2", "make"), user_text("[Request interrupted by user]")], skip_sidechain=False)
    assert s.tools == {}


def test_context_is_the_last_messages_prompt_size():
    s = FileStats()
    fold(s, [assistant("m1", "claude-opus-5-5", U1),
             assistant("m2", "claude-opus-5-5", {"input_tokens": 3, "cache_read_input_tokens": 40_000,
                                                 "cache_creation_input_tokens": 500, "output_tokens": 9})],
         skip_sidechain=False)
    assert s.context == 40_503


def test_an_agent_call_is_not_the_current_tool():
    """A subagent has a row of its own: the Agent call that started it would only say the same thing again."""
    s = FileStats()
    fold(s, [assistant("m1", "claude-opus-5-5", U1, blocks=[agent_call("t1", "review it")]), bash("t2", "make")],
         skip_sidechain=False)
    assert list(s.tools.values()) == ["Bash make"]


def test_a_synthetic_message_keeps_the_context_size():
    """An API error or "No response requested." is written as an assistant message with every count at 0."""
    s = FileStats()
    fold(s, [assistant("m1", "claude-opus-5-5", {"input_tokens": 3, "cache_read_input_tokens": 40_000}),
             assistant("m2", "<synthetic>", {})], skip_sidechain=False)
    assert s.context == 40_003


# The format canary (feat-8): tests/test_transcript_formats.py runs it on real shapes; these pin its rules.


def _turn(i):
    """One ordinary turn: a prompt, a tool call, its result, and the reply that ends it."""
    call = {"type": "tool_use", "id": f"toolu_{i}", "name": "Bash", "input": {"command": "ls"}}
    done = assistant(f"m{i}b", "claude-sonnet-5-5", U1, blocks=[{"type": "text", "text": "done"}])
    done["message"]["stop_reason"] = "end_turn"
    return [{"type": "user", "message": {"role": "user", "content": "go"}},
            assistant(f"m{i}a", "claude-sonnet-5-5", U1, blocks=[call]),
            {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"toolu_{i}"}]}},
            done]


def test_canary_quiet_and_long_normal_sessions_are_recognised():
    assert unrecognised(FileStats()) is None  # nothing written yet: no alarm
    s = FileStats()
    for i in range(500):
        fold(s, _turn(i), False)
    assert unrecognised(s) is None and format_cue(s) is None


def test_canary_counts_neither_bookkeeping_nor_sidechains_it_skips():
    s = FileStats()
    fold(s, [{"type": "api-request-blob", "hash": "x"}] * (NO_REPLY_AFTER * 2), False)
    fold(s, [assistant("m1", "claude-sonnet-5-5", U1, sidechain=True)] * NO_REPLY_AFTER, skip_sidechain=True)
    assert unrecognised(s) is None


def test_canary_a_long_quiet_stretch_is_no_alarm():
    """A long foreground subagent or Bash run writes progress, attachments and system entries, never a reply: the
    streak counts only entries owing a reply, so none of these (nor a type the panel has never seen) moves it."""
    s = FileStats()
    fold(s, _turn(0), False)
    noise = [{"type": "progress", "data": {}}, {"type": "attachment", "attachment": {}},
             {"type": "system", "subtype": "informational"}, {"type": "summary"}, {"type": "custom-title"},
             {"type": "some-new-bookkeeping", "v": 1},
             {"type": "user", "isMeta": True, "message": {"role": "user", "content": "hook context"}},
             {"type": "user", "message": {"role": "user", "content": "<bash-input>ls</bash-input>"}}]
    fold(s, noise * 200, False)
    assert s.since_reply == 0 and unrecognised(s) is None


def test_canary_no_assistant_entry_folds():
    """Prompts and tool results keep coming, and the replies are in a type the panel doesn't know."""
    prompt = {"type": "user", "version": "9.0.0", "message": {"role": "user", "content": "go"}}
    reply = {"type": "model_turn", "version": "9.0.0", "payload": {}}
    s = FileStats()
    fold(s, [prompt, reply] * (NO_REPLY_AFTER - 1), False)
    assert unrecognised(s) is None
    fold(s, [prompt, reply], False)
    assert unrecognised(s) == "no assistant messages"
    assert format_cue(s) == "transcript format not recognised (9.0.0)"
    fold(s, _turn(1), False)  # a reply that folds: the streak is over
    assert unrecognised(s) is None


def test_canary_no_usage_no_model_no_results():
    no_usage = assistant("m1", "claude-sonnet-5-5", U1)
    del no_usage["message"]["usage"]
    no_model = assistant("m1", None, U1)
    s = FileStats()
    fold(s, [no_usage] * NO_FIELD_AFTER, False)
    assert unrecognised(s) == "no usage"
    s = FileStats()
    fold(s, [no_model] * NO_FIELD_AFTER, False)
    assert unrecognised(s) == "no model"
    s = FileStats()
    for i in range(UNANSWERED_AFTER):  # results arrive, but in a shape that closes nothing
        call = assistant(f"m{i}", "claude-sonnet-5-5", U1, blocks=[{"type": "tool_use", "id": f"t{i}", "name": "Bash"}])
        call["message"]["stop_reason"] = "tool_use"
        fold(s, [call, {"type": "user", "message": {"content": [{"type": "tool_output", "tool_use_id": f"t{i}"}]}}], False)
    assert unrecognised(s) == "no tool results"
    assert format_cue(s) == "transcript format not recognised"  # no version seen


def test_canary_no_stop_reason_no_timestamp():
    with_null = assistant("m1", "claude-sonnet-5-5", U1)
    with_null["message"]["stop_reason"] = None  # a message still streaming carries the key with null: recognised
    s = FileStats()
    fold(s, [with_null] * NO_FIELD_AFTER, False)
    assert unrecognised(s) is None
    s = FileStats()
    fold(s, [assistant("m1", "claude-sonnet-5-5", U1)] * NO_FIELD_AFTER, False)  # no stop_reason key at all
    assert unrecognised(s) == "no stop_reason"
    no_time = assistant("m1", "claude-sonnet-5-5", U1)
    no_time["message"]["stop_reason"] = "end_turn"
    del no_time["timestamp"]
    s = FileStats()
    fold(s, [no_time] * NO_FIELD_AFTER, False)
    assert unrecognised(s) == "no timestamp"


def test_an_entry_that_cannot_fold_is_skipped_whole_and_the_rest_fold():
    """Checked before anything applies: none of the bad entry lands (not its model, burn or open call)."""
    s = FileStats()
    bad = assistant(["unhashable"], "claude-haiku-5-5", U1, blocks=[{"type": "tool_use", "id": "t1", "name": "Bash"}])
    fold(s, [bad, assistant("m2", "claude-opus-5-5", U1)], False)
    assert s.model == "claude-opus-5-5" and s.seen_ids == {"m2"} and s.burn == 115 and not s.open_tools
    assert s.reply_errors == 0  # the good reply after it ends the streak
    s = FileStats()
    fold(s, [assistant("m1", "claude-sonnet-5-5", U1, blocks=[{"type": "tool_use", "id": "t1", "name": "Bash"}]),
             {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1"},
                                                      {"type": "tool_result", "tool_use_id": ["x"]}]}}], False)
    assert s.open_tools == {"t1"} and not s.awaiting_reply and s.user_errors == 1  # neither result applied


def test_an_entry_whose_type_is_a_list_is_counted_and_the_batch_goes_on():
    s = FileStats()
    weird = {"type": ["assistant"], "message": {"id": "m1"}}
    fold(s, [weird, assistant("m2", "claude-opus-5-5", U1)], False)
    assert s.model == "claude-opus-5-5"
    s = FileStats()
    fold(s, [weird] * NO_FIELD_AFTER, False)
    assert unrecognised(s) == "entries that don't fold"


def test_canary_user_errors_are_their_own_streak():
    """A good reply between broken tool results doesn't reset them: they are a different kind of entry."""
    bad_result = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": {"id": "t"}}]}}
    good_reply = assistant("m1", "claude-sonnet-5-5", U1)
    good_reply["message"]["stop_reason"] = "tool_use"
    s = FileStats()
    fold(s, [bad_result, good_reply] * NO_FIELD_AFTER, False)
    assert unrecognised(s) == "entries that don't fold"


def test_canary_interrupted_calls_are_forgiven_but_turn_ends_are_not():
    def calls(n, start):
        e = assistant(f"m{start}", "claude-sonnet-5-5", U1, blocks=[{"type": "tool_use", "id": f"t{start + k}",
                                                                     "name": "Bash"} for k in range(n)])
        e["message"]["stop_reason"] = "tool_use"
        return e
    interrupt = {"type": "user", "message": {"role": "user", "content": "[Request interrupted by user for tool use]"}}
    s = FileStats()
    for i in range(UNANSWERED_AFTER):
        fold(s, [calls(3, i * 3), interrupt], False)
    assert s.calls_unanswered == 0 and unrecognised(s) is None
    s = FileStats()
    for i in range(UNANSWERED_AFTER // 3):  # every turn ends with its calls never answered: a renamed tool_result
        end = calls(3, i * 3)
        end["message"]["stop_reason"] = "end_turn"
        fold(s, [end], False)
    assert unrecognised(s) == "no tool results"


def test_a_model_that_is_not_text_is_ignored():
    s = FileStats()
    e = assistant("m1", {"name": "x"}, U1, effort=["high"])
    fold(s, [assistant("m0", "claude-opus-5-5", U1), e], False)
    assert (s.model, s.effort) == ("claude-opus-5-5", "medium")
