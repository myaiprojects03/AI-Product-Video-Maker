"""Build the styled subtitle file that FFmpeg burns into the video."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageFilter

from ..voice.models import Caption

# Laid out on a 1080x1920 canvas; libass scales it to the real output size.
# TikTok, Reels and Shorts cover roughly the bottom fifth with the post text and
# the right edge with buttons, and a strip at the top with tabs, so both caption
# positions stay inside those areas.
MARGIN_SIDE = 140
WHITE = "&H00FFFFFF"
HIGHLIGHT = "&H0000D7FF"  # ASS colors are BGR: this is a warm yellow


@dataclass(frozen=True)
class CaptionStyle:
    font: str
    size: int
    highlight: str
    outline: int  # thickness of the dark edge, or the padding of the box
    shadow: int
    boxed: bool = False  # a dark panel behind the words instead of an edge around them


CAPTION_STYLES: dict[str, CaptionStyle] = {
    "bold": CaptionStyle("Arial Black", 92, HIGHLIGHT, outline=7, shadow=2),
    "clean": CaptionStyle("Arial", 84, "&H008AC54C", outline=5, shadow=1),  # white with a mint highlight
    "box": CaptionStyle("Arial Black", 78, HIGHLIGHT, outline=16, shadow=0, boxed=True),
}
DEFAULT_STYLE = "bold"
NO_CAPTIONS = "off"
FONT, FONT_SIZE = CAPTION_STYLES[DEFAULT_STYLE].font, CAPTION_STYLES[DEFAULT_STYLE].size


@dataclass(frozen=True)
class Position:
    alignment: int  # ASS numpad alignment: 2 is bottom center, 8 is top center
    margin: int  # distance from that edge of the frame
    band: tuple[int, int]  # the rows a two-line caption covers


BOTTOM = Position(alignment=2, margin=470, band=(1210, 1450))
TOP = Position(alignment=8, margin=250, band=(250, 490))


def choose_position(samples: Sequence[Image.Image]) -> Position:
    """Put captions wherever they're least likely to cover the product.

    One position is used for the whole ad, judged by its worst shot. Bottom is the
    convention, so top has to be clearly emptier to win.
    """

    def busyness(position: Position) -> float:
        worst = 0.0
        for image in samples:
            small = image.convert("L").resize((270, 480)).filter(ImageFilter.GaussianBlur(1))
            a = np.asarray(small, dtype=np.float32)
            gy, gx = np.gradient(a)
            top, bottom = (row // 4 for row in position.band)
            band = np.hypot(gx, gy)[top:bottom, MARGIN_SIDE // 4 : (1080 - MARGIN_SIDE) // 4]
            worst = max(worst, float(band.mean()))
        return worst

    return TOP if busyness(TOP) < 0.7 * busyness(BOTTOM) else BOTTOM


def _header(position: Position, style: CaptionStyle) -> str:
    # BorderStyle 3 draws a box in the outline colour (kept solid: see-through boxes stack up where
    # the highlighted word splits the line into pieces); 1 draws an edge around each letter.
    border, edge = (3, "&H00262626") if style.boxed else (1, "&H00101010")
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV
Style: Caption,{style.font},{style.size},{WHITE},{edge},&H80000000,-1,{border},{style.outline},{style.shadow},{position.alignment},{MARGIN_SIDE},{MARGIN_SIDE},{position.margin}

[Events]
Format: Layer, Start, End, Style, Text
"""


def _time(seconds: float) -> str:
    cs = round(seconds * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def _escape(text: str) -> str:
    # Braces start style overrides in ASS and a backslash starts an escape.
    return text.replace("\\", "/").replace("{", "(").replace("}", ")")


def to_ass(
    captions: Sequence[Caption], position: Position = BOTTOM, style: CaptionStyle = CAPTION_STYLES[DEFAULT_STYLE]
) -> str:
    """One event per word, showing the whole caption with that word highlighted."""
    lines = []
    for caption in captions:
        words = caption.words
        for i, word in enumerate(words):
            start = caption.start if i == 0 else word.start
            end = caption.end if i == len(words) - 1 else words[i + 1].start
            if round(end * 100) <= round(start * 100):
                continue
            text = " ".join(
                f"{{\\c{style.highlight}}}{_escape(w.text)}{{\\c{WHITE}}}" if j == i else _escape(w.text)
                for j, w in enumerate(words)
            )
            lines.append(f"Dialogue: 0,{_time(start)},{_time(end)},Caption,{text}")
    return _header(position, style) + "\n".join(lines) + "\n"
