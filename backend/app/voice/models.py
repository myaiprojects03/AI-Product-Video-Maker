"""Output types for voiceover and caption generation. All times are in seconds."""

from pydantic import BaseModel


class Word(BaseModel):
    text: str
    start: float
    end: float


class Caption(BaseModel):
    """A few words shown on screen together."""

    start: float
    end: float
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


class SceneTiming(BaseModel):
    role: str
    photo: int
    voiceover: str
    start: float  # when this scene's photo appears
    end: float  # when the next scene's photo appears


class Timeline(BaseModel):
    """Everything the video renderer needs to know about the audio."""

    duration: float
    voice: str
    speed: float
    scenes: list[SceneTiming]
    captions: list[Caption]
    warnings: list[str] = []
