"""Turn a generated script into a voiceover and synced captions.

    python backend/scripts/make_voiceover.py outputs/scripts/travel-mug.json
    python backend/scripts/make_voiceover.py outputs/scripts/travel-mug.json --voice am_michael --speed 1.1 --preview

You can edit the "voiceover" lines in the script file first; that's what gets spoken and captioned.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from pydantic import ValidationError  # noqa: E402

from app.script import Script  # noqa: E402
from app.voice import build_voiceover  # noqa: E402
from app.voice.tts import DEFAULT_VOICE, VOICES  # noqa: E402


def make_preview(out_dir: Path, duration: float) -> Path:
    """A plain video with the audio and captions, for checking the sync by eye."""
    ffmpeg = ROOT / ".tools" / "ffmpeg" / "ffmpeg.exe"
    style = "Fontname=Arial,Fontsize=16,Bold=1,Outline=1,Alignment=2,MarginV=130"
    subprocess.run(
        [
            str(ffmpeg), "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c=0x1c1c22:s=540x960:r=30:d={duration:.3f}",
            "-i", "voiceover.wav",
            "-vf", f"subtitles=captions.srt:force_style='{style}'",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", "-movflags", "+faststart", "preview.mp4",
        ],
        cwd=out_dir, check=True,
    )
    return out_dir / "preview.mp4"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    voices = "\n".join(f"  {k:<11} {v}" for k, v in VOICES.items())
    parser = argparse.ArgumentParser(
        description=__doc__, epilog=f"voices:\n{voices}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("script", type=Path, help="a .json file from outputs/scripts")
    parser.add_argument("--voice", default=DEFAULT_VOICE, choices=VOICES, metavar="NAME")
    parser.add_argument("--speed", type=float, default=1.0, help="0.7 (slower) to 1.5 (faster)")
    parser.add_argument("--preview", action="store_true", help="also make preview.mp4 and open it")
    args = parser.parse_args()

    try:
        data = json.loads(args.script.read_text(encoding="utf-8"))
        script = Script.model_validate(data["script"])
    except FileNotFoundError:
        print(f"File not found: {args.script}")
        return 1
    except (json.JSONDecodeError, KeyError, TypeError, ValidationError) as e:
        print(f"{args.script} is not a valid script file:\n{e}")
        return 1

    out_dir = ROOT / "outputs" / "voiceover" / args.script.stem
    t0 = time.perf_counter()
    try:
        timeline = build_voiceover(script.scenes, out_dir, args.voice, args.speed)
    except ValueError as e:
        print(e)
        return 1

    print(f"\n{timeline.duration:.1f} s of audio, {len(timeline.captions)} captions, "
          f"made in {time.perf_counter() - t0:.0f} s\n")
    for c in timeline.captions:
        print(f"  {c.start:5.2f} - {c.end:5.2f}   {c.text}")
    for warning in timeline.warnings:
        print(f"\n  CHECK THIS: {warning}")
    print(f"\nSaved to {out_dir.relative_to(ROOT)}")

    if args.preview:
        preview = make_preview(out_dir, timeline.duration)
        print(f"Preview: {preview.relative_to(ROOT)}")
        if hasattr(os, "startfile") and not os.environ.get("NO_OPEN"):
            os.startfile(preview)
    return 0


if __name__ == "__main__":
    sys.exit(main())
