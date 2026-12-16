"""Phase 0 check: generate a voiceover with Kokoro and time it."""

import time
from pathlib import Path

import httpx
import soundfile as sf
from kokoro_onnx import Kokoro

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models" / "kokoro"
OUT = ROOT / "outputs" / "phase0"
RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"

TEXT = (
    "Tired of coffee that goes cold before you finish it? "
    "Meet the Ember Trail travel mug. "
    "Double-wall steel keeps your drink hot for eight hours, "
    "and the leakproof lid means you can throw it in your bag without thinking twice. "
    "It fits any car cup holder and comes in four colors. "
    "Grab yours today."
)


def fetch(name: str) -> Path:
    path = MODELS / name
    if path.exists():
        return path
    MODELS.mkdir(parents=True, exist_ok=True)
    print(f"downloading {name} ...", flush=True)
    part = path.with_suffix(path.suffix + ".part")
    with httpx.stream("GET", f"{RELEASE}/{name}", follow_redirects=True, timeout=120) as r:
        r.raise_for_status()
        with part.open("wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    part.replace(path)
    return path


def main() -> None:
    model, voices = fetch("kokoro-v1.0.onnx"), fetch("voices-v1.0.bin")
    OUT.mkdir(parents=True, exist_ok=True)

    t0 = time.perf_counter()
    kokoro = Kokoro(str(model), str(voices))
    t1 = time.perf_counter()
    samples, rate = kokoro.create(TEXT, voice="af_heart", speed=1.0, lang="en-us")
    t2 = time.perf_counter()

    out = OUT / "voiceover.wav"
    sf.write(out, samples, rate)
    print(f"model load:   {t1 - t0:6.1f} s")
    print(f"synthesis:    {t2 - t1:6.1f} s for {len(samples) / rate:.1f} s of audio")
    print(f"saved:        {out}")


if __name__ == "__main__":
    main()
