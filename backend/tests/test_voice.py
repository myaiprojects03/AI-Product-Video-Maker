import json

import numpy as np
import pytest
import soundfile as sf

from app.script.models import Scene
from app.voice import build_voiceover
from app.voice.align import align
from app.voice.captions import close_gaps, group, to_srt
from app.voice.models import Caption, Word
from app.voice.speech_text import to_speech


def words(*items: tuple[str, float, float]) -> list[Word]:
    return [Word(text=t, start=s, end=e) for t, s, e in items]


def timed(sentence: str) -> list[Word]:
    return [Word(text=t, start=i, end=i + 1) for i, t in enumerate(sentence.split())]


# --- what the voice reads ---

@pytest.mark.parametrize("written, spoken", [
    ("Just $34.99 today", "Just 34 dollars and 99 cents today"),
    ("Just $59.", "Just 59 dollars."),
    ("Just $1", "Just 1 dollar"),
    ("Just $0.99", "Just 99 cents"),
    ("Now $1,299.00", "Now 1,299 dollars"),
    ("Only $5.5", "Only 5 dollars and 50 cents"),
    ("Yours for USD 45", "Yours for 45 dollars"),
    ("Holds 500ml", "Holds 500 milliliters"),
    ("Weighs 2.5 kg", "Weighs 2.5 kilograms"),
    ("Just 1kg", "Just 1 kilogram"),
    ("A 5000mAh battery", "A 5000 milliamp hours battery"),
    ('A 15" laptop', "A 15 inch laptop"),
    ("Open 24/7", "Open 24 7"),
    ("Salt & pepper", "Salt and pepper"),
])
def test_to_speech(written, spoken):
    assert to_speech(written) == spoken


@pytest.mark.parametrize("text", [
    "Grab yours today.", "Hours of comfort", "Cars 2 and 3", "A 5 gallon jug", "Order on WhatsApp.",
])
def test_to_speech_leaves_ordinary_text_alone(text):
    assert to_speech(text) == text


# --- matching script words to Whisper's timings ---

def test_exact_match_uses_whisper_times():
    heard = words(("Grab", 0.1, 0.4), ("yours", 0.4, 0.8), ("today.", 0.8, 1.3))
    result, match = align("Grab yours today.", heard, 1.5)
    assert result == heard
    assert match == 1


def test_script_spelling_wins_over_whispers():
    heard = words(("Meet", 0, 0.4), ("Loomy", 0.4, 0.9), ("serum", 0.9, 1.4))
    result, _ = align("Meet Lumi serum", heard, 1.5)
    assert [w.text for w in result] == ["Meet", "Lumi", "serum"]
    assert (result[1].start, result[1].end) == (0.4, 0.9)


def test_price_takes_the_whole_time_it_was_spoken():
    heard = words(("Just", 0, 0.4), ("34", 0.4, 0.9), ("dollars", 0.9, 1.4), ("and", 1.4, 1.6),
                  ("99", 1.6, 2.1), ("cents", 2.1, 2.6), ("today", 2.6, 3.0))
    result, _ = align("Just $34.99 today", heard, 3.0)
    assert [w.text for w in result] == ["Just", "$34.99", "today"]
    assert (result[1].start, result[1].end) == pytest.approx((0.4, 2.6))


def test_word_whisper_missed_still_gets_time():
    heard = words(("for", 0, 0.4), ("45", 0.4, 1.6))
    result, _ = align("for USD 45", heard, 2.0)
    assert [w.text for w in result] == ["for", "USD", "45"]
    assert all(w.end > w.start for w in result)


def test_extra_word_from_whisper_is_not_shown():
    heard = words(("Grab", 0, 0.4), ("um", 0.4, 0.6), ("yours", 0.6, 1.0))
    result, _ = align("Grab yours", heard, 1.0)
    assert [w.text for w in result] == ["Grab", "yours"]


