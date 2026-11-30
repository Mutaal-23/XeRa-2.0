# XeRa 2.0

A private personal AI companion: persistent identity, owned memory, local
speech, and a replaceable paid intelligence API.

**XeRa** is the project. **Hera** is the main agent; **Xeno** is her younger
brother; **Forge**, **Sage** and **Lens** are the interns. See
[docs/09-agents.md](docs/09-agents.md).

This repository is the clean start described in the Rev 0.1 architecture plan.
Nothing from XeRa v1 or the Jarvis experiments is imported.

## Rules of the house

1. Only the intelligence API may cost money. Voice, avatar, UI, storage and
   orchestration stay free, open-source or self-hosted.
2. Hera owns experience, identity, permissions and continuity. Repositories
   supply replaceable capabilities.
3. No single third-party repository owns the product.
4. Measure on real hardware before promising a number.
5. Nothing sensitive leaves owned hardware except what is deliberately sent.

## Status

| Area | State |
| --- | --- |
| Conversation | SSE streaming turns, two-mind Hera (voice + brain), cooperative cancel, Hera/Xeno switch |
| Memory | SQLite + FTS5, local embeddings, hybrid recall, facts, journal, commitments, audit, documents |
| Voice | Out: local Piper WAV, sentence by sentence. In: host recorder + local faster-whisper |
| Perception | Screen OCR (`grim` + `tesseract`), Lens vision, camera behind approval |
| Tools | Permission gate, inline approvals and resume, web search/fetch, image generation with free fallback |
| Scheduling | Due reminders, nightly memory extraction, daily SQLite backup timer |
| Intelligence | NanoGPT voice; Gemini brain with NanoGPT DeepSeek quota fallback; Groq workers with Gemini fallback |
| Clients | React + TypeScript + Vite web, Tauri 2 desktop, Flutter Android |
| Install | Portable tree + `install.sh`, no root (D-037); always-on Oracle VM behind Tailscale (D-044) |
| Avatar | VRM 1.0 in `three` + `@pixiv/three-vrm`, server-owned wardrobe (D-034) |

Current feature status is in [docs/20-capability-status.md](docs/20-capability-status.md);
audit findings and checks are in [docs/19-reliability-checklist.md](docs/19-reliability-checklist.md).

## Configure

Copy `server/.env.example` to `server/.env` and fill in:

```bash
HERA_NANOGPT_API_KEY=...            # voice, brain fallback, vision
HERA_NANOGPT_BASE_URL=https://api.nano-gpt.com/api/v1
HERA_VOICE_MODEL=gemma-4-12b-it-starry-ocean
HERA_GEMINI_KEY_FILE=~/.config/xera/gemini.key
HERA_GEMINI_MODEL=gemini-3.5-flash-lite
HERA_WORKER_MODEL=openai/gpt-oss-120b
HERA_API_TOKEN=                     # optional; required before broader exposure
HERA_UPSTREAM_URL=                  # optional; share VM conversations with desktop
HERA_TTS_VOICE=/abs/path/voice.onnx  # optional local speech (Piper)
HERA_ASR_MODEL=base.en               # optional local speech-to-text (faster-whisper)
```

Secrets live outside the repository in `~/.config/xera/`. The server reads
`server/.env`; it is gitignored and never packaged. Rotation steps are in
[docs/18-operations.md](docs/18-operations.md).

Check every configured lane with `server/.venv/bin/python server/scripts/verify_lanes.py`.
`GET /health` reports which capabilities are configured without printing keys.

## Quick start

Backend (pinned to the reviewed dependency set):

```bash
cd server
python3 -m venv .venv
.venv/bin/pip install -e ".[voice,dev]" -c constraints.txt
.venv/bin/uvicorn hera.main:app --reload --port 8787
```

Frontend:

```bash
cd app
npm ci
npm run dev
```

The UI runs on `http://localhost:5173` and proxies `/api` to `:8787`.

## Desktop app

```bash
./scripts/build-app.sh        # UI + Tauri binary (first build ~5 min)
```

Launch **XeRa** from the app menu, or run `app/src-tauri/target/release/xera`.
The window starts the Python service itself (unless one is already listening on
`:8787`) and stops it when the window closes.

