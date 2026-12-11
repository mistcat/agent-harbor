"""Synthesize the blocked-ship thunderclap into agent_panel/assets/thunder.wav, stdlib only.
Run: python3 scripts/make_thunder.py [OUT.wav]   (OUT.wav instead of the asset, to compare a change by ear)

A crack, then a low rumble. The crack is a short tear of noise high-passed well above the rumble, up in half a
millisecond and gone in tens of milliseconds, pushed half again louder through a soft limiter so nothing clips. The
rumble rolls: low-passed noise under a handful of swells that come later and softer, fading to silence by the end.
It keeps a band around 220 Hz as well as its deep body, so a laptop speaker still carries it.

The settings below are the candidate picked by ear ("h50", from a round of candidates).
"""
import math
import random
import struct
import sys
import wave
from pathlib import Path

RATE = 22050
ASSETS = Path(__file__).resolve().parent.parent / "agent_panel" / "assets"

SECONDS = 3.6
SEED = 5
TEAR_HZ = 4500  # the crack's high-pass: far above the rumble
TEAR_TAU = 0.012  # the crack's decay, in seconds
CRACK_GAIN = 1.5  # the crack against a rumble weighted RUMBLE, both first scaled to a peak of 1
KNEE = 0.75  # the soft limiter leaves anything below this alone; the rumble (at most RUMBLE) never reaches it
RUMBLE = 0.6
BODY_HZ, BAND_HZ, BAND = 60, 220, 0.45  # the rumble's deep body and its upper band (the band's weight)
SWELLS = [(0.06, 0.08, 0.30, 0.7), (0.35, 0.20, 0.60, 1.0), (1.20, 0.25, 0.70, 0.6), (2.10, 0.30, 0.60, 0.30)]
# (start, rise, fall, weight) in seconds: each swell of the rumble comes up, then rolls away
SKIPPED_DRAWS = 14  # the seed's draws the earlier candidates spent on crackles: skipped, so the rumble is as heard
FADE_S = 0.3  # end on silence, never a click


def normalized(xs: list[float]) -> list[float]:
    peak = max(abs(x) for x in xs) or 1.0
    return [x / peak for x in xs]


def lowpass(xs: list[float], hz: float, passes: int) -> list[float]:
    """A one-pole low-pass run `passes` times (a steeper slope), each pass scaled back to a peak of 1."""
    a = 1 - math.exp(-2 * math.pi * hz / RATE)
    for _ in range(passes):
        y, out = 0.0, []
        for x in xs:
            y += a * (x - y)
            out.append(y)
        xs = normalized(out)
    return xs


def highpass(xs: list[float], hz: float, passes: int) -> list[float]:
    """The input minus a one-pole low-pass of it, `passes` times over (a steeper slope), unscaled."""
    a = 1 - math.exp(-2 * math.pi * hz / RATE)
    for _ in range(passes):
        y, out = 0.0, []
        for x in xs:
            y += a * (x - y)
            out.append(x - y)
        xs = out
    return xs


def swell(t: float, start: float, rise: float, fall: float) -> float:
    """0 before `start`, up to 1 over `rise` seconds, then an exponential fall."""
    if t < start:
        return 0.0
    if t < start + rise:
        return math.sin(0.5 * math.pi * (t - start) / rise)
    return math.exp(-(t - start - rise) / fall)


def limit(x: float) -> float:
    """Untouched below KNEE; above it, a tanh curve that bends smoothly toward a ceiling of 1 and never reaches it."""
    if abs(x) <= KNEE:
        return x
    return math.copysign(KNEE + (1 - KNEE) * math.tanh((abs(x) - KNEE) / (1 - KNEE)), x)


def thunder() -> list[float]:
    rng = random.Random(SEED)
    n = int(RATE * SECONDS)
    white = [rng.uniform(-1, 1) for _ in range(n)]
    for _ in range(SKIPPED_DRAWS):
        rng.random()
    rumble_noise = [rng.uniform(-1, 1) for _ in range(n)]
    hiss = highpass(white, TEAR_HZ, passes=3)
    body = lowpass(rumble_noise, BODY_HZ, passes=3)
    band = lowpass(rumble_noise, BAND_HZ, passes=2)
    crack, roll = [], []
    for i in range(n):
        t = i / RATE
        crack.append(hiss[i] * min(1.0, t / 0.0005) * math.exp(-t / TEAR_TAU))
        roll.append((body[i] + BAND * band[i]) * sum(w * swell(t, s, r, f) for s, r, f, w in SWELLS))
    out = [limit(CRACK_GAIN * c + RUMBLE * r) for c, r in zip(normalized(crack), normalized(roll))]
    fade = int(RATE * FADE_S)
    for i in range(fade):
        out[n - fade + i] *= 1 - (i + 1) / fade
    return out


def write(path: Path, samples: list[float]) -> None:
    peak = max(abs(s) for s in samples)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(s / peak * 30000)) for s in samples))


def main(out: Path = ASSETS / "thunder.wav") -> None:
    write(out, thunder())


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ASSETS / "thunder.wav")
