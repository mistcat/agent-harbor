"""Synthetic transcript builders. Field names checked against real transcripts 2026-11-13.

Differences from the spec: an Agent tool_use's `input.model` is optional, and a
subagent .meta.json may lack `finished`.
"""
import json
from pathlib import Path

TS = "2026-11-13T12:00:00.000Z"

# The ceiling of a wait that ends as soon as its condition holds (a fake recorded, a follower printed, a server came
# up): it only costs time when something is wrong, so it is generous. Under load (a parallel run, other suites) a
# tight one was the first thing to fail. A wait whose length is the point (nothing must happen for N s) or a bound
# being tested (the follower stops within 3 s) is not one of these.
WAIT_S = 20


def assistant(msg_id, model, usage, effort="medium", blocks=(), sidechain=False, ts=TS, advisor_model=None):
    u = {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 0}
    u.update(usage)
    e = {
        "type": "assistant",
        "timestamp": ts,
        "isSidechain": sidechain,
        "effort": effort,
        "message": {"id": msg_id, "model": model, "usage": u, "content": list(blocks)},
    }
    if advisor_model:
        e["advisorModel"] = advisor_model
    return e


def agent_call(tool_id, description, model="sonnet", subagent_type="general-purpose"):
    return {
        "type": "tool_use", "id": tool_id, "name": "Agent",
        "input": {"description": description, "model": model, "subagent_type": subagent_type, "prompt": "x"},
    }


def advisor_call(ts=TS):
    return {"type": "server_tool_use", "id": "srvtoolu_" + ts, "name": "advisor", "input": {}, "timestamp": ts}


def write_jsonl(path: Path, entries, partial_tail: str = ""):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        for e in entries:
            f.write(json.dumps(e) + "\n")
        f.write(partial_tail)


class Fed:
    """A FleetCalls, ShipsLog or Lightning fed the way the app feeds it: one fleetevents.FleetEvents, each snapshot's
    Events passed in. Its update takes what the consumer's used to (a snapshot, and the time where it needs one)."""

    def __init__(self, consumer, fleet=None):
        from agent_panel.fleetevents import FleetEvents
        self.consumer = consumer
        self.fleet = fleet if fleet is not None else FleetEvents()

    def update(self, snap, *args):
        from agent_panel.shipslog import ShipsLog
        from agent_panel.weather import Lightning
        c = self.consumer
        if isinstance(c, Lightning):
            return c.update(args[0], self.fleet.update(snap))
        if isinstance(c, ShipsLog):
            return c.update(snap, args[0], self.fleet.update(snap, args[0]))
        return c.update(snap, self.fleet.update(snap, *args))

    def __getattr__(self, name):
        return getattr(self.consumer, name)


def fed(consumer):
    return Fed(consumer)


# ---- the panel app under Textual's pilot: poll it, don't wait for its timer ----

async def polled(pilot, polls=1):
    """Poll the app `polls` times, as its POLL_S timer would (each poll reads the watcher, then paints), then wait for
    the screen to take the last paint. In place of a fixed pause for the timer: no wall time, so no load to outrun.
    The app has already polled once by the time run_test hands over the pilot (on_mount)."""
    for _ in range(polls):
        pilot.app.poll()
    await pilot.pause()


def fresh_read(make_watcher, size, read, polls=0, root=Path("/proj/demo")):
    """`read(app)` on a new app of `size` on `make_watcher()`, after its first paint (the poll on mount) and `polls`
    more polls (a watcher whose later polls bring news, such as a sequence of snapshots)."""
    import asyncio
    from agent_panel.app import AgentPanelApp

    async def go():
        app = AgentPanelApp(make_watcher(), root)
        async with app.run_test(size=size) as pilot:
            await polled(pilot, polls)
            return read(app)
    return asyncio.run(go())


def sweep(make_watcher, width, heights, read, polls=0, root=Path("/proj/demo")):
    """`read(app)` at each height in turn, on one app (on `make_watcher()`, `polls` polls in as fresh_read) resized
    through them and polled once at each, as the timer's next poll would.

    A resized app isn't a fresh one: it carries its last paint's sizes and its widgets' content. So at the first
    height, and at each height where a display flag flips (a bool in the reading, which `read` returns as a dict),
    a fresh app of that size is read too, and must lay out the same (every bool and number in the reading: display
    flags, sizes, positions): a bug in a fresh app's first paint (its budget worked out before any layout) still
    fails. Text isn't compared: a spinner's frame differs with how long each app has run. `read` leaves out what a
    hidden widget says and measures, which a resized app keeps from when it showed."""
    import asyncio
    from agent_panel.app import AgentPanelApp
    heights = list(heights)

    async def go():
        app = AgentPanelApp(make_watcher(), root)
        async with app.run_test(size=(width, heights[0])) as pilot:
            await polled(pilot, polls)
            out = []
            for h in heights:
                await pilot.resize_terminal(width, h)
                await polled(pilot)
                out.append(read(app))
            return out
    swept = asyncio.run(go())

    def flags(r):
        return {k: v for k, v in r.items() if isinstance(v, bool)}

    def layout(r):
        return {k: v for k, v in r.items() if v is None or isinstance(v, (bool, int))}
    for i, h in enumerate(heights):
        if i == 0 or flags(swept[i]) != flags(swept[i - 1]):
            fresh = layout(fresh_read(make_watcher, (width, h), read, polls, root))
            assert fresh == layout(swept[i]), f"at {width}x{h}, a fresh app lays out {fresh}, the resized one {layout(swept[i])}"
    return swept


def wait_until(check, timeout=WAIT_S, step=0.05, fail=True):
    """Call `check` until it returns something truthy, and return that. For a wait whose ceiling only costs time when
    something is wrong (never for a bound under test). Past `timeout` seconds: fail (AssertionError), or with
    fail=False return the last result, for a caller that wants what there is by then (a wait that something
    *doesn't* happen)."""
    import time
    end = time.monotonic() + timeout
    while True:
        got = check()
        if got:
            return got
        if time.monotonic() >= end:
            assert not fail, f"still not true after {timeout} s: {getattr(check, '__qualname__', check)}"
            return got
        time.sleep(step)
