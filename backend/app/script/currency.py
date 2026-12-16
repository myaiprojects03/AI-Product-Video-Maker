"""This project prices everything in US dollars."""

import re

_CODES = "Rs|PKR|INR|AED|SAR|GBP|EUR|CAD|AUD|JPY|CNY"
_OTHER = re.compile(
    "|".join([
        "[£€₹₨¥]",
        r"(?<![A-Za-z])(?!US\$)[A-Z]{1,2}\$",  # C$, A$, HK...
        rf"\b(?:{_CODES})\.?\s?\d[\d,.]*",  # Rs 4,500
        rf"\d[\d,.]*\s?(?:{_CODES})\b",  # 4500 PKR
        r"\b(?:rupees?|euros?|dirhams?|riyals?|yen)\b",
    ]),
    re.IGNORECASE,
)


def find_other_currency(text: str) -> str | None:
    """Return the first non-dollar price or currency in the text, if there is one."""
    match = _OTHER.search(text)
    return match.group(0).rstrip(".,") if match else None
