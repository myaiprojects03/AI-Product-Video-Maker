"""Phase 0 check: get word-level timestamps from faster-whisper and time it.

Run check_tts.py first.
"""

import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models" / "whisper"
os.environ.setdefault("HF_HOME", str(MODELS / "hf"))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from faster_whisper import WhisperModel  # noqa: E402  (must come after HF_HOME is set)

AUDIO = ROOT / "outputs" / "phase0" / "voiceover.wav"


def main() -> None:
    for size in ("base.en", "small.en"):
        model = WhisperModel(size, device="cpu", compute_type="int8", download_root=str(MODELS))
        t0 = time.perf_counter()
        segments, _ = model.transcribe(str(AUDIO), word_timestamps=True)
        words = [w for s in segments for w in s.words]
        took = time.perf_counter() - t0

        print(f"\n{size}: {took:.1f} s, {len(words)} words")
        print("  text:  " + "".join(w.word for w in words).strip())
        for w in words[:6]:
            print(f"  {w.start:5.2f} -> {w.end:5.2f}  {w.word.strip()}")


if __name__ == "__main__":
    main()
