import pytest

from app.script.guard import find_unsupported
from app.script.models import ProductBrief, Scene, Script

BRIEF = ProductBrief(
    name="Ember Trail Mug",
    features=["Keeps drinks hot for 8 hours", "Water-resistant sleeve", "Comes in four colors"],
    price="$34.99",
)


def check(text: str, brief: ProductBrief = BRIEF) -> list[str]:
    return find_unsupported(Script(scenes=[Scene(role="hook", voiceover=text, photo=1)]), brief)


@pytest.mark.parametrize("text", [
    "Hot for eight hours.",
    "Hot for 8 hours.",
    "Pick from 4 colors.",
    "Yours for $34.99.",
    "Yours for thirty-four ninety-nine.",
    "Yours for thirty-four dollars and ninety-nine cents.",
    "A water-resistant sleeve.",
    "One sip and you'll get it.",
])
def test_allows_supported(text):
    assert check(text) == []


@pytest.mark.parametrize("text", [
    "Hot for twelve hours.",
    "Hot for 24 hours.",
    "Only $19.99 today.",
    "Only nineteen ninety-nine today.",
    "Yours for thirty-four forty-nine.",
    "Get 20% off.",
    "Save twenty five dollars.",
    "Loved by two thousand people.",
    "Free shipping on every order.",
    "Backed by a lifetime warranty.",
    "Satisfaction guaranteed.",
    "It's completely waterproof.",
    "Our best-selling mug.",
    "Limited time only.",
    "Dermatologist recommended.",
])
def test_blocks_unsupported(text):
    assert check(text) != []


def test_claim_is_allowed_when_the_user_made_it():
    brief = ProductBrief(name="Mug", features=["Lifetime warranty", "Free shipping"])
    assert check("Free shipping and a lifetime warranty.", brief) == []


def test_any_price_is_blocked_when_none_was_given():
    brief = ProductBrief(name="Mug", features=["Steel"])
    assert check("Just $15.", brief) != []
