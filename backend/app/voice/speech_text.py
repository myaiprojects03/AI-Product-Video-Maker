"""Rewrite ad copy into the form the TTS voice should read.

Kokoro reads "$34.99" as "dollar thirty four point nine nine" and "500ml" as
"five hundred M L". This only affects what is spoken: captions always show the
original text.
"""

import re

_NUMBER = r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?"

# prefix -> (singular, plural, minor singular, minor plural). Dollars only, by design.
_CURRENCIES = {
    r"(?:US)?\$": ("dollar", "dollars", "cent", "cents"),
    r"USD\s?": ("dollar", "dollars", "cent", "cents"),
}

_UNITS = {
    "ml": ("milliliter", "milliliters"),
    "l": ("liter", "liters"),
    "kg": ("kilogram", "kilograms"),
    "g": ("gram", "grams"),
    "mg": ("milligram", "milligrams"),
    "mm": ("millimeter", "millimeters"),
    "cm": ("centimeter", "centimeters"),
    "oz": ("ounce", "ounces"),
    "lb": ("pound", "pounds"),
    "lbs": ("pound", "pounds"),
    "mah": ("milliamp hour", "milliamp hours"),
    "hrs": ("hour", "hours"),
    "mins": ("minute", "minutes"),
}


def _money(match: re.Match, names: tuple[str, str, str, str]) -> str:
    one, many, minor_one, minor_many = names
    whole, fraction = match.group(1), match.group(2)
    units = int(whole.replace(",", ""))
    minor = int(fraction.ljust(2, "0")) if fraction else 0
    major_text = f"{whole} {one if units == 1 else many}"
    minor_text = f"{minor} {minor_one if minor == 1 else minor_many}"
    if not minor:
        return major_text
    if not units:
        return minor_text
    return f"{major_text} and {minor_text}"


def _unit(match: re.Match) -> str:
    number, unit = match.group(1), match.group(2)
    one, many = _UNITS[unit.lower()]
    return f"{number} {one if number == '1' else many}"


def to_speech(text: str) -> str:
    for prefix, names in _CURRENCIES.items():
        text = re.sub(
            rf"(?<![A-Za-z]){prefix}{_NUMBER}",
            lambda m, names=names: _money(m, names),
            text,
            flags=re.IGNORECASE,
        )
    units = "|".join(sorted(_UNITS, key=len, reverse=True))
    text = re.sub(rf"(\d+(?:\.\d+)?)\s?({units})\b", _unit, text, flags=re.IGNORECASE)
    text = re.sub(r'(\d+(?:\.\d+)?)\s?["”″]', r"\1 inch", text)
    text = re.sub(r"\b24\s?/\s?7\b", "24 7", text)
    text = text.replace("&", " and ")
    return re.sub(r"\s+", " ", text).strip()
