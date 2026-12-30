"""Weather (agent_panel/weather.py): drawn last, on blank cells only, and only when the composer is given one."""
from agent_panel.effects import Shot, fire
from agent_panel.harbor import compose_harbor, compose_lifted, compose_ships, render_harbor
from agent_panel.lanes import labelled
from agent_panel.sailing import layout
from agent_panel.vessels import FLAG
from agent_panel.weather import (BOLT, BOLT_STYLE, CLOUD, CLOUD_BOTTOM, CLOUD_STYLE, FOG, LIT_STYLE, MOON, SKY_ROWS,
                                 SMALL_BOLT_STYLE, SUN, WEATHER_MIN_ROWS, Weather, cloud_at, draw_weather, is_day,
                                 raised_ids)
from agent_panel.weather import BLANK
from tests.helpers import fed, polled
from tests.test_tree import ag

ALL = Weather(hour=12, fog=True, lit=frozenset({"w/main", "main"}))


def fleet(n_subs: int = 1, done: int = 0, flagship_blocked: bool = False):
    """A flagship, its running subagents, `done` finished ones (docked), a blocked ship and an idle ship."""
    out = [ag("main", None, 0, "main", "opus 5.5", status="blocked" if flagship_blocked else "running",
              blocked_kind="permission" if flagship_blocked else None, burn=400_000)]
    out += [ag(f"main/a{i}", "main", 1, f"t{i}", burn=60_000) for i in range(n_subs)]
    out += [ag(f"main/d{i}", "main", 1, f"d{i}", status="done", finished_at=float(i)) for i in range(done)]
    out += [ag("w/main", None, 0, "feat-27", burn=80_000, status="blocked", blocked_kind="question", ship="w"),
            ag("v/main", None, 0, "def-41", burn=1000, status="idle", ship="v")]
    return out


def blocked_fleet(n: int):
    """A running flagship and `n` blocked ships, sloops and galleons in turn: a galleon's flag is in its lane's clear
    row, so its cloud's top row can land on the lane above's hulls."""
    return [ag("main", None, 0, "main", "opus 5.5", burn=400_000)] + [
        ag(f"s{i}/main", None, 0, f"s{i}", burn=400_000 if i % 2 else 80_000, status="blocked", blocked_kind="question",
           ship=f"s{i}") for i in range(n)]


def cells(agents, w, h, frame=0, weather=None, **kw):
    boats, _ = layout(agents, w, h, {})
    return compose_harbor(agents, boats, w, h, frame, weather=weather, **kw), boats


def fallback(agents, w, h, frame=0, weather=None):
    """The harbor as a ship with no room for a lifted flag draws it: every flag where it is, each cloud around the
    mast. Drawn through the same functions compose_harbor uses, with nothing lifted."""
    boats, _ = layout(agents, w, h, {})
    grid = compose_ships(agents, boats, w, h, frame)
    draw_weather(grid, agents, boats, labelled(agents, w, h), weather or Weather(), frame)
    return grid, boats


def where(grid, ch):
    return [(x, y) for y, row in enumerate(grid) for x, (c, _) in enumerate(row) if c == ch]


def test_weather_never_changes_a_drawn_cell():
    """Every non-blank cell of the harbor as drawn for the weather (its blocked flags lifted where there is room) is
    the same char and style with all of the weather on: boats, labels, signals, the captain, the dock, coal, shots,
    the cannon flash and the overflow count."""
    scenes = [(fleet(), {}), (fleet(3, done=4), {"coal": 6}), (fleet(1, flagship_blocked=True), {}),
              (fleet(12, done=2), {"coal": 2})]  # 12 subagents overflow a short harbor: "+N more"
    sizes = [(30, 10), (50, 10), (72, 10), (72, 12), (72, 14), (72, 15), (72, 16), (100, 22), (120, 30)]
    saw_more = False
    for agents, kw in scenes:
        for w, h in sizes:
            for frame in (0, 3, 4, 9):
                boats, _ = layout(agents, w, h, {})
                main = boats.get("main")
                shots = [fire(main), Shot(x=w / 2, y=0, vx=1, splash=2)] if main else []
                for flash in (False, True):
                    args = (agents, boats, w, h, frame, shots, flash, True, kw.get("coal"))
                    _, lift, _ = compose_lifted(agents, boats, w, h, frame, flash, True, kw.get("coal"))
                    bare = compose_ships(*args, lift)
                    wet = compose_harbor(*args, weather=ALL)
                    saw_more |= "more" in "".join(c for c, _ in bare[0])
                    for y, row in enumerate(bare):
                        for x, cell in enumerate(row):
                            if cell != BLANK:
                                assert wet[y][x] == cell, (w, h, frame, flash, x, y, cell, wet[y][x])
    assert saw_more