Build a portable install:

```bash
scripts/package.sh                 # builds dist/XeRa-<version>-x86_64.tar.zst
tar -xf dist/XeRa-*.tar.zst && cd XeRa-* && ./install.sh
```

`package.sh` creates `server/.venv` if a clean checkout has none, builds the UI,
assembles the sidecar, then builds the binary. The archive holds no API keys,
database, generated images or backups. `install.sh` copies the owner's
`~/.config/xera/xera.env` into the tree and rewrites absolute voice/key paths.
Runtime state lives in `${XDG_DATA_HOME:-~/.local/share}/xera-state`, so
reinstalling preserves conversations and generated selfies.

On Arch, install `gst-plugins-good` and `gst-libav` before using the desktop
app. Without them WebKitGTK cannot create `autoaudiosink` and the window
crashes (D-042).

## On your phone

Start the server with `HERA_HOST=0.0.0.0` and open the Tailscale/LAN URL.
Browser push-to-talk records on the phone and uploads to
`/api/v1/speech/transcribe`; continuous live mode remains desktop-only.
Microphone access needs HTTPS (Tailscale Serve) or localhost. Before exposing the
service beyond localhost, set `HERA_API_TOKEN` in the protected environment file;
web uses a login cookie and Android uses a bearer token. See
[Operations](docs/18-operations.md#enable-application-authentication).

The native client in `mobile/` uses the same FastAPI contract:

```bash
cd mobile
flutter pub get
flutter test
flutter run
```

Set the server URL in the app's Settings drawer. Debug builds only: release
signing is not configured yet (see [docs/18-operations.md](docs/18-operations.md)).

## Always-on server (Oracle VM)

XeRa runs 24/7 on the existing Oracle ARM VM behind Tailscale HTTPS:

```text
https://instance-20261110-1326.tail90e587.ts.net
```

```bash
XERA_REMOTE=jarvis scripts/deploy-oracle.sh
```

The script checks the VM's capabilities, copies code/config/persona/UI without
secrets or state, installs the pinned dependency set, seeds memory only when the
VM database is absent, and enables the daily backup timer. Override the target
with `XERA_REMOTE` and `XERA_DEST`. See [docs/18-operations.md](docs/18-operations.md).

## Backup and restore

```bash
scripts/backup-db.sh          # consistent snapshot + integrity check + retention
scripts/restore-db.sh <snapshot.db>   # stop the service first
```

The VM timer `xera-backup.timer` runs daily at 03:30 local time and keeps 14
snapshots by default. The restore drill is documented and scripted.

## Tests and checks

```bash
cd server && .venv/bin/pytest      # backend
cd app && npm run build            # type-check and build UI
cd mobile && flutter test          # Android client
cargo check --manifest-path app/src-tauri/Cargo.toml
scripts/check-docs.sh              # docs links, decisions, retired providers
scripts/ops-selftest.sh            # scripts: backup, restore, installer, invariants
```

CI runs all of these plus a gitleaks history scan
(`.github/workflows/ci.yml`).

## Layout

```
app/          React + TypeScript UI, Tauri desktop shell
server/       FastAPI integration service
mobile/       Flutter Android client
contracts/    Event and interface contracts shared by every client
config/       Agent roster, voices, workspaces, systemd units
docs/         Vision, architecture, decisions, roadmap, operations
scripts/      Build, deploy, backup and check helpers
persona/      Voice prompt material
```

## Avatar

Hera is a **VRM** (VRoid) model rendered with three.js: she blinks, lip-syncs
while speaking, looks at you, and changes expression with `emotion.changed`.
Models live in `app/public/models/hera/` (gitignored). The server chooses the
outfit (`hera/wardrobe.py`): night → casual, day → blue dress, roughly one day
in seven → a special outfit, and an explicit request overrides the day.

There is no outfit button; she decides. `GET /api/v1/avatar` reports the choice,
and `avatar.outfit` events swap the model live. Selfies are generated media
(D-050), never a replacement for the VRM.

## Documentation

Read in order: [Vision](docs/00-vision.md), [Architecture](docs/01-architecture.md),
[Decisions](docs/02-decisions.md), [Roadmap](docs/03-roadmap.md), [Operations](docs/18-operations.md).
