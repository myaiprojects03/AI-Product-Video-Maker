"""Make a finished video ad from a product folder.

The folder holds 1-10 photos and a brief.json. The first time you run this it writes
the script and shows it to you; nothing is rendered until you approve it.

    python backend/scripts/make_ad.py outputs/my-products
    python backend/scripts/make_ad.py outputs/my-products --voice am_michael
    python backend/scripts/make_ad.py outputs/my-products --new-script

To change the wording, edit outputs/scripts/<folder name>.json and run it again.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from pydantic import ValidationError  # noqa: E402

from app.script import ProductBrief, Script, ScriptGenerationError, generate_script  # noqa: E402
from app.video import RenderError, render_video  # noqa: E402
from app.voice import build_voiceover  # noqa: E402
from app.voice.tts import DEFAULT_VOICE, VOICES  # noqa: E402

IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp"}


class UserError(Exception):
    pass


def write_script(folder: Path, path: Path) -> None:
    brief_path = folder / "brief.json"
    if not brief_path.is_file():
        raise UserError(f"There's no brief.json in {folder}. Add one with the product's name and features.")
    try:
        brief = ProductBrief.model_validate_json(brief_path.read_text(encoding="utf-8"))
    except ValidationError as e:
        raise UserError(f"brief.json needs fixing:\n{e}") from e
    photos = sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGE_TYPES)
    print("Writing the script (usually 10-45 seconds)...", flush=True)
    try:
        result = generate_script(brief, photos)
    except (ScriptGenerationError, ValueError) as e:
        raise UserError(str(e)) from e
    path.parent.mkdir(parents=True, exist_ok=True)
    saved = result.model_dump() | {"photos": [p.name for p in photos]}
    path.write_text(json.dumps(saved, indent=2, ensure_ascii=False), encoding="utf-8")


def load_script(folder: Path, path: Path) -> tuple[Script, list[Path], list[str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        script = Script.model_validate(data["script"])
        photos = [folder / name for name in data["photos"]]
    except (json.JSONDecodeError, KeyError, TypeError, ValidationError) as e:
        raise UserError(f"{path} is not a valid script file. Fix it, or run again with --new-script.\n{e}") from e
    for photo in photos:
        if not photo.is_file():
            raise UserError(f"{photo.name} is no longer in {folder}. Run again with --new-script.")
    for i, scene in enumerate(script.scenes, start=1):
        if not 1 <= scene.photo <= len(photos):
            raise UserError(f"Scene {i} uses photo {scene.photo}, but there are {len(photos)} photos.")
    return script, photos, data.get("warnings", [])


def show(script: Script, photos: list[Path], warnings: list[str]) -> None:
    print()
    for i, scene in enumerate(script.scenes, start=1):
        print(f"  {i}. {scene.role.upper():<8} [{photos[scene.photo - 1].name}]")
        print(f"     {scene.voiceover}\n")
    for warning in warnings:
        print(f"  CHECK THIS: {warning}")
    if warnings:
        print()


def approved(path: Path) -> bool:
    if not sys.stdin.isatty():
        print("Review the script above, then run again with --yes to make the video.")
        return False
    answer = input("Make the video with this script? [y/n] ").strip().lower()
    if answer in ("y", "yes"):
        return True
    print(f"\nStopped. To change the wording, edit {path}\nand run this command again.")
    return False


def progress(fraction: float) -> None:
    print(f"\r  rendering {fraction:4.0%}", end="", flush=True)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    voices = "\n".join(f"  {k:<11} {v}" for k, v in VOICES.items())
    parser = argparse.ArgumentParser(
        description=__doc__, epilog=f"voices:\n{voices}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("folder", type=Path)
    parser.add_argument("--voice", default=DEFAULT_VOICE, choices=VOICES, metavar="NAME")
    parser.add_argument("--speed", type=float, default=1.0, help="0.7 (slower) to 1.5 (faster)")
    parser.add_argument("--new-script", action="store_true", help="throw away the saved script and write a new one")
    parser.add_argument("--yes", action="store_true", help="skip the approval question")
    args = parser.parse_args()

    folder = args.folder.resolve()
    if not folder.is_dir():
        print(f"Folder not found: {args.folder}")
        return 1
    name = folder.name
    script_path = ROOT / "outputs" / "scripts" / f"{name}.json"

    try:
        if args.new_script or not script_path.exists():
            write_script(folder, script_path)
        script, photos, warnings = load_script(folder, script_path)
        show(script, photos, warnings)
        if not (args.yes or approved(script_path)):
            return 0

        t0 = time.perf_counter()
        print("Recording the voiceover and timing the captions...", flush=True)
        audio_dir = ROOT / "outputs" / "voiceover" / name
        timeline = build_voiceover(script.scenes, audio_dir, args.voice, args.speed)
        out = render_video(
            timeline, photos, audio_dir / "voiceover.wav",
            ROOT / "outputs" / "videos" / f"{name}.mp4", on_progress=progress,
        )
    except (UserError, RenderError, ValueError) as e:
        print(f"\n{e}")
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.")
        return 130

    for warning in timeline.warnings:
        print(f"\n  CHECK THIS: {warning}")
    print(f"\n\nDone in {time.perf_counter() - t0:.0f} s: {timeline.duration:.0f} second ad")
    print(f"  {out.relative_to(ROOT)}")
    if hasattr(os, "startfile") and not os.environ.get("NO_OPEN"):
        os.startfile(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
