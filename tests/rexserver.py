"""A private, throwaway Rex server for outcome tests, plus recording fake `claude`/`agent-panel`.

Rex panes do not inherit the caller's environment, so each fake has its log path baked into its
body and is meant to be launched by absolute path (with env passed as `env K=V <fake>`).
"""
import glob
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
from tests.helpers import WAIT_S

_HELPER = "Contents/Helpers/Rex Server.rex/Contents/MacOS/rex"
_RECORD_ENV = ("AGENT_SESSION_NAME", "AGENT_SESSION_INBOX", "CLAUDE_CONFIG_DIR", "TEST_MARKER", "REX_BLOCK",
               "PORT_X", "AGENT_SESSION_SERVER", "AGENT_SESSION_ROLE", "AGENT_SESSION_CONTROLLER_ID_FILE")


def find_rex():
    """The real rex binary (never PATH: it may hold the test shim or a user wrapper)."""
    env = os.environ.get("AGENT_HARBOR_REX")
    if env and os.access(env, os.X_OK):
        return Path(env)
    home = os.path.expanduser("~")
    for pattern in (f"/Applications/Rex*.app/{_HELPER}", f"{home}/Applications/Rex*.app/{_HELPER}"):
        for cand in sorted(glob.glob(pattern)):
            if os.access(cand, os.X_OK):
                return Path(cand)
    return None


def server_env(environ=None) -> dict:
    """The private server's environment: the caller's, less any AGENT_SESSION_* variable. Rex panes inherit the
    server's environment, so a suite run from an agent's own pane would otherwise give every fake that agent's
    identity (a controller's fake Claude would report as the agent)."""
    environ = os.environ if environ is None else environ
    return {k: v for k, v in environ.items() if not k.startswith("AGENT_SESSION_")}


def _json(proc):
    try:
        return json.loads(proc.stdout)
    except ValueError:
        return {}


def _items(data, key):
    return data.get(key, []) if isinstance(data, dict) else data


def real_server_sessions():
    """Sessions of the user's real Rex, or None if it is not running. Never autostarts it."""
    rex = find_rex()
    if rex is None:
        return None
    p = subprocess.run([str(rex), "--autostart=false", "ls", "--json"],
                       capture_output=True, text=True, timeout=15)
    if p.returncode != 0:
        return None
    return _items(_json(p), "sessions")


# Label prefixes the outcome tests' sessions use (repo dirs proj, plain, "my proj"; config PREFIXes zz-, qq-).
TEST_LABEL_PREFIXES = ("proj-", "zz-", "qq-", "plain-", "my proj-")


def leaked_sessions(before, after, labels):
    """Sessions in `after` (the real server's, at teardown) that were not in `before` (at startup) and
    look like a test's: a label with a test prefix, or one some test used on the private server."""
    if before is None or after is None:
        return []
    old = {s.get("session_id") for s in before}
    return [s for s in after if s.get("session_id") not in old
            and (s.get("label") in labels or str(s.get("label", "")).startswith(TEST_LABEL_PREFIXES))]


class RexServer:
    def __init__(self, rex, root, proc):
        self.real, self.root, self.proc = rex, Path(root), proc
        self.sock = str(self.root / "s")
        self.bin = self.root / "bin"
        self.labels = set()  # every session label seen on the private server (for the tripwire)

    def rex(self, *args, timeout=20):
        return subprocess.run([str(self.real), "-S", self.sock, "--autostart=false", *map(str, args)],
                              capture_output=True, text=True, timeout=timeout)

    def sessions(self):
        found = _items(_json(self.rex("ls", "--json")), "sessions")
        self.labels.update(s["label"] for s in found if s.get("label"))
        return found

    def windows(self, session_id):
        return _items(_json(self.rex("window", "ls", "-s", session_id, "--json")), "windows")

    def view(self, session_id):
        return _json(self.rex("do", "-s", session_id, "-e", "return rex.session.view{}"))

    def kill_all(self):
        for s in self.sessions():
            sid = s.get("session_id") or s.get("id")
            if sid:
                self.rex("kill", sid)

    def stop(self):
        try:
            self.rex("server", "stop", timeout=10)
        except subprocess.TimeoutExpired:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.proc.wait()
        shutil.rmtree(self.root, ignore_errors=True)


