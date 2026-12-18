import io
import json
import threading
import time
from concurrent.futures import Executor, Future, ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.api import uploads
from app.api.jobs import Runner
from app.api.main import create_app
from app.api.store import ProjectStore
from app.script import ScriptGenerationError
from app.script.models import Scene, Script, ScriptResult
from app.video import RenderError
from app.voice.models import Timeline

ACCOUNT = {"name": "Test Person", "email": "test@example.com", "password": "correct-horse-battery"}
BRIEF = {"name": "Ember Mug", "features": ["Keeps drinks hot for 8 hours"], "price": "$34.99"}


# --- helpers ---

class Inline(Executor):
    """Runs a job immediately, so a test sees its result without waiting."""

    def submit(self, fn, /, *args, **kwargs):
        future = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except BaseException as e:
            future.set_exception(e)
        return future


def jpeg(size=(800, 600), color="teal", fmt="JPEG", **save) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt, **save)
    return buf.getvalue()


def noisy_jpeg(size=(800, 600)) -> bytes:
    """Random pixels don't compress, so cutting this file short really does cut off picture data."""
    import os
    img = Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def files(*photos: bytes, names=None):
    names = names or [f"p{i}.jpg" for i in range(len(photos))]
    return [("photos", (n, data, "image/jpeg")) for n, data in zip(names, photos)]


def fake_script(brief, photos):
    scenes = [
        Scene(role="hook", voiceover="Tired of cold coffee " * 3, photo=1),
        Scene(role="benefit", voiceover="It keeps drinks hot for eight hours " * 2, photo=min(2, len(photos))),
        Scene(role="cta", voiceover="Grab yours today " * 3, photo=1),
    ]
    return ScriptResult(script=Script(scenes=scenes), provider="fake", warnings=["Check this: x"])


def fake_voiceover(scenes, out_dir, voice, speed):
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "voiceover.wav").write_bytes(b"RIFF")
    return Timeline(duration=21.0, voice=voice, speed=speed, scenes=[], captions=[], warnings=[])


def fake_render(timeline, photos, audio, out, on_progress=None, **_):
    for i in range(1, 5):
        on_progress and on_progress(i / 4)
    out.write_bytes(b"0123456789" * 100)
    return out


class Env:
    def __init__(self, tmp_path, **parts):
        self.dir = tmp_path / "projects"
        self.calls = {"voiceover": 0, "render": 0}
        generate, voiceover, render = (parts.get(k) for k in ("generate", "voiceover", "render"))

        def counted(name, fn):
            def wrapper(*a, **k):
                self.calls[name] += 1
                return fn(*a, **k)
            return wrapper

        self.runner = Runner(
            ProjectStore(self.dir),
            generate=generate or fake_script,
            voiceover=counted("voiceover", voiceover or fake_voiceover),
            render=counted("render", render or fake_render),
            script_executor=parts.get("script_executor", Inline()),
            render_executor=parts.get("render_executor", Inline()),
        )
        self.client = TestClient(create_app(runner=self.runner))
        self.client.__enter__()
        assert self.client.post("/api/auth/signup", json=ACCOUNT).status_code == 201

    def restarted(self) -> TestClient:
        """A new server on the same folder, as after a restart. Uses the same fake models."""
        runner = Runner(
            ProjectStore(self.dir), generate=fake_script, voiceover=fake_voiceover, render=fake_render,
            script_executor=Inline(), render_executor=Inline(),
        )
        client = TestClient(create_app(runner=runner))
        assert client.post("/api/auth/login", json=ACCOUNT).status_code == 200  # accounts are on disk too
        return client

    def create(self, brief=BRIEF, photos=None) -> dict:
        photos = photos or [jpeg(), jpeg((600, 800), "orange")]
        r = self.client.post("/api/projects", data={"brief": json.dumps(brief)}, files=files(*photos))
        assert r.status_code == 201, r.text
        return r.json()

    def ready(self) -> dict:
        project = self.create()
        r = self.client.post(f"/api/projects/{project['id']}/script")
        assert r.status_code == 202, r.text
        return self.client.get(f"/api/projects/{project['id']}").json()

    def render(self, project, **body):
        body = {"script_revision": project["script_revision"], **body}
        return self.client.post(f"/api/projects/{project['id']}/render", json=body)

    def get(self, project):
        return self.client.get(f"/api/projects/{project['id']}").json()


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    yield e
    e.client.__exit__(None, None, None)


