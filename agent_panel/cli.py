import argparse
import os
import sys
from pathlib import Path

from agent_panel.fleet import Fleet
from agent_panel.sailing import KEEP_DONE_S


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="agent-panel",
        description="Read-only live view of a Claude Code session's agents, plus the sessions in the repo's other worktrees.",
    )
    p.add_argument("--cwd", type=Path, default=Path.cwd(), help="project directory to follow (default: current)")
    p.add_argument("--config-dir", type=Path, default=None, help="Claude config dir (default: $CLAUDE_CONFIG_DIR, else the newest of ~/.claude*)")
    p.add_argument("--session", help="pin one session id instead of following the newest")
    p.add_argument("--also-repo", type=Path, action="append", default=[], metavar="PATH",
                   help="also show the worktree sessions of another git repo (repeatable)")
    p.add_argument("--no-sound", action="store_true", help="no sounds at all")
    p.add_argument("--no-captain", action="store_true", help="don't draw the pirate captain on the main ship")
    p.add_argument("--keep-done", type=float, default=KEEP_DONE_S, metavar="SECONDS",
                   help="how long a finished subagent stays on screen (default: %(default)s)")
    for a in argv if argv is not None else sys.argv[1:]:
        if a == "--attention-sound" or a.startswith("--attention-sound="):
            p.error("--attention-sound was removed: the controller's panel now plays a fixed set of sounds "
                    "(see docs/agent-panel.md); use --no-sound to silence them all")
        if a == "--":
            break
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["__blockfeed"]:  # the inbox follower's block feed (agent_panel/blockfeed.py), not a panel
        from agent_panel.blockfeed import main as blockfeed
        return blockfeed(argv[1:])
    from agent_panel.app import AgentPanelApp
    from agent_panel.progress import Progress
    from agent_panel.rexstatus import RexStatus
    from agent_panel import rexstream
    from agent_panel.rexstream import RexLive
    from agent_panel.sound import players

    args = parse_args(argv)
    cwd = args.cwd.resolve()
    # The flagship follows --cwd and tolerates a project dir that doesn't exist yet; the repo's other
    # git worktrees each add a ship with its own flotilla.
    # Rex says which ships are blocked (agent-session __ships, never autostarting Rex); without it, transcripts only.
    # One Rex event stream per panel (RexLive) stands in for most __ships calls; polling is its fallback.
    # Rex sets REX_BLOCK in every pane, so inside Rex a missing read shows as "no rex" in the header.
    # The panel's own session, asked once: the panel exits when the stream says it was destroyed (def-13).
    rex = rexstream.find_rex()
    live = RexLive(RexStatus(), rex=rex, home=rexstream.own_session(rex))
    watcher = Fleet(cwd, args.config_dir, pinned=args.session, also_repos=[p.resolve() for p in args.also_repo],
                    rex=live, in_rex="REX_BLOCK" in os.environ, progress=Progress())
    sounds = players(not args.no_sound)
    try:
        AgentPanelApp(watcher, cwd, sounds["cannon"], captain=not args.no_captain, keep_done=args.keep_done,
                     attention=sounds["deep"], ahoy=sounds["ahoy"], thunder=sounds["thunder"],
                     pinned=args.session).run()
    finally:
        watcher.rex.stop()  # the stream child goes with the panel (the app stops it too, on unmount)
    return 0
