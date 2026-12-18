"""What the API sends and receives."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..script.editing import estimated_seconds
from ..script.models import ProductBrief, Script
from ..video.render import DEFAULT_MUSIC_VOLUME, MUSIC_VOLUME_RANGE
from ..video.subtitles import CAPTION_STYLES, DEFAULT_STYLE, NO_CAPTIONS
from ..voice.tts import DEFAULT_VOICE, MAX_SPEED, MIN_SPEED, VOICES
from .store import Project, Status


class PhotoOut(BaseModel):
    n: int  # the number scenes use to refer to this photo
    url: str
    thumb_url: str


class ProjectOut(BaseModel):
    id: str
    created_at: datetime
    updated_at: datetime
    brief: ProductBrief
    photos: list[PhotoOut]
    status: Status
    error: str | None
    script: Script | None
    script_revision: int
    script_provider: str | None
    warnings: list[str]
    estimated_seconds: int | None
    voice: str
    speed: float
    caption_style: str
    music: str | None
    music_volume: float
    stage: str | None  # "queued", "voiceover" or "rendering" while busy
    progress: float  # 0 to 1 while rendering
    video_url: str | None
    video_seconds: float | None
    render_warnings: list[str]


def to_out(p: Project, stage: str | None, progress: float) -> ProjectOut:
    base = f"/api/projects/{p.id}"
    return ProjectOut(
        id=p.id, created_at=p.created_at, updated_at=p.updated_at, brief=p.brief,
        photos=[
            PhotoOut(n=n, url=f"{base}/photos/{n}", thumb_url=f"{base}/photos/{n}?size=thumb")
            for n in range(1, len(p.photos) + 1)
        ],
        status=p.status, error=p.error, script=p.script, script_revision=p.script_revision,
        script_provider=p.script_provider, warnings=p.warnings,
        estimated_seconds=estimated_seconds(p.script) if p.script else None,
        voice=p.voice, speed=p.speed, caption_style=p.caption_style, music=p.music,
        music_volume=p.music_volume, stage=stage, progress=progress,
        video_url=f"{base}/video" if p.status == "done" else None,
        video_seconds=p.video_seconds, render_warnings=p.render_warnings,
    )


class EditedScene(BaseModel):
    """Checked by script.editing.check_edit, which gives friendlier messages than field rules."""

    role: Literal["hook", "benefit", "cta"]
    voiceover: str
    photo: int


class ScriptEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = Field(description="The script_revision these edits are based on")
    scenes: list[EditedScene]


class RenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    script_revision: int = Field(description="The script_revision the user reviewed and approved")
    voice: str = DEFAULT_VOICE
    speed: float = Field(default=1.0, ge=MIN_SPEED, le=MAX_SPEED)
    caption_style: str = DEFAULT_STYLE
    music_volume: float = Field(default=DEFAULT_MUSIC_VOLUME, ge=MUSIC_VOLUME_RANGE[0], le=MUSIC_VOLUME_RANGE[1])

    @field_validator("caption_style")
    @classmethod
    def _known_style(cls, v: str) -> str:
        if v != NO_CAPTIONS and v not in CAPTION_STYLES:
            raise ValueError(f"unknown caption style. Choose from: {', '.join([*CAPTION_STYLES, NO_CAPTIONS])}")
        return v

    @field_validator("voice")
    @classmethod
    def _known_voice(cls, v: str) -> str:
        if v not in VOICES:
            raise ValueError(f"unknown voice. Choose from: {', '.join(VOICES)}")
        return v


class CaptionStyleOut(BaseModel):
    id: str
    name: str


class VoiceOut(BaseModel):
    id: str
    description: str


class HealthOut(BaseModel):
    ok: bool
    problems: list[str]
    ffmpeg: bool
    gemini_key: bool
    groq_key: bool
    voice_model: bool
    status: Literal["ready", "degraded", "broken"]
