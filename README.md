# XeRa 2.0

A private personal AI companion: persistent identity, owned memory, natural
low-latency voice, and a replaceable paid intelligence API.

**XeRa** is the project. **Hera** is the main agent; **Xeno** is her younger
brother; **Forge**, **Sage** and **Lens** are the interns. See
[docs/09-agents.md](docs/09-agents.md).

This repository is the clean start described in the Rev 0.1 architecture plan.
Nothing from XeRa v1 or the Jarvis experiments is imported. Proven ideas are
carried as written decisions, not as code.

## Rules of the house

1. Only the intelligence API may cost money. Voice, avatar, UI, storage and
   orchestration stay free, open-source or self-hosted.
2. Hera owns experience, identity, permissions and continuity. Repositories
   supply replaceable capabilities.
3. No single third-party repository owns the product.
4. Measure on real hardware before promising a number.
5. Nothing sensitive leaves owned hardware except what is deliberately sent.

## Status

The backend is complete as a companion core; the UI is a working client.

| Area | State |
| --- | --- |
| Conversation | Streaming turns, two-mind Hera (voice + brain), work turns answer straight from the brain, Hera/Xeno switch |
| Memory | SQLite + FTS5, local embeddings, facts, journal, commitments, audit |
| Voice | Out: Piper (local WAV, streamed sentence by sentence). In: local faster-whisper + host recorder |
| Perception | Screen OCR (grim + tesseract) and Lens vision |
| Tools | Permission gate, approvals, camera, image generation |
| Scheduling | Reminders (spoken in chat when due) and nightly memory extraction |
| Intelligence | NanoGPT Starry Ocean voice; Gemini brain (NanoGPT DeepSeek quota fallback); Groq workers (Gemini fallback) |
| UI | React + TypeScript + Vite, dark/light, section rail, restored chat history |
| Install | Portable tree + `install.sh`, no root (D-037) |
| Avatar | VRM 1.0 in `three` + `@pixiv/three-vrm`, server-owned wardrobe (D-034) |

## Configure

Copy `server/.env.example` to `server/.env` and fill in:

```bash
HERA_NANOGPT_API_KEY=...            # voice, brain, vision, embeddings
HERA_NANOGPT_BASE_URL=https://api.nano-gpt.com/api/v1
HERA_VOICE_MODEL=gemma-4-12b-it-starry-ocean
HERA_LLM_MODEL=thinkingmachines/inkling-2-mini
HERA_GEMINI_KEY_FILE=~/.config/xera/gemini.key
HERA_GEMINI_MODEL=gemini-3.5-flash-lite
HERA_WORKER_MODEL=openai/gpt-oss-120b
HERA_TTS_VOICE=/abs/path/voice.onnx  # optional local speech (Piper)
HERA_ASR_MODEL=base.en               # optional local speech-to-text (faster-whisper)
```

Check every configured lane with `cd server && .venv/bin/python scripts/verify_lanes.py`.

## Desktop audio requirement

On Arch, install `gst-plugins-good` and `gst-libav` before using the Tauri app.
Without them WebKitGTK cannot create `autoaudiosink` and the window crashes.

## Install as an app

```bash
scripts/package.sh                 # builds dist/XeRa-<version>-x86_64.tar.zst
tar -xf dist/XeRa-*.tar.zst && cd XeRa-* && ./install.sh
```

On a phone, run the server with `HERA_HOST=0.0.0.0` and open the Tailscale/LAN URL. Browser push-to-talk records on the phone and uploads to `/speech/transcribe`; continuous live mode remains desktop-only. Microphone access requires HTTPS (Tailscale Serve) or localhost.

That copies everything (binary, service, virtualenv, voice, UI) into
`~/.local/share/xera` and adds a desktop entry. No root, no system packages.
The archive contains no API keys; `install.sh` copies your protected `~/.config/xera/xera.env` into the installed tree.


## Layout

```
app/          React + TypeScript UI (Vite)
server/       FastAPI integration service
contracts/    Event and interface contracts shared by every client
docs/         Vision, architecture, decisions, roadmap, risks
scripts/      Local development helpers
```

## Quick start

Backend:

```bash
cd server
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/uvicorn hera.main:app --reload --port 8787
```

Frontend:

```bash
cd app
npm install
npm run dev
```

The UI runs on `http://localhost:5173` and proxies `/api` to `:8787`.

## Run it as a desktop app

```bash
./scripts/build-app.sh        # builds the UI + the Tauri binary (first build ~5 min)
```

Then launch **XeRa** from your app menu — it's installed as a desktop entry — or
run:

```bash
app/src-tauri/target/release/xera
```

That is one native window with no browser and no URL bar. On start it launches
the Python service itself (unless one is already on `:8787`) and stops it when
the window closes.

`XeRa.desktop` is the launcher; the copy in `~/.local/share/applications/` puts
it in the menu.

Browser fallback for development:

```bash
./scripts/app.sh              # serves UI + API on :8787 and opens the browser
```

## On your phone

The script binds `0.0.0.0`, so any device on the same network can open
`http://<your-computer-LAN-ip>:8787`. The UI is a PWA: use the browser's
"Install app" / "Add to Home Screen" for a full-screen icon.

Security: there is no login yet, so this is **LAN only**. For access outside
your home, put it behind Tailscale or a reverse proxy — never expose port 8787
to the internet.

## Avatar

Hera is a **VRM** (VRoid) model rendered with three.js, not a picture. She
blinks, lip-syncs while speaking, looks at you, and changes expression with
`emotion.changed`.

Models live in `app/public/models/hera/` (gitignored). The server chooses the
outfit (`hera/wardrobe.py`):

| When | Outfit |
| --- | --- |
| night, 22:00–07:00 | casual hoodie |
| day, default | navy blue dress |
| ~1 day in 7 | a special outfit (red / formal pink / white shirt) |
| you ask | whatever you name — "wear the red dress" |

There is no outfit button; she decides. `GET /api/v1/avatar` reports the choice,
and `avatar.outfit` events swap the model live.

Optional Live2D (off by default):
`VITE_AVATAR_MODEL=/models/<name>/<name>.model3.json npm run build`.


## Documentation

Read in order: [Vision](docs/00-vision.md), [Architecture](docs/01-architecture.md),
[Decisions](docs/02-decisions.md), [Roadmap](docs/03-roadmap.md).

## Always-on server (Oracle VM)

XeRa runs 24/7 on the existing Oracle ARM VM behind Tailscale HTTPS:

```text
https://instance-20261110-1326.tail90e587.ts.net
```

Deploy updates with:

```bash
scripts/deploy-oracle.sh
```

The service is `xera-api.service`; state lives in `~/xera/server/data` on the
VM. The laptop may be off.

## Android app (Flutter)

`mobile/` is the native Android client. It talks to the same FastAPI API over
Tailscale/LAN and adds phone-local microphone recording, native audio playback,
chat history, Hera/Xeno switching, inline tool approvals and an avatar WebView.

```bash
cd mobile
flutter pub get
flutter run
# or
flutter build apk --debug
```

Set the server URL in the app's Settings drawer (default:
`http://100.100.129.33:8787`). The app requests `INTERNET` and `RECORD_AUDIO`;
cleartext HTTP is enabled for trusted Tailscale/LAN use.