@pytest.fixture(scope="session")
def rex_server():
    real = find_rex()
    if real is None:
        pytest.skip("Rex binary not found (set AGENT_HARBOR_REX)")
    real_before = real_server_sessions()
    root = tempfile.mkdtemp(prefix="rx.", dir="/tmp")
    (Path(root) / "init.lua").write_text("")
    (Path(root) / "bin").mkdir()
    sock = str(Path(root) / "s")
    log = open(Path(root) / "server.log", "w")
    proc = subprocess.Popen(
        [str(real), "server", "run", "--listen", sock, "--state-dir", str(Path(root) / "state"),
         "--restore=false", "--config", str(Path(root) / "init.lua")],
        stdout=log, stderr=subprocess.STDOUT, start_new_session=True, env=server_env())
    server = RexServer(real, root, proc)
    shim = server.bin / "rex"
    shim.write_text(f'#!/bin/sh\nexec "{real}" -S "{sock}" --autostart=false "$@"\n')
    shim.chmod(0o755)
    try:
        deadline = time.monotonic() + WAIT_S
        while not os.path.exists(sock):
            if time.monotonic() > deadline or proc.poll() is not None:
                raise RuntimeError(f"private Rex server did not come up: {(Path(root) / 'server.log').read_text()}")
            time.sleep(0.05)
        deadline = time.monotonic() + WAIT_S
        while server.rex("ls", "--json").returncode != 0:
            if time.monotonic() > deadline:
                raise RuntimeError("private Rex server not answering")
            time.sleep(0.1)
        yield server
    finally:
        server.stop()
        log.close()
    # Tripwire: a test that bypassed the shim would have made its sessions on the user's real server.
    leaked = leaked_sessions(real_before, real_server_sessions(), server.labels)
    if leaked:
        pytest.fail(f"tests created sessions on the REAL Rex server: {leaked}", pytrace=False)


FAKE_BODY = '''#!{python}
import json, os, sys
env = {{k: os.environ[k] for k in {keys!r} if k in os.environ}}
with open({log!r}, "a") as f:
    f.write(json.dumps({{"argv": sys.argv, "env": env, "cwd": os.getcwd()}}) + "\\n")
print("FAKE-AGENT-MARKER {name}", flush=True)
os.execv("/bin/sleep", ["sleep", "600"])
'''


# The default `gh` on every test PATH: it records its argv (one JSON list per line in gh.log) and refuses, so no
# test can reach the real GitHub. tests/fakegh.py replaces it with one that answers.
GH_BODY = '''#!{python}
import json, sys
with open({log!r}, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
sys.stderr.write("fake gh: unexpected call\\n")
sys.exit(97)
'''


SHELL_BODY = '''#!/bin/sh
pwd >> {log!r}
'''


class Fakes:
    def __init__(self, directory):
        self.dir = Path(directory)

    def recorded(self, name):
        log = self.dir / f"{name}.log"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines() if line.strip()]

    def shell_cwds(self, count=1, timeout=WAIT_S):
        """The cwd of each run of the fake $SHELL, waiting up to `timeout` for `count` of them."""
        log = self.dir / "shell.log"
        deadline = time.monotonic() + timeout
        while True:
            cwds = log.read_text().splitlines() if log.exists() else []
            if len(cwds) >= count or time.monotonic() > deadline:
                return cwds
            time.sleep(0.1)

    def wait_recorded(self, name, count=1, timeout=WAIT_S):
        deadline = time.monotonic() + timeout
        while True:
            rec = self.recorded(name)
            if len(rec) >= count or time.monotonic() > deadline:
                return rec
            time.sleep(0.1)


@pytest.fixture
def fakes(tmp_path):
    d = tmp_path / "fakes"
    d.mkdir()
    for name in ("claude", "agent-panel"):
        script = d / name
        script.write_text(FAKE_BODY.format(python=sys.executable, keys=_RECORD_ENV, name=name, log=str(d / f"{name}.log")))
        script.chmod(0o755)
    gh = d / "gh"
    gh.write_text(GH_BODY.format(python=sys.executable, log=str(d / "gh.log")))
    gh.chmod(0o755)
    shell = d / "shell"  # a $SHELL that records its cwd (one line per run) and exits
    shell.write_text(SHELL_BODY.format(log=str(d / "shell.log")))
    shell.chmod(0o755)
    return Fakes(d)

