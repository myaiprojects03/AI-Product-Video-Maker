"""Phase 0 check: render a realistic vertical ad with FFmpeg and time it.

Three placeholder photos of different shapes, blurred background fill, slow zoom,
crossfades, burned-in captions and the Kokoro voiceover. Run check_tts.py first.
"""

import os
import subprocess
import time
from pathlib import Path

import soundfile as sf
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models" / "whisper"
os.environ.setdefault("HF_HOME", str(MODELS / "hf"))

from faster_whisper import WhisperModel  # noqa: E402  (must come after HF_HOME is set)

OUT = ROOT / "outputs" / "phase0"
BIN = ROOT / ".tools" / "ffmpeg"
W, H, FPS, FADE = 1080, 1920, 30, 0.5
PHOTOS = [
    ("landscape.jpg", (4000, 3000), "#c0563b"),
    ("square.jpg", (2000, 2000), "#2f6f6a"),
    ("portrait.jpg", (3000, 4000), "#4a4e8c"),
]


def make_photos() -> None:
    for name, size, color in PHOTOS:
        img = Image.new("RGB", size, color)
        d = ImageDraw.Draw(img)
        w, h = size
        d.ellipse((w * 0.25, h * 0.25, w * 0.75, h * 0.75), fill="#f2e8d5")
        d.rectangle((0, 0, w - 1, h - 1), outline="white", width=w // 60)
        img.save(OUT / name, quality=90)


def ass_time(t: float) -> str:
    cs = round(t * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def make_captions(audio: Path) -> None:
    model = WhisperModel("small.en", device="cpu", compute_type="int8", download_root=str(MODELS))
    segments, _ = model.transcribe(str(audio), word_timestamps=True)
    words = [w for s in segments for w in s.words]
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV",
        "Style: Cap,Arial,72,&H00FFFFFF,&H00000000,&H80000000,-1,1,5,0,2,120,120,520", "",
        "[Events]",
        "Format: Layer, Start, End, Style, Text",
    ]
    for i in range(0, len(words), 4):
        group = words[i : i + 4]
        text = "".join(w.word for w in group).strip()
        lines.append(f"Dialogue: 0,{ass_time(group[0].start)},{ass_time(group[-1].end)},Cap,{text}")
    (OUT / "captions.ass").write_text("\n".join(lines), encoding="utf-8")


def render(audio: Path) -> None:
    n = len(PHOTOS)
    total = sf.info(str(audio)).duration
    scene = (total + FADE * (n - 1)) / n
    frames = round(scene * FPS)

    args = [str(BIN / "ffmpeg.exe"), "-y", "-hide_banner", "-loglevel", "error"]
    for name, _, _ in PHOTOS:
        args += ["-i", name]
    args += ["-i", audio.name]

    graph = []
    for i in range(n):
        graph.append(
            f"[{i}:v]split[b{i}][f{i}];"
            f"[b{i}]scale={W // 4}:{H // 4}:force_original_aspect_ratio=increase,"
            f"crop={W // 4}:{H // 4},boxblur=12:2,scale={W * 2}:{H * 2}[bg{i}];"
            f"[f{i}]scale={W * 2}:{H * 2}:force_original_aspect_ratio=decrease[fg{i}];"
            f"[bg{i}][fg{i}]overlay=(W-w)/2:(H-h)/2,"
            f"zoompan=z='1+0.08*on/{frames}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2'"
            f":d={frames}:s={W}x{H}:fps={FPS},setsar=1,format=yuv420p[v{i}]"
        )
    last = "v0"
    for i in range(1, n):
        graph.append(
            f"[{last}][v{i}]xfade=transition=fade:duration={FADE}"
            f":offset={i * (frames / FPS - FADE):.3f}[x{i}]"
        )
        last = f"x{i}"
    graph.append(f"[{last}]subtitles=captions.ass[out]")

    args += [
        "-filter_complex", ";".join(graph), "-map", "[out]", "-map", f"{n}:a",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "sample.mp4",
    ]
    t0 = time.perf_counter()
    subprocess.run(args, cwd=OUT, check=True)
    took = time.perf_counter() - t0

    probe = subprocess.check_output(
        [str(BIN / "ffprobe.exe"), "-v", "error", "-show_entries",
         "stream=codec_name,width,height:format=duration", "-of", "default=nw=1", "sample.mp4"],
        cwd=OUT, text=True,
    )
    print(f"render: {took:.1f} s for a {total:.1f} s video")
    print(probe)


if __name__ == "__main__":
    audio = OUT / "voiceover.wav"
    make_photos()
    make_captions(audio)
    render(audio)
