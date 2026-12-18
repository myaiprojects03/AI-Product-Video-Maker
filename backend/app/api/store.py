"""Projects live on disk, one folder each, so they survive a restart.

    <root>/<id>/project.json   everything about the project except the files
    <root>/<id>/photos/        01.jpg, 02.jpg ... and thumbnails
    <root>/<id>/audio/         voiceover, captions and timeline
    <root>/<id>/video.mp4      the finished ad
"""

import json
import os
import re
import shutil
import threading
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from ..script.models import ProductBrief, Script
from ..voice.tts import DEFAULT_VOICE
from ..video.render import WORK_PREFIX
from .uploads import ProcessedPhoto

Status = Literal["draft", "writing_script", "script_ready", "queued", "rendering", "done"]
BUSY: frozenset[str] = frozenset({"writing_script", "queued", "rendering"})
_ID = re.compile(r"^[0-9a-f]{32}$")


class NotFound(Exception):
    pass


class Conflict(Exception):
    """The request is valid but not allowed in the project's current state."""


class Project(BaseModel):
    id: str
    owner: str | None = None  # the account this belongs to. Older projects have none and stay hidden.
    created_at: datetime
    updated_at: datetime
    brief: ProductBrief
    photos: list[str]  # file names inside photos/
    status: Status = "draft"
    error: str | None = None  # why the last attempt failed. The project stays resumable.
    script: Script | None = None
    script_revision: int = 0
    script_provider: str | None = None
    warnings: list[str] = []  # things to double-check in the script
    voice: str = DEFAULT_VOICE
    speed: float = 1.0
    caption_style: str = "bold"
    music: str | None = None  # the name to show; the file is music.m4a in the project folder
    music_volume: float = 0.15
    video_seconds: float | None = None
    render_warnings: list[str] = []


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ProjectStore:
    def __init__(self, root: Path):
        self.root = root
        self._lock = threading.RLock()

    # --- locations ---

    def folder(self, project_id: str) -> Path:
        if not _ID.match(project_id):
            raise NotFound(project_id)
        return self.root / project_id

    def photo_path(self, project_id: str, n: int, thumb: bool = False) -> Path:
        return self.folder(project_id) / "photos" / f"{'thumb_' if thumb else ''}{n:02}.jpg"

    def audio_dir(self, project_id: str) -> Path:
        return self.folder(project_id) / "audio"

    def music_path(self, project_id: str) -> Path:
        return self.folder(project_id) / "music.m4a"

    def video_path(self, project_id: str) -> Path:
        return self.folder(project_id) / "video.mp4"

    # --- reading and writing ---

    def _read(self, project_id: str) -> Project:
        path = self.folder(project_id) / "project.json"
        try:
            return Project.model_validate_json(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise NotFound(project_id) from None

    def _write(self, project: Project) -> None:
        path = self.folder(project.id) / "project.json"
        temp = path.with_suffix(".tmp")
        temp.write_text(project.model_dump_json(indent=2), encoding="utf-8")
        os.replace(temp, path)  # readers never see a half-written file

    def create(self, brief: ProductBrief, photos: list[ProcessedPhoto], owner: str | None = None) -> Project:
        project_id = uuid.uuid4().hex
        folder = self.folder(project_id)
        (folder / "photos").mkdir(parents=True)
        names = []
        for n, photo in enumerate(photos, start=1):
            self.photo_path(project_id, n).write_bytes(photo.full)
            self.photo_path(project_id, n, thumb=True).write_bytes(photo.thumb)
            names.append(f"{n:02}.jpg")
        now = _now()
        project = Project(id=project_id, owner=owner, created_at=now, updated_at=now, brief=brief, photos=names)
        with self._lock:
            self._write(project)
        return project

    def get(self, project_id: str) -> Project:
        with self._lock:
            return self._read(project_id)

    def update(self, project_id: str, change: Callable[[Project], None]) -> Project:
        """Apply a change atomically. The change may raise Conflict to refuse it."""
        with self._lock:
            project = self._read(project_id)
            change(project)
            project.updated_at = _now()
            self._write(project)
            return project

    def list(self) -> list[Project]:
        with self._lock:
            if not self.root.is_dir():
                return []
            found = []
            for folder in self.root.iterdir():
                if folder.is_dir() and _ID.match(folder.name):
                    try:
                        found.append(self._read(folder.name))
                    except (NotFound, ValueError):
                        continue  # a damaged project shouldn't hide the others
            return sorted(found, key=lambda p: p.updated_at, reverse=True)

    def delete(self, project_id: str) -> None:
        with self._lock:
            project = self._read(project_id)
            if project.status in BUSY:
                raise Conflict("This project is busy. Wait for it to finish, or cancel it, first.")
            shutil.rmtree(self.folder(project_id))

    def remove_video(self, project_id: str) -> None:
        self.video_path(project_id).unlink(missing_ok=True)
        for leftover in self.folder(project_id).glob(f"{WORK_PREFIX}*"):  # from a render that crashed
            shutil.rmtree(leftover, ignore_errors=True)
        shutil.rmtree(self.audio_dir(project_id), ignore_errors=True)
