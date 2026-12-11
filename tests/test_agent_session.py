"""Run the real bin/agent-session inbox and bin/agent-stop-hook against a temp git repo.

The inbox tests use the outcome tests' world: a temp repo with a private Rex server's shim first on
PATH (the launcher loads the config through `rex do`), so nothing here can reach the user's real Rex.
The Stop-hook tests never touch Rex: their `world` is a temp HOME with no rex on PATH at all. The
argv-level checks live as outcome tests in tests/test_outcomes.py.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_outcomes import make_world, tool_links
from tests.helpers import WAIT_S

BIN = Path(__file__).resolve().parent.parent / "bin"
SESSION = BIN / "agent-session"
HOOK = BIN / "agent-stop-hook"

HOOK_TESTS = ("test_hook_", "test_one_report_", "test_mentions_")


@pytest.fixture
def world(request, tmp_path):
    """The Stop-hook tests get a Rex-free world (no Rex binary or server needed); every other test,
    the inbox ones, gets the outcome tests' private-server world."""
    if request.node.originalname.startswith(HOOK_TESTS):
        class W:
            pass

        w = W()
        w.env = {"PATH": tool_links(tmp_path / "tools"), "HOME": str(tmp_path),
                 "XDG_STATE_HOME": str(tmp_path / "state"), "SHELL": "/bin/sh", "LANG": "en_US.UTF-8"}
        return w
    return make_world(tmp_path, request.getfixturevalue("rex_server"), request.getfixturevalue("fakes"))


def run(cmd, cwd, env=None, **kw):
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, **kw)


def test_inbox_env_override_and_reading(world):
    inbox = world.state / "agent-session" / "proj" / "inbox"
    inbox.mkdir(parents=True)
    (inbox / "a-200").write_text("second\n")
    (inbox / "b-100").write_text("first\n")
    r = world.session("inbox")
    assert r.returncode == 0, r.stderr
    assert r.stdout.index("first") < r.stdout.index("second")
    assert (inbox / "read" / "a-200").exists()
    assert world.session("inbox").stdout.strip() == "no new agent reports"
    other = world.tmp / "elsewhere"
    other.mkdir()
    (other / "c-1").write_text("override\n")
    world.env["AGENT_SESSION_INBOX"] = str(other)
    assert "override" in world.session("inbox").stdout


def hook(env, stdin, _cwd=None, **extra):
    e = {k: v for k, v in env.items() if not k.startswith("AGENT_SESSION_")}
    e.update(extra)
    return run([str(HOOK)], _cwd, e, input=stdin)


def test_hook_never_overwrites_another_writers_report(world, tmp_path):
    """The follower can publish a report at the hook's chosen name between its check and its rename."""
    from tests.test_outcomes import all_reports, rival_writer_bin
    inbox = tmp_path / "hookbox"
    inbox.mkdir()
    done = rival_writer_bin(tmp_path / "rivalbin", inbox)
    env = {**world.env, "PATH": f"{tmp_path / 'rivalbin'}:{world.env['PATH']}"}
    r = hook(env, json.dumps({"last_assistant_message": "all done"}), AGENT_SESSION_NAME="a",
             AGENT_SESSION_INBOX=str(inbox))
    assert r.returncode == 0 and done.exists()
    texts = all_reports(inbox)
    assert len(texts) == 2 and "rival\n" in texts, texts
    assert not list(inbox.glob(".*"))  # no temp file left behind
    names = sorted(p.name for p in inbox.iterdir())
    assert names[0].startswith("a-") and names[1] == names[0] + "." + names[1].rsplit(".", 1)[1]


def test_hook_writes_report_only_when_both_vars_set(world, tmp_path):
    inbox = tmp_path / "hookbox"
    payload = json.dumps({"last_assistant_message": "all done"})
    assert hook(world.env, payload).returncode == 0
    assert hook(world.env, payload, AGENT_SESSION_NAME="a").returncode == 0
    assert hook(world.env, payload, AGENT_SESSION_INBOX=str(inbox)).returncode == 0
    assert not inbox.exists()
    r = hook(world.env, payload, AGENT_SESSION_NAME="a", AGENT_SESSION_INBOX=str(inbox))
    assert r.returncode == 0
    (report,) = list(inbox.iterdir())
    assert report.name.startswith("a-")
    text = report.read_text()
    assert "agent: a" in text and "all done" in text


def project_with_hook(root, settings=None, settings_file="settings.json"):
    """A project with its own executable bin/agent-stop-hook, a copy of the real one, optionally wired in
    .claude/<settings_file> with the given Stop command."""
    (root / "bin").mkdir(parents=True)
    own = root / "bin" / "agent-stop-hook"
    shutil.copy(HOOK, own)
    own.chmod(0o755)
    if settings is not None:
        (root / ".claude").mkdir()
        hooks = {"Stop": [{"hooks": [{"type": "command", "command": settings}]}]}
        (root / ".claude" / settings_file).write_text(json.dumps({"hooks": hooks}))
    return own


