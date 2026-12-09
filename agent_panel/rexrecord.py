"""The `agent-session __ships --json` answer: parsing it, and each ship's root status record when it speaks for
Claude (`claude_record`)."""
import json
import os

CLAUDE_STATES = ("idle", "working", "done", "blocked", "error")
CLAUDE_APPS = ("claude-code",)  # a record's effective_app (else app) when it is Claude's
# A record's owner is the terminal's foreground process when the report arrived. It decides only when a record has
# neither app key: the live check (2026-12-07, Rex 1.0.2-preview.1) saw a native install's records owned by a process
# named "claude", but other installs run Claude Code as `node`, or behind a LAUNCH_WRAPPER process.
CLAUDE_OWNER = "claude"


def _parse(stdout: str) -> dict | None:
    """The whole `__ships` object, or None unless it holds a list of ships, each a dict."""
    try:
        data = json.loads(stdout)
    except ValueError:
        return None
    ships = data.get("ships") if isinstance(data, dict) else None
    if not isinstance(ships, list) or not all(isinstance(s, dict) for s in ships):
        return None
    return data


def claude_record(ship: dict) -> dict | None:
    """The ship's root status record when it speaks for Claude: a known state, and an effective_app (else app) in
    CLAUDE_APPS, whatever its owner. Only a record with neither app key falls back to its owner, which must be named
    CLAUDE_OWNER or be absent (a server that sends none of these). Else None, so a record another program left in the
    block can't drive the ship. Child records (a subagent's, a Monitor's) never count: only the root record is the
    ship's state."""
    st = ship.get("status") if isinstance(ship, dict) else None
    if not isinstance(st, dict) or st.get("state") not in CLAUDE_STATES:
        return None
    app = st.get("effective_app") or st.get("app")
    if app is not None:
        return st if app in CLAUDE_APPS else None
    owner = st.get("owner")
    name = owner.get("name") if isinstance(owner, dict) else None
    return st if name is None or os.path.basename(str(name)) == CLAUDE_OWNER else None
