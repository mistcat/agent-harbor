"""The seam Up next stands on: the panel's RexStatus runs the real `agent-session queue --json` through the launcher
(private Rex server, no autostart, the fake `gh` only), and a controller's Fleet puts the view on its snapshot beside
the ship roots it links to. Fleet queue Phase B, Task 14 Step 5."""
import json
import time

import pytest

from tests import fakegh
from tests.queuehelp import conf, q, setup_done, state_file  # noqa: F401  (autouse fixture)
from tests.test_outcomes import SESSION, new
from tests.helpers import wait_until


def panel_fleet(world, *names):
    from agent_panel.fleet import Fleet
    from agent_panel.rexstatus import RexStatus
    from agent_panel.session import slug_dir
    from tests.test_session import make_session
    cfg = world.tmp / "panel-cfg"
    for p in (world.repo, *(world.wt(n) for n in names)):
        make_session(slug_dir(p.resolve(), cfg), "s-" + p.name)
    rex = RexStatus(exe=str(SESSION), env=world.env, background=False)
    return Fleet(world.repo, cfg, rex=rex), rex


def test_a_controllers_panel_reads_the_queue_through_the_real_launcher(world):
    new(world, "feat-23-csv")
    assert q(world, "add", "CSV export", "--id", "feat-23").returncode == 0
    fleet, _ = panel_fleet(world, "feat-23-csv")
    snap = fleet.poll()
    assert snap.controller and snap.queue is not None and not snap.queue.unread
    (it,) = [i for i in snap.queue.items if not i["inferred"]]
    root = next(a for a in snap.agents if a.parent_id is None and a.worktree == "feat-23-csv")
    assert root.rex_open is True and it["id"] == "feat-23" and it["agent"] == root.worktree


@pytest.mark.load_sensitive
def test_a_stale_gh_project_cache_answers_at_once_and_refreshes_on_its_own(world):
    conf(world, "QUEUE_SOURCE=gh-project acme/7 List=Focus\n")
    cards = [fakegh.card("PVTI_test_1", "FEAT-23 : CSV export", fields={"List": "Focus"})]
    fakegh.install(world, pages=[fakegh.page(cards)])
    assert q(world, "sync").returncode == 0
    for name, key in (("queue-source.json", "fetched_at"), ("queue-refresh.json", "attempted_at")):
        f = state_file(world, name)
        data = json.loads(f.read_text())
        data[key] -= 61
        f.write_text(json.dumps(data))
    before = json.loads(state_file(world, "queue-source.json").read_text())["fetched_at"]
    _, rex = panel_fleet(world)
    start = time.monotonic()
    view = rex.fetch_queue(world.repo)
    assert time.monotonic() - start < 3
    assert view is not None and [i["id"] for i in view.items if not i["inferred"]] == ["feat-23"]
    wait_until(lambda: json.loads(state_file(world, "queue-source.json").read_text())["fetched_at"] > before)


def test_an_unlinked_agent_is_off_list_through_the_real_launcher(world):
    """The real `queue --json` lists an unlinked worktree as an inferred row naming itself; Up next still puts it on
    the off-list line."""
    from agent_panel.upnext import off_list, roots
    new(world, "deps-gems")
    assert q(world, "add", "CSV export", "--id", "feat-23").returncode == 0
    fleet, _ = panel_fleet(world, "deps-gems")
    snap = fleet.poll()
    assert [a.worktree for a in off_list(snap.queue, roots(snap.agents))] == ["deps-gems"]
