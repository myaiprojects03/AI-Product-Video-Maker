"""Generate an ad script for a product folder.

A product folder contains brief.json and 1-10 photos. Photos are numbered in filename order.

    python backend/scripts/make_script.py backend/samples/travel-mug
    python backend/scripts/make_script.py backend/samples/travel-mug --only groq
"""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from pydantic import ValidationError  # noqa: E402

from app.script import ProductBrief, ScriptGenerationError, generate_script  # noqa: E402
from app.script.generator import default_fact_checker, default_providers  # noqa: E402

IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp"}


def main() -> int:
    # The Windows console defaults to cp1252, which can't print characters models often use.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--only", metavar="TEXT", help="use only models whose name contains TEXT, e.g. groq's 'qwen'")
    args = parser.parse_args()

    brief_path = args.folder / "brief.json"
    if not brief_path.is_file():
        print(f"No brief.json in {args.folder}")
        return 1
    try:
        brief = ProductBrief.model_validate_json(brief_path.read_text(encoding="utf-8"))
    except ValidationError as e:
        print(f"brief.json is invalid:\n{e}")
        return 1
    photos = sorted(p for p in args.folder.iterdir() if p.suffix.lower() in IMAGE_TYPES)

    providers = default_providers()
    if args.only:
        wanted = "qwen" if args.only.lower() == "groq" else args.only.lower()
        providers = [p for p in providers if wanted in p.name.lower()]

    t0 = time.perf_counter()
    try:
        result = generate_script(brief, photos, providers, default_fact_checker())
    except (ScriptGenerationError, ValueError) as e:
        print(e)
        return 1

    for failure in result.failed_attempts:
        print(f"  (skipped) {failure}")
    s = result.script
    print(f"\n{brief.name}  |  {result.provider}  |  {s.word_count} words  |  {time.perf_counter() - t0:.1f} s\n")
    for i, scene in enumerate(s.scenes, start=1):
        print(f"  {i}. {scene.role.upper():<8} [{photos[scene.photo - 1].name}]")
        print(f"     {scene.voiceover}\n")

    for warning in result.warnings:
        print(f"  CHECK THIS: {warning}")
    if result.warnings:
        print()

    out = ROOT / "outputs" / "scripts" / f"{args.folder.resolve().name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    saved = result.model_dump() | {"photos": [p.name for p in photos]}
    out.write_text(json.dumps(saved, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved to {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
