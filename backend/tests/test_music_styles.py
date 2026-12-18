import io
import json
import subprocess

import numpy as np
import pytest
import soundfile as sf

from app.api import music as music_mod
from app.video.render import RenderError, filter_graph, find_ffmpeg, render_video
from app.video.subtitles import CAPTION_STYLES, DEFAULT_STYLE, NO_CAPTIONS, to_ass
from app.voice.models import Timeline
from tests.test_api import Env, env, jpeg  # noqa: F401  (env is a fixture)
from tests.test_api import ACCOUNT
from tests.test_video import caption, make_inputs, needs_ffmpeg, scene


# --- caption styles ---

def ass(style):
    return to_ass([caption(("Grab", 1.0, 1.4), ("yours", 1.5, 2.0))], style=CAPTION_STYLES[style])


def test_every_style_is_a_real_look():
    assert set(CAPTION_STYLES) == {"bold", "clean", "box"} and DEFAULT_STYLE in CAPTION_STYLES
    fonts = {s.font for s in CAPTION_STYLES.values()}
    assert {"Arial Black", "Arial"} <= fonts


def test_styles_differ_in_the_subtitle_file():
    bold, clean, box = ass("bold"), ass("clean"), ass("box")
    assert "Arial Black,92" in bold and "Arial,84" in clean
    assert "&H008AC54C" in clean and "&H0000D7FF" in bold  # different highlight colours
    style_line = lambda text: next(l for l in text.splitlines() if l.startswith("Style:")).split(",")
    assert style_line(bold)[7] == "1" and style_line(box)[7] == "3"  # edge around letters vs a box


def test_the_default_look_is_the_bold_one():
    captions = [caption(("a", 0, 1))]
    assert to_ass(captions) == to_ass(captions, style=CAPTION_STYLES["bold"])
    assert "Arial Black,92" in to_ass(captions) and "{\\c&H0000D7FF}a" in to_ass(captions)


# --- the filter graph ---

def test_without_music_only_the_voice_is_normalised():
    g = filter_graph(captions=True, music=False, music_volume=0.15, seconds=20)
    assert "subtitles=captions.ass" in g and "[1:a]loudnorm" in g and "amix" not in g


def test_no_captions_means_no_subtitle_filter():
    assert "subtitles" not in filter_graph(captions=False, music=False, music_volume=0.15, seconds=20)


def test_music_is_ducked_under_the_voice_and_faded():
    g = filter_graph(captions=True, music=True, music_volume=0.2, seconds=20)
    assert "sidechaincompress" in g and "volume=0.200" in g and "afade=t=in" in g and "afade=t=out:st=18.00" in g
    assert "amix=inputs=2:duration=first" in g


def test_music_volume_is_kept_in_a_sensible_range():
    assert "volume=0.500" in filter_graph(True, True, 5.0, 20)
    assert "volume=0.050" in filter_graph(True, True, 0.0, 20)


def test_a_very_short_ad_still_gets_a_valid_fade():
    assert "st=0.00" in filter_graph(True, True, 0.15, 1.0)


def test_unknown_caption_style_is_refused(tmp_path):
    timeline, photos, audio = make_inputs(tmp_path)
    with pytest.raises(RenderError, match="caption style"):
        render_video(timeline, photos, audio, tmp_path / "x.mp4", caption_style="neon")


# --- real renders ---

def probe(path):
    out = subprocess.check_output([
        str(music_mod.find_ffprobe()), "-v", "error", "-of", "json", "-show_entries", "stream=codec_name:format=duration", str(path),
    ])
    return json.loads(out)


def decode(path, rate=24000):
    raw = subprocess.check_output([find_ffmpeg(), "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"])
    return np.frombuffer(raw, dtype="<f4")


def energy_at(x, rate, hz, start, end):
    seg = x[int(start * rate) : int(end * rate)]
    seg = seg * np.hanning(len(seg))
    spec = np.abs(np.fft.rfft(seg)) ** 2
    freqs = np.fft.rfftfreq(len(seg), 1 / rate)
    return float(spec[(freqs > hz - 15) & (freqs < hz + 15)].sum())


@needs_ffmpeg
@pytest.mark.parametrize("style", [*CAPTION_STYLES, NO_CAPTIONS])
def test_every_caption_style_renders_a_playable_video(tmp_path, style):
    timeline, photos, audio = make_inputs(tmp_path)
    out = render_video(timeline, photos, audio, tmp_path / "ad.mp4", size=(216, 384), fps=10, caption_style=style)
    assert {s["codec_name"] for s in probe(out)["streams"]} == {"h264", "aac"}