@pytest.mark.parametrize("settings_file", ["settings.json", "settings.local.json"])
def test_hook_defers_to_a_project_that_wires_its_own_copy(world, tmp_path, settings_file):
    """A project whose settings run its own bin/agent-stop-hook gets one report, not two."""
    inbox = tmp_path / "hookbox"
    proj = tmp_path / "proj-with-hook"
    own = project_with_hook(proj, '"$CLAUDE_PROJECT_DIR"/bin/agent-stop-hook', settings_file)
    payload = json.dumps({"last_assistant_message": "x"})
    vars = dict(AGENT_SESSION_NAME="a", AGENT_SESSION_INBOX=str(inbox), CLAUDE_PROJECT_DIR=str(proj))
    assert hook(world.env, payload, **vars).returncode == 0  # the user-level hook stands down
    assert not inbox.exists()
    e = {k: v for k, v in world.env.items() if not k.startswith("AGENT_SESSION_")} | vars
    assert run([str(own)], None, e, input=payload).returncode == 0  # the project's own copy reports
    assert len(list(inbox.iterdir())) == 1
    assert hook(world.env, payload, **(vars | dict(CLAUDE_PROJECT_DIR=str(tmp_path / "plain")))).returncode == 0
    assert len(list(inbox.iterdir())) == 2


@pytest.mark.parametrize("settings", [None, "command -v agent-stop-hook >/dev/null && agent-stop-hook || true", 'f="$HOME/.local/bin/agent-stop-hook"; [ -x "$f" ] || f="$(command -v agent-stop-hook)"; [ -n "$f" ] && "$f" || true'])
def test_hook_reports_from_a_worktree_with_an_unwired_copy(world, tmp_path, settings):
    """An agent-harbor worktree has its own bin/agent-stop-hook, but its settings don't run it (or run only
    the one on PATH), so the user-level hook is the only one reporting and must not stand down."""
    inbox = tmp_path / "hookbox"
    wt = tmp_path / "agent-harbor-worktrees" / "harbor-x"
    project_with_hook(wt, settings)
    payload = json.dumps({"last_assistant_message": "report"})
    r = hook(world.env, payload, AGENT_SESSION_NAME="harbor-x", AGENT_SESSION_INBOX=str(inbox), CLAUDE_PROJECT_DIR=str(wt))
    assert r.returncode == 0
    (report,) = list(inbox.iterdir())
    assert "agent: harbor-x" in report.read_text() and "report" in report.read_text()


USER_STOP = 'f="$HOME/.local/bin/agent-stop-hook"; [ -x "$f" ] || f="$(command -v agent-stop-hook)"; [ -n "$f" ] && "$f" || true'  # as the README wires it
OLD_USER_STOP = "command -v agent-stop-hook >/dev/null && agent-stop-hook || true"  # as the README wired it before 2026-12-06


def one_stop(world, tmp_path, proj, user_cmds=(USER_STOP,)):
    """One stop, as Claude runs it: every user-level Stop command, then every command in the project's
    .claude/settings{,.local}.json Stop hooks, from the project dir, with ~/.local/bin/agent-stop-hook a
    symlink to the real hook. Returns how many reports landed."""
    home = tmp_path / "home"
    local = home / ".local" / "bin"
    if not local.exists():
        local.mkdir(parents=True)
        (local / "agent-stop-hook").symlink_to(HOOK)
    inbox = tmp_path / "hookbox"
    shutil.rmtree(inbox, ignore_errors=True)
    env = {k: v for k, v in world.env.items() if not k.startswith("AGENT_SESSION_")}
    env.update(HOME=str(home), PATH=f"{local}:{env['PATH']}", CLAUDE_PROJECT_DIR=str(proj),
               AGENT_SESSION_NAME="a", AGENT_SESSION_INBOX=str(inbox))
    cmds = list(user_cmds)
    for f in ("settings.json", "settings.local.json"):
        if (proj / ".claude" / f).exists():
            data = json.loads((proj / ".claude" / f).read_text())
            cmds += [h["command"] for m in data.get("hooks", {}).get("Stop", []) for h in m["hooks"]]
    for cmd in cmds:
        assert run(["bash", "-c", cmd], proj, env, input=json.dumps({"last_assistant_message": "x"})).returncode == 0
    return len(list(inbox.iterdir())) if inbox.exists() else 0


@pytest.mark.parametrize("cmd,reports", [(USER_STOP, 1), (OLD_USER_STOP, 0)], ids=["readme", "old-readme"])
def test_user_stop_command_reports_without_local_bin_on_path(world, tmp_path, cmd, reports):
    """Rex starts an agent's Claude in the login environment, which may lack ~/.local/bin (when only ~/.zshrc
    adds it). The README's command names the hook in full, so the report still lands; the old one, which
    looked the hook up on PATH, silently wrote nothing."""
    home = tmp_path / "home"
    local = home / ".local" / "bin"
    local.mkdir(parents=True)
    (local / "agent-stop-hook").symlink_to(HOOK)
    inbox = tmp_path / "hookbox"
    proj = tmp_path / "plain"
    proj.mkdir()
    env = {k: v for k, v in world.env.items() if not k.startswith("AGENT_SESSION_")}
    path = ":".join(d for d in env["PATH"].split(":") if not d.endswith("/.local/bin") and "agent-harbor" not in d)
    env.update(HOME=str(home), PATH=path, CLAUDE_PROJECT_DIR=str(proj),
               AGENT_SESSION_NAME="a", AGENT_SESSION_INBOX=str(inbox))
    assert run(["bash", "-c", "command -v agent-stop-hook || true"], proj, env).stdout == ""
    r = run(["bash", "-c", cmd], proj, env, input=json.dumps({"last_assistant_message": "x"}))
    assert r.returncode == 0, r.stderr
    assert (len(list(inbox.iterdir())) if inbox.exists() else 0) == reports


