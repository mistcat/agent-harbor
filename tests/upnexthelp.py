"""Helpers shared by the Up next tests (fleet queue Phase B, Tasks 14 to 17): `queue --json` objects, views, ship
roots, and a runner that answers by the command's word. Made-up names only (the repo is public)."""
import subprocess
import threading

from agent_panel.queuedata import UpNextView
from tests.test_tree import ag

EXE = "/fake/agent-session"
NOW = 1_800_000_000.0
SHIPS = '{"state": "/s", "inbox": "/s/inbox", "worktrees": "/w", "prefix": "p-", "ships": []}'
# The source of a roadmap file edited 2 h ago.
ROADMAP = {"type": "roadmap-file", "name": "ROADMAP.md", "age": 7200, "stale": False, "error": None}


def item(id, title=None, **over) -> dict:
    """One `queue --json` item, with every field Phase A writes."""
    d = {"id": id, "key": id, "title": f"Title {id}" if title is None else title, "order": 1, "agent": None,
         "matches": [], "branch": None, "after": [], "status": None, "finished": False, "epic": None,
         "description": None, "done_in": None, "state": "queued", "open": False, "merged": False, "deployed": False,
         "waiting": False, "next": False, "inferred": False, "stacks_on": None, "merged_at": None, "hidden": False,
         "meta": None}
    d.update(over)
    return d


def inferred(name, **over) -> dict:
    """The row `queue --json` gives an agent worktree no item links (the git fallback): its `agent` is itself."""
    return item(name, f"agent/{name}", agent=name, branch=f"agent/{name}", inferred=True, state="open", order=None,
                **over)


def model(**over) -> dict:
    """A whole version 1 `queue --json` object."""
    d = {"version": 1, "now": NOW, "exists": True, "setup_done": True,
         "config": {"nudge": True, "low": 1, "deploy_mode": "manual", "merge_check": "git", "merge_target": "local"},
         "source": None, "items": [], "epics": {}, "suggestions": [], "providers": [], "stale_refs": False}
    d.update(over)
    return d


def view(**over) -> UpNextView:
    d = dict(exists=True, setup_done=True, nudge=True, low=1, source=None, items=(), suggestions=0)
    d.update(over)
    return UpNextView(**d)


def ship(name, status, **over):
    """An agent ship's root: its worktree is `name`, its Rex session open, Rex deciding its state."""
    kw = dict(ship=name, worktree=name, rex_open=True, state_from="rex")
    kw.update(over)
    return ag(f"{name}/main" if name else "main", None, 0, name or "main", status=status, **kw)


def flagship(status="idle"):
    """The controller's own root."""
    return ag("main", None, 0, "main", status=status, ship="", controller=True, rex_open=True)


class ArgvRunner:
    """A runner like tests/test_rexstatus.py's FakeRunner that answers by the argv's second word: `answers[word]` is a
    stdout string, an exception to raise, or a (threading.Event, stdout) pair to wait on first. Records each call."""

    def __init__(self, answers: dict):
        self.answers = answers
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        ans = self.answers.get(argv[1], "")
        if isinstance(ans, BaseException):
            raise ans
        if isinstance(ans, tuple) and isinstance(ans[0], threading.Event):
            ans[0].wait(10)
            ans = ans[1]
        return subprocess.CompletedProcess(argv, 0, ans, None)

    def calls_for(self, word: str) -> list:
        return [(argv, kw) for argv, kw in self.calls if argv[1] == word]