def long_inputs(tmp_path):
    """An 8 second ad where the voice only speaks from 2.5 s to 5 s."""
    photos = [tmp_path / "1.jpg", tmp_path / "2.jpg"]
    for p, size in zip(photos, [(400, 300), (300, 500)]):
        from PIL import Image
        Image.new("RGB", size, "teal").save(p)
    rate = 24000
    voice = np.zeros(8 * rate, np.float32)
    t = np.arange(int(2.5 * rate)) / rate
    voice[int(2.5 * rate) : int(5 * rate)] = 0.25 * np.sin(2 * np.pi * 220 * t)
    audio = tmp_path / "voice.wav"
    sf.write(audio, voice, rate)
    track = tmp_path / "bed.m4a"
    t = np.arange(12 * rate) / rate
    sf.write(tmp_path / "bed.wav", (0.4 * np.sin(2 * np.pi * 440 * t)).astype(np.float32), rate)
    subprocess.run([find_ffmpeg(), "-y", "-v", "error", "-i", str(tmp_path / "bed.wav"), "-c:a", "aac", str(track)], check=True)
    timeline = Timeline(duration=8.0, voice="t", speed=1.0, scenes=[scene(1, 0, 4), scene(2, 4, 8)],
                        captions=[caption(("Hello", 2.6, 3.4))])
    return timeline, photos, audio, track


@needs_ffmpeg
def test_music_is_heard_quietly_and_drops_when_the_voice_speaks(tmp_path):
    timeline, photos, audio, track = long_inputs(tmp_path)
    plain = render_video(timeline, photos, audio, tmp_path / "plain.mp4", size=(108, 192), fps=8)
    mixed = render_video(timeline, photos, audio, tmp_path / "mixed.mp4", size=(108, 192), fps=8, music=track, music_volume=0.3)
    rate = 24000
    p, m = decode(plain), decode(mixed)
    assert energy_at(p, rate, 440, 1.6, 2.4) < 1e-3 * max(1.0, energy_at(m, rate, 440, 1.6, 2.4))  # no music without it
    before_voice = energy_at(m, rate, 440, 1.6, 2.4)
    under_voice = energy_at(m, rate, 440, 3.2, 4.7)
    assert before_voice > 0
    assert under_voice < 0.6 * before_voice  # ducked while the voice is speaking
    assert energy_at(m, rate, 220, 3.2, 4.7) > 5 * under_voice  # and the voice still dominates
    assert abs(len(m) / rate - 8.0) < 0.4  # the music doesn't make the ad longer


@needs_ffmpeg
def test_a_short_music_track_loops_to_cover_the_whole_ad(tmp_path):
    timeline, photos, audio, track = long_inputs(tmp_path)
    short = tmp_path / "short.m4a"
    subprocess.run([find_ffmpeg(), "-y", "-v", "error", "-i", str(track), "-t", "3", "-c:a", "aac", str(short)], check=True)
    out = render_video(timeline, photos, audio, tmp_path / "loop.mp4", size=(108, 192), fps=8, music=short, music_volume=0.3)
    x = decode(out)
    assert energy_at(x, 24000, 440, 1.6, 2.4) > 0 and abs(len(x) / 24000 - 8.0) < 0.4
    assert energy_at(x, 24000, 440, 5.2, 5.9) > 0  # long after the 3 second track ended: still playing


# --- uploading music ---

def tone_bytes(seconds, fmt="WAV", rate=24000):
    t = np.arange(int(seconds * rate)) / rate
    buf = io.BytesIO()
    sf.write(buf, (0.3 * np.sin(2 * np.pi * 330 * t)).astype(np.float32), rate, format=fmt)
    return buf.getvalue()


def upload(env, project, data, name="song.wav"):
    return env.client.post(f"/api/projects/{project['id']}/music", files={"file": (name, data, "audio/wav")})


@needs_ffmpeg
def test_music_can_be_added_and_removed(env):
    project = env.create()
    r = upload(env, project, tone_bytes(10), "My Song (v2).wav")
    assert r.status_code == 200 and r.json()["music"] == "My Song (v2).wav"
    path = env.runner.store.music_path(project["id"])
    assert path.is_file() and {s["codec_name"] for s in probe(path)["streams"]} == {"aac"}
    gone = env.client.delete(f"/api/projects/{project['id']}/music")
    assert gone.status_code == 200 and gone.json()["music"] is None and not path.exists()


