# ZeRa — Project Hera 2.0

A private personal AI companion: persistent identity, owned memory, natural
low-latency voice, and a replaceable paid intelligence API.

**ZeRa** is the project. **Hera** is the main agent; **Xeno** is her younger
brother; **Forge**, **Sage** and **Lens** are the interns. See
[docs/09-agents.md](docs/09-agents.md).

This repository is the clean start described in the Rev 0.1 architecture plan.
Nothing from ZeRa v1 or the Jarvis experiments is imported. Proven ideas are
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

Phase 0, day one: repository, contracts, docs and runnable shells.

| Area | State |
| --- | --- |
| Assistant runtime | Hermes Agent, leading candidate, POC required |
| Avatar | Persona Engine (Live2D), candidate, isolation required |
| UI | React + TypeScript + Vite + Tauri 2 |
| Integration service | FastAPI, thin adapter only |
| Voice | sherpa-onnx + Silero VAD + WebRTC APM + Kokoro |
| Storage | SQLite + FTS5 |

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

## Documentation

Read in order: [Vision](docs/00-vision.md), [Architecture](docs/01-architecture.md),
[Decisions](docs/02-decisions.md), [Roadmap](docs/03-roadmap.md).
