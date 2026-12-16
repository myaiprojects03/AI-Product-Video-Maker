"""Prepare product photos for sending to a vision model."""

import io
import math
from collections.abc import Sequence
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


def _open(path: Path, max_side: int) -> Image.Image:
    with Image.open(path) as raw:
        img = ImageOps.exif_transpose(raw)  # phone photos are often stored sideways
        img.thumbnail((max_side, max_side))
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            flat = Image.new("RGB", img.size, "white")
            flat.paste(img, mask=img.getchannel("A"))
            return flat
        return img.convert("RGB")


def _jpeg(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def as_jpegs(paths: Sequence[Path], max_side: int = 768) -> list[bytes]:
    return [_jpeg(_open(p, max_side)) for p in paths]


def contact_sheet(paths: Sequence[Path], cell: int = 384) -> bytes:
    """All photos in one numbered grid, for models that limit images per request."""
    cols = math.ceil(math.sqrt(len(paths)))
    rows = math.ceil(len(paths) / cols)
    label_h = 44
    sheet = Image.new("RGB", (cols * cell, rows * (cell + label_h)), "white")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=30)
    for i, path in enumerate(paths):
        img = _open(path, cell - 12)
        x, y = (i % cols) * cell, (i // cols) * (cell + label_h)
        draw.text((x + cell // 2, y + label_h // 2), f"Photo {i + 1}", "black", font, anchor="mm")
        sheet.paste(img, (x + (cell - img.width) // 2, y + label_h + (cell - img.height) // 2))
    return _jpeg(sheet)