@needs_ffmpeg
def test_the_name_shown_never_contains_a_path(env):
    r = upload(env, env.create(), tone_bytes(10), "..\\..\\secret\\<b>song</b>.wav")
    shown = r.json()["music"]
    assert shown == "b.wav" and not set(shown) & set("\\/<>")  # only the last part of the name, cleaned


@needs_ffmpeg
@pytest.mark.parametrize("data, message", [
    (b"", "empty"),
    (b"just some text, not audio", "audio file"),
    (b"#EXTM3U\n#EXT-X-VERSION:3\nfile:///C:/Windows/win.ini\n", "audio file"),  # a playlist pointing at local files
    (b"ffconcat version 1.0\nfile 'C:/Windows/win.ini'\n", "audio file"),
])
def test_things_that_are_not_audio_are_refused(env, data, message):
    r = upload(env, env.create(), data, "song.mp3")
    assert r.status_code == 422 and message in r.json()["detail"]


@needs_ffmpeg
def test_too_short_and_too_big_are_refused_with_a_reason(env, monkeypatch):
    project = env.create()
    assert "too short" in upload(env, project, tone_bytes(3)).json()["detail"]
    monkeypatch.setattr(music_mod, "MAX_BYTES", 1000)
    assert "larger than" in upload(env, project, tone_bytes(10)).json()["detail"]


@needs_ffmpeg
def test_a_failed_upload_keeps_the_previous_music(env):
    project = env.create()
    upload(env, project, tone_bytes(10), "first.wav")
    assert upload(env, project, b"nope", "second.mp3").status_code == 422
    assert env.client.get(f"/api/projects/{project['id']}").json()["music"] == "first.wav"
    assert env.runner.store.music_path(project["id"]).is_file()


@needs_ffmpeg
def test_music_cannot_change_while_busy_or_on_someone_elses_project(env):
    project = env.create()
    env.runner.store.update(project["id"], lambda p: setattr(p, "status", "rendering"))
    assert upload(env, project, tone_bytes(10)).status_code == 409
    assert env.client.delete(f"/api/projects/{project['id']}/music").status_code == 409
    env.runner.store.update(project["id"], lambda p: setattr(p, "status", "draft"))
    from fastapi.testclient import TestClient
    other = TestClient(env.client.app)
    other.post("/api/auth/signup", json={**ACCOUNT, "email": "other@example.com"})
    r = other.post(f"/api/projects/{project['id']}/music", files={"file": ("a.wav", tone_bytes(10), "audio/wav")})
    assert r.status_code == 404 and not env.runner.store.music_path(project["id"]).exists()


# --- choosing styles and music when making the video ---

def test_caption_styles_are_listed(env):
    r = env.client.get("/api/caption-styles")
    assert [s["id"] for s in r.json()] == ["bold", "clean", "box", "off"]


def test_the_chosen_look_reaches_the_renderer_and_is_remembered(tmp_path):
    seen = {}

    def render(timeline, photos, audio, out, on_progress=None, **options):
        seen.update(options)
        out.write_bytes(b"x" * 100)
        return out

    e = Env(tmp_path, render=render)
    try:
        project = e.ready()
        r = e.render(project, caption_style="clean", music_volume=0.3)
        assert r.status_code == 202, r.text
        assert seen == {"caption_style": "clean", "music": None, "music_volume": 0.3}
        done = e.get(project)
        assert done["caption_style"] == "clean" and done["music_volume"] == 0.3
    finally:
        e.client.__exit__(None, None, None)


@needs_ffmpeg
def test_uploaded_music_is_given_to_the_renderer(tmp_path):
    seen = {}

    def render(timeline, photos, audio, out, on_progress=None, **options):
        seen.update(options)
        out.write_bytes(b"x" * 100)
        return out

    e = Env(tmp_path, render=render)
    try:
        project = e.ready()
        assert upload(e, project, tone_bytes(10)).status_code == 200
        e.render(project)
        assert seen["music"] == e.runner.store.music_path(project["id"])
    finally:
        e.client.__exit__(None, None, None)


@pytest.mark.parametrize("body", [{"caption_style": "neon"}, {"music_volume": 0.9}, {"music_volume": 0.0}])
def test_bad_options_are_refused(env, body):
    project = env.ready()
    assert env.render(project, **body).status_code == 422
    assert env.get(project)["status"] == "script_ready"


def test_the_boxed_style_uses_a_solid_panel():
    # A see-through panel shows dark stripes where the highlighted word splits the line into pieces.
    style_line = next(l for l in ass("box").splitlines() if l.startswith("Style:")).split(",")
    outline_colour = style_line[4]
    assert outline_colour.upper().startswith("&H00")  # alpha 00 is fully opaque
