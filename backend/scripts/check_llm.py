"""Phase 0 check: confirm the Gemini (with an image) and Groq keys work, and time them.

Reads keys from .env in the project root. Never prints them.
"""

import base64
import io
import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def gemini(key: str) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (256, 256), "red").save(buf, format="JPEG")
    model = os.getenv("GEMINI_MODEL") or "gemini-flash-latest"
    r = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": key},
        json={"contents": [{"parts": [
            {"text": "What color is this image? Answer in one word."},
            {"inline_data": {"mime_type": "image/jpeg",
                             "data": base64.b64encode(buf.getvalue()).decode()}},
        ]}]},
        timeout=60,
    )
    if r.is_error:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:400]}")
    parts = r.json()["candidates"][0]["content"]["parts"]
    answer = "".join(p.get("text", "") for p in parts).strip()
    if "red" not in answer.lower():
        raise RuntimeError(f"{model} replied {answer!r} to a red image")
    return f"{model} read the image ({answer})"


def groq(key: str) -> str:
    model = os.getenv("GROQ_MODEL") or "openai/gpt-oss-20b"
    r = httpx.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model,
              "messages": [{"role": "user", "content": "Reply with the single word: ready"}]},
        timeout=60,
    )
    if r.is_error:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:400]}")
    answer = (r.json()["choices"][0]["message"]["content"] or "").strip()
    if "ready" not in answer.lower():
        raise RuntimeError(f"{model} gave an unexpected reply: {answer!r}")
    return f"{model} replied ({answer})"


def main() -> int:
    failed = False
    for name, var, check in [("Gemini", "GEMINI_API_KEY", gemini), ("Groq", "GROQ_API_KEY", groq)]:
        key = os.getenv(var, "").strip()
        if not key:
            print(f"{name}: SKIPPED - {var} is empty in .env")
            failed = True
            continue
        t0 = time.perf_counter()
        try:
            detail = check(key)
        except Exception as e:
            print(f"{name}: FAILED - {str(e).replace(key, '***')}")
            failed = True
        else:
            print(f"{name}: OK in {time.perf_counter() - t0:.1f} s - {detail}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
