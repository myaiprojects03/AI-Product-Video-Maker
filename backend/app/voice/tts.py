"""Text to speech with Kokoro.

Two things make the difference between a robotic read and a natural one:

* Pronunciation comes from misaki, the converter Kokoro was trained with, rather than the
  generic one built into kokoro-onnx. It gets questions, stress and word endings right.
* Text is read one sentence at a time with a pause that fits how each sentence ends,
  instead of one flat breath-less pass.
"""

import re
import zlib
from functools import lru_cache
from pathlib import Path

import httpx
import numpy as np

from ..config import ROOT

MODELS = ROOT / "models" / "kokoro"
_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"

# A short list of the better-sounding English voices. id -> description
VOICES = {
    "bf_emma": "British, female, natural",
    "bm_george": "British, male",
    "af_heart": "American, female, warm",
    "af_bella": "American, female, energetic",
    "am_michael": "American, male, calm",
    "am_fenrir": "American, male, bold",
}
DEFAULT_VOICE = "bf_emma"
MIN_SPEED, MAX_SPEED = 0.7, 1.5
NATURAL_PACE = 0.93  # a speed of 1.0 means this: a touch slower than Kokoro's rushed default
FADE = 0.006  # seconds; stops clicks where one sentence meets the next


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


@lru_cache(maxsize=2)
def _g2p(british: bool):
    """Text to phonemes. Words missing from its dictionary (brand names) fall back to espeak."""
    from misaki import en, espeak

    return en.G2P(trf=False, british=british, fallback=espeak.EspeakFallback(british=british))


def split_sentences(text: str) -> list[str]:
    """Split at sentence ends. A full stop before a lowercase word ("vs. the") is not an end."""
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])", text.strip()) if s]


def pause_after(sentence: str) -> float:
    """Seconds of silence after a sentence: longer after a question, and after a long sentence.

    Varies a little from sentence to sentence, so the rhythm isn't a metronome, but depends
    only on the sentence itself, so the same script always gives the same audio.
    """
    base = {"?": 0.46, "!": 0.36}.get(sentence.rstrip("\"')")[-1:], 0.40)
    base *= 0.85 + 0.30 * min(len(sentence.split()), 14) / 14
    wobble = (zlib.crc32(sentence.encode("utf-8")) % 2001) / 1000 - 1  # -1 .. 1
    return base * (1 + 0.12 * wobble)


def synthesize(text: str, voice: str = DEFAULT_VOICE, speed: float = 1.0) -> tuple[np.ndarray, int]:
    """Return (mono float32 samples, sample rate) for the given spoken text."""
    if voice not in VOICES:
        raise ValueError(f"unknown voice {voice!r}; choose from: {', '.join(VOICES)}")
    if not MIN_SPEED <= speed <= MAX_SPEED:
        raise ValueError(f"speed must be between {MIN_SPEED} and {MAX_SPEED}")
    model, g2p = _model(), _g2p(voice.startswith("b"))

    spoken: list[tuple[str, np.ndarray]] = []
    for sentence in split_sentences(text):
        phonemes, _ = g2p(sentence)
        if not phonemes.strip():  # nothing sayable, such as a lone dash
            continue
        samples, rate = model.create(phonemes, voice=voice, speed=speed * NATURAL_PACE, is_phonemes=True)
        samples = samples.astype(np.float32)
        fade = min(round(FADE * rate), len(samples) // 2)
        samples[:fade] *= np.linspace(0, 1, fade, dtype=np.float32)
        samples[len(samples) - fade :] *= np.linspace(1, 0, fade, dtype=np.float32)
        spoken.append((sentence, samples))
    if not spoken:
        raise ValueError("there is nothing to say in that text")

    parts: list[np.ndarray] = []
    for i, (sentence, samples) in enumerate(spoken):
        parts.append(samples)
        if i < len(spoken) - 1:
            parts.append(np.zeros(round(pause_after(sentence) * rate), np.float32))
    return np.concatenate(parts), rate
