# AI Product Video Maker

Turns product photos and a few details into a short vertical video ad with a script, voiceover and captions. The script is reviewed and approved before the video is rendered.

**Status:** Complete. Backend API, accounts, the React app, caption styles and optional background music.

## How it works

```mermaid
flowchart LR
    A["Photos and details"] --> B["Script<br/>Gemini, Groq fallback"]
    B --> C{{"You review and<br/>edit the script"}}
    C -->|approve| D["Voiceover<br/>Kokoro"]
    D --> E["Caption timing<br/>faster-whisper"]
    E --> F["Video<br/>Pillow frames + FFmpeg"]
    M["Your music<br/>(optional)"] -.-> F
    F --> G["1080x1920 MP4<br/>with captions"]
```

```mermaid
flowchart TB
    UI["React app<br/>(Vite, port 5173)"] -- "/api, same-origin cookie" --> API["FastAPI<br/>(port 8000)"]
    API --> Store[("outputs/projects<br/>one folder per ad")]
    API --> Jobs["Background jobs<br/>2 script workers, 1 render worker"]
    Jobs --> LLM["Gemini / Groq"]
    Jobs --> Voice["Kokoro + faster-whisper"]
    Jobs --> FF["FFmpeg"]
```

Nothing is made until you approve the script, and every step runs on your own computer except the script writing, which calls the Gemini or Groq free tier.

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

One command starts everything, opens the site, and stops both programs when you press Ctrl+C:

```powershell
.\start.ps1
```

The first run installs the website's packages. Add `-NoBrowser` to skip opening the browser. If a port is busy (`8000` for the API, `5173` for the site) it tells you instead of failing quietly. To use other ports, set `API_PORT` and `WEB_PORT` before starting the two programs by hand (a second copy of the site also needs `npm run dev -- --bypass-lock`).

To run the two programs yourself instead, start the API:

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

On the review screen you can also choose:

- **Voice and pace.** Six English voices; the default is a natural British voice.
- **Caption style.** *Bold* (white with a yellow highlight on the spoken word), *Clean* (lighter type, mint highlight), *Boxed* (words on a dark panel) or *No captions*.
- **Background music (optional).** Upload your own MP3, WAV or M4A (up to 20 MB, at least 8 seconds). It plays quietly under the voice, drops further whenever the voice speaks, fades in and out, and loops if it is shorter than the ad. Nothing is bundled, so there are no licensing surprises. Only use music you have the right to use.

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
| Approve and make the video | `POST /api/projects/{id}/render` with the `script_revision` you reviewed, and optionally `voice`, `speed`, `caption_style` and `music_volume` |
| Watch progress | `GET /api/projects/{id}` (`stage`, `progress`) |
| Add or remove music | `POST` or `DELETE /api/projects/{id}/music` (the track is checked and converted before it is kept) |
| Stop it | `POST /api/projects/{id}/cancel` |
| Play or download | `GET /api/projects/{id}/video` (add `?download=true` to download) |

Also: `GET /api/projects`, `DELETE /api/projects/{id}`, `GET /api/voices`, `GET /api/caption-styles`, `GET /api/health`.

Things the API guarantees:

- A video is only made from a script revision that was explicitly approved. If the script changed since, the request is refused with `409`.
- One video is rendered at a time; others wait with `status: "queued"`.
- Failed or interrupted work leaves the project usable. A failed render keeps its script, so retrying is one request. After a server restart, busy projects come back as retryable.
- Music uploads are probed with FFprobe, must be a real audio container (playlists that point at other files are refused), and are re-encoded to plain AAC, which drops cover art and tags.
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
cd frontend; npm test
```

The backend tests include real FFmpeg renders (they are skipped if FFmpeg isn't installed), for example checking that music really gets quieter while the voice is speaking.

## Limits

- It runs on your computer and is built for one person or a small group on a trusted network. There is no HTTPS or password reset.
- The script step needs internet and a free Gemini or Groq key. Everything after that is offline.
- Voiceover is English only. Prices are US dollars only.
- On a CPU-only computer (an Intel i5 from 2018) an 18 second ad took about 40 seconds to make.

## Checks

Each script tests one part of the stack. Run them in order; model files download on first use.

```powershell
.\.venv\Scripts\python.exe backend\scripts\check_tts.py
.\.venv\Scripts\python.exe backend\scripts\check_captions.py
.\.venv\Scripts\python.exe backend\scripts\check_render.py
.\.venv\Scripts\python.exe backend\scripts\check_llm.py
```

Output goes to `outputs\phase0\`.
