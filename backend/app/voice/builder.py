"""Turn an approved script into a voiceover track and a caption timeline."""

from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
import soundfile as sf

from ..script.currency import find_other_currency
from ..script.models import Scene
from . import align, captions, polish, transcribe, tts
from .models import Caption, SceneTiming, Timeline, Word
from .speech_text import to_speech

LEAD_IN = 0.15  # silence before the first word
PAUSE = 0.6  # silence between scenes, a beat longer than between sentences
TAIL = 0.6  # silence after the last word, so the ad doesn't cut off abruptly
MIN_MATCH = 0.5

Synthesize = Callable[[str, str, float], tuple[np.ndarray, int]]
Transcribe = Callable[[np.ndarray, int], list[Word]]
Finish = Callable[[np.ndarray, int], np.ndarray]


def build_voiceover(
    scenes: Sequence[Scene],
    out_dir: Path,
    voice: str = tts.DEFAULT_VOICE,
    speed: float = 1.0,
    synthesize: Synthesize = tts.synthesize,
    word_timings: Transcribe = transcribe.word_timings,
    finish: Finish = polish.polish,
) -> Timeline:
    """Write voiceover.wav, captions.srt and timeline.json into out_dir.

    `finish` is applied to the finished audio and must not change its length.
    """
    if not scenes:
        raise ValueError("the script has no scenes")
    for i, scene in enumerate(scenes, start=1):
        if not scene.voiceover.strip():
            raise ValueError(f"scene {i} has no text")
        if found := find_other_currency(scene.voiceover):
            raise ValueError(f'scene {i} says "{found}". Prices must be in US dollars, like "$34.99".')

    chunks: list[np.ndarray] = []
    timings: list[SceneTiming] = []
    all_captions: list[Caption] = []
    warnings: list[str] = []
    rate = 0
    position = 0  # in samples, so rounding errors don't build up across scenes

    for i, scene in enumerate(scenes):
        audio, rate = synthesize(to_speech(scene.voiceover), voice, speed)
        before = LEAD_IN if i == 0 else 0.0
        after = TAIL if i == len(scenes) - 1 else PAUSE
        lead, gap = round(before * rate), round(after * rate)

        offset = (position + lead) / rate
        words, match = align.align(scene.voiceover, word_timings(audio, rate), len(audio) / rate)
        if match < MIN_MATCH:
            warnings.append(
                f"Scene {i + 1}: only {match:.0%} of the words were recognized. "
                "Listen for mispronunciations and check the caption timing."
            )
        for word in words:
            word.start += offset
            word.end += offset
        all_captions += captions.group(words)

        start = position / rate
        chunks += [np.zeros(lead, np.float32), audio, np.zeros(gap, np.float32)]
        position += lead + len(audio) + gap
        timings.append(SceneTiming(
            role=scene.role, photo=scene.photo, voiceover=scene.voiceover,
            start=start, end=position / rate,
        ))

    duration = position / rate
    captions.close_gaps(all_captions, duration)
    if not 15 <= duration <= 30:
        warnings.append(f"The voiceover is {duration:.0f} seconds; the target is 15 to 30.")

    timeline = Timeline(
        duration=duration, voice=voice, speed=speed,
        scenes=timings, captions=all_captions, warnings=warnings,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    sf.write(out_dir / "voiceover.wav", finish(np.concatenate(chunks), rate), rate)
    (out_dir / "captions.srt").write_text(captions.to_srt(all_captions), encoding="utf-8")
    (out_dir / "timeline.json").write_text(timeline.model_dump_json(indent=2), encoding="utf-8")
    return timeline
