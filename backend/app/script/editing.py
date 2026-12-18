"""Validate a script that a person has edited by hand."""

from collections.abc import Sequence

from .currency import find_other_currency
from .guard import find_unsupported
from .models import ProductBrief, Scene, Script

MAX_SCENES = 8
MAX_SCENE_CHARS = 400
WORDS_PER_SECOND = 2.8  # measured from Kokoro at the natural pace, pauses included
SHORT_WORDS, LONG_WORDS = 45, 90  # roughly 15 and 30 seconds


def estimated_seconds(script: Script) -> int:
    return round(script.word_count / WORDS_PER_SECOND)


def check_edit(
    scenes: Sequence, photo_count: int, brief: ProductBrief
) -> tuple[Script, list[str]]:
    """Return the cleaned script and warnings, or raise ValueError with the reasons.

    The person is the authority on their own product, so claims they add are only
    flagged, not blocked. The dollars-only rule is a rule of the project and is blocked.
    """
    errors = []
    if not 1 <= len(scenes) <= MAX_SCENES:
        errors.append(f"A script needs 1 to {MAX_SCENES} scenes (this has {len(scenes)}).")
    for i, scene in enumerate(scenes, start=1):
        text = " ".join(scene.voiceover.split())
        if not text:
            errors.append(f"Scene {i} has no text.")
        elif len(text) > MAX_SCENE_CHARS:
            errors.append(f"Scene {i} is too long ({len(text)} characters; the limit is {MAX_SCENE_CHARS}).")
        elif found := find_other_currency(text):
            errors.append(f'Scene {i} says "{found}". Prices must be in US dollars, like "$34.99".')
        if not 1 <= scene.photo <= photo_count:
            errors.append(f"Scene {i} uses photo {scene.photo}, but there are {photo_count} photos.")
    if errors:
        raise ValueError(" ".join(errors))

    script = Script(scenes=[
        Scene(role=s.role, voiceover=" ".join(s.voiceover.split()), photo=s.photo) for s in scenes
    ])
    warnings = [f"Check this: {p}." for p in find_unsupported(script, brief)]
    if script.word_count < SHORT_WORDS:
        warnings.append(f"This will run about {estimated_seconds(script)} seconds. Ads work best at 15 to 30.")
    elif script.word_count > LONG_WORDS:
        warnings.append(f"This will run about {estimated_seconds(script)} seconds. Ads work best at 15 to 30.")
    return script, warnings
