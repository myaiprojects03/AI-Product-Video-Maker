import pytest
from pydantic import ValidationError

from app.script.guard import find_unsupported
from app.script.models import ProductBrief, Scene, Script
from app.voice import build_voiceover


def brief(**fields) -> ProductBrief:
    return ProductBrief(**{"name": "Lamp", "features": ["Foldable arm"], **fields})


@pytest.mark.parametrize("given, stored", [
    ("$34.99", "$34.99"), ("34.99", "$34.99"), ("1,299", "$1,299"),
    ("USD 45", "USD 45"), ("45 dollars", "45 dollars"), ("From $20", "From $20"), ("", ""),
])
def test_dollar_prices_are_accepted(given, stored):
    assert brief(price=given).price == stored


@pytest.mark.parametrize("price", [
    "Rs 4,500", "Rs. 4500", "4500 PKR", "\u00a319.50", "\u20ac25", "C$40", "AED 120", "900 rupees", "cheap",
])
def test_other_prices_are_rejected(price):
    with pytest.raises(ValidationError, match="US dollars"):
        brief(price=price)


def test_other_currency_is_rejected_outside_the_price_field():
    with pytest.raises(ValidationError, match="US dollars"):
        brief(features=["Worth Rs 9,000"])


@pytest.mark.parametrize("text", ["Cars 2 and 3 fit.", "It weighs 2 pounds.", "Yours for US$20."])
def test_no_false_alarms(text):
    brief(description=text)


def test_generated_script_in_another_currency_is_rejected():
    script = Script(scenes=[Scene(role="cta", voiceover="Yours in rupees today.", photo=1)])
    assert any("not in US dollars" in p for p in find_unsupported(script, brief()))


def test_hand_edited_script_in_another_currency_is_rejected(tmp_path):
    scenes = [Scene(role="cta", voiceover="Yours for Rs 4,500.", photo=1)]
    with pytest.raises(ValueError, match="US dollars"):
        build_voiceover(scenes, tmp_path)
