"""Text to speech with Kokoro."""

from functools import lru_cache
from pathlib import Path

import httpx
import numpy as np

from ..config import ROOT

MODELS = ROOT / "models" / "kokoro"
_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"

# A short list of the better-sounding English voices. id -> description
VOICES = {
    "af_heart": "American, female, warm",
    "af_bella": "American, female, energetic",
    "am_michael": "American, male, calm",
    "am_fenrir": "American, male, bold",
    "bf_emma": "British, female",
    "bm_george": "British, male",
}
DEFAULT_VOICE = "af_heart"
MIN_SPEED, MAX_SPEED = 0.7, 1.5


def _fetch(name: str) -> Path:
    path = MODELS / name
    if path.exists():
        return path
    MODELS.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {name} (first run only)...", flush=True)
    part = path.with_suffix(path.suffix + ".part")
    with httpx.stream("GET", f"{_RELEASE}/{name}", follow_redirects=True, timeout=120) as r:
        r.raise_for_status()
        with part.open("wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    part.replace(path)
    return path


@lru_cache(maxsize=1)
def _model():
    from kokoro_onnx import Kokoro

    return Kokoro(str(_fetch("kokoro-v1.0.onnx")), str(_fetch("voices-v1.0.bin")))


def synthesize(text: str, voice: str = DEFAULT_VOICE, speed: float = 1.0) -> tuple[np.ndarray, int]:
    """Return (mono float32 samples, sample rate) for the given spoken text."""
    if voice not in VOICES:
        raise ValueError(f"unknown voice {voice!r}; choose from: {', '.join(VOICES)}")
    if not MIN_SPEED <= speed <= MAX_SPEED:
        raise ValueError(f"speed must be between {MIN_SPEED} and {MAX_SPEED}")
    lang = "en-gb" if voice.startswith("b") else "en-us"
    samples, rate = _model().create(text, voice=voice, speed=speed, lang=lang)
    return samples.astype(np.float32), rate
