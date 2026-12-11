"""Outcome tests for the per-repo hooks (.agent-session/setup and teardown in the main checkout): their
env and cwd, the values file they share, streamed setup output, and teardown on done, on rollback and
on a signal. The hooks are small /bin/sh scripts that record what they saw."""
import itertools
import os
import signal
import subprocess
import threading
import time

import pytest

from tests.test_outcomes import SESSION, broken_procps_bin, git, new, real, with_env

OPT_IN_MSG = ("agent-session: this repo has .agent-session hooks; allow them with: "
              "git config --local agent-session.runHooks true\n")
# Records cwd, the AGENT_SESSION_*/PORT_X env, whether .env, the worktree and claude's log exist.
RECORD = ('{{ echo "cwd=$(pwd -P)"; env | grep -E "^(AGENT_SESSION_[A-Z_]*|PORT_X)=";'
          ' [ -f "$AGENT_SESSION_WORKTREE/.env" ] && echo has_env=1 || echo has_env=0;'
          ' [ -d "$AGENT_SESSION_WORKTREE" ] && echo wt_exists=1 || echo wt_exists=0;'
          ' [ -e "{claude_log}" ] && echo claude_ran=1 || echo claude_ran=0;'
          ' echo end; }} >> "{log}"\n')
_MARKS = itertools.count(1)


def new_marker():
    """`sleep 30.<pid><n>`: an argv no other process has, not even a test in another suite or xdist worker running
    now (sleepers() scans every process on the machine, and kill_sleepers() kills what it finds)."""
    return f"sleep 30.{os.getpid()}{next(_MARKS):03d}"


def opt_in(world):
    git(world.repo, "config", "--local", "agent-session.runHooks", "true")


def hook(world, name, body, record=True):
    """Write .agent-session/<name> as a /bin/sh script (recording to <tmp>/<name>.rec first) and make it executable."""
    d = world.repo / ".agent-session"
    d.mkdir(exist_ok=True)
    text = "#!/bin/sh\n"
    if record:
        text += RECORD.format(log=world.tmp / f"{name}.rec", claude_log=world.fakes.dir / "claude.log")
    path = d / name
    path.write_text(text + body)
    path.chmod(0o755)
    return path


def runs(world, name):
    """Each recorded run of a hook, as a dict of what it saw."""
    log = world.tmp / f"{name}.rec"
    if not log.exists():
        return []
    out, cur = [], {}
    for line in log.read_text().splitlines():
        if line == "end":
            out.append(cur)
            cur = {}
        elif "=" in line:
            k, v = line.split("=", 1)
            cur[k] = v
    return out


def sleepers(marker):
    ps = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
    return [int(line.split(None, 1)[0]) for line in ps.splitlines()
            if line.split(None, 1)[1:] == [marker]]


def kill_sleepers(marker):
    for pid in sleepers(marker):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def assert_gone(world, name="a1"):
    assert not world.wt(name).exists()
    assert "proj-worktrees" not in git(world.repo, "worktree", "list")
    assert not git(world.repo, "branch", "--list", f"agent/{name}")
    assert world.sid_of(f"proj-{name}") is None


def test_setup_runs_with_env_in_worktree(world):
    hook(world, "setup", "exit 0\n")
    opt_in(world)
    new(world, "a1")
    (r,) = runs(world, "setup")
    wt = world.wt("a1")
    assert r["cwd"] == real(wt)
    assert r["AGENT_SESSION_NAME"] == "a1"
    assert real(r["AGENT_SESSION_ROOT"]) == real(world.repo)
    assert real(r["AGENT_SESSION_WORKTREE"]) == real(wt)
    assert r["AGENT_SESSION_BRANCH"] == "agent/a1"
    assert r["AGENT_SESSION_MODE"] == "agent"
    assert r["AGENT_SESSION_SERVER"] == "0"
    assert r["AGENT_SESSION_VALUES"].endswith("/agent-session-values")
    assert r["has_env"] == "1"  # after the git-ignored copy
    assert r["claude_ran"] == "0"  # before the session opens
    assert world.fakes.wait_recorded("claude", 1)


