import json

import pytest
from PIL import Image

from app.script import ProductBrief, ScriptGenerationError, generate_script
from app.script.images import contact_sheet
from app.script.providers import ProviderError

BRIEF = ProductBrief(name="Mug", features=["Steel body"])
FILLER = "this is a simple steel mug that feels really good to hold every morning"


def reply(extra: str = "", photo: int = 1) -> str:
    return json.dumps({"scenes": [
        {"role": "hook", "voiceover": f"{FILLER} {extra}", "photo": photo},
        {"role": "benefit", "voiceover": f"{FILLER} and afternoon too", "photo": 1},
        {"role": "benefit", "voiceover": f"{FILLER} and evening too", "photo": 1},
        {"role": "cta", "voiceover": "go and get the mug today", "photo": 1},
    ]})


class Fake:
    def __init__(self, name, *responses):
        self.name, self.responses, self.messages = name, list(responses), []

    def complete(self, system, user, photos):
        self.messages.append(user)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class FakeChecker:
    def __init__(self, *answers):
        self.answers = list(answers)

    def check(self, script, brief):
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def photos(tmp_path):
    path = tmp_path / "a.jpg"
    Image.new("RGB", (100, 100), "red").save(path)
    return [path]


def test_first_provider_wins(photos):
    first, second = Fake("first", reply()), Fake("second")
    result = generate_script(BRIEF, photos, [first, second])
    assert result.provider == "first"
    assert second.messages == []


def test_outage_moves_to_next_provider_without_retrying(photos):
    first = Fake("first", ProviderError("HTTP 503"))
    second = Fake("second", reply())
    result = generate_script(BRIEF, photos, [first, second])
    assert result.provider == "second"
    assert len(first.messages) == 1
    assert "503" in result.failed_attempts[0]


def test_invented_claim_is_sent_back_for_a_rewrite(photos):
    first = Fake("first", reply("with free shipping"), reply())
    result = generate_script(BRIEF, photos, [first])
    assert "free shipping" not in result.script.model_dump_json()
    assert "rejected" in first.messages[1]


def test_two_bad_answers_move_to_next_provider(photos):
    first = Fake("first", "not json", reply("with a lifetime warranty"))
    second = Fake("second", reply())
    assert generate_script(BRIEF, photos, [first, second]).provider == "second"


def test_nonexistent_photo_is_rejected(photos):
    first = Fake("first", reply(photo=7), reply())
    result = generate_script(BRIEF, photos, [first])
    assert "photo 7" in result.failed_attempts[0]


def test_too_short_is_rejected(photos):
    short = json.dumps({"scenes": [
        {"role": r, "voiceover": "nice mug", "photo": 1} for r in ("hook", "benefit", "cta")
    ]})
    result = generate_script(BRIEF, photos, [Fake("first", short, reply())])
    assert "words" in result.failed_attempts[0]


def test_everything_failing_raises_with_reasons(photos):
    providers = [Fake("a", ProviderError("HTTP 503")), Fake("b", ProviderError("HTTP 429"))]
    with pytest.raises(ScriptGenerationError, match="(?s)503.*429"):
        generate_script(BRIEF, photos, providers)


def test_flagged_claim_gets_one_rewrite(photos):
    first = Fake("first", reply(), reply())
    result = generate_script(BRIEF, photos, [first], FakeChecker(["brightens skin"], []))
    assert result.warnings == []
    assert "brightens skin" in first.messages[1]


def test_still_flagged_after_rewrite_is_returned_with_warnings(photos):
    first = Fake("first", reply(), reply())
    result = generate_script(BRIEF, photos, [first], FakeChecker(["brightens"], ["glows"]))
    assert result.warnings == ["glows"]
    assert len(first.messages) == 2


def test_flagged_script_survives_an_outage_during_the_rewrite(photos):
    first = Fake("first", reply(), ProviderError("HTTP 503"))
    result = generate_script(BRIEF, photos, [first], FakeChecker(["brightens"]))
    assert result.warnings == ["brightens"]


def test_fact_checker_outage_becomes_a_warning(photos):
    first = Fake("first", reply(), reply())
    checker = FakeChecker(ProviderError("down"), ProviderError("down"))
    result = generate_script(BRIEF, photos, [first], checker)
    assert "unavailable" in result.warnings[0]


def test_photo_count_is_checked():
    with pytest.raises(ValueError):
        generate_script(BRIEF, [], [])


@pytest.mark.parametrize("count", [1, 3, 6, 10])
def test_contact_sheet_is_one_jpeg(tmp_path, count):
    paths = []
    for i in range(count):
        path = tmp_path / f"{i}.png"
        Image.new("RGBA", (640, 480), "blue").save(path)
        paths.append(path)
    assert contact_sheet(paths)[:2] == b"\xff\xd8"
