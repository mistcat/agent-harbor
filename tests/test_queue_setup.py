"""`agent-session queue setup` (flags, and questions on a TTY) and the first-use notice. Through the real launcher,
against a private Rex server and the fake `gh` only. No `setup_done` fixture: every test starts unconfigured."""
import json
import os
import pty
import subprocess

from tests import fakegh
from tests.queuehelp import q, qjson, state_file
from tests.test_outcomes import SESSION
from tests.test_queue_source import CARDS, two_pages


def config_text(world):
    f = world.repo / ".agent-session" / "config"
    return f.read_text() if f.exists() else ""


def run_on_pty(world, args, answers):
    """Run the launcher with a TTY on stdin (the answers already typed), stdout and stderr captured; 30 s limit."""
    master, slave = pty.openpty()
    try:
        os.write(master, "".join(a + "\n" for a in answers).encode())
        r = subprocess.run([str(SESSION), *args], cwd=world.repo, env=world.env, stdin=slave, capture_output=True,
                           text=True, timeout=30)
    finally:
        os.close(slave)
        os.close(master)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def test_setup_flags_record_the_choices(world):
    r = q(world, "setup", "--deploy-ref", "origin/production", "--merge-check", "git")
    assert (r.returncode, r.stdout) == (
        0, "Recorded in .agent-session/config: DEPLOY_MODE=branch DEPLOY_REF=origin/production MERGE_CHECK=git\n")
    text = config_text(world)
    assert "DEPLOY_MODE=branch\n" in text and "DEPLOY_REF=origin/production\n" in text
    assert q(world, "setup", "--deploy-tag", "v*").returncode == 0
    text = config_text(world)
    assert "DEPLOY_MODE=tag\n" in text and "DEPLOY_TAG_PATTERN=v*\n" in text and "DEPLOY_REF" not in text
    assert q(world, "setup", "--manual").returncode == 0
    assert "DEPLOY_TAG_PATTERN" not in config_text(world)
    assert qjson(world)["setup_done"] is True


def test_setup_keeps_the_rest_of_the_config(world):
    (world.repo / ".agent-session").mkdir()
    (world.repo / ".agent-session" / "config").write_text("# ours\nPREFIX=zz-\n")
    q(world, "setup", "--manual")
    assert config_text(world) == "# ours\nPREFIX=zz-\nDEPLOY_MODE=manual\n"


def test_bad_setup_values_die_and_write_nothing(world):
    r = q(world, "setup", "--deploy-ref", "--upload-pack=x")
    assert (r.returncode, r.stderr) == (
        1, "agent-session: config: DEPLOY_REF must be a git ref name: '--upload-pack=x'\n")
    r = q(world, "setup", "--manual", "--deploy-tag", "v*")
    assert r.returncode == 1 and r.stdout.startswith("agent-session queue [--json]\n")   # one deploy choice only
    assert config_text(world) == ""


