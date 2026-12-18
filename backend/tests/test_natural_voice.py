import numpy as np
import pytest

from app.voice import polish, tts


# --- splitting into sentences ---

def test_splits_at_sentence_ends():
    assert tts.split_sentences("Want a mug? Yes! It is great. Buy it.") == [
        "Want a mug?", "Yes!", "It is great.", "Buy it.",
    ]


def test_a_full_stop_before_a_lowercase_word_is_not_a_sentence_end():
    assert tts.split_sentences("Better vs. the rest. Buy.") == ["Better vs. the rest.", "Buy."]


def test_numbers_and_quotes_can_start_a_sentence():
    assert tts.split_sentences('Wow. 5 dollars. "Great."') == ["Wow.", "5 dollars.", '"Great."']


def test_blank_text_has_no_sentences():
    assert tts.split_sentences("   ") == []


# --- pauses ---

def test_pauses_are_longer_after_questions_than_statements():
    # Same length and similar text, so only the ending differs (the small wobble is under 12%).
    assert tts.pause_after("Do you like it now?") > tts.pause_after("You will like it now.") * 1.05


def test_pause_is_the_same_every_time_but_not_the_same_for_every_sentence():
    assert tts.pause_after("Hello there.") == tts.pause_after("Hello there.")
    pauses = {tts.pause_after(f"Sentence number {n} ends here.") for n in range(20)}
    assert len(pauses) > 10


@pytest.mark.parametrize("sentence", ["Hi.", "Really?", "Wow!", "A much longer sentence " * 5 + "ends.", '"Quoted."'])
def test_pauses_stay_within_a_natural_range(sentence):
    assert 0.25 < tts.pause_after(sentence) < 0.7


# --- reading it out, with a fake Kokoro ---

class FakeModel:
    def __init__(self):
        self.calls = []

    def create(self, phonemes, voice, speed, is_phonemes):
        self.calls.append((phonemes, voice, speed, is_phonemes))
        return np.full(2400, 0.5, np.float32), 24000


@pytest.fixture
def fake(monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(tts, "_model", lambda: model)
    seen = []

    def g2p_for(british):
        seen.append(british)
        return lambda s: (f"<{s}>" if any(c.isalpha() for c in s) else "", None)

    monkeypatch.setattr(tts, "_g2p", g2p_for)
    model.british = seen
    return model


def test_each_sentence_is_read_on_its_own_with_a_pause_between(fake):
    audio, rate = tts.synthesize("One. Two? Three!", "bf_emma")
    assert rate == 24000
    assert [c[0] for c in fake.calls] == ["<One.>", "<Two?>", "<Three!>"]
    pauses = round(tts.pause_after("One.") * rate) + round(tts.pause_after("Two?") * rate)
    assert len(audio) == 3 * 2400 + pauses  # no pause after the last sentence
    assert audio[-1] == 0 and audio[0] == 0  # faded, so no clicks at the joins
    assert audio.dtype == np.float32


def test_speed_one_is_the_natural_pace(fake):
    tts.synthesize("Hello there.", "bf_emma", 1.0)
    tts.synthesize("Hello there.", "bf_emma", 1.2)
    assert fake.calls[0][2] == pytest.approx(tts.NATURAL_PACE)
    assert fake.calls[1][2] == pytest.approx(1.2 * tts.NATURAL_PACE)
    assert all(c[3] for c in fake.calls)  # phonemes, not raw text


def test_british_voices_get_british_pronunciation(fake):
    tts.synthesize("Hello.", "bf_emma")
    tts.synthesize("Hello.", "af_heart")
    assert fake.british == [True, False]


def test_unsayable_pieces_are_skipped(fake):
    audio, _ = tts.synthesize("Hello. 5. Bye.", "bf_emma")
    assert [c[0] for c in fake.calls] == ["<Hello.>", "<Bye.>"]


def test_nothing_to_say_is_an_error(fake):
    with pytest.raises(ValueError, match="nothing to say"):
        tts.synthesize("...", "bf_emma")


def test_bad_voice_and_speed_are_rejected(fake):
    with pytest.raises(ValueError, match="unknown voice"):
        tts.synthesize("Hi.", "nobody")
    with pytest.raises(ValueError, match="speed"):
        tts.synthesize("Hi.", "bf_emma", 3.0)


def test_the_default_voice_is_emma_and_is_offered():
    assert tts.DEFAULT_VOICE == "bf_emma" and "bf_emma" in tts.VOICES


# --- the studio finish, with a real FFmpeg ---

def _has_ffmpeg():
    try:
        from app.video.render import find_ffmpeg
        find_ffmpeg()
        return True
    except Exception:
        return False


needs_ffmpeg = pytest.mark.skipif(not _has_ffmpeg(), reason="FFmpeg is not installed")


def speech_like(seconds=3.0, rate=24000):
    t = np.arange(round(seconds * rate)) / rate
    tone = 0.5 * np.sin(2 * np.pi * 180 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 3 * t) ** 2)
    tone[round(1.0 * rate) : round(1.5 * rate)] = 0  # a pause
    return tone.astype(np.float32)


@needs_ffmpeg
def test_polish_keeps_the_exact_length():
    x = speech_like()
    assert len(polish.polish(x, 24000)) == len(x)


@needs_ffmpeg
def test_polish_fills_digital_silence_with_faint_room_tone_and_never_clips():
    x = speech_like()
    y = polish.polish(x, 24000)
    gap = y[round(1.1 * 24000) : round(1.4 * 24000)]
    assert 0 < np.abs(gap).max() < 0.01  # not digital zero, and nowhere near the voice
    assert np.abs(y).max() <= 0.96
    assert np.abs(y).max() > 0.1  # and the voice is still there


@needs_ffmpeg
def test_polish_removes_rumble_and_softens_the_top_end():
    rate = 24000
    t = np.arange(rate * 2) / rate
    hiss, rumble, body = (0.2 * np.sin(2 * np.pi * f * t).astype(np.float32) for f in (9500, 30, 400))

    def level(x):
        return float(np.sqrt(np.mean(polish.polish(x, rate)[rate // 2 :] ** 2)))

    assert level(rumble) < 0.4 * level(body)  # 30 Hz thumps are cut
    assert level(hiss) < 0.97 * level(body)  # the 9.5 kHz edge sits a little lower than the voice


def test_polish_of_nothing_is_nothing():
    assert len(polish.polish(np.zeros(0, np.float32), 24000)) == 0