def worktree(tmp_path, settings=None, settings_file="settings.json"):
    """A worktree-like project carrying its own copy of the hook, with optional .claude settings."""
    wt = tmp_path / "agent-harbor-worktrees" / "harbor-x"
    (wt / "bin").mkdir(parents=True)
    shutil.copy(HOOK, wt / "bin" / "agent-stop-hook")
    (wt / "bin" / "agent-stop-hook").chmod(0o755)
    if settings is not None:
        (wt / ".claude").mkdir()
        (wt / ".claude" / settings_file).write_text(json.dumps(settings))
    return wt


def stop_hooks(*cmds):
    return {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": c} for c in cmds]}]}}


@pytest.mark.parametrize("settings_file", ["settings.json", "settings.local.json"])
def test_one_report_when_the_project_wires_its_own_copy(world, tmp_path, settings_file):
    wt = worktree(tmp_path, stop_hooks('"$CLAUDE_PROJECT_DIR"/bin/agent-stop-hook'), settings_file)
    assert one_stop(world, tmp_path, wt) == 1
    assert one_stop(world, tmp_path, wt, user_cmds=()) == 1  # that one is the project's: the user copy stood down


@pytest.mark.parametrize("cmd", ["~/.local/bin/agent-stop-hook", '"$HOME/.local/bin/agent-stop-hook"'])
def test_one_report_when_the_project_wires_the_user_level_install(world, tmp_path, cmd):
    """X2: the project's hooks run ~/.local/bin/agent-stop-hook (no user-level wiring): that is not a copy."""
    assert one_stop(world, tmp_path, worktree(tmp_path, stop_hooks(cmd)), user_cmds=()) == 1


def test_one_report_when_the_project_wires_a_path_that_resolves_to_the_running_hook(world, tmp_path):
    """5a: the project's hooks run the installed hook by its absolute real path, from a worktree with a copy."""
    assert one_stop(world, tmp_path, worktree(tmp_path, stop_hooks(str(HOOK))), user_cmds=()) == 1


@pytest.mark.parametrize("settings", [
    {"permissions": {"allow": ["Bash(bin/agent-stop-hook:*)", "Bash(./bin/agent-stop-hook)"]}},  # X4
    {"env": {"STOP_HOOK": "$CLAUDE_PROJECT_DIR/bin/agent-stop-hook"}, "statusLine": {"command": "bin/agent-stop-hook"}},
])
def test_mentions_outside_hooks_never_count(world, tmp_path, settings):
    assert one_stop(world, tmp_path, worktree(tmp_path, settings)) == 1


# --- path identity: an agent restored by Rex has none of the env `new` launched it with ----------

def git_in(cwd, *args):
    r = run(["git", *args], cwd)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def managed_worktree(tmp_path, rex_id="git-dir", inbox=True, parent="proj-worktrees", name="a1"):
    """A repo `proj` and a linked worktree <parent>/<name>, holding what `new` saves: the Rex ID (in the
    worktree's .env, plain or quoted with CRLF, in its git dir, or nowhere) and the inbox path (in its git dir;
    True for an absolute one, or the text to save). Returns (wt, inbox)."""
    repo = tmp_path / "proj"
    repo.mkdir()
    git_in(repo, "init", "-q", "-b", "trunk")
    git_in(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "init")
    wt = tmp_path / parent / name
    git_in(repo, "worktree", "add", "-q", "-b", "agent/x", str(wt))
    gitdir = Path(git_in(wt, "rev-parse", "--absolute-git-dir"))
    box = tmp_path / "saved box"
    if rex_id == "env":
        (wt / ".env").write_text("SECRET=1\nAGENT_SESSION_REX_ID=session:abc\n")
    elif rex_id == "env-quoted-crlf":
        (wt / ".env").write_bytes(b'SECRET=1\r\nAGENT_SESSION_REX_ID="session:abc"\r\n')
    elif rex_id == "git-dir":
        (gitdir / "agent-session-rex-id").write_text("session:abc\n")
    if inbox:
        (gitdir / "agent-session-inbox").write_text(f"{box if inbox is True else inbox}\n")
    return wt, box


@pytest.mark.parametrize("rex_id", ["env", "env-quoted-crlf", "git-dir"])
def test_hook_reports_without_env_in_a_new_made_worktree(world, tmp_path, rex_id):
    wt, box = managed_worktree(tmp_path, rex_id=rex_id)
    r = hook(world.env, json.dumps({"last_assistant_message": "restored report"}), CLAUDE_PROJECT_DIR=str(wt))
    assert r.returncode == 0
    (report,) = list(box.iterdir())
    assert report.name.startswith("a1-")
    assert report.read_text().startswith("agent: a1\n") and "restored report" in report.read_text()


@pytest.mark.parametrize("case", ["no-rex-id", "no-inbox", "relative-inbox", "main-checkout", "not-under-worktrees",
                                  "invalid-name", "name-too-long", "fake-worktree"])
def test_hook_ignores_unmanaged_worktree(world, tmp_path, case):
    """Path identity needs everything `new` leaves: a linked worktree of <repo> at <repo>-worktrees/<name> (a
    valid agent name) with a saved Rex ID and an absolute saved inbox. The main checkout's git dir holds the
    controller's Rex ID: never an agent."""
    wt, box = managed_worktree(
        tmp_path, rex_id=None if case == "no-rex-id" else "git-dir",
        inbox={"no-inbox": False, "relative-inbox": "relbox"}.get(case, True),
        parent="elsewhere" if case == "not-under-worktrees" else "proj-worktrees",
        name={"invalid-name": "Bad_Name", "name-too-long": "a" * 42}.get(case, "a1"))
    project = wt
    if case == "main-checkout":
        project = tmp_path / "proj"
        gitdir = Path(git_in(project, "rev-parse", "--absolute-git-dir"))
        (gitdir / "agent-session-rex-id").write_text("session:ctl\n")
        (gitdir / "agent-session-inbox").write_text(f"{box}\n")
    if case == "fake-worktree":
        # foo-worktrees/a1 whose .git points at proj's worktree: not a worktree of foo.
        (tmp_path / "foo").mkdir()
        git_in(tmp_path / "foo", "init", "-q")
        project = tmp_path / "foo-worktrees" / "a1"
        project.mkdir(parents=True)
        (project / ".git").write_text((wt / ".git").read_text())
    r = hook(world.env, json.dumps({"last_assistant_message": "x"}), _cwd=tmp_path, CLAUDE_PROJECT_DIR=str(project))
    assert r.returncode == 0
    assert not box.exists() and not (tmp_path / "relbox").exists()


def test_hook_env_wins_over_saved_identity(world, tmp_path):
    wt, box = managed_worktree(tmp_path)
    inbox = tmp_path / "envbox"
    r = hook(world.env, json.dumps({"last_assistant_message": "x"}), CLAUDE_PROJECT_DIR=str(wt),
             AGENT_SESSION_NAME="from-env", AGENT_SESSION_INBOX=str(inbox))
    assert r.returncode == 0
    (report,) = list(inbox.iterdir())
    assert report.read_text().startswith("agent: from-env\n")
    assert not box.exists()


# --- inbox --follow -------------------------------------------------------------------------

import queue
import signal
import threading
import time


class Follower:
    """`agent-session inbox --follow` running in the background, its stdout read line by line."""

    def __init__(self, world, *extra):
        self.proc = subprocess.Popen(
            [str(SESSION), "inbox", "--follow", "--interval", "0.2", *extra],
            cwd=world.repo, env=world.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.lines = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.proc.stdout:
            self.lines.put(line)

    def read(self, n, timeout=WAIT_S):
        out = []
        for _ in range(n):
            out.append(self.lines.get(timeout=timeout))
        return "".join(out)

    def quiet(self, seconds=0.6):
        time.sleep(seconds)
        return self.lines.empty()

    @staticmethod
    def eventually(check, timeout=WAIT_S):
        end = time.monotonic() + timeout
        while not check():
            assert time.monotonic() < end, "timed out"
            time.sleep(0.05)
        return True

    def stop(self, sig=signal.SIGTERM):
        if self.proc.poll() is None:
            self.proc.send_signal(sig)
        return self.proc.wait(timeout=WAIT_S)


@pytest.fixture
def follow(world):
    inbox = world.tmp / "box"
    inbox.mkdir()
    world.env["AGENT_SESSION_INBOX"] = str(inbox)
    started = []

    def start(*extra):
        f = Follower(world, *extra)
        started.append(f)
        return f

    yield inbox, start
    for f in started:
        if f.proc.poll() is None:
            f.proc.kill()
            f.proc.wait()


def test_follow_prints_report_that_arrives_later_and_archives_it(follow):
    inbox, start = follow
    f = start()
    assert f.quiet()  # nothing yet, and no "no new agent reports" line
    (inbox / "alpha-1700000000").write_text("alpha stopped\n")
    assert f.read(3) == "== alpha-1700000000\nalpha stopped\n\n"
    assert f.eventually((inbox / "read" / "alpha-1700000000").exists)
    assert not (inbox / "alpha-1700000000").exists()
    assert f.quiet()
    assert f.proc.poll() is None  # still following
    assert f.stop() == 0


def drop(inbox, name, text):
    """Write a report the way agent-stop-hook does: a dotted temp file, then a rename."""
    tmp = inbox / f".{name}.tmp"
    tmp.write_text(text)
    tmp.rename(inbox / name)


def test_follow_prints_two_reports_in_one_interval_oldest_first_once(follow):
    inbox, start = follow
    inbox.rmdir()
    f = start("--interval", "1")
    time.sleep(0.3)
    # Both reports appear in one rename of the whole folder, so no listing can see just one.
    staging = inbox.with_name("staging")
    staging.mkdir()
    drop(staging, "b-200", "second\n")
    drop(staging, "a-100", "first\n")
    staging.rename(inbox)
    assert f.read(6) == "== a-100\nfirst\n\n== b-200\nsecond\n\n"
    assert f.quiet(1.5)
    assert sorted(p.name for p in (inbox / "read").iterdir()) == ["a-100", "b-200"]
    f.stop()


def test_follow_survives_a_competing_plain_inbox_and_each_report_prints_once(follow, world):
    inbox, start = follow
    f = start("--interval", "0.02")
    names = [f"r{i:02d}-{1000 + i}" for i in range(40)]
    plain = []
    for i, name in enumerate(names):
        drop(inbox, name, f"body {name}\n")
        if i % 2:
            plain.append(world.session("inbox").stdout)
        time.sleep(0.01)
    time.sleep(0.5)
    assert f.proc.poll() is None, f.proc.stderr.read()
    printed = []
    while not f.lines.empty():
        printed.append(f.lines.get())
    out = "".join(printed) + "".join(plain)
    for name in names:
        assert out.count(f"== {name}\n") == 1, name
        assert out.count(f"body {name}\n") == 1, name
    assert sorted(p.name for p in (inbox / "read").iterdir()) == sorted(names)
    assert f.stop() == 0


def test_follow_skips_an_unreadable_report_and_keeps_going(follow):
    inbox, start = follow
    drop(inbox, "bad-100", "secret\n")
    (inbox / "bad-100").chmod(0)
    f = start("--interval", "0.1")
    assert f.quiet(0.8)
    assert f.proc.poll() is None
    drop(inbox, "good-200", "fine\n")
    assert f.read(3) == "== good-200\nfine\n\n"
    assert (inbox / "bad-100").exists()  # left for a human, not archived unprinted
    assert f.stop() == 0
    err = f.proc.stderr.read()
    assert err.count("bad-100") == 1, err  # warned once, not every interval
    (inbox / "bad-100").chmod(0o644)


def test_archiving_never_overwrites_an_earlier_report_of_the_same_name(world):
    inbox = world.tmp / "box"
    (inbox / "read").mkdir(parents=True)
    world.env["AGENT_SESSION_INBOX"] = str(inbox)
    (inbox / "read" / "a-100").write_text("earlier\n")
    (inbox / "read" / "a-100.1").write_text("earlier too\n")
    (inbox / "a-100").write_text("later\n")
    r = world.session("inbox")
    assert (r.returncode, r.stdout) == (0, "== a-100\nlater\n\n")
    assert (inbox / "read" / "a-100").read_text() == "earlier\n"
    assert (inbox / "read" / "a-100.1").read_text() == "earlier too\n"
    assert (inbox / "read" / "a-100.2").read_text() == "later\n"


def test_follow_prints_reports_already_waiting(follow):
    inbox, start = follow
    (inbox / "a-100").write_text("waiting\n")
    f = start()
    assert f.read(3) == "== a-100\nwaiting\n\n"
    f.stop()


def test_follow_waits_for_an_inbox_that_does_not_exist_yet(follow):
    inbox, start = follow
    inbox.rmdir()  # the controller starts the watcher before any agent has stopped
    f = start()
    assert f.quiet()
    assert f.proc.poll() is None
    inbox.mkdir()
    (inbox / "alpha-100").write_text("first stop\n")
    assert f.read(3) == "== alpha-100\nfirst stop\n\n"
    assert f.eventually((inbox / "read" / "alpha-100").exists)
    assert f.stop() == 0


def test_follow_ignores_dotfile_temp_until_renamed(follow):
    inbox, start = follow
    f = start()
    tmp = inbox / ".alpha-300.tmp"
    tmp.write_text("whole report\n")
    assert f.quiet()
    assert tmp.exists()
    tmp.rename(inbox / "alpha-300")
    assert f.read(3) == "== alpha-300\nwhole report\n\n"
    assert f.quiet()
    f.stop()


@pytest.mark.load_sensitive
@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT])
def test_follow_exits_promptly_on_signal(follow, sig):
    inbox, start = follow
    f = start("--interval", "30")
    # The first heartbeat (in the state dir, not beside this inbox) is written inside follow_inbox, after its trap is
    # set: signal only then.
    assert f.eventually(lambda: any((inbox.parent / "state").rglob("inbox.heartbeat")), timeout=15)
    t0 = time.monotonic()
    assert f.stop(sig) == 0
    assert time.monotonic() - t0 < 3
    assert f.proc.stderr.read() == ""


