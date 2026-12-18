import json
import re

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import ValidationError

from .. import config
from ..script.editing import check_edit
from ..script.models import ProductBrief
from ..video.render import RenderError, find_ffmpeg
from ..video.subtitles import CAPTION_STYLES, NO_CAPTIONS
from ..voice import tts
from .auth import current_user
from .jobs import Runner
from .music import MusicError, process_music
from .schemas import CaptionStyleOut, HealthOut, ProjectOut, RenderRequest, ScriptEdit, VoiceOut, to_out
from .store import Conflict, NotFound, Project, ProjectStore
from .uploads import UploadError, process_uploads

router = APIRouter(prefix="/api")


def _store(request: Request) -> ProjectStore:
    return request.app.state.store


def _runner(request: Request) -> Runner:
    return request.app.state.runner


def _out(request: Request, project: Project) -> ProjectOut:
    stage, progress = _runner(request).live(project.id)
    return to_out(project, stage, progress)


def _get(request: Request, project_id: str) -> Project:
    """The project, if it exists and belongs to whoever is logged in. Someone else's looks like no project."""
    user = current_user(request)
    try:
        project = _store(request).get(project_id)
    except NotFound:
        raise HTTPException(404, "That project doesn't exist.") from None
    if project.owner != user.id:
        raise HTTPException(404, "That project doesn't exist.")
    return project


@router.get("/health", response_model=HealthOut)
def health() -> HealthOut:
    try:
        find_ffmpeg()
        ffmpeg = True
    except RenderError:
        ffmpeg = False
    gemini, groq = bool(config.get("GEMINI_API_KEY")), bool(config.get("GROQ_API_KEY"))
    voice_model = (tts.MODELS / "kokoro-v1.0.onnx").is_file()
    problems = []
    if not ffmpeg:
        problems.append("FFmpeg is not installed, so videos can't be made.")
    if not (gemini or groq):
        problems.append("No API key is set, so scripts can't be written. Add one to .env.")
    status = "broken" if problems else "ready"
    if not problems and not (gemini and groq):
        problems.append("Only one of the two API keys is set, so there is no fallback if it fails.")
        status = "degraded"
    if not voice_model:
        problems.append("The voice model will download the first time a video is made.")
        status = "degraded" if status == "ready" else status
    return HealthOut(
        ok=not any("can't" in p for p in problems), problems=problems, ffmpeg=ffmpeg,
        gemini_key=gemini, groq_key=groq, voice_model=voice_model, status=status,
    )


@router.get("/voices", response_model=list[VoiceOut])
def voices() -> list[VoiceOut]:
    return [VoiceOut(id=k, description=v) for k, v in tts.VOICES.items()]


CAPTION_NAMES = {"bold": "Bold", "clean": "Clean", "box": "Boxed", NO_CAPTIONS: "No captions"}


@router.get("/caption-styles", response_model=list[CaptionStyleOut])
def caption_styles() -> list[CaptionStyleOut]:
    return [CaptionStyleOut(id=k, name=CAPTION_NAMES[k]) for k in [*CAPTION_STYLES, NO_CAPTIONS]]


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(
    request: Request,
    brief: str = Form(description="The product details, as a JSON object"),
    photos: list[UploadFile] = File(default=[]),
) -> ProjectOut:
    user = current_user(request)
    try:
        parsed = ProductBrief.model_validate(json.loads(brief))
    except json.JSONDecodeError:
        raise HTTPException(422, "The product details aren't valid JSON.") from None
    except ValidationError as e:
        raise HTTPException(422, _readable(e)) from None
    try:
        processed = process_uploads([(f.filename, f.file) for f in photos])
    except UploadError as e:
        raise HTTPException(422, str(e)) from None
    return _out(request, _store(request).create(parsed, processed, owner=user.id))


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(request: Request) -> list[ProjectOut]:
    user = current_user(request)
    return [_out(request, p) for p in _store(request).list() if p.owner == user.id]


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(request: Request, project_id: str) -> ProjectOut:
    return _out(request, _get(request, project_id))


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(request: Request, project_id: str) -> Response:
    _get(request, project_id)
    try:
        _store(request).delete(project_id)
    except Conflict as e:
        raise HTTPException(409, str(e)) from None
    return Response(status_code=204)


@router.post("/projects/{project_id}/script", response_model=ProjectOut, status_code=202)
def write_script(request: Request, project_id: str) -> ProjectOut:
    """Start writing (or rewriting) the script. Poll the project until it's script_ready."""
    _get(request, project_id)
    try:
        return _out(request, _runner(request).start_script(project_id))
    except Conflict as e:
        raise HTTPException(409, str(e)) from None


