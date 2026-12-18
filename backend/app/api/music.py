"""Background music that a person uploads for their own ad.

The upload is untrusted. It is checked before it is used, and converted to a plain AAC file,
which also throws away cover art and tags and proves the file can really be decoded.
"""

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import BinaryIO

from ..video.render import RenderError, find_ffmpeg

MAX_BYTES = 20 * 1024 * 1024
MIN_SECONDS = 8  # shorter than this would loop obviously under a 15 to 30 second ad
MAX_SECONDS = 15 * 60

# Playlists and "concat" files can point FFmpeg at other files on this computer, so only
# ordinary audio containers are accepted.
ALLOWED_FORMATS = {"mp3", "wav", "ogg", "flac", "mov", "mp4", "m4a", "aac", "matroska", "webm", "aiff", "opus"}


class MusicError(Exception):
    """The file can't be used. The message is safe to show."""


def find_ffprobe() -> str:
    ffmpeg = Path(find_ffmpeg())
    for name in ("ffprobe.exe", "ffprobe"):
        if (ffmpeg.parent / name).is_file():
            return str(ffmpeg.parent / name)
    if found := shutil.which("ffprobe"):
        return found
    raise RenderError("FFprobe was not found. See the Setup section of the README.")


def _label(name: str | None) -> str:
    return re.sub(r"[^\w .,()'-]", "", Path(name or "").name)[:60].strip() or "the music file"


def probe(path: Path) -> tuple[set[str], float, bool]:
    """(container formats, seconds, has an audio track) of a file, without playing it."""
    done = subprocess.run(
        [find_ffprobe(), "-v", "error", "-protocol_whitelist", "file", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, timeout=30,
    )
    if done.returncode:
        raise MusicError("That doesn't look like an audio file.")
    info = json.loads(done.stdout or "{}")
    formats = set((info.get("format", {}).get("format_name") or "").split(","))
    has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
    try:
        seconds = float(info.get("format", {}).get("duration") or 0)
    except ValueError:
        seconds = 0.0
    return formats, seconds, has_audio


def process_music(name: str | None, file: BinaryIO, dest: Path) -> str:
    """Check the upload and write it to `dest` as AAC. Returns a name to show the person."""
    label = _label(name)
    data = file.read(MAX_BYTES + 1)
    if not data:
        raise MusicError(f"{label} is empty.")
    if len(data) > MAX_BYTES:
        raise MusicError(f"{label} is larger than {MAX_BYTES // 2**20} MB.")

    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".music-") as tmp:
        raw, out = Path(tmp) / "upload", Path(tmp) / "music.m4a"  # no extension: the name is never trusted
        raw.write_bytes(data)
        try:
            formats, seconds, has_audio = probe(raw)
        except subprocess.TimeoutExpired:
            raise MusicError(f"{label} took too long to read.") from None
        if not has_audio or not formats & ALLOWED_FORMATS:
            raise MusicError(f"{label} isn't an audio file we can use. Try an MP3, WAV, M4A or similar.")
        if seconds < MIN_SECONDS:
            raise MusicError(f"{label} is too short. Use a track of at least {MIN_SECONDS} seconds.")
        if seconds > MAX_SECONDS:
            raise MusicError(f"{label} is too long. Use a track under {MAX_SECONDS // 60} minutes.")
        done = subprocess.run(
            [find_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "file",
             "-i", str(raw), "-vn", "-map_metadata", "-1", "-ac", "2", "-ar", "48000",
             "-c:a", "aac", "-b:a", "160k", str(out)],
            capture_output=True, timeout=120,
        )
        if done.returncode or not out.is_file():
            raise MusicError(f"{label} couldn't be read. It may be damaged.")
        out.replace(dest)
    return label