def test_follow_and_wait_are_mutually_exclusive(world):
    for args in (("--follow", "--wait"), ("--wait", "--follow")):
        r = world.session("inbox", *args)
        assert r.returncode != 0
        assert "--follow and --wait" in r.stderr
        assert r.stdout == ""


@pytest.mark.parametrize("bad", ["0", "abc", "-1", ""])
def test_follow_rejects_bad_interval(world, bad):
    r = world.session("inbox", "--follow", "--interval", bad)
    assert r.returncode != 0
    assert "--interval" in r.stderr


def test_timeout_does_not_go_with_follow(world):
    r = world.session("inbox", "--follow", "--timeout", "5")
    assert r.returncode != 0
    assert "--timeout" in r.stderr


def test_interval_needs_follow(world):
    r = world.session("inbox", "--interval", "2")
    assert r.returncode != 0
    assert "--interval" in r.stderr


def test_plain_inbox_and_wait_output_unchanged(world):
    inbox = world.tmp / "box"
    inbox.mkdir()
    world.env["AGENT_SESSION_INBOX"] = str(inbox)
    (inbox / "b-200").write_text("second\n")
    (inbox / "a-100").write_text("first\n")
    (inbox / ".c-50.tmp").write_text("partial\n")
    r = world.session("inbox")
    assert (r.returncode, r.stdout, r.stderr) == (0, "== a-100\nfirst\n\n== b-200\nsecond\n\n", "")
    assert (inbox / ".c-50.tmp").exists()
    r = world.session("inbox")
    assert (r.returncode, r.stdout) == (0, "no new agent reports\n")
    (inbox / "d-300").write_text("third\n")
    r = world.session("inbox", "--wait", "--timeout", "5")
    assert (r.returncode, r.stdout, r.stderr) == (0, "== d-300\nthird\n\n", "")
    r = world.session("inbox", "--wait", "--timeout", "0")
    assert (r.returncode, r.stdout) == (2, "")
    assert r.stderr == "agent-session: no agent reports after 0s\n"