def test_nothing_recognized_spreads_words_over_the_audio():
    result, match = align("Grab yours today", [], 3.0)
    assert match == 0
    assert result[0].start == 0
    assert result[-1].end == pytest.approx(3.0)


def test_times_never_go_backwards_or_past_the_end():
    heard = words(("a", 0.5, 1.2), ("b", 1.0, 1.8), ("c", 1.7, 9.0))
    result, _ = align("a b c", heard, 2.0)
    times = [t for w in result for t in (w.start, w.end)]
    assert times == sorted(times)
    assert times[-1] <= 2.0


# --- grouping into captions ---

def texts(sentence: str) -> list[str]:
    return [c.text for c in group(timed(sentence))]


def test_no_stranded_last_word():
    assert all(len(t.split()) > 1 for t in texts("colors to match your daily routine."))


def test_breaks_at_sentence_ends():
    assert texts("Grab one. It is great.") == ["Grab one.", "It is great."]


def test_currency_code_stays_with_its_number():
    assert any("USD 45." in t for t in texts("You can get yours for USD 45."))


def test_nothing_is_lost_or_reordered():
    sentence = "Upgrade your morning commute, for just $34.99, and grab yours today."
    assert " ".join(texts(sentence)) == sentence


def test_one_very_long_word_still_fits_somewhere():
    assert texts("Supercalifragilisticexpialidociously") == ["Supercalifragilisticexpialidociously"]


def test_short_gaps_are_closed_and_long_ones_are_not():
    captions = [
        Caption(start=0, end=1, words=timed("a")),
        Caption(start=1.2, end=2, words=timed("b")),
        Caption(start=4, end=5, words=timed("c")),
    ]
    close_gaps(captions, duration=5.1)
    assert [c.end for c in captions] == pytest.approx([1.2, 2.2, 5.1])


def test_srt_format():
    caption = Caption(start=61.5, end=63.042, words=timed("Grab yours"))
    assert to_srt([caption]) == "1\n00:01:01,500 --> 00:01:03,042\nGrab yours\n"


# --- the whole step, with fake models ---

def fake_synthesize(text, voice, speed):
    return np.full(len(text.split()) * 1000, 0.1, np.float32), 1000


def fake_timings(samples, rate):
    return []


SCENES = [
    Scene(role="hook", voiceover="Need a mug?", photo=2),
    Scene(role="cta", voiceover="Yours for $5.", photo=1),
]


def test_builds_audio_captions_and_timeline(tmp_path):
    spoken = []

    def synthesize(text, voice, speed):
        spoken.append(text)
        return fake_synthesize(text, voice, speed)

    timeline = build_voiceover(SCENES, tmp_path, synthesize=synthesize, word_timings=fake_timings)

    assert spoken == ["Need a mug?", "Yours for 5 dollars."]
    shown = " ".join(c.text for c in timeline.captions)
    assert shown == "Need a mug? Yours for $5."

    # Scenes are contiguous and cover the whole file.
    assert timeline.scenes[0].start == 0
    assert timeline.scenes[0].end == timeline.scenes[1].start
    assert timeline.scenes[1].end == timeline.duration
    assert [s.photo for s in timeline.scenes] == [2, 1]
    assert sf.info(tmp_path / "voiceover.wav").duration == pytest.approx(timeline.duration)

    saved = json.loads((tmp_path / "timeline.json").read_text(encoding="utf-8"))
    assert saved["duration"] == timeline.duration
    assert (tmp_path / "captions.srt").exists()


def test_warns_when_whisper_recognizes_nothing(tmp_path):
    timeline = build_voiceover(SCENES, tmp_path, synthesize=fake_synthesize, word_timings=fake_timings)
    assert any("Scene 1" in w for w in timeline.warnings)


def test_empty_scene_is_rejected(tmp_path):
    scene = Scene.model_construct(role="hook", voiceover="   ", photo=1)
    with pytest.raises(ValueError, match="no text"):
        build_voiceover([scene], tmp_path, synthesize=fake_synthesize, word_timings=fake_timings)
