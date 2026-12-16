"""Input and output types for script generation."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .currency import find_other_currency


class ProductBrief(BaseModel):
    """What the user tells us about their product."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    features: list[str] = Field(min_length=1, max_length=15)
    description: str = Field(default="", max_length=2000)
    price: str = Field(default="", max_length=60)
    audience: str = Field(default="", max_length=300)
    tone: str = Field(default="", max_length=100)
    cta: str = Field(default="", max_length=200)

    @field_validator("price")
    @classmethod
    def _price_in_dollars(cls, value: str) -> str:
        if re.fullmatch(r"\d[\d,]*(?:\.\d{1,2})?", value):
            return f"${value}"
        if value and not find_other_currency(value) and not re.search(r"\$|\bUSD\b|\bdollars?\b", value, re.I):
            raise ValueError(f'price must be in US dollars, like "$34.99" (got "{value}")')
        return value

    @model_validator(mode="after")
    def _only_dollars(self):
        for text in [self.name, self.description, self.price, self.audience, self.cta, *self.features]:
            if found := find_other_currency(text):
                raise ValueError(f'prices must be in US dollars, like "$34.99" (found "{found}")')
        return self

    def as_text(self) -> str:
        lines = [f"Product name: {self.name}"]
        if self.description:
            lines.append(f"Description: {self.description}")
        lines.append("Features:")
        lines += [f"- {f}" for f in self.features]
        lines.append(f"Price: {self.price or 'not provided, do not mention price'}")
        if self.audience:
            lines.append(f"Target audience: {self.audience}")
        if self.tone:
            lines.append(f"Tone: {self.tone}")
        lines.append(f"Call to action: {self.cta or 'not provided, write a simple generic one'}")
        return "\n".join(lines)


class Scene(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    role: Literal["hook", "benefit", "cta"]
    voiceover: str = Field(min_length=1)
    photo: int = Field(description="1-based number of the photo shown during this scene")


class Script(BaseModel):
    scenes: list[Scene]

    @property
    def word_count(self) -> int:
        return sum(len(s.voiceover.split()) for s in self.scenes)


class ScriptResult(BaseModel):
    script: Script
    provider: str
    warnings: list[str] = []  # shown to the user on the review screen
    failed_attempts: list[str] = []
