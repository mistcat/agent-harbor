"""Synthesize the blocked-ship thunderclap, stdlib only. Run: python3 scripts/make_thunder.py

A crack, then a low rumble. The crack is bright noise with crackling re-strikes in the first
candidates (a-c), one pitched snap in d-f, and a short high-passed tear of noise in g-i. The rumble rolls: low-passed
noise under a handful of swells that come later and softer, fading to silence by the end. The rumble keeps a
band around 100-300 Hz as well as its deep body, so a laptop speaker still carries it.

  python3 scripts/make_thunder.py                  # writes agent_panel/assets/thunder.wav (the chosen variant)
  python3 scripts/make_thunder.py --candidates DIR # writes DIR/thunder-<name>.wav for every variant
"""
import argparse
import math
import random
import struct
import wave
from pathlib import Path

RATE = 22050
ASSETS = Path(__file__).resolve().parent.parent / "agent_panel" / "assets"

# Each variant: total length; the crack (its decay, and how many crackles follow it over how long); the rumble (its
# weight under the crack, its low-pass in Hz for the body and the upper band, and its swells as (start, rise, fall,
# weight)).
VARIANTS = {
    "a": dict(seconds=2.6, seed=3, crack_tau=0.018, rumble=0.55, crackles=5, crackle_span=0.12,
              body_hz=70, band_hz=260, band=0.55,
              swells=[(0.02, 0.04, 0.35, 1.0), (0.45, 0.10, 0.45, 0.55), (1.10, 0.15, 0.55, 0.30)]),
    "b": dict(seconds=3.6, seed=5, crack_tau=0.025, rumble=0.6, crackles=7, crackle_span=0.18,
              body_hz=60, band_hz=220, band=0.45,
              swells=[(0.06, 0.08, 0.30, 0.7), (0.35, 0.20, 0.60, 1.0), (1.20, 0.25, 0.70, 0.6),
                      (2.10, 0.30, 0.60, 0.30)]),
    "c": dict(seconds=4.4, seed=9, crack_tau=0.035, rumble=0.7, crackles=4, crackle_span=0.25,
              body_hz=45, band_hz=180, band=0.35,
              swells=[(0.10, 0.15, 0.50, 0.8), (0.60, 0.30, 0.80, 1.0), (1.60, 0.35, 0.90, 0.7),
                      (2.70, 0.40, 0.80, 0.35)]),
}
# One snap instead of the crackles (Nate: "more of a crack vs a static electric sound"): a click of noise lasting
# `click_tau` plus a whip tone falling from `snap_hz` to a tenth of it, gone over `snap_tau`. d and e keep b's and c's
# rumbles (same seeds, same noise); f is a bigger, lower snap on b's rumble.
SNAP = dict(click_tau=0.003, snap_hz=1800, snap_tau=0.022)
VARIANTS["d"] = {**VARIANTS["b"], **SNAP}
VARIANTS["e"] = {**VARIANTS["c"], **SNAP}
VARIANTS["f"] = {**VARIANTS["b"], **SNAP, "click_tau": 0.005, "snap_hz": 900, "snap_tau": 0.04}
# A tear instead (Nate, after d-f: "the original thunder was better ... the crack should be like higher pitch"): no
# tone, just noise high-passed at `tear_hz` (well above the rumble), a fast attack and a `tear_tau` decay, plus a
# couple of fixed tiny ticks as (start, weight, decay). g, h and i all sit on b's rumble (same seed, same noise).
VARIANTS["g"] = {**VARIANTS["b"], "tear_hz": 2500, "tear_tau": 0.015, "ticks": []}
VARIANTS["h"] = {**VARIANTS["g"], "tear_hz": 4500, "tear_tau": 0.012}
VARIANTS["i"] = {**VARIANTS["g"], "tear_tau": 0.03, "ticks": [(0.07, 0.35, 0.008), (0.12, 0.2, 0.006)]}
# Nate picked h and asked for its crack louder by half and by four fifths. The crack already peaks at full scale, so
# a louder crack goes through a soft limiter instead (see `limit`): the rumble, which peaks at 0.6, stays below its
# knee and so keeps h's level, and the crack's peaks fold under the ceiling while its body gets louder.
VARIANTS["h50"] = {**VARIANTS["h"], "crack_gain": 1.5}
VARIANTS["h80"] = {**VARIANTS["h"], "crack_gain": 1.8}
KNEE = 0.75  # the soft limiter leaves anything below this alone
CHOSEN = "b"  # what main() writes to assets; set by ear from the candidates


