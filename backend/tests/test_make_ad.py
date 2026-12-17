"""The review step: nothing may be voiced or rendered until the user approves the script."""

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

_spec = importlib.util.spec_from_file_location(
    "make_ad", Path(__file__).resolve().parents[1] / "scripts" / "make_ad.py"
)
make_ad = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_ad)


@pytest.fixture
def run(tmp_path, monkeypatch):
    folder = tmp_path / "mug"
    folder.mkdir()
    Image.new("RGB", (10, 10)).save(folder / "a.jpg")
    scripts = tmp_path / "outputs" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "mug.json").write_text(json.dumps({
        "script": {"scenes": [{"role": "hook", "voiceover": "Need a mug?", "photo": 1}]},
        "photos": ["a.jpg"],
    }))

    calls = []

    def voiceover(*args, **kwargs):
        calls.append("voiceover")
        return SimpleNamespace(duration=2.0, warnings=[])

    def render(timeline, photos, audio, out, **kwargs):
        calls.append("render")
        return out

    monkeypatch.setattr(make_ad, "ROOT", tmp_path)
    monkeypatch.setattr(make_ad, "build_voiceover", voiceover)
    monkeypatch.setattr(make_ad, "render_video", render)
    monkeypatch.setenv("NO_OPEN", "1")
    monkeypatch.setattr(sys.stdout, "reconfigure", lambda **_: None, raising=False)

    def invoke(*flags, answer=None, interactive=True):
        monkeypatch.setattr(sys, "argv", ["make_ad.py", str(folder), *flags])
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: interactive))
        monkeypatch.setattr("builtins.input", lambda _: answer)
        assert make_ad.main() == 0
        return calls

    return invoke


@pytest.mark.parametrize("answer", ["n", "", "no", "wait"])
def test_anything_but_yes_stops_before_any_work(run, answer):
    assert run(answer=answer) == []


@pytest.mark.parametrize("answer", ["y", "YES"])
def test_yes_makes_the_video(run, answer):
    assert run(answer=answer) == ["voiceover", "render"]


def test_no_terminal_and_no_flag_stops(run):
    assert run(interactive=False) == []


def test_yes_flag_skips_the_question(run):
    assert run("--yes", interactive=False) == ["voiceover", "render"]