def unreadable(inbox, name):
    drop(inbox, name, "secret\n")
    (inbox / name).chmod(0)


@pytest.fixture
def box(world):
    inbox = world.tmp / "box"
    inbox.mkdir()
    world.env["AGENT_SESSION_INBOX"] = str(inbox)
    yield inbox
    for p in inbox.iterdir():
        p.chmod(0o755 if p.is_dir() else 0o644)


def test_wait_keeps_waiting_past_an_unreadable_report(world, box):
    unreadable(box, "bad-100")
    t0 = time.monotonic()
    r = world.session("inbox", "--wait", "--timeout", "3")
    assert time.monotonic() - t0 >= 2.5
    assert (r.returncode, r.stdout) == (2, "")
    assert r.stderr.count("bad-100") == 1, r.stderr  # warned once, not every pass
    assert r.stderr.endswith("agent-session: no agent reports after 3s\n")


def test_wait_prints_a_report_that_arrives_after_an_unreadable_one(world, box):
    unreadable(box, "bad-100")
    p = subprocess.Popen([str(SESSION), "inbox", "--wait", "--timeout", "20"], cwd=world.repo,
                         env=world.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(1)
    assert p.poll() is None
    drop(box, "good-200", "fine\n")
    out, _ = p.communicate(timeout=10)
    assert (p.returncode, out) == (0, "== good-200\nfine\n\n")


def test_plain_inbox_says_no_reports_when_it_could_print_none(world, box):
    unreadable(box, "bad-100")
    r = world.session("inbox")
    assert (r.returncode, r.stdout) == (0, "no new agent reports\n")
    assert "bad-100" in r.stderr


def test_plain_inbox_says_no_reports_when_another_reader_claimed_them(world, box):
    # A report listed but gone before the move: simulate the follower winning the race with a
    # fake mv that archives the file itself and then fails, as a losing mv would.
    drop(box, "a-100", "first\n")
    fake = world.tmp / "racebin"
    fake.mkdir()
    mv = fake / "mv"
    mv.write_text('#!/bin/sh\nmkdir -p "$(dirname "$2")"\n/bin/mv "$1" "$2"\nexit 1\n')
    mv.chmod(0o755)
    world.env["PATH"] = f"{fake}:{world.env['PATH']}"
    r = world.session("inbox")
    assert (r.returncode, r.stdout) == (0, "no new agent reports\n")


def test_closed_output_leaves_reports_unread(world, box):
    drop(box, "a-100", "first\n")
    drop(box, "b-200", "second\n")
    rd, wr = os.pipe()
    os.close(rd)  # the reader is gone before anything is written
    try:
        p = subprocess.run([str(SESSION), "inbox"], cwd=world.repo, env=world.env, stdout=wr,
                           stderr=subprocess.PIPE, text=True, timeout=10)
    finally:
        os.close(wr)
    assert p.returncode == 1
    assert "agent-session: output closed; left a-100 in the inbox\n" in p.stderr
    assert sorted(x.name for x in box.iterdir() if x.name != "read") == ["a-100", "b-200"]
    assert not (box / "read").exists() or not list((box / "read").iterdir())


def test_follow_whose_reader_exits_leaves_the_report_unread(world, box):
    rd, wr = os.pipe()
    p = subprocess.Popen([str(SESSION), "inbox", "--follow", "--interval", "0.1"], cwd=world.repo,
                         env=world.env, stdout=wr, stderr=subprocess.PIPE, text=True)
    os.close(wr)
    time.sleep(0.4)
    os.close(rd)
    drop(box, "a-100", "first\n")
    assert p.wait(timeout=5) == 1
    assert "agent-session: output closed; left a-100 in the inbox\n" in p.stderr.read()
    assert (box / "a-100").read_text() == "first\n"
    assert not list((box / "read").iterdir()) if (box / "read").exists() else True


def test_peek_prints_unread_reports_and_leaves_them(world, box):
    (box / "b-200").write_text("second\n")
    (box / "a-100").write_text("first\n")
    for _ in range(2):
        r = world.session("inbox", "--peek")
        assert (r.returncode, r.stdout, r.stderr) == (0, "== a-100\nfirst\n\n== b-200\nsecond\n\n", "")
    assert sorted(p.name for p in box.iterdir()) == ["a-100", "b-200"]
    assert "first" in world.session("inbox").stdout
    r = world.session("inbox", "--peek")
    assert (r.returncode, r.stdout) == (0, "no new agent reports\n")


def test_count_prints_the_number_of_unread_reports(world, box):
    assert world.session("inbox", "--count").stdout == "0\n"
    (box / "a-100").write_text("first\n")
    (box / "b-200").write_text("second\n")
    (box / ".c-300.tmp").write_text("partial\n")
    r = world.session("inbox", "--count")
    assert (r.returncode, r.stdout, r.stderr) == (0, "2\n", "")
    assert (box / "a-100").exists() and (box / "b-200").exists()


def test_count_works_before_the_inbox_exists(world):
    world.env["AGENT_SESSION_INBOX"] = str(world.tmp / "nowhere")
    assert world.session("inbox", "--count").stdout == "0\n"
    assert not (world.tmp / "nowhere").exists()


@pytest.mark.parametrize("other", [["--wait"], ["--follow"], ["--count"], ["--timeout", "5"], ["--interval", "1"]])
def test_peek_and_count_stand_alone(world, other):
    for flag_ in ("--peek", "--count"):
        if other == [flag_]:
            continue
        r = world.session("inbox", flag_, *other)
        assert r.returncode != 0, (flag_, other)
        assert flag_ in r.stderr


def transcript(path, *entries):
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return str(path)


def said(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def test_hook_skips_a_report_with_no_message(world, tmp_path):
    inbox = tmp_path / "hookbox"
    for payload in ({}, {"last_assistant_message": ""}, {"last_assistant_message": "  \n"}):
        r = hook(world.env, json.dumps(payload), AGENT_SESSION_NAME="a", AGENT_SESSION_INBOX=str(inbox))
        assert r.returncode == 0
    assert not inbox.exists() or not list(inbox.iterdir())


def test_hook_falls_back_to_the_transcripts_last_text(world, tmp_path):
    inbox = tmp_path / "hookbox"
    tool_use = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {}}]}}
    t = transcript(tmp_path / "t.jsonl", said("early words"), {"type": "user", "message": {"content": "go"}},
                   said("Report: tests green, branch ready."), tool_use)
    r = hook(world.env, json.dumps({"transcript_path": t}), AGENT_SESSION_NAME="a", AGENT_SESSION_INBOX=str(inbox))
    assert r.returncode == 0
    (report,) = list(inbox.iterdir())
    text = report.read_text()
    assert "Report: tests green, branch ready." in text and "early words" not in text


