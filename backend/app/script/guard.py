"""Catch facts in a generated script that the user never provided.

This is a deterministic check for the highest-risk inventions: numbers (prices,
percentages, durations, counts) and common advertising claims. It is deliberately
strict. A false positive only costs a regeneration; a miss can put a fake
discount in someone's ad.
"""

import re

from .currency import find_other_currency
from .models import ProductBrief, Script

# "one" is left out on purpose: "one sip", "the one you'll keep" and so on.
_UNITS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_SCALES = {"hundred": 100, "thousand": 1000, "million": 1_000_000}

_CLAIMS = {
    "discount": r"\bdiscount|\b(?:on sale|sale price)\b|%\s*off|\bpercent off\b|\bhalf (?:price|off)\b",
    "free shipping or delivery": r"\bfree (?:shipping|delivery)\b|\bships? free\b",
    "free returns or trial": r"\bfree (?:returns?|trial)\b|\brisk[- ]free\b",
    "guarantee": r"\bguarantee",
    "warranty": r"\bwarrant(?:y|ies|ied)\b",
    "money back": r"\bmoney[- ]back\b",
    "scarcity": r"\blimited (?:time|stock|edition|offer)\b|\bselling (?:out|fast)\b|\bwhile (?:stocks?|supplies) last",
    "popularity": r"\bbest[- ]?sell|\bviral\b|\bcustomers love\b|\bfive[- ]star|\brated\b|\breviews?\b",
    "award": r"\baward",
    "ranking": r"#\s?1\b|\bnumber one\b|\bworld'?s (?:best|first|finest)\b",
    "certification": r"\bcertified\b|\bapproved\b",
    "expert backing": r"\b(?:dermatologist|doctor|clinically|scientifically|lab)\b",
    "waterproof": r"\bwater[- ]?proof",
}


def _numbers(text: str) -> set[str]:
    """Every number in the text, as digits, whether written as '8' or 'eight'."""
    text = text.lower()
    found = set()
    for raw in re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?", text):
        value = raw.replace(",", "")
        if "." in value:
            value = value.rstrip("0").rstrip(".")
        found.add(value.lstrip("0") or "0")

    text = re.sub(r"\s+(?:dollars?|pounds?|euros?)\s+and\s+(?=[a-z -]+\s(?:cents?|pence)\b)", " ", text)
    total = current = 0
    active = False
    whole = None  # the "thirty-four" of a price spoken as "thirty-four ninety-nine"
    for word in re.findall(r"[a-z]+|[^a-z\s-]+", text):
        if word in _UNITS or word in _TENS:
            value = _UNITS.get(word) or _TENS[word]
            tail = current % 100
            # A second two-digit number can't extend the first: it's the cents.
            if active and whole is None and total == 0 and 0 < current < 1000 and (
                tail >= 10 and (value >= 10 or tail < 20 or tail % 10)
            ):
                whole, current = current, 0
            current += value
            active = True
        elif word in _SCALES and active:
            scale = _SCALES[word]
            if scale == 100:
                current *= scale
            else:
                total += current * scale
                current = 0
        else:
            if active:
                found.add(_join(whole, total + current))
            total = current = 0
            active = False
            whole = None
    if active:
        found.add(_join(whole, total + current))
    return found


def _join(whole: int | None, number: int) -> str:
    if whole is None:
        return str(number)
    return f"{whole}.{number:02}".rstrip("0").rstrip(".")


def find_unsupported(script: Script, brief: ProductBrief) -> list[str]:
    """Return a description of each number or claim that isn't backed by the brief."""
    source = " ".join([
        brief.name, brief.description, brief.price, brief.audience, brief.cta, *brief.features,
    ])
    spoken = " ".join(s.voiceover for s in script.scenes)

    problems = [
        f'the number {n} is not in the brief'
        for n in sorted(_numbers(spoken) - _numbers(source))
    ]
    if found := find_other_currency(spoken):
        problems.append(f'"{found}" is not in US dollars; prices must be in dollars')
    for label, pattern in _CLAIMS.items():
        match = re.search(pattern, spoken, re.IGNORECASE)
        if match and not re.search(pattern, source, re.IGNORECASE):
            problems.append(f'"{match.group(0)}" ({label}) is not supported by the brief')
    return problems
