"""The lighthouse on the real panel (feat-6 slice 2): a controller's panel whose header shows the inbox mark passes
the harbor a Light built from the same Snapshot fields (lit, dark, dim on a fallback detector) and lays its boats out
with the lighthouse's strip; every other panel gets no lighthouse and no strip, so its boats sit where they did. The
beam's time comes from the panel's clock, and the lighthouse never speeds the panel up."""
from pathlib import Path

import agent_panel.app as app_mod
from agent_panel.app import AgentPanelApp, lighthouse
from agent_panel.lanes import labelled, lane_width
from agent_panel.lighthouse import LAMP, OUT, Light, reserve_for
from agent_panel.sailing import _width, bounds
from tests.helpers import polled
from tests.test_app import OneSnapshot, controller_snap, run
from tests.test_tree import ag

SIZE = (100, 60)  # tall enough for the harbor to have the lighthouse under the table and the band


def fleet(n=10):
    """An idle flagship and `n` idle ships: anchored, so their places only change with the layout."""
    return [ag("main", None, 0, "main", status="idle")] + [
        ag(f"s{i}/main", None, 0, f"s{i}", status="idle", ship=f"s{i}", burn=80_000) for i in range(n)]


def snap(watching=True, detector="stream", controller=True, agents=None):
    s = controller_snap(None, agents=agents if agents is not None else fleet())
    s.controller = controller
    s.inbox_watching = watching
    s.inbox_detector = detector if watching else None
    return s


def drive(monkeypatch, snaps, size=SIZE, polls=1):
    """Run the panel through `snaps` (`polls` polls each); per snapshot, what the harbor and the layout were last
    given, the boats, the harbor's text and the panel's fps."""
    lights, reserves = [], []
    real_render, real_layout = app_mod.render_harbor, app_mod.layout

    def render(*a, **kw):
        lights.append(kw.get("lighthouse"))
        return real_render(*a, **kw)

    def lay(*a, **kw):
        reserves.append(a[4] if len(a) > 4 else kw.get("reserve"))
        return real_layout(*a, **kw)
    monkeypatch.setattr(app_mod, "render_harbor", render)
    monkeypatch.setattr(app_mod, "layout", lay)
    source = OneSnapshot(snaps[0])

    async def go():
        out = []
        app = AgentPanelApp(source, Path("/proj/demo"))
        async with app.run_test(size=size) as pilot:
            for s in snaps:
                source.snap = s
                for _ in range(polls):
                    await polled(pilot)
                harbor = app.query_one("#harbor")
                out.append(dict(light=lights[-1], reserve=reserves[-1], boats=dict(app.boats), text=harbor.content,
                                fps=app._fps, size=harbor.size, header=str(app.query_one("#header").content)))
        return out
    return run(go())


def test_the_lighthouse_follows_the_header_mark():
    """None without a mark (an agent's panel, or a controller before agent-session names the inbox); else lit or
    dark as the mark says, the detector passed on."""
    assert lighthouse(None, 10) is None
    assert lighthouse(snap(watching=None), 10) is None
    assert lighthouse(snap(True, "poll"), 25) == Light(True, "poll", 25)
    assert lighthouse(snap(False), 25) == Light(False, None, 25)


def test_a_watching_controller_shows_a_lit_lighthouse_and_lays_out_with_its_strip(monkeypatch):
    (out,) = drive(monkeypatch, [snap(True, "stream")])
    assert "inbox ●" in out["header"]
    assert out["light"] is not None and out["light"].watching and out["light"].detector == "stream"
    rows, width = out["size"].height, out["size"].width
    assert out["reserve"] == reserve_for(fleet(), width, rows, labelled(fleet(), width, rows)) is not None
    assert "▟█▙" in out["text"].plain and LAMP[0] in out["text"].plain


def test_a_controller_not_watching_shows_it_dark(monkeypatch):
    (out,) = drive(monkeypatch, [snap(False)])
    assert "inbox ○" in out["header"]
    assert out["light"] == Light(False, None, out["light"].turn)
    assert OUT[0] in out["text"].plain and out["reserve"] is not None


def test_no_mark_no_lighthouse_and_no_strip(monkeypatch):
    """An agent's panel (and a controller with no inbox read): no lighthouse, and the layout is given no strip, so
    its boats sit cell for cell where they did before the lighthouse existed."""
    for s in (snap(None, controller=False), snap(None)):
        (out,) = drive(monkeypatch, [s])
        assert "inbox" not in out["header"]
        assert out["light"] is None and out["reserve"] is None
        assert "▟█▙" not in out["text"].plain