def test_hook_skips_when_the_transcript_has_no_text_either(world, tmp_path):
    inbox = tmp_path / "hookbox"
    for t in (transcript(tmp_path / "t.jsonl", {"type": "user", "message": {"content": "go"}}),
              str(tmp_path / "missing.jsonl")):
        hook(world.env, json.dumps({"transcript_path": t}), AGENT_SESSION_NAME="a", AGENT_SESSION_INBOX=str(inbox))
    assert not inbox.exists() or not list(inbox.iterdir())


def test_inbox_usage_text_matches_the_lua_usage():
    """bin/agent-session-inbox prints its own copy of the usage (it runs without Rex); it must stay the Lua's."""
    lua = (BIN.parent / "agent_panel" / "lua" / "agent-session.lua").read_text()
    lua_usage = lua.split("local USAGE = [[\n", 1)[1].split("]]", 1)[0]
    inbox = (BIN / "agent-session-inbox").read_text()
    inbox_usage = inbox.split("cat <<'USAGE'\n", 1)[1].split("\nUSAGE\n", 1)[0] + "\n"
    assert "agent-session inbox [" in lua_usage
    assert inbox_usage == lua_usage


def test_the_block_flavor_is_defined_once():
    """panel.FLAVOR is the one terminal-block flavor every module opens blocks with."""
    lua = BIN.parent / "agent_panel" / "lua"
    defs = [f.name for f in lua.rglob("*.lua") if '"com.superlogical.terminal.shell"' in f.read_text()]
    assert defs == ["panel.lua"]


