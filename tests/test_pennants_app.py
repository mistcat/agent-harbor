"""Rank pennants on the real panel (feat-4 slice 2): a controller's panel passes the harbor the ranks of the ships on
Up next's top three items, they follow the queue's order, and no boat moves when they change."""
from pathlib import Path

import agent_panel.app as app_mod
from agent_panel.app import AgentPanelApp
from agent_panel.pennants import PENNANT, RANK_STYLES, Rank
from tests.test_app import OneSnapshot, controller_snap, run
from tests.upnexthelp import flagship, item, ship, view


def fleet():
    return [flagship(), ship("api", "idle"), ship("ui", "idle"), ship("db", "idle"), ship("docs", "idle")]


def queue(*order):
    return view(items=tuple(item(f"f-{n}", agent=name) for n, name in enumerate(order, 1)))


def drive(monkeypatch, snaps, size=(110, 44)):
    """Run the panel through `snaps` in turn (one poll's worth each); per snapshot, the ranks the harbor was last
    given, the boats' places, and the harbor's text."""
    seen = []
    real = app_mod.render_harbor

    def spy(*a, **kw):
        seen.append(kw.get("ranks"))
        return real(*a, **kw)
    monkeypatch.setattr(app_mod, "render_harbor", spy)
    source = OneSnapshot(snaps[0])

    async def go():
        out = []
        app = AgentPanelApp(source, Path("/proj/demo"))
        async with app.run_test(size=size) as pilot:
            for s in snaps:
                source.snap = s
                await pilot.pause(1.2)
                out.append((seen[-1], {i: (b.x, b.lane, b.direction) for i, b in app.boats.items()},
                            app.query_one("#harbor").content))
        return out
    return run(go())


def pennant_styles(text):
    """The styles the harbor's pennant glyphs are drawn in."""
    return {str(s.style) for s in text.spans if s.end > s.start and set(text.plain[s.start:s.end]) <= set(PENNANT)}


def test_a_controller_harbor_gets_the_up_next_ranks_and_they_follow_the_queue_order(monkeypatch):
    agents = fleet()
    first, second, third = drive(monkeypatch, [controller_snap(queue("ui", "api", "db"), agents=agents),
                                               controller_snap(queue("db", "docs", "ui"), agents=agents),
                                               controller_snap(queue("docs"), agents=agents)])
    assert first[0] == {"ui/main": Rank(1), "api/main": Rank(2), "db/main": Rank(3)}
    assert second[0] == {"db/main": Rank(1), "docs/main": Rank(2), "ui/main": Rank(3)}  # api left the top 3
    assert third[0] == {"docs/main": Rank(1)}
    assert PENNANT[0] * 2 in first[2].plain or PENNANT[1] * 2 in first[2].plain
    assert pennant_styles(first[2]) and pennant_styles(first[2]) <= set(RANK_STYLES.values())
    # No boat moved while the ranks changed (every ship is idle: anchored).
    assert first[1] == second[1] == third[1]


def test_no_ranks_on_an_agent_panel_or_without_a_queue(monkeypatch):
    agents = fleet()
    agent_panel = controller_snap(queue("ui"), agents=agents)
    agent_panel.controller = False
    (a,), = [drive(monkeypatch, [agent_panel])]
    (b,), = [drive(monkeypatch, [controller_snap(None, agents=agents)])]
    assert not a[0] and not b[0]
    assert PENNANT[0] * 2 not in a[2].plain and PENNANT[1] * 2 not in a[2].plain
