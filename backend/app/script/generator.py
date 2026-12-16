"""Generate a validated ad script, falling back across providers."""

import json
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from .. import config
from . import prompt
from .factcheck import GroqFactChecker
from .guard import find_unsupported
from .models import ProductBrief, Script, ScriptResult
from .providers import Gemini, Groq, Provider, ProviderError

MAX_PHOTOS = 10
# Kokoro speaks about 3 words a second, so this keeps the ad inside 15-30 seconds.
MIN_WORDS, MAX_WORDS = 48, 80
ATTEMPTS_PER_PROVIDER = 2


class ScriptGenerationError(Exception):
    def __init__(self, attempts: list[str]):
        self.attempts = attempts
        detail = "\n".join(f"- {a}" for a in attempts) or "- no API keys are configured"
        super().__init__(f"Could not generate a script:\n{detail}")


def default_providers() -> list[Provider]:
    providers: list[Provider] = []
    if key := config.get("GEMINI_API_KEY"):
        providers.append(Gemini(config.get("GEMINI_MODEL", "gemini-flash-latest"), key, timeout=50))
        providers.append(Gemini(config.get("GEMINI_FALLBACK_MODEL", "gemini-flash-lite-latest"), key))
    if key := config.get("GROQ_API_KEY"):
        providers.append(Groq(config.get("GROQ_VISION_MODEL", "qwen/qwen3.8-27b"), key))
    return providers


def default_fact_checker() -> GroqFactChecker | None:
    if key := config.get("GROQ_API_KEY"):
        return GroqFactChecker(config.get("GROQ_FACTCHECK_MODEL", "openai/gpt-oss-120b"), key)
    return None


def _fact_check(checker, script: Script, brief: ProductBrief) -> list[str]:
    if checker is None:
        return ["The automatic fact check is not configured. Read the claims carefully."]
    try:
        return checker.check(script, brief)
    except ProviderError:
        return ["The automatic fact check was unavailable. Read the claims carefully."]


def _parse(raw: str) -> Script:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json")
    return Script.model_validate(json.loads(text))


def _problems(script: Script, brief: ProductBrief, photo_count: int) -> list[str]:
    problems = []
    scenes = script.scenes
    if not 3 <= len(scenes) <= 6:
        problems.append(f"there are {len(scenes)} scenes; use 3 to 6")
    elif [s.role for s in scenes] != ["hook", *["benefit"] * (len(scenes) - 2), "cta"]:
        problems.append('roles must be "hook" first, "cta" last and "benefit" in between')
    if not MIN_WORDS <= script.word_count <= MAX_WORDS:
        problems.append(f"the voiceover is {script.word_count} words; write 55 to 70")
    for i, s in enumerate(scenes, start=1):
        if not 1 <= s.photo <= photo_count:
            problems.append(f"scene {i} uses photo {s.photo}, but photos are numbered 1 to {photo_count}")
    return problems + find_unsupported(script, brief)


def generate_script(
    brief: ProductBrief,
    photos: Sequence[Path],
    providers: Sequence[Provider] | None = None,
    fact_checker=None,
) -> ScriptResult:
    if not 1 <= len(photos) <= MAX_PHOTOS:
        raise ValueError(f"expected 1 to {MAX_PHOTOS} photos, got {len(photos)}")
    if providers is None:
        providers = default_providers()
        fact_checker = fact_checker or default_fact_checker()

    base = prompt.user_message(brief, len(photos))
    failures: list[str] = []
    # A script that passed every hard check but was flagged by the fact checker.
    # We ask for one rewrite; if nothing better arrives, it's returned with warnings.
    flagged: ScriptResult | None = None
    for provider in providers:
        message = base
        for _ in range(ATTEMPTS_PER_PROVIDER):
            try:
                raw = provider.complete(prompt.SYSTEM, message, photos)
            except ProviderError as e:
                failures.append(f"{provider.name}: {e}")
                if flagged:
                    return flagged
                break  # outage or rate limit: move on to the next provider
            try:
                script = _parse(raw)
            except (json.JSONDecodeError, ValidationError) as e:
                problems = [f"the response was not valid JSON in the required shape ({str(e)[:200]})"]
            else:
                problems = _problems(script, brief, len(photos))
                if not problems:
                    warnings = _fact_check(fact_checker, script, brief)
                    result = ScriptResult(
                        script=script, provider=provider.name,
                        warnings=warnings, failed_attempts=failures,
                    )
                    if not warnings or flagged or fact_checker is None:
                        return result
                    flagged = result
                    problems = [f"unsupported claim {w}" for w in warnings]
            failures.append(f"{provider.name}: rejected: " + "; ".join(problems))
            message = (
                f"{base}\n\nYour previous script was rejected for these reasons. "
                "Write a new one that fixes all of them:\n" + "\n".join(f"- {p}" for p in problems)
            )
    if flagged:
        return flagged
    raise ScriptGenerationError(failures)
