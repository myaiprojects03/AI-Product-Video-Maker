# AI Product Video Maker

Turns product photos and a few details into a short vertical video ad with a script, voiceover and captions. The script is reviewed and approved before the video is rendered.

**Status:** Phase 2 (voiceover and captions) complete. Video rendering is next.

## Stack

| Need           | Tool                          |
| -------------- | ----------------------------- |
| Script         | Gemini, with Groq as fallback |
| Voiceover      | Kokoro (`kokoro-onnx`, CPU)   |
| Caption timing | faster-whisper (`small.en`)   |
| Video          | FFmpeg with Python            |
| Backend        | FastAPI                       |
| Frontend       | React                         |

## Setup (Windows)

Requires Python 3.11 or 3.12.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
Copy-Item .env.example .env   # then add your Gemini and Groq keys
```

Download the [FFmpeg essentials build](https://www.gyan.dev/ffmpeg/builds/) and put `ffmpeg.exe` and `ffprobe.exe` in `.tools\ffmpeg\`.

## Generate a script

A product folder holds 1 to 10 photos and a `brief.json`:

```json
{
  "name": "Ember Trail Travel Mug",
  "features": ["Keeps drinks hot for 8 hours", "Leakproof lid"],
  "price": "$34.99",
  "audience": "Commuters",
  "tone": "Friendly",
  "cta": "Grab yours today"
}
```

Only `name` and `features` are required. `description` is also accepted. Prices are in US dollars only. Then run:

```powershell
.\.venv\Scripts\python.exe backend\scripts\make_script.py backend\samples\travel-mug
```

There are five sample products in `backend\samples\` (with placeholder photos). The script is printed and saved to `outputs\scripts\`.

How it works:

1. The brief and photos go to Gemini Flash. If it's overloaded or rate limited, the request falls back to Gemini Flash-Lite, then to Qwen on Groq.
2. The result is validated: scene structure, length, photo references, and any number or common ad claim (discounts, warranties, free shipping...) that isn't in the brief. Failures are sent back for a rewrite.
3. A second model fact-checks the wording against the brief. Claims it still doubts after one rewrite are returned as warnings for the human reviewer.

## Generate the voiceover and captions

Takes a script from the previous step. You can edit its `voiceover` lines first.

```powershell
.\.venv\Scripts\python.exe backend\scripts\make_voiceover.py outputs\scripts\travel-mug.json --preview
```

`--preview` makes a plain video with the audio and captions and opens it. Other options are `--voice` (six English voices; see `--help`) and `--speed` (0.7 to 1.5).

Output goes to `outputs\voiceover\<name>\`: `voiceover.wav`, `captions.srt`, and a `timeline.json` with scene and word timings for the renderer.

How it works:

1. Each scene's text is converted to a spoken form (`$34.99` becomes "34 dollars and 99 cents") and voiced with Kokoro.
2. faster-whisper finds when each word is spoken.
3. Those timings are matched back to the original script, so captions show the approved text and not the transcription.
4. Words are grouped into short captions that break at punctuation.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest backend
```

## Checks

Each script tests one part of the stack. Run them in order; model files download on first use.

```powershell
.\.venv\Scripts\python.exe backend\scripts\check_tts.py
.\.venv\Scripts\python.exe backend\scripts\check_captions.py
.\.venv\Scripts\python.exe backend\scripts\check_render.py
.\.venv\Scripts\python.exe backend\scripts\check_llm.py
```

Output goes to `outputs\phase0\`.
