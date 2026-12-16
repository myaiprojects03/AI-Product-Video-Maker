"""Give each word of the approved script a start and end time.

Whisper tells us when things were said but not reliably what: it writes "8" for
"eight" and guesses at brand names. So the script supplies the words, and Whisper
only supplies the timing.
"""

import re
from collections.abc import Sequence
from difflib import SequenceMatcher

from .models import Word
from .speech_text import to_speech


def _key(token: str) -> str:
    return re.sub(r"[\W_]+", "", token.lower())


def _spread(tokens: Sequence[str], start: float, end: float) -> list[Word]:
    """Divide a time span between tokens, in proportion to how long each takes to say."""
    weights = [max(len(to_speech(t)), 1) for t in tokens]
    per_unit = (end - start) / sum(weights)
    words, t = [], start
    for token, weight in zip(tokens, weights):
        words.append(Word(text=token, start=t, end=t + weight * per_unit))
        t += weight * per_unit
    return words


def align(script: str, heard: Sequence[Word], duration: float) -> tuple[list[Word], float]:
    """Return the script's words with timings, and the fraction that matched Whisper exactly."""
    tokens = script.split()
    if not tokens:
        return [], 1.0
    if not heard:
        return _spread(tokens, 0.0, duration), 0.0

    matcher = SequenceMatcher(
        None, [_key(t) for t in tokens], [_key(w.text) for w in heard], autojunk=False
    )

    # Break both sequences into spans: (token from, token to, heard from, heard to, is exact).
    spans: list[list] = []
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            spans += [[i1 + k, i1 + k + 1, j1 + k, j1 + k + 1, True] for k in range(i2 - i1)]
        else:
            spans.append([i1, i2, j1, j2, False])

    # A span with words on only one side can't be timed alone, so fold it into a neighbor.
    k = 0
    while len(spans) > 1 and k < len(spans):
        i1, i2, j1, j2, _ = spans[k]
        if i1 == i2 or j1 == j2:
            other = k + 1 if k + 1 < len(spans) else k - 1
            lo, hi = sorted((k, other))
            a, b = spans[lo], spans[hi]
            spans[lo : hi + 1] = [[a[0], b[1], a[2], b[3], False]]
            k = lo
        else:
            k += 1

    words: list[Word] = []
    exact = 0
    for i1, i2, j1, j2, is_exact in spans:
        words += _spread(tokens[i1:i2], heard[j1].start, heard[j2 - 1].end)
        exact += is_exact

    # Keep times in order and inside the audio.
    previous = 0.0
    for word in words:
        word.start = min(max(word.start, previous), duration)
        word.end = min(max(word.end, word.start), duration)
        previous = word.end
    return words, exact / len(tokens)