def test_no_boat_on_the_controllers_harbor_is_in_the_strip(monkeypatch):
    agents = fleet(40)  # every lane full; 72 wide, so without the strip the top lane's last boat is at the wall
    outs = drive(monkeypatch, [snap(True, agents=agents)] * 3, size=(72, 60), polls=3)
    for out in outs:
        r = out["reserve"]
        assert r is not None and r.lanes
        w = out["size"].width
        assert not any(b.lane in r.lanes and b.x > bounds(lane_width(b.lane, w, r), _width(b), b.flagship)[1]
                       for b in out["boats"].values())
    assert outs[0]["boats"] == outs[1]["boats"] == outs[2]["boats"]  # anchored: nobody moves


def test_the_mark_appearing_moves_boats_out_of_the_strip_once(monkeypatch):
    """A controller whose inbox mark appears (agent-session names the inbox): boats in the strip move out on that
    frame, none of them into "+N more" while their lane has room, then hold; when the mark goes, nobody moves back.
    The fleet fills the harbor up to the wall, then one ship of the lane beside the tower leaves (and every ship in
    "+N more", so none of them takes its place), so there is room."""
    agents = fleet(40)  # every lane full, up to the wall (72 wide: a lane's last slot is at the wall)
    source = OneSnapshot(snap(None, agents=agents))

    async def go():
        app = AgentPanelApp(source, Path("/proj/demo"))
        async with app.run_test(size=(72, 60)) as pilot:
            await polled(pilot)
            rows, w = app.query_one("#harbor").size.height, app.query_one("#harbor").size.width
            r = reserve_for(agents, w, rows, labelled(agents, w, rows))
            lane = min(r.lanes - {0})
            leaving = min((b for b in app.boats.values() if b.lane == lane), key=lambda b: b.x).agent_id
            rest = [a for a in agents if a.id != leaving and a.id in app.boats]  # and those in "+N more"
            source.snap = snap(None, agents=rest)
            await polled(pilot)
            before = dict(app.boats)
            out = []
            for s in (snap(True, agents=rest), snap(True, agents=rest), snap(None, agents=rest)):
                source.snap = s
                await polled(pilot)
                await polled(pilot)
                out.append(dict(app.boats))
            return before, out, r, w
    before, (first, later, gone), r, w = run(go())
    caught = {i for i, b in before.items()
              if b.lane in r.lanes and b.x > bounds(lane_width(b.lane, w, r), _width(b), b.flagship)[1]}
    assert caught
    assert caught <= set(first)  # none of them went to "+N more"
    assert all(first[i] != before[i] for i in caught)
    assert not any(b.lane in r.lanes and b.x > bounds(lane_width(b.lane, w, r), _width(b), b.flagship)[1]
                   for b in first.values())
    assert later == first
    assert {i: gone[i] for i in first} == first


def test_the_beam_turns_with_the_panels_ticks_and_never_speeds_it_up(monkeypatch):
    """Light.turn is the panel's lighthouse.Beam: each tick moves it on one tick's length at the panel's fps (0.5 s at
    the idle 2 fps), a poll's paint doesn't move it, and the lit lighthouse leaves an idle fleet's panel at 2 fps.
    No clock is read or patched."""
    seen = []
    real = app_mod.render_harbor

    def render(*a, **kw):
        seen.append(kw.get("lighthouse"))
        return real(*a, **kw)
    monkeypatch.setattr(app_mod, "render_harbor", render)
    source = OneSnapshot(snap(True))

    async def go():
        app = AgentPanelApp(source, Path("/proj/demo"))
        async with app.run_test(size=SIZE) as pilot:
            await polled(pilot)
            idle_fps = app._fps  # as the panel set it for this fleet, lighthouse lit
            app._timer.pause()  # only the ticks below: no real one lands between them
            before = app.beam.tenths
            await polled(pilot)  # a poll's paint: the beam stays where it was
            after_poll = app.beam.tenths
            app._fps = 2.0
            app.tick()
            app.tick()
            return before, after_poll, app.beam.tenths, seen[-1].turn, idle_fps
    before, after_poll, after, at, fps = run(go())
    assert after_poll == before and after == before + 10 and at == after
    assert fps == 2