def test_hook_controller_role_writes_session_id(world, tmp_path):
    f = tmp_path / "state" / "controller-claude-id"
    role = {"AGENT_SESSION_ROLE": "controller", "AGENT_SESSION_CONTROLLER_ID_FILE": str(f)}
    r = hook(world.env, json.dumps({"session_id": "abc-123"}), **role)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    assert f.read_text() == "abc-123\n"
    assert not list(f.parent.glob("*.tmp"))
    f.unlink()

    # A bad id leaves the file absent.
    for bad in ("../x", "", "-x", "a b"):
        assert hook(world.env, json.dumps({"session_id": bad}), **role).returncode == 0
        assert not f.exists(), bad
    assert hook(world.env, "not json", **role).returncode == 0
    assert not f.exists()

    # An agent identity wins: its report is written and the file isn't touched.
    inbox = tmp_path / "hookbox"
    r = hook(world.env, json.dumps({"session_id": "abc-123", "last_assistant_message": "all done"}),
             AGENT_SESSION_NAME="a", AGENT_SESSION_INBOX=str(inbox), **role)
    assert r.returncode == 0
    (report,) = list(inbox.iterdir())
    assert "agent: a" in report.read_text()
    assert not f.exists()


def test_hook_controller_role_skips_a_claude_under_claude(world, tmp_path):
    """A `claude -p` run from inside the controller's Claude inherits the role; with two claude
    processes above the hook it records nothing (the controller's Claude runs straight under Rex)."""
    nest = tmp_path / "nest"
    nest.mkdir()
    fake = nest / "claude"  # bash run by this name, so ps reports it as claude (a copy gets killed)
    fake.symlink_to("/bin/bash")
    f = tmp_path / "controller-claude-id"
    e = {k: v for k, v in world.env.items() if not k.startswith("AGENT_SESSION_")}
    e.update(AGENT_SESSION_ROLE="controller", AGENT_SESSION_CONTROLLER_ID_FILE=str(f))
    inner = f"'{HOOK}'; true"
    r = run([str(fake), "-c", f'"{fake}" -c "{inner}"; true'], None, e, input='{"session_id":"abc-123"}')
    assert r.returncode == 0, r.stderr
    assert not f.exists()


# --- the transcript pin (agent-session-claude in the checkout's git dir) -------------------------

