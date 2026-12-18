"""Run the slow steps in the background, one render at a time.

Writing a script is mostly waiting on the network, so a couple can run at once. A render
uses the whole CPU, so renders queue up and run one by one.
"""

import logging
import threading
from collections.abc import Callable
from concurrent.futures import Executor, ThreadPoolExecutor

from ..script import ScriptGenerationError, generate_script
from ..video import RenderError, render_video
from ..voice import build_voiceover
from .store import BUSY, Conflict, Project, ProjectStore

log = logging.getLogger("app.api")

INTERRUPTED = "This was interrupted when the server restarted. Please try again."
VOICE_SHARE = 0.25  # of the progress bar; recording and timing the voice before the frames


class Cancelled(Exception):
    pass


class Runner:
    def __init__(
        self,
        store: ProjectStore,
        generate=generate_script,
        voiceover=build_voiceover,
        render=render_video,
        script_executor: Executor | None = None,
        render_executor: Executor | None = None,
    ):
        self.store = store
        self._generate, self._voiceover, self._render = generate, voiceover, render
        self._script_pool = script_executor or ThreadPoolExecutor(2, thread_name_prefix="script")
        self._render_pool = render_executor or ThreadPoolExecutor(1, thread_name_prefix="render")
        self._live: dict[str, tuple[str, float]] = {}  # id -> (stage, progress), only while busy
        self._cancel: set[str] = set()
        self._before_script: dict[str, str] = {}

    # --- what the UI polls ---

    def live(self, project_id: str) -> tuple[str | None, float]:
        return self._live.get(project_id, (None, 0.0))

    # --- starting work ---

    def start_script(self, project_id: str) -> Project:
        def change(p: Project) -> None:
            if p.status in BUSY:
                raise Conflict("This project is already busy. Wait for it to finish first.")
            self._before_script[project_id] = p.status
            p.status, p.error = "writing_script", None

        project = self.store.update(project_id, change)
        self._script_pool.submit(self._script_job, project_id)
        return project

    def start_render(
        self, project_id: str, script_revision: int, voice: str, speed: float,
        caption_style: str = "bold", music_volume: float = 0.15,
    ) -> Project:
        def change(p: Project) -> None:
            if p.status in BUSY:
                raise Conflict("This project is already busy. Wait for it to finish first.")
            if p.script is None:
                raise Conflict("Write and review a script before making the video.")
            if script_revision != p.script_revision:
                raise Conflict(
                    "The script changed since you reviewed it. Review the latest version, then approve it."
                )
            p.status, p.error, p.voice, p.speed = "queued", None, voice, speed
            p.caption_style, p.music_volume = caption_style, music_volume
            p.video_seconds, p.render_warnings = None, []

        project = self.store.update(project_id, change)
        self.store.remove_video(project_id)
        self._cancel.discard(project_id)
        self._live[project_id] = ("queued", 0.0)
        self._render_pool.submit(self._render_job, project_id)
        return project

    def cancel(self, project_id: str) -> Project:
        project = self.store.get(project_id)
        if project.status not in ("queued", "rendering"):
            raise Conflict("Only a video that is waiting or being made can be cancelled.")
        self._cancel.add(project_id)
        return project

    def recover(self) -> None:
        """After a restart, no job is actually running. Put busy projects back to a usable state."""
        def fix(p: Project) -> None:
            p.status = "script_ready" if p.script else "draft"
            p.error = INTERRUPTED

        for project in self.store.list():
            if project.status in BUSY:
                self.store.update(project.id, fix)
                self.store.remove_video(project.id)  # any partial video and scratch files

    # --- the jobs ---

    def _script_job(self, project_id: str) -> None:
        previous = self._before_script.pop(project_id, "draft")
        try:
            project = self.store.get(project_id)
            photos = [self.store.photo_path(project_id, n) for n in range(1, len(project.photos) + 1)]
            result = self._generate(project.brief, photos)
        except (ScriptGenerationError, ValueError) as e:
            self._script_failed(project_id, previous, str(e))
        except Exception:
            log.exception("Writing the script failed unexpectedly")
            self._script_failed(project_id, previous, "Something went wrong while writing the script.")
        else:
            def done(p: Project) -> None:
                p.status, p.error = "script_ready", None
                p.script, p.script_provider, p.warnings = result.script, result.provider, result.warnings
                p.script_revision += 1
                p.video_seconds, p.render_warnings = None, []
            self.store.update(project_id, done)
            self.store.remove_video(project_id)  # it belongs to the old script

    def _script_failed(self, project_id: str, previous: str, message: str) -> None:
        def fail(p: Project) -> None:
            p.status, p.error = previous, message  # an existing script stays untouched
        self.store.update(project_id, fail)

    def _render_job(self, project_id: str) -> None:
        try:
            if project_id in self._cancel:
                raise Cancelled
            project = self.store.update(project_id, lambda p: setattr(p, "status", "rendering"))
            self._live[project_id] = ("voiceover", 0.0)
            audio_dir = self.store.audio_dir(project_id)
            timeline = self._voiceover(project.script.scenes, audio_dir, project.voice, project.speed)

            def progress(fraction: float) -> None:
                if project_id in self._cancel:
                    raise Cancelled
                self._live[project_id] = ("rendering", VOICE_SHARE + (1 - VOICE_SHARE) * fraction)

            if project_id in self._cancel:
                raise Cancelled
            photos = [self.store.photo_path(project_id, n) for n in range(1, len(project.photos) + 1)]
            music = self.store.music_path(project_id)
            self._render(timeline, photos, audio_dir / "voiceover.wav",
                         self.store.video_path(project_id), on_progress=progress,
                         caption_style=project.caption_style,
                         music=music if project.music and music.is_file() else None,
                         music_volume=project.music_volume)

            def done(p: Project) -> None:
                p.status, p.error = "done", None
                p.video_seconds, p.render_warnings = timeline.duration, timeline.warnings
            self.store.update(project_id, done)
        except Cancelled:
            self._render_stopped(project_id, None)
        except (RenderError, ValueError) as e:
            self._render_stopped(project_id, str(e))
        except Exception:
            log.exception("Rendering failed unexpectedly")
            self._render_stopped(project_id, "Something went wrong while making the video.")
        finally:
            self._live.pop(project_id, None)
            self._cancel.discard(project_id)

    def _render_stopped(self, project_id: str, error: str | None) -> None:
        def stop(p: Project) -> None:
            p.status, p.error = "script_ready", error
        self.store.update(project_id, stop)
        self.store.remove_video(project_id)
