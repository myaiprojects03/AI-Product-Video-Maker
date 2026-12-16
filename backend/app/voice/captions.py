"""Group timed words into short on-screen captions."""

import re
from collections.abc import Sequence

from .models import Caption, Word

MAX_WORDS = 4
MAX_CHARS = 24
_CURRENCY_CODES = {"usd"}


def _phrases(words: Sequence[Word]) -> list[list[Word]]:
    """Split at sentence ends, and at commas once there are at least two words."""
    phrases: list[list[Word]] = []
    current: list[Word] = []
    for word in words:
        current.append(word)
        ends_sentence = re.search(r"[.!?…][\"'”’)]*$", word.text)
        ends_clause = re.search(r"[,;:]$", word.text) and len(current) >= 2
        if ends_sentence or ends_clause:
            phrases.append(current)
            current = []
    if current:
        phrases.append(current)
    return phrases


def _units(phrase: Sequence[Word]) -> list[list[Word]]:
    """Words that may not be separated from each other, e.g. "Rs" and "4,500"."""
    units: list[list[Word]] = []
    for word in phrase:
        if units and units[-1][-1].text.lower() in _CURRENCY_CODES:
            units[-1].append(word)
        else:
            units.append([word])
    return units


def _text_length(units: Sequence[list[Word]]) -> int:
    return len(" ".join(w.text for unit in units for w in unit))


def _balanced(units: list[list[Word]]) -> list[list[list[Word]]]:
    """Split into the fewest captions that fit, with lengths as even as possible."""
    # best[i] = (number of captions, unevenness, split) for units[i:]
    best: list[tuple[int, int, list]] = [(0, 0, [])] * (len(units) + 1)
    for i in range(len(units) - 1, -1, -1):
        options = []
        for j in range(i + 1, len(units) + 1):
            chunk = units[i:j]
            fits = sum(map(len, chunk)) <= MAX_WORDS and _text_length(chunk) <= MAX_CHARS
            if not fits and j > i + 1:
                break
            count, unevenness, rest = best[j]
            options.append((count + 1, unevenness + _text_length(chunk) ** 2, [chunk, *rest]))
        best[i] = min(options, key=lambda o: o[:2])
    return best[0][2]


def group(words: Sequence[Word]) -> list[Caption]:
    """Split one scene's words into short captions, breaking at punctuation where possible."""
    captions = []
    for phrase in _phrases(words):
        for chunk in _balanced(_units(phrase)):
            flat = [w for unit in chunk for w in unit]
            captions.append(Caption(start=flat[0].start, end=flat[-1].end, words=flat))
    return captions


def close_gaps(captions: list[Caption], duration: float, max_gap: float = 0.4) -> None:
    """Hold each caption until the next one starts, so text doesn't flicker between them."""
    for caption, following in zip(captions, captions[1:]):
        if following.start - caption.end <= max_gap:
            caption.end = following.start
        else:
            caption.end += 0.2
    if captions:
        captions[-1].end = min(captions[-1].end + 0.3, duration)


def _srt_time(t: float) -> str:
    ms = round(t * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def to_srt(captions: Sequence[Caption]) -> str:
    return "\n".join(
        f"{i}\n{_srt_time(c.start)} --> {_srt_time(c.end)}\n{c.text}\n"
        for i, c in enumerate(captions, start=1)
    )
