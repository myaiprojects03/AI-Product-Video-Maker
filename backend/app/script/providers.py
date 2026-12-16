"""LLM backends. Each takes the same input and returns the model's raw text."""

import base64
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx

from . import images

# Seconds. Short on purpose: when a model is overloaded it often hangs, and the next one is usually fine.
DEFAULT_TIMEOUT = 25
MAX_RATE_LIMIT_WAIT = 20  # seconds; anything longer and we move to the next provider


class ProviderError(Exception):
    """The provider could not be reached or did not return a usable response."""


class Provider(Protocol):
    name: str

    def complete(self, system: str, user: str, photos: Sequence[Path]) -> str: ...


def _retry_after(r: httpx.Response) -> float | None:
    match = re.search(r"try again in ([\d.]+)s", r.text)
    return float(match.group(1)) if match else None


def _post(url: str, headers: dict, body: dict, timeout: float = DEFAULT_TIMEOUT) -> dict:
    for attempt in range(2):
        try:
            r = httpx.post(url, headers=headers, json=body, timeout=httpx.Timeout(timeout, connect=10))
        except httpx.HTTPError as e:
            raise ProviderError(f"{type(e).__name__}: {e}") from e
        wait = _retry_after(r) if r.status_code == 429 else None
        if attempt == 0 and wait is not None and wait <= MAX_RATE_LIMIT_WAIT:
            time.sleep(wait + 1)
            continue
        break
    if r.is_error:
        try:
            message = r.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = r.text
        raise ProviderError(f"HTTP {r.status_code}: {str(message)[:300]}")
    return r.json()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


@dataclass
class Gemini:
    model: str
    api_key: str
    timeout: float = DEFAULT_TIMEOUT

    @property
    def name(self) -> str:
        return self.model

    def complete(self, system: str, user: str, photos: Sequence[Path]) -> str:
        parts: list[dict] = [{"text": user}]
        for i, jpeg in enumerate(images.as_jpegs(photos), start=1):
            parts.append({"text": f"Photo {i}:"})
            parts.append({"inline_data": {"mime_type": "image/jpeg", "data": _b64(jpeg)}})
        data = _post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            {"x-goog-api-key": self.api_key},
            {
                "system_instruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": parts}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    # With default thinking, Flash can take minutes to write 60 words.
                    "thinkingConfig": {"thinkingLevel": "low"},
                },
            },
            self.timeout,
        )
        try:
            out = data["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError) as e:
            raise ProviderError(f"no content in response: {str(data)[:300]}") from e
        return "".join(p.get("text", "") for p in out if not p.get("thought"))


@dataclass
class Groq:
    model: str
    api_key: str

    @property
    def name(self) -> str:
        return self.model

    def complete(self, system: str, user: str, photos: Sequence[Path]) -> str:
        # Groq's vision model accepts at most 3 images, so send one numbered grid.
        sheet = images.contact_sheet(photos)
        data = _post(
            "https://api.groq.com/openai/v1/chat/completions",
            {"Authorization": f"Bearer {self.api_key}"},
            {
                "model": self.model,
                "response_format": {"type": "json_object"},
                "reasoning_effort": "none",
                "max_completion_tokens": 900,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": [
                        {"type": "text", "text": f"{user}\nThe photos are combined in one labelled grid."},
                        {"type": "image_url",
                         "image_url": {"url": f"data:image/jpeg;base64,{_b64(sheet)}"}},
                    ]},
                ],
            },
        )
        return data["choices"][0]["message"]["content"] or ""
