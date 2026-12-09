"""agent-session, the launcher, as the panel runs it: finding the one from the same install, and running it with a
bound that stops its whole process group on a timeout."""
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path


def run_bounded(argv, *, timeout, **kw) -> subprocess.CompletedProcess:
    """subprocess.run, except that a timeout stops the launcher's whole process group with SIGTERM first, so
    `rex do` under it ends too and the launcher's own cleanup runs; SIGKILL only if that doesn't do it."""
    with subprocess.Popen(argv, stdout=subprocess.PIPE, text=True, start_new_session=True, **kw) as p:
        try:
            out, _ = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            for sig, wait in ((signal.SIGTERM, 1.0), (signal.SIGKILL, None)):
                try:
                    os.killpg(p.pid, sig)
                except OSError:
                    pass
                try:
                    p.communicate(timeout=wait)
                    break
                except subprocess.TimeoutExpired:
                    continue
            raise
        return subprocess.CompletedProcess(argv, p.returncode, out, None)


def find_agent_session() -> str | None:
    """agent-session from the same install as this panel: beside the running agent-panel script or its Python first
    (a panel and a launcher from two installs would disagree about `__ships`), else on PATH."""
    for d in (Path(sys.argv[0]).parent, Path(sys.argv[0]).resolve().parent, Path(sys.executable).parent):
        f = d / "agent-session"
        if f.is_file() and os.access(f, os.X_OK):
            return str(f)
    return shutil.which("agent-session")
