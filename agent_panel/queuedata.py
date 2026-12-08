"""What the panel knows of the fleet queue: the parsed `agent-session queue --json` object (version 1), as Up next
reads it. A leaf module: it imports nothing from agent_panel, so the reader (rexstatus), the snapshot (session) and
the renderer (upnext) can all use it without a cycle."""
import json
from dataclasses import dataclass


@dataclass(frozen=True)
class UpNextView:
    exists: bool  # queue.json exists
    setup_done: bool  # `queue setup` has been run (DEPLOY_MODE is set)
    nudge: bool  # QUEUE_NUDGE
    low: int  # QUEUE_LOW: the nudge's "items left" threshold
    source: dict | None  # {"type", "name", "project", "filter", "age", "stale", "error", ...}; None: the local queue
    items: tuple[dict, ...]  # each `queue --json` item, in the list's order
    suggestions: int  # how many suggestions wait
    unread: bool = False  # no good read in the last minute (UNREAD)


# A controller's queue read was tried and none is good: Up next says so and lists every ship as off-list.
UNREAD = UpNextView(True, True, False, 0, None, (), 0, unread=True)


def parse_queue(stdout: str) -> UpNextView | None:
    """The view in a `queue --json` text, or None unless it is a JSON object with version 1, a list of items each an
    object with a string id, and a config object."""
    try:
        data = json.loads(stdout)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("version") != 1:
        return None
    items, config = data.get("items"), data.get("config")
    if not isinstance(items, list) or not isinstance(config, dict):
        return None
    if not all(isinstance(i, dict) and isinstance(i.get("id"), str) for i in items):
        return None
    source = data.get("source")
    low = config.get("low")
    sugs = data.get("suggestions")
    return UpNextView(exists=data.get("exists") is True, setup_done=data.get("setup_done") is True,
                      nudge=config.get("nudge") is True,
                      low=low if isinstance(low, int) and not isinstance(low, bool) else 1,
                      source=source if isinstance(source, dict) else None, items=tuple(items),
                      suggestions=len(sugs) if isinstance(sugs, list) else 0)