def lowpass(xs: list[float], hz: float, passes: int = 2) -> list[float]:
    """A one-pole low-pass run `passes` times (a steeper slope), each pass scaled back to the input's peak."""
    a = 1 - math.exp(-2 * math.pi * hz / RATE)
    for _ in range(passes):
        y, out = 0.0, []
        for x in xs:
            y += a * (x - y)
            out.append(y)
        xs = normalized(out)
    return xs


def normalized(xs: list[float]) -> list[float]:
    peak = max(abs(x) for x in xs) or 1.0
    return [x / peak for x in xs]


def swell(t: float, start: float, rise: float, fall: float) -> float:
    """0 before `start`, up to 1 over `rise` seconds, then an exponential fall."""
    if t < start:
        return 0.0
    if t < start + rise:
        return math.sin(0.5 * math.pi * (t - start) / rise)
    return math.exp(-(t - start - rise) / fall)


def snap(t: float, white: float, v: dict) -> float:
    """One whip-crack at t=0: a click of noise and a tone sweeping down fast, both through a soft clip for bite."""
    if t > 8 * v["snap_tau"]:
        return 0.0
    hi = v["snap_hz"]
    # The phase of a tone falling from hi to hi/10 with a 6 ms time constant, integrated in closed form.
    phase = 2 * math.pi * (hi / 10 * t + 0.9 * hi * 0.006 * (1 - math.exp(-t / 0.006)))
    attack = min(1.0, t / 0.0005)  # half a millisecond up: sharp, without a DC step
    x = attack * (white * math.exp(-t / v["click_tau"]) + math.sin(phase) * math.exp(-t / v["snap_tau"]))
    return math.tanh(2.5 * x)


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


def tear(t: float, hiss: float, v: dict) -> float:
    """A close strike's tearing crack: bright noise up in half a millisecond, gone over `tear_tau`, plus ticks."""
    env = min(1.0, t / 0.0005) * math.exp(-t / v["tear_tau"])
    env += sum(w * math.exp(-(t - s) / d) for s, w, d in v["ticks"] if t >= s)
    return hiss * env


def limit(x: float) -> float:
    """Untouched below KNEE; above it, a tanh curve that bends smoothly toward a ceiling of 1 and never reaches it."""
    if abs(x) <= KNEE:
        return x
    return math.copysign(KNEE + (1 - KNEE) * math.tanh((abs(x) - KNEE) / (1 - KNEE)), x)


def thunder(v: dict) -> list[float]:
    rng = random.Random(v["seed"])
    n = int(RATE * v["seconds"])
    white = [rng.uniform(-1, 1) for _ in range(n)]
    # The crack: the noise minus its own low end (bright), decaying in tens of milliseconds, plus short crackles,
    # each a smaller re-strike at a random moment inside the crack's span.
    bright = [w - lo for w, lo in zip(white, lowpass(white, 900, passes=1))]
    strikes = [(0.0, 1.0)] + [(rng.uniform(0.01, v["crackle_span"]), rng.uniform(0.2, 0.6))
                              for _ in range(v["crackles"])]
    hiss = highpass(white, v["tear_hz"], passes=3) if "tear_hz" in v else white
    rumble_noise = [rng.uniform(-1, 1) for _ in range(n)]
    body = lowpass(rumble_noise, v["body_hz"], passes=3)
    band = lowpass(rumble_noise, v["band_hz"], passes=2)
    crack, roll = [], []
    for i in range(n):
        t = i / RATE
        crack.append(snap(t, bright[i], v) if "snap_hz" in v else tear(t, hiss[i], v) if "tear_hz" in v else
                     bright[i] * sum(w * math.exp(-(t - s) / v["crack_tau"]) for s, w in strikes if t >= s))
        roll.append((body[i] + v["band"] * band[i]) * sum(w * swell(t, s, r, f) for s, r, f, w in v["swells"]))
    # Each part to a peak of 1, then mixed: the crack is the loudest moment and the rumble sits under it.
    gain = v.get("crack_gain", 1.0)
    out = [c * gain + v["rumble"] * r for c, r in zip(normalized(crack), normalized(roll))]
    if gain > 1:
        out = [limit(x) for x in out]
    fade = int(RATE * 0.3)  # end on silence, never a click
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


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--candidates", type=Path, help="write every variant here as thunder-<name>.wav instead")
    args = p.parse_args(argv)
    if args.candidates:
        for name, v in VARIANTS.items():
            write(args.candidates / f"thunder-{name}.wav", thunder(v))
    else:
        write(ASSETS / "thunder.wav", thunder(VARIANTS[CHOSEN]))


if __name__ == "__main__":
    main()
