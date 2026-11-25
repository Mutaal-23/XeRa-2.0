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
| Conversation | Streaming turns, two-mind Hera (voice + brain), mode/route control |
| Memory | SQLite + FTS5, local embeddings, facts, journal, commitments, audit |
| Voice | Piper, local WAV (`/api/v1/speech/synthesize`) |
| Perception | Screen OCR (grim + tesseract) and Lens vision |
| Tools | Permission gate, approvals, camera, image generation |
| Scheduling | Reminders and nightly memory extraction |
| Intelligence | NanoGPT: `z-ai/glm-4.7-flash` voice, `deepseek/deepseek-v4.1-flash` brain |
| UI | React + TypeScript + Vite, dark/light, section rail |
| Runtime | Hermes vs native remains an open decision (D-016) |
| Avatar | Placeholder; contract is stable (D-017) |

## Configure

Copy `server/.env.example` to `server/.env` and fill in:

```bash
HERA_NANOGPT_API_KEY=...            # voice, brain, vision, embeddings
HERA_NANOGPT_BASE_URL=https://api.nano-gpt.com/api/v1
HERA_VOICE_MODEL=z-ai/glm-4.7-flash
HERA_LLM_MODEL=deepseek/deepseek-v4.1-flash
HERA_TTS_VOICE=/abs/path/voice.onnx  # optional local speech
```

Check every configured lane with `cd server && .venv/bin/python scripts/verify_lanes.py`.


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

## Run it as one app

```bash
./scripts/app.sh          # builds the UI once, serves UI + API, opens browser
```

One process on port 8787. The built UI is served by FastAPI, so there is no
second server and no dev tooling. Add `--no-open` to start headless.

`XeRa.desktop` is a launcher: copy it to `~/.local/share/applications/` and the
app appears in the desktop menu.

## On your phone

The script binds `0.0.0.0`, so any device on the same network can open
`http://<your-computer-LAN-ip>:8787`. The UI is a PWA: use the browser's
"Install app" / "Add to Home Screen" for a full-screen icon.

Security: there is no login yet, so this is **LAN only**. For access outside
your home, put it behind Tailscale or a reverse proxy — never expose port 8787
to the internet.

## Avatar

A Live2D prototype is wired in: `app/public/assets/live2dcubismcore.min.js` plus
`pixi-live2d-display`. The model lives at
`app/public/models/haru/Haru.model3.json` (sample, gitignored).

Replace it with your own model:

```bash
# put <name>.model3.json + moc3 + textures + motions under:
app/public/models/<name>/
# then build with:
VITE_AVATAR_MODEL=/models/<name>/<name>.model3.json npm run build
```

Behaviour: Idle motion, TapBody while speaking, expressions F01–F08 on
`emotion.changed`, mouth movement on `ParamMouthOpenY`. If the model fails to
load it falls back to `app/public/avatar.png`, then the monogram.

Live2D/animated avatars remain a later phase (D-017); the event contract
(`avatar.state`, `emotion.changed`) is already there for it. The chosen path is
a Cubism Web SDK renderer; Persona Engine was rejected (no licence, CUDA-only,
C#/Spout desktop).


## Documentation

Read in order: [Vision](docs/00-vision.md), [Architecture](docs/01-architecture.md),
[Decisions](docs/02-decisions.md), [Roadmap](docs/03-roadmap.md).
