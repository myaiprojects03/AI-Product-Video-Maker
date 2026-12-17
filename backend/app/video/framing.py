"""Fit a photo of any shape into a vertical frame, and animate it.

If a photo is close enough to 9:16 it fills the frame. Otherwise some of the excess
is cropped away to keep the product large, and the space that remains is filled
with a blurred copy of the photo.
"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps

MAX_FULL_BLEED_CROP = 0.20  # fill the frame if that loses no more than this much of the photo
MAX_CROP = 0.28  # otherwise, crop at most this much before blur-filling
ZOOM = 0.08
PAN_ZOOM = 0.10


@dataclass(frozen=True)
class Motion:
    zoom_from: float
    zoom_to: float
    pan_from: float  # -1 is the far left of the available slack, 1 the far right
    pan_to: float


MOTIONS = [
    Motion(1.0, 1 + ZOOM, 0, 0),  # push in
    Motion(1 + ZOOM, 1.0, 0, 0),  # pull out
    Motion(1 + PAN_ZOOM, 1 + PAN_ZOOM, -0.35, 0.35),  # drift right
    Motion(1.0, 1 + ZOOM, 0, 0),
    Motion(1 + PAN_ZOOM, 1 + PAN_ZOOM, 0.35, -0.35),  # drift left
]


def window_size(photo: tuple[int, int], frame: tuple[int, int]) -> tuple[int, int]:
    """The on-screen size of the sharp part of the photo."""
    pw, ph = photo
    fw, fh = frame
    photo_ratio, frame_ratio = pw / ph, fw / fh
    lost = 1 - min(photo_ratio, frame_ratio) / max(photo_ratio, frame_ratio)
    if lost <= MAX_FULL_BLEED_CROP:
        return fw, fh
    if photo_ratio > frame_ratio:  # wider than the frame: crop the sides a bit
        ratio = max(photo_ratio * (1 - MAX_CROP), frame_ratio)
        return fw, min(fh, round(fw / ratio))
    ratio = min(photo_ratio / (1 - MAX_CROP), frame_ratio)  # taller than the frame
    return min(fw, round(fh * ratio)), fh


def focus_point(img: Image.Image) -> tuple[float, float]:
    """Roughly where the subject is, as fractions of width and height.

    Product photos tend to have detail on the product and little elsewhere, so
    this takes the center of mass of the strongest edges.
    """
    small = img.convert("L")
    small.thumbnail((256, 256))
    a = np.asarray(small.filter(ImageFilter.GaussianBlur(1)), dtype=np.float32)
    gy, gx = np.gradient(a)
    energy = np.hypot(gx, gy)
    energy[energy < np.percentile(energy, 90)] = 0
    total = energy.sum()
    if total <= 0:
        return 0.5, 0.5
    ys, xs = np.indices(energy.shape)
    return (
        float((xs * energy).sum() / total / max(energy.shape[1] - 1, 1)),
        float((ys * energy).sum() / total / max(energy.shape[0] - 1, 1)),
    )


def crop_to_ratio(img: Image.Image, ratio: float, focus: tuple[float, float]) -> Image.Image:
    """The largest crop with the given width/height ratio, centered on focus where possible."""
    w, h = img.size
    cw, ch = (round(h * ratio), h) if w / h > ratio else (w, round(w / ratio))
    left = min(max(round(focus[0] * w - cw / 2), 0), w - cw)
    top = min(max(round(focus[1] * h - ch / 2), 0), h - ch)
    return img.crop((left, top, left + cw, top + ch))


def _background(img: Image.Image, frame: tuple[int, int]) -> Image.Image:
    fw, fh = frame
    small = crop_to_ratio(img, fw / fh, (0.5, 0.5)).resize((fw // 8, fh // 8))
    small = small.filter(ImageFilter.GaussianBlur(max(fw // 180, 1)))
    blurred = small.resize(frame, Image.Resampling.BICUBIC)
    return Image.blend(blurred, Image.new("RGB", frame, "black"), 0.10)


def _feather(size: tuple[int, int], frame: tuple[int, int]) -> Image.Image | None:
    """A mask that softens the edges where the photo meets the blurred background."""
    w, h = size
    edge = max(round(min(frame) * 0.09), 1)

    def ramp(length: int, active: bool) -> np.ndarray:
        r = np.ones(length, np.float32)
        if active:
            n = min(edge, length // 2)
            t = np.linspace(0, 1, n, dtype=np.float32)
            t = t * t * (3 - 2 * t)
            r[:n], r[length - n :] = t, t[::-1]
        return r

    if size == frame:
        return None
    mask = np.outer(ramp(h, h < frame[1]), ramp(w, w < frame[0]))
    return Image.fromarray((mask * 255).astype(np.uint8), "L")


class Shot:
    """One photo, ready to be drawn at any point in its animation."""

    def __init__(self, path: Path, frame: tuple[int, int], motion: Motion):
        with Image.open(path) as raw:
            img = ImageOps.exif_transpose(raw)
            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGBA")
                flat = Image.new("RGB", img.size, "white")
                flat.paste(img, mask=img.getchannel("A"))
                img = flat
            else:
                img = img.convert("RGB")

        self.frame = frame
        self.motion = motion
        self.window = window_size(img.size, frame)
        ww, wh = self.window
        img = crop_to_ratio(img, ww / wh, focus_point(img))

        # Camera photos are huge. Keep only the resolution the deepest zoom needs.
        max_zoom = max(motion.zoom_from, motion.zoom_to)
        if img.width > ww * max_zoom:
            img = img.resize((round(ww * max_zoom), round(wh * max_zoom)), Image.Resampling.LANCZOS)
        self.source = img
        self.position = ((frame[0] - ww) // 2, (frame[1] - wh) // 2)
        self.mask = _feather(self.window, frame)
        self.background = None if self.mask is None else _background(img, frame)

    def draw(self, progress: float) -> Image.Image:
        t = min(max(progress, 0.0), 1.0)
        t = 0.5 * t + 0.5 * (t * t * (3 - 2 * t))  # gentle ease, without stopping dead
        m = self.motion
        zoom = m.zoom_from + (m.zoom_to - m.zoom_from) * t
        pan = m.pan_from + (m.pan_to - m.pan_from) * t
        w, h = self.source.size
        cw, ch = w / zoom, h / zoom
        left = (w - cw) / 2 * (1 + pan)
        top = (h - ch) / 2
        sharp = self.source.resize(
            self.window, Image.Resampling.BICUBIC, box=(left, top, left + cw, top + ch)
        )
        if self.background is None:
            return sharp
        out = self.background.copy()
        out.paste(sharp, self.position, self.mask)
        return out
