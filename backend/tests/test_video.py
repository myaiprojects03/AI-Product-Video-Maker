import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from PIL import Image

from app.video import RenderError, render_video
from app.video.framing import MOTIONS, Shot, crop_to_ratio, focus_point, window_size
from app.video.render import Cut, find_ffmpeg, frames, plan_cuts
from app.video.subtitles import BOTTOM, HIGHLIGHT, TOP, choose_position, to_ass
from app.voice.models import Caption, SceneTiming, Timeline, Word

FRAME = (1080, 1920)


# --- framing ---

@pytest.mark.parametrize("photo", [(1080, 1920), (4435, 6649), (900, 1500)])
def test_near_vertical_photos_fill_the_frame(photo):
    assert window_size(photo, FRAME) == FRAME


@pytest.mark.parametrize("photo", [(3648, 2736), (7952, 5304), (2000, 2000), (6000, 2000)])
def test_wide_photos_keep_full_width_and_crop_only_so_much(photo):
    w, h = window_size(photo, FRAME)
    assert w == 1080 and h < 1920
    kept = (photo[0] / photo[1]) / (w / h)
    assert 1 / kept >= 0.719


def test_very_tall_photo_is_pillarboxed():
    w, h = window_size((600, 4000), FRAME)
    assert h == 1920 and w < 1080


def test_crop_follows_the_focus_point_without_leaving_the_photo():
    img = Image.new("L", (1000, 500))
    img.paste(255, (900, 0, 1000, 500))
    assert crop_to_ratio(img, 1.0, (0.95, 0.5)).getpixel((499, 250)) == 255
    assert crop_to_ratio(img, 1.0, (0.0, 0.5)).getpixel((499, 250)) == 0


def test_focus_point_finds_an_off_center_subject():
    a = np.full((400, 800), 128, np.uint8)
    a[150:250, 600:700] = np.indices((100, 100)).sum(0) // 10 % 2 * 255
    x, y = focus_point(Image.fromarray(a))
    assert 0.7 < x < 0.9 and 0.35 < y < 0.65


def test_flat_photo_focuses_on_the_middle():
    assert focus_point(Image.new("L", (100, 100), 128)) == (0.5, 0.5)


@pytest.mark.parametrize("photo_size", [(400, 300), (300, 533), (100, 700), (64, 64)])
@pytest.mark.parametrize("motion", MOTIONS)
def test_every_shape_and_motion_draws_a_full_frame(tmp_path, photo_size, motion):
    path = tmp_path / "p.png"
    Image.new("RGBA", photo_size, "orange").save(path)
    shot = Shot(path, (108, 192), motion)
    for progress in (0, 0.5, 1):
        image = shot.draw(progress)
        assert image.size == (108, 192) and image.mode == "RGB"


# --- cuts and crossfades ---

def scene(photo, start, end):
    return SceneTiming(role="benefit", photo=photo, voiceover="x", start=start, end=end)


def test_consecutive_scenes_with_the_same_photo_become_one_cut():
    cuts = plan_cuts([scene(1, 0, 2), scene(1, 2, 5), scene(2, 5, 7), scene(1, 7, 9)], fps=10)
    assert cuts == [Cut(1, 0, 50), Cut(2, 50, 70), Cut(1, 70, 90)]


class Solid:
    def __init__(self, value):
        self.value = value
        self.progress = []

    def draw(self, progress):
        self.progress.append(progress)
        return Image.new("L", (1, 1), self.value)


def test_frame_count_is_unchanged_by_crossfades():
    cuts = [Cut(1, 0, 40), Cut(2, 40, 43), Cut(3, 43, 100)]
    assert len(list(frames(cuts, [Solid(0), Solid(100), Solid(200)], fade=12))) == 100


def test_crossfade_moves_smoothly_from_one_shot_to_the_next():
    values = [f.getpixel((0, 0)) for f in frames([Cut(1, 0, 30), Cut(2, 30, 60)], [Solid(0), Solid(240)], fade=12)]
    assert values[:24] == [0] * 24
    assert values[36:] == [240] * 24
    assert values[24:36] == sorted(set(values[24:36]))


def test_animation_progress_stays_in_range():
    shots = [Solid(0), Solid(100)]
    list(frames([Cut(1, 0, 30), Cut(2, 30, 60)], shots, fade=12))
    for shot in shots:
        assert min(shot.progress) == 0 and max(shot.progress) == 1


# --- subtitles ---

