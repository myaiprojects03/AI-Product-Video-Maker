"""Check and clean up uploaded photos.

Uploads are untrusted. Each one is decoded as a real image (the file name and the
declared type are ignored), limited in size, and re-saved. Re-saving also applies the
camera's rotation, converts to standard sRGB colors, and drops all metadata, including
the GPS location phones embed.
"""

import io
from dataclasses import dataclass
from typing import BinaryIO

from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError

MAX_FILES = 10
MAX_BYTES = 25 * 1024 * 1024
MAX_PIXELS = 80_000_000
MIN_LONG_SIDE = 600
MAX_SIDE = 3000  # plenty for a 1080x1920 video, even zoomed in
THUMB_SIDE = 480
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}

_SRGB = ImageCms.createProfile("sRGB")


class UploadError(ValueError):
    """The user's upload can't be used. The message says why, in plain words."""


@dataclass
class ProcessedPhoto:
    full: bytes
    thumb: bytes


def _label(name: str | None) -> str:
    name = (name or "a file").replace("\\", "/").rsplit("/", 1)[-1]
    return f'"{name[:50]}"'


def read_limited(file: BinaryIO, name: str | None) -> bytes:
    data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise UploadError(f"{_label(name)} is larger than {MAX_BYTES // 2**20} MB.")
    return data


def _to_srgb(img: Image.Image) -> Image.Image:
    profile = img.info.get("icc_profile")
    if not profile or img.mode not in ("RGB", "CMYK", "L"):
        return img
    try:
        source = ImageCms.ImageCmsProfile(io.BytesIO(profile))
        return ImageCms.profileToProfile(img, source, _SRGB, outputMode="RGB")
    except (ImageCms.PyCMSError, OSError, ValueError):
        return img  # an unreadable profile is common; the photo is still fine


def _jpeg(img: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)  # no exif= or icc_profile=, so none is kept
    return buf.getvalue()


def process_photo(data: bytes, name: str | None) -> ProcessedPhoto:
    label = _label(name)
    try:
        img = Image.open(io.BytesIO(data))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise UploadError(f"{label} isn't a photo we can read. Use a JPEG, PNG or WebP.") from None
    if img.format not in ALLOWED_FORMATS:
        raise UploadError(f"{label} is a {img.format} file. Use a JPEG, PNG or WebP.")
    if img.width * img.height > MAX_PIXELS:
        raise UploadError(f"{label} is too large ({img.width}x{img.height} pixels).")
    try:
        img.load()
        img = ImageOps.exif_transpose(img)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise UploadError(f"{label} looks damaged or incomplete.") from None
    if max(img.size) < MIN_LONG_SIDE:
        raise UploadError(
            f"{label} is too small ({img.width}x{img.height}). "
            f"It needs to be at least {MIN_LONG_SIDE} pixels on its longest side."
        )

    if img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info:
        rgba = img.convert("RGBA")
        flat = Image.new("RGB", rgba.size, "white")
        flat.paste(rgba, mask=rgba.getchannel("A"))
        img = flat
    img = _to_srgb(img).convert("RGB")

    full = img.copy()
    full.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    thumb = img.copy()
    thumb.thumbnail((THUMB_SIDE, THUMB_SIDE), Image.Resampling.LANCZOS)
    return ProcessedPhoto(full=_jpeg(full, 92), thumb=_jpeg(thumb, 80))


def process_uploads(files: list[tuple[str | None, BinaryIO]]) -> list[ProcessedPhoto]:
    if not files:
        raise UploadError("Add at least one photo.")
    if len(files) > MAX_FILES:
        raise UploadError(f"That's {len(files)} photos. The limit is {MAX_FILES}.")
    return [process_photo(read_limited(file, name), name) for name, file in files]
