"""The thunderclap generator (scripts/make_thunder.py): a crack first, a rumble after it, silence at the end."""
import importlib.util
import math
import wave
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "make_thunder.py"
spec = importlib.util.spec_from_file_location("make_thunder", SCRIPT)
make_thunder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make_thunder)
RATE = make_thunder.RATE


def rms(xs):
    return math.sqrt(sum(x * x for x in xs) / len(xs))


@pytest.fixture(scope="module")
def rendered():
    return {name: make_thunder.thunder(v) for name, v in make_thunder.VARIANTS.items()}


def test_each_variant_has_its_length_and_ends_silent(rendered):
    for name, xs in rendered.items():
        assert len(xs) == int(RATE * make_thunder.VARIANTS[name]["seconds"])
        assert xs[-1] == 0.0  # the fade lands on silence: no click as the player stops


def test_the_crack_is_the_loudest_moment_and_the_rumble_rolls_on(rendered):
    for name, xs in rendered.items():
        peak = max(abs(x) for x in xs)
        assert max(abs(x) for x in xs[: int(RATE * 0.3)]) == peak, name  # the crack, not a later swell, peaks
        assert rms(xs[int(RATE * 1.0): int(RATE * 1.5)]) > 0.05 * peak, name  # still rumbling a second in


def test_same_seed_same_sound(rendered):
    assert make_thunder.thunder(make_thunder.VARIANTS["a"]) == rendered["a"]


def test_candidates_write_one_wav_each(tmp_path):
    make_thunder.main(["--candidates", str(tmp_path)])
    for name, v in make_thunder.VARIANTS.items():
        with wave.open(str(tmp_path / f"thunder-{name}.wav")) as w:
            assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, RATE)
            assert w.getnframes() == int(RATE * v["seconds"])


def test_a_snap_is_one_short_crack(rendered):
    """d, e and f strike once: loud for the first 20 ms, at least 10 dB down by 80-100 ms, under the rumble."""
    snaps = [name for name, v in make_thunder.VARIANTS.items() if "snap_hz" in v]
    assert snaps == ["d", "e", "f"]
    for name in snaps:
        xs = rendered[name]
        head, later = rms(xs[: int(RATE * 0.02)]), rms(xs[int(RATE * 0.08): int(RATE * 0.10)])
        assert later < head * 10 ** (-10 / 20), name


def test_a_tear_is_short_and_high(rendered):
    """g, h, i, h50 and h80 tear once on b's rumble: at least 10 dB down by 40-60 ms, and b's rumble untouched."""
    tears = [name for name, v in make_thunder.VARIANTS.items() if "tear_hz" in v]
    assert tears == ["g", "h", "i", "h50", "h80"]
    for name in tears:
        xs = rendered[name]
        head, later = rms(xs[: int(RATE * 0.02)]), rms(xs[int(RATE * 0.04): int(RATE * 0.06)])
        assert later < head * 10 ** (-10 / 20), name
        assert make_thunder.VARIANTS[name]["tear_hz"] >= 2000, name  # well above the rumble's 60 and 220 Hz
        after = int(RATE * 0.6)  # past every crack: what's left is the rumble, b's sample for sample
        assert max(abs(x - y) for x, y in zip(xs[after:], rendered["b"][after:])) < 1e-4, name


@pytest.mark.parametrize("name, gain", [("h50", 1.5), ("h80", 1.8)])
def test_a_louder_crack_is_limited_and_leaves_h_rumble_alone(rendered, name, gain):
    xs, h = rendered[name], rendered["h"]
    assert make_thunder.VARIANTS[name]["crack_gain"] == gain
    assert max(abs(x) for x in xs) < 1.0  # the limiter folds the crack's peaks under full scale: nothing clips
    assert rms(xs[: int(RATE * 0.02)]) > rms(h[: int(RATE * 0.02)]) * 10 ** (2.5 / 20)  # the crack is louder
    after = int(RATE * 0.6)
    assert xs[after:] == h[after:]  # the rumble sits under the knee: h's own, sample for sample


def test_the_limiter_leaves_quiet_samples_alone_and_never_reaches_full_scale():
    assert make_thunder.limit(0.5) == 0.5 and make_thunder.limit(-0.75) == -0.75
    assert 0.75 < make_thunder.limit(1.8) < 1.0 and make_thunder.limit(-5.0) == -make_thunder.limit(5.0)