def test_no_weather_by_default():
    agents = fleet()
    boats, _ = layout(agents, 72, 14, {})
    plain = render_harbor(agents, boats, 72, 14, 0)
    assert render_harbor(agents, boats, 72, 14, 0, weather=None) == plain
    assert CLOUD not in plain.plain and SUN not in plain.plain and FOG not in plain.plain


def rows(grid):
    return ["".join(c for c, _ in row) for row in grid]


def test_without_room_the_flag_stays_and_the_cloud_wraps_the_mast():
    """The fallback sandwich: the cloud's top row just above the flag, its rounded bottom row (with a small yellow
    bolt) just below, the mast tip poking through the middle."""
    agents = fleet()
    grid, boats = fallback(agents, 72, 14)
    text = rows(grid)
    flag_y = next(y for y, line in enumerate(text) if f"{FLAG}question" in line)
    x = text[flag_y - 1].index(CLOUD)
    b = boats["w/main"]
    assert round(b.x) <= x + len(CLOUD) // 2 < round(b.x) + 7  # over the boat
    assert all(grid[flag_y - 1][x + i][1] == CLOUD_STYLE for i in range(len(CLOUD)))
    bottom = text[flag_y + 1][x:x + len(CLOUD)]
    assert bottom == CLOUD_BOTTOM[:2] + "▲" + BOLT + CLOUD_BOTTOM[4], bottom  # the mast tip pokes through
    assert grid[flag_y + 1][x + 3] == (BOLT, SMALL_BOLT_STYLE)
    assert sum(line.count(CLOUD) for line in text) == 1  # the idle ship and the running flagship get none


def test_without_room_a_blocked_flagship_s_cloud_wraps_the_captain_s_hat():
    agents = [ag("main", None, 0, "main", "opus 5.5", status="blocked", blocked_kind="question", burn=1000)]
    grid, boats = fallback(agents, 40, 12)
    text = rows(grid)
    say_y = next(y for y, line in enumerate(text) if f"{FLAG}question" in line)
    x = text[say_y].index(FLAG)
    assert text[say_y - 1][x:x + len(CLOUD)] == CLOUD
    assert text[say_y + 1][x:x + len(CLOUD)] == CLOUD_BOTTOM[0] + "▄▄▄" + BOLT  # hat pokes through
    grid, _ = fallback(fleet(flagship_blocked=True), 72, 14)
    assert sum(line.count(CLOUD) for line in rows(grid)) == 2


def test_the_cloud_bobs_with_its_flag():
    agents = fleet()
    tops = set()
    for f in range(16):
        text = rows(cells(agents, 72, 14, frame=f, weather=Weather())[0])  # lifted: the flag still sits inside
        flag_y = next(y for y, line in enumerate(text) if f"{FLAG}question" in line)
        assert CLOUD in text[flag_y - 1] and BOLT in text[flag_y + 1], f
        tops.add(flag_y - 1)
    assert len(tops) == 2  # it did bob