def test_setup_values_reach_claude_ready_and_rules(world):
    hook(world, "setup", 'echo PORT_X=3101 >> "$AGENT_SESSION_VALUES"\necho "ready port=3101" >> "$AGENT_SESSION_VALUES"\n')
    (world.repo / ".agent-session" / "agent-rules.md").write_text("- use port {{PORT_X}}\n")
    opt_in(world)
    r = new(world, "a1", "--prompt", "go")
    c = world.fakes.wait_recorded("claude", 1)
    assert c, "fake claude never ran"
    assert c[0]["env"]["PORT_X"] == "3101"
    assert "use port 3101" in c[0]["argv"][-1]
    assert "{{" not in c[0]["argv"][-1]
    lines = r.stdout.rstrip("\n").split("\n")
    sid = world.sid_of("proj-a1")
    assert lines[-6:] == [
        "Ready.",
        f"  worktree:  {world.wt('a1')}",
        "  branch:    agent/a1",
        "  port:      3101",
        f"  rex:       {sid} (proj-a1)",
        "Tear down with: agent-session done a1",
    ]
    assert r.stderr == ""


def test_setup_output_streams_before_it_ends(world):
    hook(world, "setup", "echo hello-setup\nsleep 3\nexit 0\n", record=False)
    opt_in(world)
    p = subprocess.Popen([str(SESSION), "new", "a1"], cwd=world.repo, env=world.env, start_new_session=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    seen = {}
    start = time.monotonic()

    def read():
        for line in p.stdout:
            seen.setdefault(line.rstrip("\n"), time.monotonic() - start)

    t = threading.Thread(target=read)
    t.start()
    try:
        p.wait(timeout=60)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
    end = time.monotonic() - start
    t.join(timeout=10)
    err = p.stderr.read()
    assert p.returncode == 0, err
    assert "== Running .agent-session/setup" in seen, seen
    assert "hello-setup" in seen, seen
    assert seen["== Running .agent-session/setup"] <= seen["hello-setup"]
    assert end - seen["hello-setup"] >= 2, (seen, end)


def test_setup_failure_rolls_back_and_runs_teardown(world):
    hook(world, "setup", "exit 3\n")
    hook(world, "teardown", "exit 0\n")
    opt_in(world)
    r = world.session("new", "a1")
    assert r.returncode == 3, r.stderr
    assert "== Setup failed; rolling back" in r.stderr
    (t,) = runs(world, "teardown")
    assert t["cwd"] == real(world.wt("a1"))
    assert t["AGENT_SESSION_NAME"] == "a1"
    assert_gone(world)


def test_partial_setup_values_reach_teardown(world):
    hook(world, "setup", 'echo PORT_X=3101 >> "$AGENT_SESSION_VALUES"\nexit 3\n')
    hook(world, "teardown", "exit 0\n")
    opt_in(world)
    r = world.session("new", "a1")
    assert r.returncode == 3, r.stderr
    (t,) = runs(world, "teardown")
    assert t["PORT_X"] == "3101"
    assert_gone(world)


def interrupt_setup(world, setup_body, marker, sig=signal.SIGINT):
    """Run `new a1` with this setup, send `sig` (SIGINT unless given) to its process group once setup has
    started, and return (exit code, stdout, stderr, the pids still running `marker` once the launcher has
    exited)."""
    started = world.tmp / "setup-started"
    hook(world, "setup", setup_body.replace("STARTED", str(started)))
    opt_in(world)
    p = subprocess.Popen([str(SESSION), "new", "a1"], cwd=world.repo, env=world.env, start_new_session=True,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 30
        while not started.exists() and p.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert started.exists(), p.communicate(timeout=10)
        assert sleepers(marker), "setup's sleep isn't running"
        time.sleep(0.5)
        os.killpg(p.pid, sig)
        out, err = p.communicate(timeout=30)
        left = sleepers(marker)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
        kill_sleepers(marker)
    return p.returncode, out, err, left


def test_signal_during_setup_runs_teardown(world):
    sleeper = new_marker()
    # Ignores SIGINT (so does its sleep, which inherits that), so only the launcher's TERM ends them.
    # Teardown records whether TERM still ends what it runs, and whether its stdin is /dev/null.
    hook(world, "teardown", 'sh -c \'kill -TERM $$; sleep 1\'; echo "child_term=$?" >> "{}"\n'
                            '[ /dev/fd/0 -ef /dev/null ] && echo stdin_null=1 >> "{}"\nexit 0\n'
                            .format(world.tmp / "teardown.extra", world.tmp / "teardown.extra"))
    rc, out, err, left = interrupt_setup(
        world, f"trap '' INT\necho PORT_X=3101 >> \"$AGENT_SESSION_VALUES\"\ntouch \"STARTED\"\n{sleeper}\nexit 0\n",
        sleeper)
    assert rc == 130, err
    assert left == [], "setup's processes outlived the rollback"
    (t,) = runs(world, "teardown")
    assert t["cwd"] == real(world.wt("a1"))
    assert t["PORT_X"] == "3101"
    assert t["AGENT_SESSION_NAME"] == "a1"
    assert (world.tmp / "teardown.extra").read_text() == "child_term=143\nstdin_null=1\n"
    assert_gone(world)


def test_replayed_teardown_puts_values_after_the_wrapper(world):
    """The launcher's replay builds teardown in hooks.command's order, wrapper first and the saved values
    after it, so a value setup saved beats one the wrapper exports (as on `done`)."""
    sleeper = new_marker()
    d = world.tmp / "portwrapbin"
    d.mkdir()
    wrapper = d / "portwrap"
    wrapper.write_text('#!/bin/sh\nexport PORT_X=wrapper\n[ "$1" = -- ] && shift\nexec "$@"\n')
    wrapper.chmod(0o755)
    world.env["PATH"] = f"{d}:{world.env['PATH']}"
    (world.repo / ".agent-session").mkdir(exist_ok=True)
    (world.repo / ".agent-session" / "config").write_text("LAUNCH_WRAPPER=portwrap --\n")
    hook(world, "teardown", "exit 0\n")
    rc, out, err, left = interrupt_setup(
        world, f"trap '' INT\necho PORT_X=3101 >> \"$AGENT_SESSION_VALUES\"\ntouch \"STARTED\"\n{sleeper}\nexit 0\n",
        sleeper)
    assert rc == 130, err
    (t,) = runs(world, "teardown")
    assert t["PORT_X"] == "3101"
    assert t["AGENT_SESSION_NAME"] == "a1"
    assert_gone(world)


def test_signal_during_setup_kills_a_setup_that_ignores_term(world):
    marker = new_marker()
    hook(world, "teardown", "exit 0\n")
    rc, out, err, left = interrupt_setup(
        world, f"trap '' INT TERM\ntouch \"STARTED\"\n{marker}\nexit 0\n", marker)
    assert rc == 130, err
    assert left == [], "a setup ignoring TERM outlived the rollback"
    assert len(runs(world, "teardown")) == 1
    assert_gone(world)


@pytest.mark.load_sensitive
def test_signal_during_setup_stops_it_without_pgrep_or_pkill(world):
    """The rollback finds setup's processes without pgrep/pkill: Homebrew's procps pgrep on macOS lists a zombie
    as its own child, which once looped the rollback for 100 s (and would have TERMed every process)."""
    sleeper = new_marker()
    calls = broken_procps_bin(world.tmp / "procpsbin")
    world.env["PATH"] = f"{calls.parent}:{world.env['PATH']}"
    hook(world, "teardown", "exit 0\n")
    t0 = time.monotonic()
    rc, out, err, left = interrupt_setup(
        world, f"trap '' INT\ntouch \"STARTED\"\n{sleeper}\nexit 0\n", sleeper)
    assert rc == 130, err
    assert time.monotonic() - t0 < 20
    assert left == [], "setup's processes outlived the rollback"
    assert not calls.exists(), calls.read_text()
    assert len(runs(world, "teardown")) == 1
    assert_gone(world)


def test_signal_during_setup_stops_a_child_that_left_its_group(world):
    """A setup child in a process group of its own (a job-control shell's background job) isn't reached by the
    TERM to setup's group, only by the rollback's walk of setup's descendants."""
    sleeper = new_marker()
    marker = new_marker()
    hook(world, "teardown", "exit 0\n")
    rc, out, err, left = interrupt_setup(
        world, f"trap '' INT\nset -m\n{marker} &\nset +m\ntouch \"STARTED\"\n{sleeper}\nexit 0\n", marker)
    assert rc == 130, err
    assert left == [], "a setup child outside setup's group outlived the rollback"
    assert_gone(world)


def test_hangup_during_setup_rolls_back(world):
    sleeper = new_marker()
    # Closing the terminal that runs `new` sends SIGHUP: the launcher still replays the journal.
    hook(world, "teardown", "exit 0\n")
    rc, out, err, left = interrupt_setup(
        world, f"trap '' INT\ntouch \"STARTED\"\n{sleeper}\nexit 0\n", sleeper, signal.SIGHUP)
    assert rc == 129, err
    assert left == [], "setup's processes outlived the rollback"
    assert len(runs(world, "teardown")) == 1
    assert_gone(world)


def test_new_killed_during_setup_leaves_a_worktree_done_force_removes(world):
    """A `new` killed outright during setup (SIGKILL, a crash: no journal replay) leaves a half-made worktree.
    It is marked from the moment it exists, so `done --force` finishes the job, teardown included."""
    started = world.tmp / "setup-started"
    marker = new_marker()
    hook(world, "setup", f'touch "{started}"\n{marker}\nexit 0\n')
    hook(world, "teardown", "exit 0\n")
    opt_in(world)
    p = subprocess.Popen([str(SESSION), "new", "a1"], cwd=world.repo, env=world.env, start_new_session=True,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 30
        while not started.exists() and p.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert started.exists(), p.communicate(timeout=10)
        # The launcher and `rex do`, then setup's own process group: nothing is left to undo anything.
        setup_pgids = {os.getpgid(pid) for pid in sleepers(marker)}
        os.killpg(p.pid, signal.SIGKILL)
        for g in setup_pgids:
            os.killpg(g, signal.SIGKILL)
        p.communicate(timeout=30)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
        kill_sleepers(marker)
    time.sleep(1)
    assert world.wt("a1").exists()
    assert git(world.repo, "branch", "--list", "agent/a1")
    assert world.sid_of("proj-a1") is None
    assert runs(world, "teardown") == []
    r = world.session("done", "a1", "--force")
    assert r.returncode == 0, r.stderr
    (t,) = runs(world, "teardown")
    assert t["AGENT_SESSION_NAME"] == "a1"
    assert t["cwd"] == real(world.wt("a1"))
    assert_gone(world)


def test_done_runs_teardown_with_saved_values(world):
    hook(world, "setup", 'echo PORT_X=3101 >> "$AGENT_SESSION_VALUES"\n')
    hook(world, "teardown", "exit 0\n")
    opt_in(world)
    new(world, "a1")
    assert runs(world, "teardown") == []
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    (t,) = runs(world, "teardown")
    assert t["PORT_X"] == "3101"
    assert t["wt_exists"] == "1"
    assert t["cwd"] == real(world.wt("a1"))
    assert_gone(world)


def test_done_runs_teardown_after_stopping_the_worktrees_processes(world):
    """A `bin/test` still running in the worktree could recreate what teardown just dropped, so teardown runs
    once `done` has TERMed the worktree's processes: the sleep is gone when the hook looks."""
    pidfile, seen = world.tmp / "sleep.pid", world.tmp / "teardown.saw"
    hook(world, "teardown",
         f'st=$(ps -o stat= -p "$(cat {pidfile})" | tr -d " ")\n'
         f'case "$st" in ""|Z*) echo gone > {seen} ;; *) echo alive > {seen} ;; esac\n', record=False)
    opt_in(world)
    new(world, "a1")
    proc = subprocess.Popen(["sleep", "300"], cwd=world.wt("a1"))
    pidfile.write_text(str(proc.pid))
    reaper = threading.Thread(target=proc.wait)
    reaper.start()
    try:
        r = world.session("done", "a1")
    finally:
        if proc.poll() is None:
            proc.kill()
        reaper.join(10)
    assert r.returncode == 0, r.stderr
    assert proc.returncode == -15
    assert seen.read_text() == "gone\n"
    assert r.stdout.index(f"== Stopped process {proc.pid} (sleep)") < r.stdout.index("== Running .agent-session/teardown")
    assert_gone(world)


def test_teardown_failure_is_not_fatal(world):
    hook(world, "teardown", "exit 1\n")
    opt_in(world)
    new(world, "a1")
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert "agent-session: warning: .agent-session/teardown failed (exit 1)\n" in r.stderr
    assert len(runs(world, "teardown")) == 1
    assert_gone(world)


def test_done_carries_on_when_teardown_cannot_be_built(world):
    """A LAUNCH_WRAPPER whose program is gone from PATH by `done` time: teardown can't even be built. `done`
    warns and still closes the session and removes the worktree."""
    from tests.test_settings import install_wrapper
    install_wrapper(world)
    hook(world, "teardown", "exit 0\n")
    (world.repo / ".agent-session" / "config").write_text("LAUNCH_WRAPPER=mywrap --\n")
    opt_in(world)
    new(world, "a1")
    world.env["PATH"] = world.env["PATH"].replace(str(world.tmp / "wrapbin") + ":", "")
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    assert r.stderr == ("agent-session: warning: .agent-session/teardown failed: "
                        "LAUNCH_WRAPPER program not found: mywrap\n")
    assert runs(world, "teardown") == []
    assert_gone(world)


def test_rollback_carries_on_when_teardown_cannot_be_built(world):
    """Setup removes the LAUNCH_WRAPPER program and fails: the rollback's teardown can't be built. It warns and
    the rollback still removes the worktree and branch."""
    from tests.test_settings import install_wrapper
    wrap, _ = install_wrapper(world)
    hook(world, "setup", f'rm -f "{wrap}"\nexit 3\n')
    hook(world, "teardown", "exit 0\n")
    (world.repo / ".agent-session" / "config").write_text("LAUNCH_WRAPPER=mywrap --\n")
    opt_in(world)
    r = world.session("new", "a1")
    assert r.returncode == 3, r.stderr
    assert ("agent-session: warning: .agent-session/teardown failed: "
            "LAUNCH_WRAPPER program not found: mywrap\n") in r.stderr
    assert runs(world, "teardown") == []
    assert_gone(world)


def test_done_without_opt_in_refuses_and_force_skips_teardown(world):
    hook(world, "teardown", "exit 0\n")
    opt_in(world)
    new(world, "a1")
    git(world.repo, "config", "--local", "--unset", "agent-session.runHooks")
    r = world.session("done", "a1")
    assert r.returncode == 1
    assert r.stderr == OPT_IN_MSG
    assert world.wt("a1").exists()
    r = world.session("done", "a1", "--force")
    assert r.returncode == 0, r.stderr
    assert ("agent-session: warning: skipping .agent-session/teardown "
            "(not allowed: agent-session.runHooks isn't true)\n") in r.stderr
    assert runs(world, "teardown") == []
    assert not world.wt("a1").exists()


def test_ls_values_column(world):
    hook(world, "setup", 'echo PORT_X=3101 >> "$AGENT_SESSION_VALUES"\n')
    (world.repo / ".agent-session" / "config").write_text("LS_VALUES=port:PORT_X\n")
    opt_in(world)
    new(world, "a1")
    r = world.session("ls")
    assert r.returncode == 0, r.stderr
    assert r.stdout == "%-28s %-36s port %-5s rex %s\n" % ("a1", "agent/a1", "3101", "open")


def test_hooks_from_main_checkout_not_worktree(world):
    d = world.repo / ".agent-session"
    git(world.repo, "checkout", "-q", "-b", "old")
    hook(world, "setup", f'echo old >> "{world.tmp / "which.rec"}"\n', record=False)
    git(world.repo, "add", "-f", ".agent-session/setup")
    git(world.repo, "commit", "-qm", "old setup")
    git(world.repo, "checkout", "-q", "trunk")
    assert not (d / "setup").exists()
    hook(world, "setup", f'echo main >> "{world.tmp / "which.rec"}"\n', record=False)
    opt_in(world)
    new(world, "a1", "--branch", "old")
    assert (world.wt("a1") / ".agent-session" / "setup").exists()
    assert (world.tmp / "which.rec").read_text() == "main\n"


@pytest.mark.parametrize("kind", ["not-executable", "symlink"])
def test_unusable_hook_file_warns_and_is_ignored(world, kind):
    d = world.repo / ".agent-session"
    d.mkdir()
    target = world.tmp / "real-setup"
    target.write_text(f'#!/bin/sh\ntouch "{world.tmp / "ran"}"\n')
    if kind == "symlink":
        target.chmod(0o755)
        (d / "setup").symlink_to(target)
    else:
        target.rename(d / "setup")
        (d / "setup").chmod(0o644)
    r = new(world, "a1")
    assert ("agent-session: warning: .agent-session/setup isn't an executable regular file; "
            "ignoring it\n") in r.stderr
    assert r.stderr.count("isn't an executable regular file") == 1
    assert "Running .agent-session/setup" not in r.stdout
    assert not (world.tmp / "ran").exists()


def test_hooks_run_through_launch_wrapper(world):
    from tests.test_settings import install_wrapper, wrapped
    wrap, log = install_wrapper(world)
    hook(world, "setup", 'echo PORT_X=3101 >> "$AGENT_SESSION_VALUES"\n')
    hook(world, "teardown", "exit 0\n")
    (world.repo / ".agent-session" / "config").write_text("LAUNCH_WRAPPER=mywrap --\n")
    opt_in(world)
    new(world, "a1")
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    hooks_run = [run[-1] for run in wrapped(log, 4) if run[-1].startswith(str(world.repo / ".agent-session"))]
    assert hooks_run == [str(world.repo / ".agent-session" / "setup"), str(world.repo / ".agent-session" / "teardown")]
    (t,) = runs(world, "teardown")
    assert t["PORT_X"] == "3101"


# ---- new --server: the Server tab, the launch record ---------------------------------------------

def wait_runs(world, name, count=1, timeout=5):
    deadline = time.monotonic() + timeout
    while True:
        rs = runs(world, name)
        if len(rs) >= count or time.monotonic() > deadline:
            return rs
        time.sleep(0.1)


@pytest.mark.parametrize("line,tabs", [("", ["Agent", "Tests", "Server"]), ("TESTS_TAB=0\n", ["Agent", "Server"])],
                         ids=["default", "no-tests-tab"])
def test_server_tab_runs_server_hook(world, line, tabs):
    hook(world, "setup", 'echo PORT_X=3101 >> "$AGENT_SESSION_VALUES"\n')
    hook(world, "server", "exit 0\n")
    (world.repo / ".agent-session" / "config").write_text(line)
    opt_in(world)
    new(world, "a1", "--server")
    (r,) = wait_runs(world, "server")
    assert r["cwd"] == real(world.wt("a1"))
    assert r["AGENT_SESSION_SERVER"] == "1"
    assert r["AGENT_SESSION_NAME"] == "a1"
    assert r["PORT_X"] == "3101"
    sid = world.sid_of("proj-a1")
    assert [w["label"] for w in world.server.windows(sid)] == tabs
    time.sleep(1)  # the hook has exited; its tab stays open
    assert len(world.server.windows(sid)) == len(tabs)


def test_server_without_hook_is_usage_error(world):
    hook(world, "setup", "exit 0\n")
    opt_in(world)
    r = world.session("new", "a1", "--server")
    assert r.returncode == 1
    assert r.stdout.startswith("agent-session new <name>")
    assert runs(world, "setup") == []
    assert_gone(world)


def test_setup_sees_server_flag(world):
    hook(world, "setup", "exit 0\n")
    hook(world, "server", "exit 0\n")
    opt_in(world)
    new(world, "a1", "--server")
    (r,) = runs(world, "setup")
    assert r["AGENT_SESSION_SERVER"] == "1"


def test_done_teardown_sees_launch_server_flag(world):
    hook(world, "setup", "exit 0\n")
    hook(world, "server", "exit 0\n")
    hook(world, "teardown", "exit 0\n")
    opt_in(world)
    new(world, "a1", "--server")
    r = world.session("done", "a1")
    assert r.returncode == 0, r.stderr
    (t,) = runs(world, "teardown")
    assert t["AGENT_SESSION_SERVER"] == "1"
    assert t["AGENT_SESSION_MODE"] == "agent"


def test_tests_tab_gets_setup_values(world):
    hook(world, "setup", 'echo PORT_X=3101 >> "$AGENT_SESSION_VALUES"\n')
    opt_in(world)
    shell = world.fakes.dir / "shell"
    shell.write_text('#!/bin/sh\necho "PORT_X=$PORT_X" >> "%s"\n' % (world.tmp / "shell.env"))
    shell.chmod(0o755)
    r = with_env(world, {"SHELL": str(shell)}, SESSION, "new", "a1")
    assert r.returncode == 0, r.stderr
    deadline = time.monotonic() + 5
    while not (world.tmp / "shell.env").exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert (world.tmp / "shell.env").read_text() == "PORT_X=3101\n"
