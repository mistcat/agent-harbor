# Transcript fixtures, one set per Claude Code version

Each folder is named for the Claude Code version every entry in it carries, and has the layout the panel reads:

    <version>/session.jsonl                          one finished turn of a main session
    <version>/session/subagents/agent-a01.jsonl      one subagent (sidechain) run
    <version>/session/subagents/agent-a01.meta.json  its meta file

`session.jsonl` holds a typed prompt, a tool call and its result (an Agent call too, when the turn had one), the
message that ends the turn, with its usage, and the system entry after it.

They keep the shape and not the content. `scripts/sanitize-transcript.py` cut them from this repo's own sessions
and replaced every string with a placeholder: `"text"`, a timestamp one second per line from 2026-01-01, ids
numbered in order of first sight (`toolu_01`, `msg_01`, `00000000-0000-4000-8000-000000000001`), a model or tool
name from a short allow-list, and the format's own words (`assistant`, `tool_use`, `end_turn`). Numbers are rounded
to two significant figures. `tests/test_transcript_formats.py` checks that no other string appears.

| Version | Main session | Subagent | Subagent linked to its Agent call |
|---|---|---|---|
| 2.1.311 | a worktree session | a run in the same session | no (the session's file has no Agent call) |
| 2.1.323 | a worktree session | the turn's own Agent call | yes |
| 2.1.326 | the controller session | the turn's own Agent call | yes |
| 2.1.332 | a worktree session | a run from another worktree session of the same version | no |

## Adding the next version

1. Find a session of this repo on the new version, ideally one with a finished turn that made an Agent call:
   `grep -l '"version":"X.Y.Z"' "$CLAUDE_CONFIG_DIR"/projects/<this repo's project folder>*/*.jsonl`.
   Use only this repo's sessions.
2. `scripts/sanitize-transcript.py <session>.jsonl tests/fixtures/transcripts/X.Y.Z`. Add
   `--subagent <path to agent-*.jsonl>` when the turn it picks has no Agent call of its own.
3. Read every file it wrote.
4. Add the version's row to `VIEWS` in `tests/test_transcript_formats.py` (model, burn, subagent model, linked).
   Add any new key to `KNOWN_KEYS` there, once you have read where it came from.
5. Run that file. If a row fails, Claude Code changed a field the panel reads. Fix `agent_panel/transcript.py`.
