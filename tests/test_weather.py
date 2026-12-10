"""Weather (agent_panel/weather.py): drawn last, on blank cells only, and only when the composer is given one."""
from agent_panel.effects import Shot, fire
from agent_panel.harbor import compose_harbor, render_harbor
from agent_panel.lanes import labelled
from agent_panel.sailing import layout
from agent_panel.vessels import FLAG
from agent_panel.weather import (BOLT, BOLT_STYLE, CLOUD, CLOUD_STYLE, FOG, LIT_STYLE, MOON, SKY_ROWS, SUN,
                                 WEATHER_MIN_ROWS, Weather, cloud_at, is_day)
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


def cells(agents, w, h, frame=0, weather=None, **kw):
    boats, _ = layout(agents, w, h, {})
    return compose_harbor(agents, boats, w, h, frame, weather=weather, **kw), boats


def where(grid, ch):
    return [(x, y) for y, row in enumerate(grid) for x, (c, _) in enumerate(row) if c == ch]


def test_weather_never_changes_a_drawn_cell():
    """Every non-blank cell of the harbor without weather is the same char and style with all of it on: boats,
    labels, signals, the captain, the dock, coal, shots, the cannon flash and the overflow count."""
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
                    bare = compose_harbor(*args)
                    wet = compose_harbor(*args, weather=ALL)
                    saw_more |= "more" in "".join(c for c, _ in bare[0])
                    for y, row in enumerate(bare):
                        for x, cell in enumerate(row):
                            if cell[0] != " ":
                                assert wet[y][x] == cell, (w, h, frame, flash, x, y, cell, wet[y][x])
    assert saw_more


def test_no_weather_by_default():
    agents = fleet()
    boats, _ = layout(agents, 72, 14, {})
    plain = render_harbor(agents, boats, 72, 14, 0)
    assert render_harbor(agents, boats, 72, 14, 0, weather=None) == plain
    assert CLOUD not in plain.plain and SUN not in plain.plain and FOG not in plain.plain


def test_a_blocked_ship_gets_a_cloud_above_its_flag():
    agents = fleet()
    grid, boats = cells(agents, 72, 14, weather=Weather())
    text = ["".join(c for c, _ in row) for row in grid]
    cloud_y = next(y for y, line in enumerate(text) if CLOUD in line)
    flag_y = next(y for y, line in enumerate(text) if f"{FLAG}question" in line)
    assert cloud_y < flag_y
    x = text[cloud_y].index(CLOUD)
    b = boats["w/main"]
    assert round(b.x) <= x + len(CLOUD) // 2 < round(b.x) + 7  # over the boat
    assert all(grid[cloud_y][x + i][1] == CLOUD_STYLE for i in range(len(CLOUD)))
    assert sum(line.count(CLOUD) for line in text) == 1  # the idle ship and the running flagship get none


def test_a_blocked_flagship_gets_a_cloud_too():
    agents = fleet(flagship_blocked=True)
    grid, _ = cells(agents, 72, 14, weather=Weather())
    assert sum("".join(c for c, _ in row).count(CLOUD) for row in grid) == 2


def test_the_cloud_holds_still_while_the_boat_bobs():
    agents = fleet()
    spots = {tuple(where(cells(agents, 72, 14, frame=f, weather=Weather())[0], CLOUD[2])) for f in range(16)}
    assert len(spots) == 1


def test_lightning_lights_only_the_named_cloud():
    agents = fleet(flagship_blocked=True)
    grid, boats = cells(agents, 72, 14, weather=Weather(lit=frozenset({"w/main"})))
    x, y = cloud_at(boats["w/main"], 14, labelled(agents, 72, 14))
    assert grid[y][x + len(CLOUD) // 2] == (BOLT, BOLT_STYLE)
    assert grid[y][x][1] == LIT_STYLE
    assert len(where(grid, BOLT)) == 1  # the flagship's cloud stays dark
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
    """Where an upper lane's boat or label takes a cell of a cloud, none of it is drawn (and no bolt hangs alone)."""
    from agent_panel.weather import CLOUD_STYLE as C, LIT_STYLE as L, BOLT_STYLE as B
    whole = absent = 0
    for agents in (fleet(), fleet(flagship_blocked=True), fleet(3, done=2, flagship_blocked=True)):
        for w in (30, 50, 72, 100):
            for h in range(WEATHER_MIN_ROWS, 31):
                boats, _ = layout(agents, w, h, {})
                lab = labelled(agents, w, h)
                for frame in (0, 4):
                    for lit in (frozenset(), frozenset({"main", "w/main"})):
                        grid = compose_harbor(agents, boats, w, h, frame, weather=Weather(lit=lit))
                        for a in agents:
                            if a.status != "blocked" or a.id not in boats:
                                continue
                            x, y = cloud_at(boats[a.id], h, lab)
                            drawn = [0 <= y < h and 0 <= x + i < w and grid[y][x + i][1] in (C, L, B)
                                     for i in range(len(CLOUD))]
                            assert all(drawn) or not any(drawn), (w, h, frame, a.id, drawn)
                            whole += all(drawn)
                            absent += not any(drawn)
    assert whole and absent  # the matrix has both cases


def test_weather_needs_the_harbor_s_minimum_plus_the_sky_rows():
    from agent_panel.band import MIN_HARBOR_ROWS
    assert WEATHER_MIN_ROWS == MIN_HARBOR_ROWS + SKY_ROWS