def caption(*words):
    items = [Word(text=t, start=s, end=e) for t, s, e in words]
    return Caption(start=items[0].start, end=items[-1].end, words=items)


def test_each_word_is_highlighted_in_turn():
    ass = to_ass([caption(("Grab", 1.0, 1.4), ("yours", 1.5, 2.0))])
    events = [line for line in ass.splitlines() if line.startswith("Dialogue")]
    assert len(events) == 2
    assert events[0].startswith("Dialogue: 0,0:00:01.00,0:00:01.50,Caption,")
    assert events[1].startswith("Dialogue: 0,0:00:01.50,0:00:02.00,Caption,")
    assert f"{{\\c{HIGHLIGHT}}}Grab" in events[0]
    assert f"{{\\c{HIGHLIGHT}}}yours" in events[1]


def test_text_cannot_inject_subtitle_commands():
    ass = to_ass([caption((r"{\fs500}big\N", 0.0, 1.0))])
    assert r"\fs500" not in ass and r"big\N" not in ass


def test_zero_length_words_are_skipped():
    ass = to_ass([caption(("a", 1.0, 1.0), ("b", 1.0, 2.0))])
    assert ass.count("Dialogue") == 1


def frame_with_detail(top: int, bottom: int) -> Image.Image:
    a = np.full((1920, 1080), 128, np.uint8)
    rows = np.indices((bottom - top, 1080)).sum(0) // 24 % 2 * 255
    a[top:bottom] = rows
    return Image.fromarray(a).convert("RGB")


def test_captions_move_to_the_top_when_the_product_is_at_the_bottom():
    assert choose_position([frame_with_detail(1100, 1600)]) == TOP


def test_captions_stay_at_the_bottom_when_the_product_is_at_the_top():
    assert choose_position([frame_with_detail(200, 600)]) == BOTTOM


def test_captions_stay_at_the_bottom_when_neither_area_is_clearly_better():
    assert choose_position([Image.new("RGB", (1080, 1920), "gray")]) == BOTTOM


def test_one_bad_shot_is_enough_to_rule_out_a_position():
    samples = [frame_with_detail(200, 600), frame_with_detail(1100, 1600), frame_with_detail(1100, 1600)]
    bottom_only = [frame_with_detail(1100, 1600)]
    assert choose_position(bottom_only) == TOP
    assert choose_position(samples) == BOTTOM


# --- a real, tiny render ---

def _has_ffmpeg():
    try:
        find_ffmpeg()
        return True
    except RenderError:
        return False


needs_ffmpeg = pytest.mark.skipif(not _has_ffmpeg(), reason="FFmpeg is not installed")


def make_inputs(tmp_path, photo=2):
    photos = []
    for i, size in enumerate([(400, 300), (300, 500)], start=1):
        path = tmp_path / f"{i}.jpg"
        Image.new("RGB", size, "teal").save(path)
        photos.append(path)
    audio = tmp_path / "voice.wav"
    t = np.arange(24000 * 2) / 24000
    sf.write(audio, (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), 24000)
    timeline = Timeline(
        duration=2.0, voice="test", speed=1.0,
        scenes=[scene(1, 0, 1), scene(photo, 1, 2)],
        captions=[caption(("Hello", 0.2, 0.9))],
    )
    return timeline, photos, audio


@needs_ffmpeg
def test_renders_a_playable_video_with_audio(tmp_path):
    timeline, photos, audio = make_inputs(tmp_path)
    out = render_video(timeline, photos, audio, tmp_path / "ad.mp4", size=(216, 384), fps=10)
    ffprobe = Path(find_ffmpeg()).with_name("ffprobe.exe" if sys.platform == "win32" else "ffprobe")
    info = json.loads(subprocess.check_output([
        str(ffprobe), "-v", "error", "-of", "json",
        "-show_entries", "stream=codec_name,width,height:format=duration", str(out),
    ]))
    streams = {s["codec_name"]: s for s in info["streams"]}
    assert set(streams) == {"h264", "aac"}
    assert (streams["h264"]["width"], streams["h264"]["height"]) == (216, 384)
    assert float(info["format"]["duration"]) == pytest.approx(2.0, abs=0.3)


def test_missing_photo_is_reported_before_rendering(tmp_path):
    timeline, photos, audio = make_inputs(tmp_path, photo=9)
    with pytest.raises(RenderError, match="photo 9"):
        render_video(timeline, photos, audio, tmp_path / "ad.mp4")
