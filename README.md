# AI Product Video Maker

Turns product photos and a few details into a short vertical video ad with a script, voiceover and captions. The script is reviewed and approved before the video is rendered.

**Status:** Phases 0 to 5 complete: the backend API, accounts, and the React frontend (landing page, sign-up and log-in, and the app for making videos). Polish is next.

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

## Make an ad

Put 1 to 10 photos and a `brief.json` (format below) in a folder, then run:

```powershell
.\.venv\Scripts\python.exe backend\scripts\make_ad.py outputs\my-products
```

It writes the script, shows it to you, and waits for a `y` before making anything. The finished 1080x1920 MP4 lands in `outputs\videos\`. To change the wording, edit `outputs\scripts\<folder name>.json` and run it again. `--new-script` writes a fresh one, and `--voice` and `--speed` work as described below.

How the video is put together:

1. Photos close to 9:16 fill the frame. Others are cropped toward the product to keep it large, and the remaining space is filled with a blurred copy.
2. Each photo gets a slow zoom or pan, rendered with sub-pixel precision, with crossfades between photos.
3. Captions highlight each word as it's spoken. They're placed at the top or bottom of the safe area, whichever is less likely to cover the product.
4. FFmpeg burns in the captions, normalizes the audio to -14 LUFS and encodes H.264/AAC.

The sections below run the script and voiceover steps on their own.

## Run the app

Two programs run side by side. Start the API:

```powershell
.\.venv\Scripts\python.exe backend\scripts\serve.py
```

and, in a second terminal, the website (needs Node.js; run `npm install` once inside `frontend`):

```powershell
cd frontend
npm install
npm run dev
```

Then open `http://localhost:5173`. The landing page describes the project. Sign up, and you land in the app: add photos and details, review and edit the script, approve it, then watch the video being made and download it.

`npm test` runs the frontend tests, and `npm run build` type-checks and builds the site. The dev server forwards `/api` to the backend, so the site and the API share one address and the log-in cookie just works.

## Accounts

Anyone using the app has an account, and each account only sees its own videos. Accounts live on this computer (`outputs\accounts\`). Passwords are stored only as salted scrypt hashes, and a log-in is a random token in an `HttpOnly` cookie of which only a hash is kept. Five wrong passwords in ten minutes pause log-ins for that email. There is no email sending, so there is no "forgot password".

## The API

The API listens on `http://127.0.0.1:8000` and nowhere else. Accounts are local and there is no HTTPS, so don't expose it to a network. Open `http://127.0.0.1:8000/docs` to try every endpoint in the browser. Everything except `GET /api/health` and `GET /api/voices` needs a log-in (`POST /api/auth/signup`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`).

Each ad is a project, saved in `outputs\projects\<id>\`, so projects survive restarts. The flow:

| Step | Request |
| --- | --- |
| Upload photos and details | `POST /api/projects` (multipart: `brief` as JSON, `photos` as files) |
| Write the script | `POST /api/projects/{id}/script`, then poll `GET /api/projects/{id}` until `status` is `script_ready` |
| Edit the script | `PUT /api/projects/{id}/script` with the `revision` you edited from |
| Approve and make the video | `POST /api/projects/{id}/render` with the `script_revision` you reviewed |
| Watch progress | `GET /api/projects/{id}` (`stage`, `progress`) |
| Stop it | `POST /api/projects/{id}/cancel` |
| Play or download | `GET /api/projects/{id}/video` (add `?download=true` to download) |

Also: `GET /api/projects`, `DELETE /api/projects/{id}`, `GET /api/voices`, `GET /api/health`.

Things the API guarantees:

- A video is only made from a script revision that was explicitly approved. If the script changed since, the request is refused with `409`.
- One video is rendered at a time; others wait with `status: "queued"`.
- Failed or interrupted work leaves the project usable. A failed render keeps its script, so retrying is one request. After a server restart, busy projects come back as retryable.
- Uploads are decoded as real images (the file name and type are ignored), limited to 10 photos of at most 25 MB each, and re-saved. That fixes rotation, converts to sRGB, and removes metadata such as GPS location.
- Errors are `{"detail": "a sentence the user can read"}`.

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

1. Each scene's text is converted to a spoken form (`$34.99` becomes "34 dollars and 99 cents").
2. Kokoro reads it one sentence at a time, using misaki (the pronunciation engine it was trained with) at a slightly relaxed pace. Pauses vary with how each sentence ends: longer after a question, shorter after a short line. The default voice is `bf_emma`.
3. The track gets a light studio finish: rumble and harshness trimmed, loud and soft words evened out, and a very quiet room tone under the gaps. This never changes timing.
4. faster-whisper finds when each word is spoken.
5. Those timings are matched back to the original script, so captions show the approved text and not the transcription.
6. Words are grouped into short captions that break at punctuation.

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
