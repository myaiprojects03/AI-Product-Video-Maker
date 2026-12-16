"""Second-pass check for claims a keyword list can't catch ("brightens your skin")."""

import json
from dataclasses import dataclass

from .models import ProductBrief, Script
from .providers import ProviderError, _post

SYSTEM = """\
You check an ad voiceover against the seller's product brief before a human reviews it.

List phrases that assert or clearly imply something factual about the product that the brief \
does not support: effects or results, health or skin benefits, durability, safety, duration, \
materials, included items, or a stronger version of a claim in the brief.

Do not list: questions or scenarios that don't promise anything, mood and feeling ("cozy"), \
the atmosphere or feeling a product is meant to create (a candle being cozy or good for unwinding), \
opinions that are obviously puffery ("you'll love it"), calls to action, or faithful paraphrases \
of the brief.

Return only JSON: {"unsupported": [{"phrase": "exact words from the script", "why": "short reason"}]}
Return {"unsupported": []} if there are none."""


@dataclass
class GroqFactChecker:
    model: str
    api_key: str

    def check(self, script: Script, brief: ProductBrief) -> list[str]:
        spoken = "\n".join(s.voiceover for s in script.scenes)
        data = _post(
            "https://api.groq.com/openai/v1/chat/completions",
            {"Authorization": f"Bearer {self.api_key}"},
            {
                "model": self.model,
                "response_format": {"type": "json_object"},
                "reasoning_effort": "low",
                "messages": [
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": f"BRIEF\n{brief.as_text()}\n\nSCRIPT\n{spoken}"},
                ],
            },
        )
        try:
            items = json.loads(data["choices"][0]["message"]["content"])["unsupported"]
            return [f'"{i["phrase"]}": {i["why"]}' for i in items]
        except (ValueError, KeyError, TypeError) as e:
            raise ProviderError(f"fact checker returned an unexpected response: {e}") from e
