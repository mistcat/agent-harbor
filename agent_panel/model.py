from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from agent_panel.progress import GitInfo


@dataclass
class Agent:
    id: str
    parent_id: str | None
    depth: int
    label: str
    agent_type: str
    model: str  # short form, e.g. "sonnet 5.5"
    effort: str | None
    status: Literal["running", "done", "idle", "blocked"]  # blocked: from Rex, a ship's root only
    burn: int
    cache_read: int
    advisor_calls: int
    last_advisor_at: str | None
    linked: bool = True
    ship: str = ""  # the worktree ship this agent sails with; "" is the flagship's flotilla
    finished_at: float | None = None  # epoch seconds a done subagent last wrote to its transcript
    watching: bool = False
    controller: bool = False
    worktree: str = ""
    turn_ended: bool = False  # a ship's root: its session's last turn is over (the flagship's is on the Snapshot)
    blocked_kind: str | None = None  # with status "blocked": Rex's kind (permission, question, auth), if it gave one
    blocked_msg: str | None = None
    blocked_at: str | None = None  # the blocked record's updated_at: FleetCalls' episode id
    # A ship's root, from `agent-session __ships`: whether its Rex session is open (None: no fresh read lists it),
    # and its Claude's root status record (state, msg, updated_at), when it has one.
    rex_open: bool | None = None
    rex_state: str | None = None
    rex_msg: str | None = None
    rex_since: str | None = None
    has_transcript: bool = True  # False: a ship Rex lists before its Claude wrote a transcript (a bare root)
    state_from: Literal["rex", "transcript", "none"] = "transcript"  # where `status` came from ("none": no source)
    last_entry_at: str | None = None  # a root: its transcript's last entry's timestamp (for `idle 12m`)
    other_repo: bool = False  # a ship's root from an --also-repo (set by Fleet)
    last_message: str | None = None  # a root: the first line of the message its last turn ended with (ship's log)
    # A ship's root, from `__ships --json --wide`: its Claude has exited (two reads in a row with the session open and
    # no Claude block; set by Fleet), the exit code when known (only an event stream sees it), the Tests and Server
    # tabs ({"tests": {"running", "exit"} | None, "server": {"exit", "ports"} | None}) and the LS_VALUES (label, value).
    claude_gone: bool = False
    exit_code: int | None = None
    tabs: dict | None = None
    values: tuple[tuple[str, str], ...] = ()
    # A ship's root (an agent's, not the controller's), from progress.Progress (set by Fleet): its git progress, and
    # the time of its newest inbox report, read or not.
    git: "GitInfo | None" = None
    checkin_at: float | None = None
    tool: str | None = None  # the newest open tool call, as transcript.tool_text (from the transcript)
    context: int = 0  # the prompt size of its transcript's last assistant message, in tokens
    format_cue: str | None = None  # its transcript's format isn't recognised: the header's warning (transcript.format_cue)

    @property
    def flagship(self) -> bool:
        """The followed session itself: the root of the flagship's flotilla (captain, cannon, advisor line)."""
        return self.parent_id is None and not self.ship
