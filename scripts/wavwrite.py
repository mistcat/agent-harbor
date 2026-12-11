"""The one WAV writer the panel's sound generators share (make_cannon.py, make_thunder.py): mono, 16-bit, RATE Hz,
each sound scaled so its peak sits at PEAK, a little under full scale."""
import struct
import wave
from pathlib import Path

RATE = 22050
PEAK = 30000
ASSETS = Path(__file__).resolve().parent.parent / "agent_panel" / "assets"


def write(path: Path, samples: list[float]) -> None:
    peak = max(abs(s) for s in samples)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(s / peak * PEAK)) for s in samples))