def wait_for(fn, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return
        time.sleep(0.01)
    raise AssertionError("timed out waiting")


# --- creating a project ---

def test_create_returns_the_project_with_photo_links(env):
    p = env.create()
    assert p["status"] == "draft" and p["script"] is None and p["error"] is None
    assert [x["n"] for x in p["photos"]] == [1, 2]
    assert env.client.get(p["photos"][0]["thumb_url"]).headers["content-type"] == "image/jpeg"
    assert env.client.get(p["photos"][1]["url"]).status_code == 200


def test_unknown_photo_number_is_not_found(env):
    p = env.create()
    assert env.client.get(f"/api/projects/{p['id']}/photos/3").status_code == 404
    assert env.client.get(f"/api/projects/{p['id']}/photos/0").status_code == 404


def test_uploaded_photos_are_cleaned_and_upright(env):
    exif = Image.Exif()
    exif[0x0112] = 6  # stored sideways, to be shown rotated
    exif[0x010F] = "SecretCameraMaker"
    p = env.create(photos=[jpeg((900, 600), exif=exif.tobytes())])
    stored = env.client.get(p["photos"][0]["url"]).content
    img = Image.open(io.BytesIO(stored))
    assert img.size == (600, 900)
    assert len(img.getexif()) == 0 and b"SecretCameraMaker" not in stored


def test_transparent_png_gets_a_white_background(env):
    buf = io.BytesIO()
    Image.new("RGBA", (700, 700), (0, 0, 0, 0)).save(buf, format="PNG")
    p = env.create(photos=[buf.getvalue()])
    img = Image.open(io.BytesIO(env.client.get(p["photos"][0]["url"]).content))
    assert img.getpixel((10, 10)) == (255, 255, 255)


def test_huge_photos_are_reduced_and_a_broken_color_profile_is_ignored(env):
    p = env.create(photos=[jpeg((5000, 3000), icc_profile=b"not a profile")])
    img = Image.open(io.BytesIO(env.client.get(p["photos"][0]["url"]).content))
    assert max(img.size) == uploads.MAX_SIDE


@pytest.mark.parametrize("brief", [
    {"features": ["x"]},
    {"name": "Mug", "features": []},
    {"name": "Mug", "features": ["x"], "price": "Rs 4,500"},
    {"name": "Mug", "features": ["x"], "surprise": 1},
])
def test_bad_details_are_rejected_in_plain_words(env, brief):
    r = env.client.post("/api/projects", data={"brief": json.dumps(brief)}, files=files(jpeg()))
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    if "price" in brief:
        assert "US dollars" in r.json()["detail"]


def test_details_that_are_not_json_are_rejected(env):
    r = env.client.post("/api/projects", data={"brief": "{nope"}, files=files(jpeg()))
    assert r.status_code == 422 and "JSON" in r.json()["detail"]


def test_missing_details_are_rejected(env):
    r = env.client.post("/api/projects", files=files(jpeg()))
    assert r.status_code == 422 and "brief" in r.json()["detail"]


@pytest.mark.parametrize("photos, names, message", [
    ([], None, "at least one photo"),
    ([jpeg()] * 11, None, "limit is 10"),
    ([b"hello, I am a text file"], ["evil.jpg"], "isn't a photo we can read"),
    ([jpeg(fmt="GIF")], ["x.jpg"], "GIF"),
    ([jpeg((300, 200))], None, "too small"),
    ([jpeg()[:600]], None, "isn't a photo we can read"),
    ([noisy_jpeg()[:200_000]], None, "damaged"),
    ([jpeg(), b"x"], ["ok.jpg", "../../etc/passwd"], "\"passwd\" isn't a photo"),  # the folder part of a file name is never shown or used
])
def test_bad_uploads_are_rejected_and_nothing_is_saved(env, photos, names, message):
    r = env.client.post("/api/projects", data={"brief": json.dumps(BRIEF)}, files=files(*photos, names=names))
    assert r.status_code == 422 and message in r.json()["detail"]
    assert env.client.get("/api/projects").json() == []


def test_oversized_uploads_are_rejected(env, monkeypatch):
    monkeypatch.setattr(uploads, "MAX_BYTES", 1000)
    r = env.client.post("/api/projects", data={"brief": json.dumps(BRIEF)}, files=files(jpeg()))
    assert r.status_code == 422 and "larger than" in r.json()["detail"]


def test_overlarge_images_are_rejected_before_decoding(env, monkeypatch):
    monkeypatch.setattr(uploads, "MAX_PIXELS", 1000)
    r = env.client.post("/api/projects", data={"brief": json.dumps(BRIEF)}, files=files(jpeg()))
    assert r.status_code == 422 and "too large" in r.json()["detail"]


# --- finding projects ---

@pytest.mark.parametrize("project_id", ["nope", "0" * 32, "A" * 32, "..", "%2e%2e"])
def test_unknown_or_malformed_ids_are_not_found(env, project_id):
    for method, path in [("get", ""), ("delete", ""), ("post", "/script"), ("get", "/video")]:
        assert getattr(env.client, method)(f"/api/projects/{project_id}{path}").status_code == 404


def test_projects_are_listed_newest_activity_first_and_survive_a_restart(env):
    a, b = env.create(), env.create()
    env.client.post(f"/api/projects/{a['id']}/script")
    assert [p["id"] for p in env.client.get("/api/projects").json()] == [a["id"], b["id"]]

    with env.restarted() as fresh:
        assert {p["id"] for p in fresh.get("/api/projects").json()} == {a["id"], b["id"]}


def test_a_damaged_project_does_not_hide_the_others(env):
    a = env.create()
    broken = env.create()
    (env.dir / broken["id"] / "project.json").write_text("{not json")
    assert [p["id"] for p in env.client.get("/api/projects").json()] == [a["id"]]


# --- writing the script ---

def test_script_is_written(env):
    p = env.ready()
    assert p["status"] == "script_ready" and p["script_revision"] == 1
    assert p["script_provider"] == "fake" and p["warnings"] == ["Check this: x"]
    assert len(p["script"]["scenes"]) == 3 and p["estimated_seconds"] > 0


def test_failed_script_leaves_the_project_ready_to_retry(tmp_path):
    attempts = []

    def flaky(brief, photos):
        attempts.append(1)
        if len(attempts) == 1:
            raise ScriptGenerationError(["gemini: HTTP 503", "groq: HTTP 429"])
        return fake_script(brief, photos)

    e = Env(tmp_path, generate=flaky)
    p = e.create()
    e.client.post(f"/api/projects/{p['id']}/script")
    failed = e.get(p)
    assert failed["status"] == "draft" and "503" in failed["error"] and failed["script"] is None

    e.client.post(f"/api/projects/{p['id']}/script")
    assert e.get(p)["status"] == "script_ready" and e.get(p)["error"] is None


def test_failed_rewrite_keeps_the_existing_script(tmp_path):
    calls = []

    def second_fails(brief, photos):
        calls.append(1)
        if len(calls) == 2:
            raise ScriptGenerationError(["down"])
        return fake_script(brief, photos)

    e = Env(tmp_path, generate=second_fails)
    p = e.ready()
    e.client.post(f"/api/projects/{p['id']}/script")
    after = e.get(p)
    assert after["status"] == "script_ready" and after["error"]
    assert after["script"] == p["script"] and after["script_revision"] == 1


def test_unexpected_crash_gives_a_safe_message(tmp_path):
    def boom(brief, photos):
        raise RuntimeError("secret internals: C:\\Users\\someone")

    e = Env(tmp_path, generate=boom)
    p = e.create()
    e.client.post(f"/api/projects/{p['id']}/script")
    assert "secret" not in e.get(p)["error"] and "went wrong" in e.get(p)["error"]


def test_rewriting_the_script_replaces_the_old_video(env):
    p = env.ready()
    env.render(p)
    assert env.get(p)["status"] == "done"
    env.client.post(f"/api/projects/{p['id']}/script")
    after = env.get(p)
    assert after["script_revision"] == 2 and after["video_url"] is None
    assert env.client.get(f"/api/projects/{p['id']}/video").status_code == 404


# --- editing the script ---

def edit(env, p, scenes, revision=None):
    return env.client.put(
        f"/api/projects/{p['id']}/script",
        json={"revision": p["script_revision"] if revision is None else revision, "scenes": scenes},
    )


def scene(text="Grab yours today for $34.99", photo=1, role="cta"):
    return {"role": role, "voiceover": text, "photo": photo}


def test_edit_saves_cleans_whitespace_and_bumps_the_revision(env):
    p = env.ready()
    r = edit(env, p, [scene("  Grab   yours \n today  ")])
    assert r.status_code == 200
    body = r.json()
    assert body["script"]["scenes"][0]["voiceover"] == "Grab yours today"
    assert body["script_revision"] == 2 and body["status"] == "script_ready"


def test_editing_after_a_render_removes_the_stale_video(env):
    p = env.ready()
    env.render(p)
    assert env.get(p)["video_url"]
    r = edit(env, p, [scene()])
    assert r.json()["video_url"] is None and r.json()["status"] == "script_ready"
    assert env.client.get(f"/api/projects/{p['id']}/video").status_code == 404


@pytest.mark.parametrize("scenes, message", [
    ([], "1 to 8 scenes"),
    ([scene()] * 9, "1 to 8 scenes"),
    ([scene("   ")], "no text"),
    ([scene("x" * 401)], "too long"),
    ([scene(photo=3)], "photo 3"),
    ([scene(photo=0)], "photo 0"),
    ([scene("Now only Rs 4,500")], "US dollars"),
    ([scene("Now only 30 euros")], "US dollars"),
])
def test_invalid_edits_are_refused(env, scenes, message):
    p = env.ready()
    r = edit(env, p, scenes)
    assert r.status_code == 422 and message in r.json()["detail"]
    assert env.get(p)["script"] == p["script"]


def test_unknown_role_is_refused(env):
    p = env.ready()
    assert edit(env, p, [scene(role="villain")]).status_code == 422


def test_stale_edit_is_refused(env):
    p = env.ready()
    assert edit(env, p, [scene()]).status_code == 200
    r = edit(env, p, [scene("Something else")])  # based on revision 1, but it's 2 now
    assert r.status_code == 409 and "Reload" in r.json()["detail"]


def test_claims_a_person_adds_are_warned_about_but_allowed(env):
    p = env.ready()
    r = edit(env, p, [scene("Now with free shipping and a 5 year warranty")])
    assert r.status_code == 200
    warnings = " ".join(r.json()["warnings"])
    assert "free shipping" in warnings and "warranty" in warnings


def test_very_short_script_is_warned_about(env):
    p = env.ready()
    assert any("seconds" in w for w in edit(env, p, [scene("Buy it")]).json()["warnings"])


# --- making the video ---

def test_render_requires_a_script(env):
    p = env.create()
    r = env.client.post(f"/api/projects/{p['id']}/render", json={"script_revision": 0})
    assert r.status_code == 409 and "script" in r.json()["detail"]
    assert env.calls["render"] == 0


def test_render_makes_a_video_that_can_be_streamed_and_downloaded(env):
    p = env.ready()
    r = env.render(p, voice="am_michael", speed=1.1)
    assert r.status_code == 202
    done = env.get(p)
    assert done["status"] == "done" and done["video_url"] and done["video_seconds"] == 21.0
    assert done["voice"] == "am_michael" and done["speed"] == 1.1 and done["stage"] is None

    video = env.client.get(done["video_url"])
    assert video.status_code == 200 and video.headers["content-type"] == "video/mp4"
    assert "inline" in video.headers["content-disposition"]
    part = env.client.get(done["video_url"], headers={"Range": "bytes=0-9"})
    assert part.status_code == 206 and part.content == b"0123456789"
    download = env.client.get(done["video_url"] + "?download=true")
    assert 'attachment; filename="ember-mug.mp4"' in download.headers["content-disposition"]


def test_render_needs_the_revision_that_was_reviewed(env):
    p = env.ready()
    edit(env, p, [scene("A new line of text here")])  # revision 2 now
    r = env.render(p)  # approving revision 1
    assert r.status_code == 409 and "changed since you reviewed" in r.json()["detail"]
    assert env.calls["render"] == 0


@pytest.mark.parametrize("body", [
    {"script_revision": 1, "voice": "nobody"},
    {"script_revision": 1, "speed": 5},
    {"script_revision": 1, "speed": 0.1},
    {"voice": "af_heart"},
    {"script_revision": 1, "extra": True},
])
def test_bad_render_options_are_refused(env, body):
    p = env.ready()
    assert env.client.post(f"/api/projects/{p['id']}/render", json=body).status_code == 422
    assert env.calls["render"] == 0


def test_failed_render_keeps_the_script_and_can_be_retried(tmp_path):
    attempts = []

    def flaky(timeline, photos, audio, out, on_progress=None, **_):
        attempts.append(1)
        if len(attempts) == 1:
            on_progress(0.5)
            raise RenderError("FFmpeg failed: out of disk space")
        return fake_render(timeline, photos, audio, out, on_progress)

    e = Env(tmp_path, render=flaky)
    p = e.ready()
    e.render(p)
    failed = e.get(p)
    assert failed["status"] == "script_ready" and "out of disk space" in failed["error"]
    assert failed["script"] == p["script"] and failed["video_url"] is None

    assert e.render(failed).status_code == 202
    ok = e.get(p)
    assert ok["status"] == "done" and ok["error"] is None and ok["video_url"]


def test_a_crash_while_voicing_is_safe_and_retryable(tmp_path):
    def boom(*a, **k):
        raise RuntimeError("internal detail")

    e = Env(tmp_path, voiceover=boom)
    p = e.ready()
    e.render(p)
    after = e.get(p)
    assert after["status"] == "script_ready" and "internal" not in after["error"]
    assert e.render(after).status_code == 202


def test_rendering_again_with_another_voice(env):
    p = env.ready()
    env.render(p)
    again = env.render(env.get(p), voice="bf_emma")
    assert again.status_code == 202 and env.get(p)["voice"] == "bf_emma"
    assert env.calls["render"] == 2


def test_progress_and_busy_rules_while_rendering(tmp_path):
    release, started = threading.Event(), threading.Event()

    def slow(timeline, photos, audio, out, on_progress=None, **_):
        started.set()
        on_progress(0.5)
        release.wait(5)
        out.write_bytes(b"video")
        return out

    pool = ThreadPoolExecutor(1)
    e = Env(tmp_path, render=slow, render_executor=pool)
    p = e.ready()
    assert e.render(p).status_code == 202
    assert started.wait(5)

    busy = e.get(p)
    assert busy["status"] == "rendering" and busy["stage"] == "rendering"
    assert 0.25 < busy["progress"] < 1
    assert e.render(p).status_code == 409                                     # a double click
    assert e.client.post(f"/api/projects/{p['id']}/script").status_code == 409
    assert edit(e, p, [scene()]).status_code == 409
    assert e.client.delete(f"/api/projects/{p['id']}").status_code == 409
    assert e.client.get(f"/api/projects/{p['id']}/video").status_code == 404

    release.set()
    wait_for(lambda: e.get(p)["status"] == "done")
    pool.shutdown()


def test_a_render_can_be_cancelled_and_started_again(tmp_path):
    started = threading.Event()

    def forever(timeline, photos, audio, out, on_progress=None, **_):
        started.set()
        for _ in range(500):
            on_progress(0.5)
            time.sleep(0.01)
        out.write_bytes(b"video")
        return out

    pool = ThreadPoolExecutor(1)
    e = Env(tmp_path, render=forever, render_executor=pool)
    p = e.ready()
    e.render(p)
    assert started.wait(5)
    assert e.client.post(f"/api/projects/{p['id']}/cancel").status_code == 200
    wait_for(lambda: e.get(p)["status"] == "script_ready")
    stopped = e.get(p)
    assert stopped["error"] is None and stopped["video_url"] is None and stopped["script"] == p["script"]

    assert e.render(stopped).status_code == 202
    assert e.client.post(f"/api/projects/{p['id']}/cancel").status_code == 200
    wait_for(lambda: e.get(p)["status"] == "script_ready")
    pool.shutdown()


def test_a_waiting_render_can_be_cancelled_before_it_starts(tmp_path):
    release, started = threading.Event(), threading.Event()

    def blocking(timeline, photos, audio, out, on_progress=None, **_):
        started.set()
        release.wait(5)
        out.write_bytes(b"video")
        return out

    pool = ThreadPoolExecutor(1)
    e = Env(tmp_path, render=blocking, render_executor=pool)
    first, second = e.ready(), e.ready()
    e.render(first)
    assert started.wait(5)
    e.render(second)
    assert e.get(second)["status"] == "queued" and e.get(second)["stage"] == "queued"

    assert e.client.post(f"/api/projects/{second['id']}/cancel").status_code == 200
    release.set()
    wait_for(lambda: e.get(first)["status"] == "done")
    wait_for(lambda: e.get(second)["status"] == "script_ready")
    assert e.calls["render"] == 1  # the cancelled one never ran
    pool.shutdown()


def test_cancel_is_refused_when_nothing_is_running(env):
    p = env.ready()
    assert env.client.post(f"/api/projects/{p['id']}/cancel").status_code == 409


# --- a restart in the middle of a job ---

@pytest.mark.parametrize("status, script, expected", [
    ("rendering", True, "script_ready"), ("queued", True, "script_ready"),
    ("writing_script", False, "draft"), ("writing_script", True, "script_ready"),
])
def test_projects_interrupted_by_a_restart_become_usable_again(env, status, script, expected):
    p = env.ready() if script else env.create()
    path = env.dir / p["id"] / "project.json"
    data = json.loads(path.read_text())
    data["status"] = status
    path.write_text(json.dumps(data))

    with env.restarted() as fresh:
        after = fresh.get(f"/api/projects/{p['id']}").json()
        assert after["status"] == expected and "restarted" in after["error"]
        if script:
            assert fresh.post(
                f"/api/projects/{p['id']}/render", json={"script_revision": after["script_revision"]}
            ).status_code == 202


def test_scratch_files_left_by_a_crashed_render_are_cleaned_up(env):
    p = env.ready()
    stale = env.dir / p["id"] / ".render-abc123"
    stale.mkdir()
    (stale / "video.mp4").write_bytes(b"half a video")
    with env.restarted():  # the cleanup happens when a render is started
        pass
    env.render(p)
    assert not stale.exists()


def test_scratch_files_are_also_cleaned_at_startup_for_interrupted_projects(env):
    p = env.ready()
    path = env.dir / p["id"] / "project.json"
    data = json.loads(path.read_text())
    data["status"] = "rendering"
    path.write_text(json.dumps(data))
    stale = env.dir / p["id"] / ".render-abc123"
    stale.mkdir()
    with env.restarted():
        assert not stale.exists()


# --- deleting ---

def test_delete_removes_everything(env):
    p = env.ready()
    env.render(p)
    assert env.client.delete(f"/api/projects/{p['id']}").status_code == 204
    assert env.client.get(f"/api/projects/{p['id']}").status_code == 404
    assert not (env.dir / p["id"]).exists()


# --- small endpoints ---

def test_voices_are_listed(env):
    voices = env.client.get("/api/voices").json()
    assert {"id": "af_heart", "description": "American, female, warm"} in voices


def test_health_never_reveals_the_keys(env, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-gemini")
    monkeypatch.setenv("GROQ_API_KEY", "super-secret-groq")
    r = env.client.get("/api/health")
    assert r.status_code == 200 and "super-secret" not in r.text
    assert r.json()["gemini_key"] is True and r.json()["groq_key"] is True


def test_health_says_what_is_missing(env, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", " ")
    monkeypatch.setenv("GROQ_API_KEY", "")
    body = env.client.get("/api/health").json()
    assert body["status"] == "broken" and body["ok"] is False
    assert any("API key" in p for p in body["problems"])
