"""The thunderclap generator (scripts/make_thunder.py): a short high crack, a rumble after it, silence at the end."""
import importlib.util
import math
import wave
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("make_thunder", ROOT / "scripts" / "make_thunder.py")
make_thunder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make_thunder)
RATE = make_thunder.RATE


def rms(xs):
    return math.sqrt(sum(x * x for x in xs) / len(xs))


@pytest.fixture(scope="module")
def xs():
    return make_thunder.thunder()


def test_its_length_and_a_silent_end(xs):
    assert len(xs) == int(RATE * make_thunder.SECONDS)
    assert xs[-1] == 0.0  # the fade lands on silence: no click as the player stops


def test_the_crack_is_short_loudest_and_never_clips(xs):
    peak = max(abs(x) for x in xs)
    assert peak < 1.0  # the soft limiter folds the crack's peaks under full scale
    assert max(abs(x) for x in xs[: int(RATE * 0.02)]) == peak  # the crack, not a later swell, peaks
    head, later = rms(xs[: int(RATE * 0.02)]), rms(xs[int(RATE * 0.04): int(RATE * 0.06)])
    assert later < head * 10 ** (-10 / 20)  # gone in tens of milliseconds
    assert rms(xs[int(RATE * 1.0): int(RATE * 1.5)]) > 0.05 * peak  # still rumbling a second in


def test_the_rumble_stays_under_the_limiter_knee(xs):
    assert max(abs(x) for x in xs[int(RATE * 0.3):]) <= make_thunder.RUMBLE < make_thunder.KNEE


def test_the_limiter_leaves_quiet_samples_alone_and_never_reaches_full_scale():
    assert make_thunder.limit(0.5) == 0.5 and make_thunder.limit(-0.75) == -0.75
    assert 0.75 < make_thunder.limit(1.8) < 1.0 and make_thunder.limit(-5.0) == -make_thunder.limit(5.0)


def test_the_committed_asset_is_what_the_generator_writes(tmp_path):
    make_thunder.main(tmp_path / "thunder.wav")
    with wave.open(str(tmp_path / "thunder.wav")) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, RATE)
    assert (tmp_path / "thunder.wav").read_bytes() == (ROOT / "agent_panel" / "assets" / "thunder.wav").read_bytes()