def test_lightning_lights_only_the_named_cloud():
    agents = fleet(flagship_blocked=True)
    grid, boats = cells(agents, 72, 14, weather=Weather(lit=frozenset({"w/main"})))
    lab = labelled(agents, 72, 14)
    _, lift, _ = compose_lifted(agents, boats, 72, 14, 0)
    x, y = cloud_at(boats["w/main"], agents[-2], 14, 72, lab, raised="w/main" in lift)
    assert grid[y][x + len(CLOUD) // 2] == (BOLT, BOLT_STYLE)  # the flash's bolt, from the top row
    assert grid[y][x][1] == LIT_STYLE and grid[y + 2][x][1] == LIT_STYLE
    assert grid[y + 2][x + 3] == (BOLT, BOLT_STYLE)  # the small bolt brightens
    styles = {s for c, s in (cell for row in grid for cell in row) if c == BOLT}
    assert styles == {BOLT_STYLE, SMALL_BOLT_STYLE}  # the flagship's cloud stays dark, its small bolt yellow
    assert len(where(grid, BOLT)) == 3
    assert any(c == CLOUD[0] and s == CLOUD_STYLE for row in grid for c, s in row)


def test_a_blocked_ship_without_a_boat_gets_no_cloud():
    agents = fleet()
    boats, _ = layout(agents, 72, 14, {})
    del boats["w/main"]
    grid = compose_harbor(agents, boats, 72, 14, 0, weather=ALL)
    assert not any(CLOUD in "".join(c for c, _ in row) for row in grid)


def test_sun_by_day_moon_by_night_from_the_hour_given():
    assert [is_day(h) for h in (0, 6, 7, 12, 18, 19, 23)] == [False, False, True, True, True, False, False]
    agents = fleet()
    for hour, glyph, other in ((7, SUN, MOON), (18, SUN, MOON), (19, MOON, SUN), (6, MOON, SUN)):
        grid, _ = cells(agents, 72, 14, weather=Weather(hour=hour))
        assert where(grid, glyph) == [(70, 0)] and not where(grid, other), hour
    grid, _ = cells(agents, 72, 14, weather=Weather())
    assert not where(grid, SUN) and not where(grid, MOON)


def test_fog_stays_in_the_sky_rows():
    agents = fleet()
    grid, _ = cells(agents, 72, 14, weather=Weather(fog=True))
    rows = {y for _, y in where(grid, FOG)}
    assert rows == set(range(SKY_ROWS))
    assert not where(cells(agents, 72, 14, weather=Weather())[0], FOG)


def test_fog_drifts_slowly():
    agents = fleet()
    a = where(cells(agents, 72, 14, frame=0, weather=Weather(fog=True))[0], FOG)
    assert a == where(cells(agents, 72, 14, frame=7, weather=Weather(fog=True))[0], FOG)
    assert a != where(cells(agents, 72, 14, frame=8, weather=Weather(fog=True))[0], FOG)


def test_a_short_harbor_drops_the_weather():
    agents = fleet()
    for h in range(1, WEATHER_MIN_ROWS):
        assert cells(agents, 72, h, weather=ALL)[0] == cells(agents, 72, h)[0], h
    assert cells(agents, 72, WEATHER_MIN_ROWS, weather=ALL)[0] != cells(agents, 72, WEATHER_MIN_ROWS)[0]


def test_a_cloud_is_whole_or_absent():
    """Where an upper lane's boat or label takes a cell of a cloud's top row, none of the cloud is drawn (no stub, no
    bolt hanging alone); a drawn cloud's bottom row always shows its small bolt."""
    from agent_panel.weather import CLOUD_STYLE as C, LIT_STYLE as L, BOLT_STYLE as B, SMALL_BOLT_STYLE as Y
    whole = absent = 0
    for agents in (fleet(), fleet(flagship_blocked=True), fleet(3, done=2, flagship_blocked=True), blocked_fleet(6)):
        for w in (30, 50, 72, 100):
            for h in range(WEATHER_MIN_ROWS, 31):
                boats, _ = layout(agents, w, h, {})
                lab = labelled(agents, w, h)
                for frame in (0, 4):
                    _, lift, _ = compose_lifted(agents, boats, w, h, frame)
                    for lit in (frozenset(), frozenset({"main", "w/main"})):
                        grid = compose_harbor(agents, boats, w, h, frame, weather=Weather(lit=lit))
                        for a in agents:
                            if a.status != "blocked" or a.id not in boats:
                                continue
                            x, y = cloud_at(boats[a.id], a, h, w, lab, frame, raised=a.id in lift)

                            def ours(yy):
                                return [0 <= yy < h and 0 <= x + i < w and grid[yy][x + i][1] in (C, L, B, Y)
                                        for i in range(len(CLOUD))]
                            top, bottom = ours(y), ours(y + 2)
                            assert all(top) or not any(top + bottom), (w, h, frame, a.id, top, bottom)
                            if all(top):
                                assert BOLT in "".join(grid[y + 2][x + i][0] for i in range(len(CLOUD)))
                            whole += all(top)
                            absent += not any(top)
    assert whole and absent  # the matrix has both cases


def test_weather_needs_the_harbor_s_minimum_plus_the_sky_rows():
    from agent_panel.band import MIN_HARBOR_ROWS
    assert WEATHER_MIN_ROWS == MIN_HARBOR_ROWS + SKY_ROWS


# ---- the lift: a blocked flag one row up where there is room, the cloud's bottom row above the mast ----

def lift_scenes():
    """(agents, w, h, frame) across sizes where a lift fits and where not, galleons under a full lane included."""
    solo = [ag("main", None, 0, "main", "opus 5.5", status="blocked", blocked_kind="question", burn=1000)]
    fleets = (fleet(), fleet(flagship_blocked=True), fleet(3, done=2, flagship_blocked=True), blocked_fleet(6),
              blocked_fleet(10), solo)
    for agents in fleets:
        for w in (30, 50, 72, 100):
            for h in (WEATHER_MIN_ROWS, 11, 12, 14, 15, 16, 18, 22, 25, 30):
                for frame in (0, 4):
                    yield agents, w, h, frame


def test_the_lift_goes_only_where_its_three_rows_fit_and_some_do():
    lifted = skipped = 0
    for agents, w, h, frame in lift_scenes():
        boats, _ = layout(agents, w, h, {})
        ids = raised_ids(agents, boats, h, w, labelled(agents, w, h))
        blocked = {a.id for a in agents if a.status == "blocked" and a.id in boats}
        assert ids <= blocked
        lifted += len(ids)
        skipped += len(blocked - ids)
    assert lifted and skipped


def test_weather_never_changes_a_drawn_cell_of_a_lifted_harbor():
    """Against the harbor as drawn with flags lifted, the weather still only fills blank cells."""
    for agents, w, h, frame in lift_scenes():
        boats, _ = layout(agents, w, h, {})
        for flash in (False, True):
            ships, _, _ = compose_lifted(agents, boats, w, h, frame, flash, True, 3)
            wet = compose_harbor(agents, boats, w, h, frame, (), flash, True, 3,
                                 weather=Weather(hour=12, fog=True, lit=frozenset({"main", "s1/main"})))
            for y, row in enumerate(ships):
                for x, cell in enumerate(row):
                    if cell != BLANK:
                        assert wet[y][x] == cell, (w, h, frame, x, y, cell, wet[y][x])


def test_the_lift_moves_only_call_outs_and_keeps_them_whole():
    """The lift changes nothing but the lifted ships' call-outs, and never clips one: every call-out the harbor shows
    unlifted, it shows whole lifted. (It can show more: a flagship galleon's call-out, cut to its flag where its mast
    top takes the row, clears the mast one row up.)"""
    from agent_panel.vessels import FLAG_STYLE
    moved = 0
    for agents, w, h, frame in lift_scenes():
        boats, _ = layout(agents, w, h, {})
        _, lift, _ = compose_lifted(agents, boats, w, h, frame)
        flat = compose_ships(agents, boats, w, h, frame)
        up = compose_ships(agents, boats, w, h, frame, lift=lift)
        for y, row in enumerate(flat):
            for x, cell in enumerate(row):
                if cell != up[y][x]:
                    assert {cell[1], up[y][x][1]} <= {"", FLAG_STYLE}, (w, h, frame, x, y, cell, up[y][x])
                    moved += 1
        for text in ("question", "permission"):
            said = sum(line.count(f"{FLAG}{text}") for line in rows(flat))
            assert sum(line.count(f"{FLAG}{text}") for line in rows(up)) >= said, (w, h, frame, text)
    assert moved


def test_a_lifted_cloud_is_whole_or_absent_and_clear_of_the_rig():
    from agent_panel.weather import CLOUD_STYLE as C, LIT_STYLE as L, BOLT_STYLE as B, SMALL_BOLT_STYLE as Y
    drawn = 0
    for agents, w, h, frame in lift_scenes():
        boats, _ = layout(agents, w, h, {})
        lab = labelled(agents, w, h)
        _, lift, _ = compose_lifted(agents, boats, w, h, frame)
        grid = compose_harbor(agents, boats, w, h, frame, weather=Weather())
        by_id = {a.id: a for a in agents}
        for a_id in lift:
            x, y = cloud_at(boats[a_id], by_id[a_id], h, w, lab, frame, raised=True)

            def ours(yy):
                return [0 <= yy < h and 0 <= x + i < w and grid[yy][x + i][1] in (C, L, B, Y)
                        for i in range(len(CLOUD))]
            top, bottom = ours(y), ours(y + 2)
            assert (all(top) and all(bottom)) or not any(top + bottom), (w, h, frame, a_id, top, bottom)
            drawn += all(top)
            if all(bottom):
                bottom_row = "".join(grid[y + 2][x + i][0] for i in range(len(CLOUD)))
                assert bottom_row == CLOUD_BOTTOM[:3] + BOLT + CLOUD_BOTTOM[4]  # clear of the rig: no mast in it
    assert drawn


def test_weather_lifts_a_flag_with_room_and_no_weather_lifts_none():
    """Any weather lifts a blocked flag that has room: the flag is a row higher than without weather. With no
    weather, or below the weather's rows, the harbor is today's, cell for cell."""
    agents = fleet()
    boats, _ = layout(agents, 72, 12, {})
    assert compose_lifted(agents, boats, 72, 12, 0)[1] == {"w/main"}  # (grid, lift, shown)
    flag_row = {name: next(y for y, line in enumerate(rows(g)) if f"{FLAG}question" in line)
                for name, g in (("bare", compose_harbor(agents, boats, 72, 12, 0)),
                                ("wet", compose_harbor(agents, boats, 72, 12, 0, weather=Weather())))}
    assert flag_row["wet"] == flag_row["bare"] - 1
    assert compose_harbor(agents, boats, 72, 12, 0) == compose_ships(agents, boats, 72, 12, 0)
    boats, _ = layout(agents, 72, 9, {})
    assert compose_harbor(agents, boats, 72, 9, 0, weather=ALL) == compose_harbor(agents, boats, 72, 9, 0)


# ---- live wiring (app.py): lightning on a block seen live, fog when Rex is stale, the sun or moon by the clock ----

def test_a_block_is_new_only_when_it_begins_live():
    """episodes.BlockedEpisodes, which thunder and the lightning both use. A ship already blocked at the
    panel's first Rex read is the baseline (trap a); a kept read across failed reads is the same episode (trap b); so
    is one across a snapshot that misses the ship, until it has been gone FORGET_AFTER snapshots."""
    from agent_panel.episodes import FORGET_AFTER, BlockedEpisodes
    from tests.test_fleet_sounds import fleet_snap
    ep = BlockedEpisodes()
    assert ep.update(fleet_snap(rex_age=None, a=("running", False))) == {}  # before the first Rex read
    assert ep.update(fleet_snap(a=("blocked", False, "t1"), b=("running", False))) == {}  # a was already blocked
    assert ep.update(fleet_snap(a=("blocked", False, "t1"), b=("blocked", False, "t5"))) == {"b": "b/main"}
    for age in (20.0, 40.0, 59.0):  # failed reads: Rex's last good read stands in, older each time
        assert ep.update(fleet_snap(rex_age=age, a=("blocked", False, "t1"), b=("blocked", False, "t5"))) == {}
    assert ep.update(fleet_snap(a=("blocked", False, "t1"))) == {}  # b missing from one snapshot...
    assert ep.known["b"] == "t5"  # ...keeps its episode
    assert ep.update(fleet_snap(a=("blocked", False, "t1"), b=("blocked", False, "t5"))) == {}  # back: the same one
    assert ep.update(fleet_snap(a=("blocked", False, "t1"), b=("blocked", False, "t6"))) == {"b": "b/main"}  # new
    for _ in range(FORGET_AFTER):
        ep.update(fleet_snap(a=("blocked", False, "t1")))
    assert "b" not in ep.known  # gone for good: back blocked, it is a new episode
    assert ep.update(fleet_snap(a=("blocked", False, "t1"), b=("blocked", False, "t6"))) == {"b": "b/main"}
    ep.update(fleet_snap(a=("blocked", False, "t1"), landed=("b",)))
    assert "b" not in ep.known  # landed
    assert ep.update(fleet_snap(a=("running", False))) == {} and "a" not in ep.known  # seen unblocked: ended


class Scripted:
    """A watcher that returns the next snapshot on each poll, or raises (a poll that failed) on None."""
    def __init__(self, *snaps):
        self.snaps = list(snaps)

    def poll(self):
        s = self.snaps.pop(0) if len(self.snaps) > 1 else self.snaps[0]
        if s is None:
            raise RuntimeError("unreadable transcript")
        return s


def test_the_panel_lights_a_cloud_once_per_live_block():
    """Through the panel's own poll: no lightning at the first read with a ship already blocked, a flash when another
    blocks, and none again on a failed poll (the kept snapshot) or a re-read of the same episode (next, 15 s on)."""
    import asyncio
    import time
    from pathlib import Path
    from agent_panel.app import AgentPanelApp
    from tests.test_fleet_sounds import fleet_snap
    first = fleet_snap(a=("blocked", False, "t1"), b=("running", False))
    blocks = fleet_snap(a=("blocked", False, "t1"), b=("blocked", False, "t5"))
    seen = []

    async def go():
        app = AgentPanelApp(Scripted(first, first, blocks, None, blocks, blocks), Path("/proj/demo"))
        async with app.run_test(size=(80, 30)):
            for _ in range(5):
                app.poll()
                now = time.monotonic()
                seen.append(set().union(*(app.lightning.frame(now) for _ in range(3))))
    asyncio.run(go())
    # on_mount polled `first` already; these are first again, blocks, a failed poll, blocks, blocks.
    assert seen == [set(), {"b/main"}, set(), set(), set()]


def test_an_agent_s_panel_gets_lightning_too():
    import asyncio
    import time
    from pathlib import Path
    from agent_panel.app import AgentPanelApp
    from tests.test_fleet_sounds import fleet_snap
    seen = []

    async def go():
        app = AgentPanelApp(Scripted(fleet_snap(controller=False, a=("running", False)),
                                     fleet_snap(controller=False, a=("blocked", False, "t1"))), Path("/proj/demo"))
        async with app.run_test(size=(80, 30)):
            app.poll()
            seen.append(app.lightning.frame(time.monotonic()))
    asyncio.run(go())
    assert seen == [{"a/main"}]


def test_lightning_repeats_on_a_clock_for_the_episode_and_stops_when_it_ends():
    from agent_panel.effects import FLASH_FRAMES
    from agent_panel.weather import LIGHTNING_EVERY_S, Lightning
    from tests.test_fleet_sounds import fleet_snap
    assert LIGHTNING_EVERY_S == 15.0
    ln = fed(Lightning())

    def lit_frames(t0, t1):
        """The frame times (10 fps) from t0 up to t1 with a lit cloud; only b's cloud is ever lit."""
        out = []
        for t in (round(t0 + k / 10, 1) for k in range(round((t1 - t0) * 10))):
            lit = ln.frame(t)
            assert lit <= {"b/main"}, (t, lit)  # never a: it was blocked before the panel looked
            if lit:
                out.append(t)
        return out
    ln.update(fleet_snap(a=("blocked", False, "t1"), b=("running", False)), -1.0)  # the first read: a already blocked
    assert not ln.busy(-1.0)
    both = fleet_snap(a=("blocked", False, "t1"), b=("blocked", False, "t5"))
    ln.update(both, 0.0)  # b blocks while we watch
    assert ln.busy(0.0)  # due before its first lit frame: the panel ticks fast for it
    assert lit_frames(0.0, 40.0) == [0.0, 0.1, 0.2, 15.0, 15.1, 15.2, 30.0, 30.1, 30.2]
    assert not ln.busy(40.0) and ln.busy(45.0)
    assert ln.busy(44.6, 0.5) and not ln.busy(44.4, 0.5)  # due by the next slow tick: speed up now
    ln.update(fleet_snap(a=("blocked", False, "t1")), 40.0)  # b missing from one snapshot (reproduced bug)...
    ln.update(both, 41.0)  # ...and back with the same episode: it keeps flashing
    assert lit_frames(40.0, 61.0) == [45.0, 45.1, 45.2, 60.0, 60.1, 60.2][:2 * FLASH_FRAMES]
    ln.update(fleet_snap(a=("blocked", False, "t1"), b=("running", False)), 62.0)  # b unblocks
    assert lit_frames(62.0, 100.0) == [] and not ln.busy(100.0)
    ln.update(fleet_snap(a=("blocked", False, "t1"), b=("blocked", False, "t9")), 101.0)  # a new episode
    assert lit_frames(101.0, 101.5) == [101.0, 101.1, 101.2]
    ln.update(fleet_snap(a=("blocked", False, "t1"), b=("blocked", False, "t10")), 102.0)  # and another
    assert lit_frames(102.0, 102.5) == [102.0, 102.1, 102.2]  # flashes as new


def test_a_passing_shot_never_moves_a_flag_or_hides_a_cloud():
    """Lift and cloud are decided before the cannon's shots, splashes and gunport flash: with shots in the air the
    harbor differs from the one without only in the cells a shot, a splash or the flash takes (reproduced at 72x14,
    frames 10-13, as a flag dropping a row and its cloud vanishing)."""
    from agent_panel.effects import advance
    agents = fleet(1, flagship_blocked=True)
    boats, _ = layout(agents, 72, 14, {})
    shots = [fire(boats["main"], i) for i in range(3)]
    effect = {"bold bright_yellow", "bright_cyan"}
    crossed = 0
    for frame in range(24):
        flash = frame < 3
        wet = compose_harbor(agents, boats, 72, 14, frame, shots, flash, weather=Weather())
        dry = compose_harbor(agents, boats, 72, 14, frame, (), flash, weather=Weather())
        for y, row in enumerate(wet):
            for x, cell in enumerate(row):
                if cell != dry[y][x]:
                    assert cell[1] in effect, (frame, x, y, cell, dry[y][x])
                    crossed += dry[y][x][1] in (CLOUD_STYLE, SMALL_BOLT_STYLE)
        shots = advance(shots)
    assert crossed  # a shot did pass through a cloud


def test_a_frame_composes_once_when_nothing_can_lift(monkeypatch):
    import agent_panel.harbor as harbor
    calls = []
    real = harbor.compose_ships
    monkeypatch.setattr(harbor, "compose_ships", lambda *a, **k: calls.append(1) or real(*a, **k))

    def count(agents, w, h, **kw):
        calls.clear()
        boats, _ = layout(agents, w, h, {})
        harbor.compose_harbor(agents, boats, w, h, 0, weather=Weather(), **kw)
        return len(calls)
    calm = [ag("main", None, 0, "main", "opus 5.5", burn=400_000)]
    assert count(calm, 72, 14) == 1  # nobody blocked
    assert count(blocked_fleet(6), 30, 22) == 1  # blocked, but no room to lift: still one
    assert count(fleet(), 72, 12) == 2  # a ship that can lift: checked a bob later too
    assert count(calm, 72, 14, shots=[Shot(x=5, y=3, vx=1)]) == 2  # shots: the harbor once more, with them


def test_fog_is_the_header_s_rex_stale_and_not_no_rex():
    from agent_panel.app import rex_mark, rex_stale
    from agent_panel.rexstatus import REX_LATE_S, STALE_S
    from tests.test_fleet_sounds import fleet_snap
    for age, stale in ((None, False), (0.0, False), (REX_LATE_S, False), (REX_LATE_S + 1, True), (STALE_S, True),
                       (STALE_S + 1, False)):
        snap = fleet_snap(rex_age=age)
        assert rex_stale(snap) is stale, age
        assert ("rex stale" in rex_mark(snap)) is stale, age
    assert "no rex" in rex_mark(fleet_snap(rex_age=STALE_S + 1))  # no rex: no fog


def test_the_panel_draws_its_weather_from_the_clock_and_rex(monkeypatch):
    import asyncio
    from pathlib import Path
    import agent_panel.app as app_mod
    from agent_panel.rexstatus import REX_LATE_S
    from tests.test_fleet_sounds import fleet_snap
    got = {}

    async def look(hour, age):
        monkeypatch.setattr(app_mod, "local_hour", lambda: hour)
        app = app_mod.AgentPanelApp(Scripted(fleet_snap(controller=False, rex_age=age)), Path("/proj/demo"))
        async with app.run_test(size=(80, 30)) as pilot:
            await polled(pilot)
            got[(hour, age)] = str(app.query_one("#harbor").content)
    for hour, age in ((12, 0.0), (23, 0.0), (12, REX_LATE_S + 5)):
        asyncio.run(look(hour, age))
    day, night, fog = got[(12, 0.0)], got[(23, 0.0)], got[(12, REX_LATE_S + 5)]
    assert SUN in day and MOON not in day and FOG not in day
    assert MOON in night and SUN not in night
    assert FOG in fog and SUN in fog


# ---- review round 1: text stays text, no lifted flag without its cloud, one source for the signal's place ----

def test_fog_never_writes_into_a_count_or_a_label():
    """A space inside text (the overflow count, labels) is text, not sky: reproduced as '+11·more' before."""
    agents = fleet(12, done=2)
    for w, frame in ((72, 8), (50, 24)):
        boats, _ = layout(agents, w, 10, {})
        bare = compose_ships(agents, boats, w, 10, frame)
        count = next(line for line in rows(bare) if "more" in line).strip()
        wet = compose_harbor(agents, boats, w, 10, frame, weather=Weather(fog=True, hour=12))
        assert count in "".join(rows(wet)), (w, frame, count)
        for y, row in enumerate(bare):
            for x, cell in enumerate(row):
                if cell != BLANK:
                    assert wet[y][x] == cell, (w, frame, x, y)


def test_a_lifted_flag_always_has_its_whole_cloud():
    """Where the overflow count holds the row a top-lane cloud needs (42x24, 68x19), raised_ids alone would lift a
    flag for no cloud; the composer keeps only the lifts whose cloud fits, and those clouds are drawn whole."""
    from agent_panel.weather import CLOUD_STYLE as C, LIT_STYLE as L, BOLT_STYLE as B, SMALL_BOLT_STYLE as Y
    dropped = 0
    for n in range(6, 15):
        agents = blocked_fleet(n)
        by_id = {a.id: a for a in agents}
        for w, h in ((42, 24), (68, 19)):
            boats, _ = layout(agents, w, h, {})
            lab = labelled(agents, w, h)
            for frame in (0, 4):
                _, lift, _ = compose_lifted(agents, boats, w, h, frame)
                dropped += len(raised_ids(agents, boats, h, w, lab) - lift)
                grid = compose_harbor(agents, boats, w, h, frame, weather=Weather())
                for i in lift:
                    x, y = cloud_at(boats[i], by_id[i], h, w, lab, frame, raised=True)
                    for yy in (y, y + 2):
                        assert all(grid[yy][x + k][1] in (C, L, B, Y) for k in range(len(CLOUD))), (n, w, h, i)
    assert dropped  # these sizes do have lifts that would have had no cloud


def test_an_unseated_flagship_s_cloud_follows_its_bow_flag():
    """A flagship whose captain doesn't fit (sailing left with its stern past the right edge) flies the flag from
    the bow; the cloud sandwiches that flag, not the empty stern (which would put it half off the grid)."""
    agents = [ag("main", None, 0, "main", "opus 5.5", status="blocked", blocked_kind="question", burn=1000)]
    boats, _ = layout(agents, 40, 14, {})
    boats["main"].x, boats["main"].direction = 31.0, -1  # an 11-wide main rowboat: its stern ends at 42
    for frame in (0, 4):
        text = rows(compose_harbor(agents, boats, 40, 14, frame, weather=Weather()))
        flag_y = next(y for y, line in enumerate(text) if f"{FLAG}question" in line)
        assert text[flag_y].index(FLAG) == 31  # from the bow
        assert text[flag_y - 1][34:39] == CLOUD, frame  # centred on the sprite
        assert BOLT in text[flag_y + 1][34:39], frame


def test_signal_at_is_where_the_flag_is_drawn():
    """vessels.signal_at, the one source of the signal's place, agrees with what draw_boats draws, lifted or not."""
    from agent_panel.vessels import signal_at
    checked = total = 0
    for agents, w, h, frame in lift_scenes():
        boats, _ = layout(agents, w, h, {})
        lab = labelled(agents, w, h)
        for lifted in (False, True):
            ids = frozenset(a.id for a in agents if a.status == "blocked") if lifted else frozenset()
            grid = compose_ships(agents, boats, w, h, frame, lift=ids)
            for a in agents:
                if a.status != "blocked" or a.id not in boats:
                    continue
                sig = signal_at(boats[a.id], a, h, w, lab, frame, True, lifted)
                if 0 <= sig.y < h - 1 and 0 <= sig.x and sig.x + len(sig.text) <= w:
                    total += 1
                    checked += "".join(grid[sig.y][sig.x + i][0] for i in range(len(sig.text))) == sig.text
    assert checked > 100 and checked >= 0.9 * total, (checked, total)  # the rest: something else held a cell


def test_the_captain_figure_is_captain_rows_tall():
    from agent_panel.vessels import _CAPTAIN, CAPTAIN_ROWS
    assert {len(lines) for lines in _CAPTAIN.values()} == {CAPTAIN_ROWS}


def test_the_lift_holds_while_the_boats_bob():
    """Whether a flag is lifted doesn't flip with the bob: decided at each boat's highest bob (raised_ids), it is the
    same on every frame for boats that stay put."""
    for agents, w, h, _ in lift_scenes():
        boats, _ = layout(agents, w, h, {})
        lifts = {compose_lifted(agents, boats, w, h, frame)[1] for frame in range(8)}
        assert len(lifts) == 1, (w, h, lifts)
