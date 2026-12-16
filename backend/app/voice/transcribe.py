"""Word-level timestamps from faster-whisper."""

import io
import os
from functools import lru_cache

import numpy as np
import soundfile as sf

from ..config import ROOT
from .models import Word

MODELS = ROOT / "models" / "whisper"
os.environ.setdefault("HF_HOME", str(MODELS / "hf"))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


@lru_cache(maxsize=1)
def _model():
    from faster_whisper import WhisperModel

    return WhisperModel("small.en", device="cpu", compute_type="int8", download_root=str(MODELS))


def word_timings(samples: np.ndarray, rate: int) -> list[Word]:
    buf = io.BytesIO()
    sf.write(buf, samples, rate, format="WAV")
    buf.seek(0)
    segments, _ = _model().transcribe(
        buf, language="en", word_timestamps=True, condition_on_previous_text=False
    )
    return [
        Word(text=w.word.strip(), start=w.start, end=w.end)
        for segment in segments
        for w in segment.words
    ]
