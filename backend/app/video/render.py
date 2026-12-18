"""Render the finished ad: animated photos + voiceover + captions -> MP4."""

import shutil
import subprocess
import tempfile
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from ..config import ROOT
from ..voice.models import SceneTiming, Timeline
from .framing import MOTIONS, Shot
from .subtitles import CAPTION_STYLES, DEFAULT_STYLE, NO_CAPTIONS, choose_position, to_ass

SIZE = (1080, 1920)
FPS = 30
CROSSFADE = 0.4  # seconds
WORK_PREFIX = ".render-"  # scratch folders; one left behind by a crash is safe to delete


class RenderError(Exception):
    pass


@dataclass(frozen=True)
class Cut:
    """A stretch of the video that shows one photo. Times are in frames."""

    photo: int
    start: int
    end: int


def plan_cuts(scenes: Sequence[SceneTiming], fps: int) -> list[Cut]:
    cuts: list[Cut] = []
    for scene in scenes:
        start, end = round(scene.start * fps), round(scene.end * fps)
        if cuts and cuts[-1].photo == scene.photo:
            # Same photo as the previous scene: keep one continuous shot.
            cuts[-1] = Cut(scene.photo, cuts[-1].start, end)
        elif end > start:
            cuts.append(Cut(scene.photo, start, end))
    return cuts


def frames(cuts: Sequence[Cut], shots: Sequence[Shot], fade: int) -> Iterator[Image.Image]:
    """Every frame of the video, crossfading around each cut."""
    # Each fade is centered on its cut, and never longer than the shorter of the two shots.
    halves = [
        min(fade // 2, (a.end - a.start) // 2, (b.end - b.start) // 2)
        for a, b in zip(cuts, cuts[1:])
    ]
    lead = [0, *halves]  # how early each shot starts fading in
    tail = [*halves, 0]  # how long each shot lingers while fading out

    def draw(k: int, frame: int) -> Image.Image:
        first, last = cuts[k].start - lead[k], cuts[k].end + tail[k]
        return shots[k].draw((frame - first) / max(last - first - 1, 1))

    for k, cut in enumerate(cuts):
        for frame in range(cut.start, cut.end):
            if k > 0 and frame < cut.start + lead[k]:
                mix = (frame - (cut.start - lead[k]) + 0.5) / (2 * lead[k])
                yield Image.blend(draw(k - 1, frame), draw(k, frame), mix)
            elif k < len(cuts) - 1 and frame >= cut.end - tail[k]:
                mix = (frame - (cut.end - tail[k]) + 0.5) / (2 * tail[k])
                yield Image.blend(draw(k, frame), draw(k + 1, frame), mix)
            else:
                yield draw(k, frame)


def find_ffmpeg() -> str:
    local = ROOT / ".tools" / "ffmpeg" / "ffmpeg.exe"
    if local.is_file():
        return str(local)
    if found := shutil.which("ffmpeg"):
        return found
    raise RenderError("FFmpeg was not found. See the Setup section of the README.")


DEFAULT_MUSIC_VOLUME = 0.15
MUSIC_VOLUME_RANGE = (0.05, 0.5)
LOUDNESS = "loudnorm=I=-14:TP=-1.5:LRA=11"  # the loudness social apps expect


def filter_graph(captions: bool, music: bool, music_volume: float, seconds: float) -> str:
    """The FFmpeg filter graph: captions on the picture, and the voice (and music) into one track."""
    low, high = MUSIC_VOLUME_RANGE
    volume = min(high, max(low, music_volume))
    picture = "[0:v]" + ("subtitles=captions.ass," if captions else "")
    picture += "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[v]"
    if not music:
        return f"{picture};[1:a]{LOUDNESS}[a]"
    fade_out = max(0.0, seconds - 2.0)
    # The music is turned down further whenever the voice is speaking ("ducking"), fades in and
    # out, and loops if it is shorter than the ad.
    return (
        f"{picture};"
        "[1:a]asplit=2[voice][key];"
        f"[2:a]volume={volume:.3f},afade=t=in:d=1.5,afade=t=out:st={fade_out:.2f}:d=2[bed];"
        "[bed][key]sidechaincompress=threshold=0.04:ratio=10:attack=15:release=350[ducked];"
        f"[voice][ducked]amix=inputs=2:duration=first:normalize=0[mix];[mix]{LOUDNESS}[a]"
    )


def render_video(
    timeline: Timeline,
    photos: Sequence[Path],
    audio: Path,
    out: Path,
    size: tuple[int, int] = SIZE,
    fps: int = FPS,
    on_progress: Callable[[float], None] | None = None,
    caption_style: str = DEFAULT_STYLE,
    music: Path | None = None,
    music_volume: float = DEFAULT_MUSIC_VOLUME,
) -> Path:
    """Make the finished video. `music` is an optional backing track, quietly under the voice."""
    if caption_style != NO_CAPTIONS and caption_style not in CAPTION_STYLES:
        raise RenderError(f"unknown caption style {caption_style!r}")
    cuts = plan_cuts(timeline.scenes, fps)
    if not cuts:
        raise RenderError("the timeline has no scenes")
    for cut in cuts:
        if not 1 <= cut.photo <= len(photos):
            raise RenderError(f"the script uses photo {cut.photo}, but there are {len(photos)} photos")

    shots = [Shot(photos[c.photo - 1], size, MOTIONS[k % len(MOTIONS)]) for k, c in enumerate(cuts)]
    total = cuts[-1].end - cuts[0].start
    position = choose_position([shot.draw(0.5) for shot in shots])
    out = out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=out.parent, prefix=WORK_PREFIX) as tmp:
        work = Path(tmp)
        if caption_style != NO_CAPTIONS:
            (work / "captions.ass").write_text(
                to_ass(timeline.captions, position, CAPTION_STYLES[caption_style]), encoding="utf-8"
            )
        partial = work / "video.mp4"
        command = [
            find_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-",
            "-i", str(audio.resolve()),
            *(["-stream_loop", "-1", "-i", str(music.resolve())] if music else []),
            "-filter_complex", filter_graph(caption_style != NO_CAPTIONS, music is not None, music_volume, total / fps),
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "fast", "-crf", "19",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
            "-movflags", "+faststart", "-shortest", partial.name,
        ]
        with open(work / "ffmpeg.log", "w+b") as log:
            process = subprocess.Popen(command, cwd=work, stdin=subprocess.PIPE, stderr=log)
            try:
                for n, image in enumerate(frames(cuts, shots, round(CROSSFADE * fps)), start=1):
                    process.stdin.write(image.tobytes())
                    if on_progress:
                        on_progress(n / total)
                process.stdin.close()
            except (BrokenPipeError, OSError):
                pass  # FFmpeg exited early; its log explains why
            except BaseException:
                process.kill()
                process.wait()
                raise
            if process.wait() != 0:
                log.seek(0)
                detail = log.read().decode(errors="replace").strip()[-800:]
                raise RenderError(f"FFmpeg failed:\n{detail}")
        # Only replace the output once the new video is complete.
        partial.replace(out)
    return out