PIN_INPUT = {"session_id": "abc-123", "transcript_path": "/cfg/projects/p/abc-123.jsonl"}
PIN_TEXT = "session_id=abc-123\ntranscript_path=/cfg/projects/p/abc-123.jsonl\n"


def pin_file(checkout):
    return Path(git_in(checkout, "rev-parse", "--absolute-git-dir")) / "agent-session-claude"


def test_hook_pins_the_agents_transcript(world, tmp_path):
    wt, box = managed_worktree(tmp_path)
    r = hook(world.env, json.dumps({**PIN_INPUT, "last_assistant_message": "done"}), CLAUDE_PROJECT_DIR=str(wt))
    assert r.returncode == 0
    assert pin_file(wt).read_text() == PIN_TEXT
    assert len(list(box.iterdir())) == 1  # the report is written as before
    assert not list(pin_file(wt).parent.glob("agent-session-claude.*"))  # no temp file left


def test_hook_pins_with_an_env_identity_too(world, tmp_path):
    wt, _ = managed_worktree(tmp_path)
    r = hook(world.env, json.dumps(PIN_INPUT), CLAUDE_PROJECT_DIR=str(wt), AGENT_SESSION_NAME="a1",
             AGENT_SESSION_INBOX=str(tmp_path / "envbox"))
    assert r.returncode == 0
    assert pin_file(wt).read_text() == PIN_TEXT


def test_hook_pins_even_without_a_message_or_when_standing_down(world, tmp_path):
    wt, box = managed_worktree(tmp_path)
    r = hook(world.env, json.dumps(PIN_INPUT), CLAUDE_PROJECT_DIR=str(wt))
    assert r.returncode == 0 and not box.exists()  # no message, no report
    assert pin_file(wt).read_text() == PIN_TEXT
    pin_file(wt).unlink()
    project_with_hook(wt, '"$CLAUDE_PROJECT_DIR"/bin/agent-stop-hook', "settings.json")
    r = hook(world.env, json.dumps({**PIN_INPUT, "last_assistant_message": "x"}), CLAUDE_PROJECT_DIR=str(wt))
    assert r.returncode == 0 and not box.exists()  # stood down: the project's own copy reports
    assert pin_file(wt).read_text() == PIN_TEXT


def test_hook_pins_the_controllers_transcript_in_the_main_git_dir(world, tmp_path):
    wt, _ = managed_worktree(tmp_path)
    main = tmp_path / "proj"
    f = tmp_path / "state" / "controller-claude-id"
    r = hook(world.env, json.dumps(PIN_INPUT), CLAUDE_PROJECT_DIR=str(main), AGENT_SESSION_ROLE="controller",
             AGENT_SESSION_CONTROLLER_ID_FILE=str(f))
    assert r.returncode == 0
    assert f.read_text() == "abc-123\n"  # as before
    assert pin_file(main).read_text() == PIN_TEXT
    assert not pin_file(wt).exists()


def test_hook_from_another_block_does_not_move_the_pin(world, tmp_path):
    """A second Claude in the worktree's Tests tab has its own REX_BLOCK: it must not take the ship's pin."""
    wt, _ = managed_worktree(tmp_path)
    gitdir = pin_file(wt).parent
    (gitdir / "agent-session-claude-block").write_text("block:claude\n")
    pin_file(wt).write_text("session_id=old\ntranscript_path=/cfg/projects/p/old.jsonl\n")
    r = hook(world.env, json.dumps(PIN_INPUT), CLAUDE_PROJECT_DIR=str(wt), REX_BLOCK="block:other")
    assert r.returncode == 0
    assert pin_file(wt).read_text() == "session_id=old\ntranscript_path=/cfg/projects/p/old.jsonl\n"
    r = hook(world.env, json.dumps(PIN_INPUT), CLAUDE_PROJECT_DIR=str(wt), REX_BLOCK="block:claude")
    assert pin_file(wt).read_text() == PIN_TEXT


@pytest.mark.parametrize("bad", [{"transcript_path": "rel/abc.jsonl"}, {"transcript_path": "/x/abc.txt"},
                                 {"transcript_path": "/x/a\nb.jsonl"}, {"transcript_path": ""},
                                 {"session_id": "../x"}, {"session_id": ""}, {"session_id": "a b"}])
def test_hook_rejects_a_relative_or_odd_transcript_path(world, tmp_path, bad):
    wt, _ = managed_worktree(tmp_path)
    r = hook(world.env, json.dumps({**PIN_INPUT, **bad}), CLAUDE_PROJECT_DIR=str(wt))
    assert r.returncode == 0
    assert not pin_file(wt).exists()


def test_hook_pins_nothing_for_a_claude_under_claude(world, tmp_path):
    """A `claude -p` run from inside an agent's Claude shares its worktree, identity and REX_BLOCK: only the
    claude-ancestors guard tells them apart."""
    wt, _ = managed_worktree(tmp_path)
    nest = tmp_path / "nest"
    nest.mkdir()
    fake = nest / "claude"
    fake.symlink_to("/bin/bash")
    e = {k: v for k, v in world.env.items() if not k.startswith("AGENT_SESSION_")}
    e["CLAUDE_PROJECT_DIR"] = str(wt)
    inner = f"'{HOOK}'; true"
    r = run([str(fake), "-c", f'"{fake}" -c "{inner}"; true'], None, e, input=json.dumps(PIN_INPUT))
    assert r.returncode == 0, r.stderr
    assert not pin_file(wt).exists()