def test_setup_with_no_flags_and_no_tty_prints_usage(world):
    r = subprocess.run([str(SESSION), "queue", "setup"], cwd=world.repo, env=world.env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 1 and r.stdout.startswith("agent-session queue [--json]\n")


def test_merge_check_gh_needs_a_working_gh(world):
    fakegh.install(world, auth=1)
    r = q(world, "setup", "--manual", "--merge-check", "gh")
    assert r.returncode == 1 and "gh auth login" in r.stderr and "--merge-check manual" in r.stderr
    assert not (world.repo / ".agent-session" / "config").exists()
    fakegh.install(world, auth=0)
    assert q(world, "setup", "--manual", "--merge-check", "gh").returncode == 0
    assert "MERGE_CHECK=gh\n" in config_text(world)


def test_setup_source_checks_the_project_scope(world):
    fakegh.install(world, auth=0, pages=two_pages(CARDS), fail_page=0)
    r = q(world, "setup", "--manual", "--source", "gh-project acme/7 List=Focus")
    assert r.returncode == 0 and "gh auth refresh -s project" in r.stderr
    assert "QUEUE_SOURCE=gh-project acme/7 List=Focus\n" in config_text(world)


def test_setup_source_carries_matching_local_items_over(world):
    q(world, "add", "DEF-127 : Loop", "--agent", "a1")
    q(world, "add", "Only local", "--id", "local-1")
    fakegh.install(world, pages=two_pages(CARDS))
    r = q(world, "setup", "--manual", "--source", "gh-project acme/7 List=Focus")
    assert r.returncode == 0, r.stderr
    assert "dropped local item 'local-1' (no matching card)\n" in r.stdout
    first = qjson(world)["items"][0]
    assert (first["id"], first["agent"]) == ("def-127", "a1")
    overlay = json.loads(state_file(world, "queue.json").read_text())["items"]
    assert [(o["key"], o["agent"]) for o in overlay] == [("PVTI_test_1", "a1")]


def test_setup_source_with_local_items_and_no_gh_changes_nothing(world):
    q(world, "add", "DEF-127 : Loop", "--agent", "a1")
    before = state_file(world, "queue.json").read_bytes()
    r = q(world, "setup", "--manual", "--source", "gh-project acme/7")    # the default fake gh exits 97
    assert r.returncode == 1 and r.stderr.startswith("agent-session: ")
    assert "QUEUE_SOURCE" not in config_text(world) and "DEPLOY_MODE" not in config_text(world)
    assert state_file(world, "queue.json").read_bytes() == before


def test_first_use_notice_once_on_stderr_never_with_json(world):
    r = q(world, "add", "One")
    assert r.returncode == 0 and r.stderr.startswith(
        "agent-session: queue: this repo has no deploy or merge setup yet.")
    assert "agent-session queue setup --manual" in r.stderr
    assert q(world, "add", "Two").stderr == ""


def test_json_never_shows_the_notice_and_leaves_it_for_a_plain_command(world):
    r = q(world, "--json")
    assert (r.returncode, r.stderr) == (0, "")
    assert json.loads(r.stdout)["setup_done"] is False
    assert q(world).stderr.startswith("agent-session: queue: this repo has no deploy or merge setup yet.")
    assert q(world).stderr == ""


def test_setup_asks_on_a_tty(world):
    out = run_on_pty(world, ["queue", "setup"], answers=["1", "origin/production", "1", "3"])
    assert "How does this repo deploy?" in out and "How does this repo merge agent work?" in out
    assert "Where does this repo's order live?" in out
    assert out.index("a roadmap file") < out.index("a GitHub Project")   # no GitHub remote: roadmap first
    text = config_text(world)
    assert "DEPLOY_MODE=branch\n" in text and "MERGE_CHECK=git\n" in text and "QUEUE_SOURCE" not in text
    assert "DEPLOY_REF=origin/production\n" in text


def test_setup_asks_for_a_roadmap_file_with_defaults(world):
    run_on_pty(world, ["queue", "setup"], answers=["3", "1", "1", "", ""])
    assert "QUEUE_SOURCE=roadmap-file ROADMAP.md\n" in config_text(world)


def test_setup_roadmap_file_prints_the_table_and_never_writes_the_file(world):
    r = q(world, "setup", "--manual", "--source", "roadmap-file ROADMAP.md")
    assert r.returncode == 0 and not (world.repo / "ROADMAP.md").exists()
    assert "| ID | Title | Status | Done in | Epic | After | Description |" in r.stdout
    assert "QUEUE_SOURCE=roadmap-file ROADMAP.md\n" in config_text(world)
    (world.repo / "ROADMAP.md").write_text("# Roadmap\n\n| ID | Title |\n|---|---|\n| feat-1 | One |\n")
    r = q(world, "setup", "--manual", "--source", "roadmap-file ROADMAP.md")
    assert "| ID |" not in r.stdout                                    # a table is there: nothing to paste
    assert q(world, "setup", "--manual", "--source", "local").returncode == 0
    assert "QUEUE_SOURCE" not in config_text(world)


def test_setup_roadmap_file_carries_local_items_over_by_id(world):
    q(world, "add", "One", "--id", "feat-1", "--agent", "a1")
    (world.repo / "ROADMAP.md").write_text("# Roadmap\n\n| ID | Title |\n|---|---|\n| feat-1 | One |\n")
    r = q(world, "setup", "--manual", "--source", "roadmap-file ROADMAP.md")
    assert r.returncode == 0 and "dropped" not in r.stdout
    assert qjson(world)["items"][0]["agent"] == "a1"


def test_the_starter_roadmap_parses():
    from pathlib import Path
    text = (Path(__file__).resolve().parent.parent / "examples" / "ROADMAP.md").read_text()
    assert "| ID | Title | Status | Done in | Epic | After | Description |" in text and "## Done" in text


def test_an_empty_answer_is_one_line_and_writes_nothing(world):
    master, slave = pty.openpty()
    try:
        os.write(master, b"3\n1\n2\n\n")                  # manual, git, a GitHub Project, then no owner
        r = subprocess.run([str(SESSION), "queue", "setup"], cwd=world.repo, env=world.env, stdin=slave,
                           capture_output=True, text=True, timeout=30)
    finally:
        os.close(slave)
        os.close(master)
    assert r.returncode == 1 and r.stderr.count("\n") == 1 and r.stderr.startswith("agent-session: queue setup: ")
    assert config_text(world) == ""
