"""Settings read from the environment and the project's .env file."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def get(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default