@router.put("/projects/{project_id}/script", response_model=ProjectOut)
def edit_script(request: Request, project_id: str, edit: ScriptEdit) -> ProjectOut:
    try:
        script, warnings = check_edit(
            edit.scenes, len(_get(request, project_id).photos), _get(request, project_id).brief
        )
    except ValueError as e:
        raise HTTPException(422, str(e)) from None

    def change(p: Project) -> None:
        if p.status in ("writing_script", "queued", "rendering"):
            raise Conflict("The project is busy. Wait for it to finish before editing.")
        if edit.revision != p.script_revision:
            raise Conflict("The script was changed somewhere else. Reload it before editing.")
        p.script, p.warnings, p.status, p.error = script, warnings, "script_ready", None
        p.script_revision += 1
        p.video_seconds, p.render_warnings = None, []

    try:
        project = _store(request).update(project_id, change)
    except Conflict as e:
        raise HTTPException(409, str(e)) from None
    _store(request).remove_video(project_id)  # the old video no longer matches the script
    return _out(request, project)


@router.post("/projects/{project_id}/render", response_model=ProjectOut, status_code=202)
def render(request: Request, project_id: str, body: RenderRequest) -> ProjectOut:
    """Approve the script the user reviewed and make the video."""
    _get(request, project_id)
    try:
        project = _runner(request).start_render(
            project_id, body.script_revision, body.voice, body.speed, body.caption_style, body.music_volume
        )
    except Conflict as e:
        raise HTTPException(409, str(e)) from None
    return _out(request, project)


@router.post("/projects/{project_id}/music", response_model=ProjectOut)
def add_music(request: Request, project_id: str, file: UploadFile = File(...)) -> ProjectOut:
    """Add (or replace) the background music. Takes effect the next time the video is made."""
    project = _get(request, project_id)
    if project.status in ("writing_script", "queued", "rendering"):
        raise HTTPException(409, "The project is busy. Wait for it to finish first.")
    store = _store(request)
    try:
        name = process_music(file.filename, file.file, store.music_path(project_id))
    except MusicError as e:
        raise HTTPException(422, str(e)) from None
    except RenderError as e:
        raise HTTPException(500, str(e)) from None
    return _out(request, store.update(project_id, lambda p: setattr(p, "music", name)))


@router.delete("/projects/{project_id}/music", response_model=ProjectOut)
def remove_music(request: Request, project_id: str) -> ProjectOut:
    project = _get(request, project_id)
    if project.status in ("writing_script", "queued", "rendering"):
        raise HTTPException(409, "The project is busy. Wait for it to finish first.")
    store = _store(request)
    store.music_path(project_id).unlink(missing_ok=True)
    return _out(request, store.update(project_id, lambda p: setattr(p, "music", None)))


@router.post("/projects/{project_id}/cancel", response_model=ProjectOut)
def cancel(request: Request, project_id: str) -> ProjectOut:
    _get(request, project_id)
    try:
        return _out(request, _runner(request).cancel(project_id))
    except Conflict as e:
        raise HTTPException(409, str(e)) from None


@router.get("/projects/{project_id}/photos/{n}")
def photo(request: Request, project_id: str, n: int, size: str = "full") -> FileResponse:
    project = _get(request, project_id)
    if not 1 <= n <= len(project.photos):
        raise HTTPException(404, "That photo doesn't exist.")
    path = _store(request).photo_path(project_id, n, thumb=size == "thumb")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/projects/{project_id}/video")
def video(request: Request, project_id: str, download: bool = False) -> FileResponse:
    project = _get(request, project_id)
    path = _store(request).video_path(project_id)
    if project.status != "done" or not path.is_file():
        raise HTTPException(404, "The video isn't ready yet.")
    name = re.sub(r"[^a-z0-9]+", "-", project.brief.name.lower()).strip("-") or "ad"
    return FileResponse(
        path, media_type="video/mp4", filename=f"{name}.mp4",
        content_disposition_type="attachment" if download else "inline",
    )


def _readable(error: ValidationError) -> str:
    parts = []
    for e in error.errors():
        where = ".".join(str(x) for x in e["loc"])
        message = e["msg"].removeprefix("Value error, ")
        parts.append(f"{where}: {message}" if where and "US dollars" not in message else message)
    return "; ".join(parts)
