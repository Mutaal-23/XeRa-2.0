# Architecture

XeRa is one companion service with replaceable clients. The service owns
behaviour, identity and memory; clients render events and capture input.

```
        web (React/Vite)      desktop (Tauri 2)      phone (Flutter)
                 \                  |                   /
                  +-------- HTTP + SSE (/api/v1) --------+
                                    |
                        Hera integration service
                        FastAPI, single process
     +--------------------+---------------------+--------------------+
     |                    |                     |                    |
  orchestration       tools + approvals     scheduler            memory
  routing, lanes      gate, audit           reminders, nightly   SQLite + FTS5
     |                    |                     |                    |
  voice / brain       web, camera, image     backups              embeddings
  Piper / whisper     OCR, workspaces                             documents
     |                    |                     |                    |
     +--------------------+---------------------+--------------------+
                                    |
                 paid intelligence APIs (the only recurring cost)
         NanoGPT voice · Gemini brain · Groq workers · optional OpenRouter
```

## Clients

| Client | Where | Role |
| --- | --- | --- |
| Web | `app/` React + TypeScript + Vite | full UI: chat, memory, tools, voice, workspaces |
| Desktop | `app/src-tauri` | one native window; starts/stops the local service |
| Android | `mobile/` Flutter | chat, native audio, mic upload, approvals, avatar WebView |

Every client consumes the same contract. Replacing a client never changes
behaviour, because behaviour is not in the client.

## Service

`server/hera/` is a thin FastAPI integration service, not a second agent
runtime. Main modules:

| Module | Responsibility |
| --- | --- |
| `main.py` | app wiring, lifespan, scheduler, UI serving |
| `api/` | HTTP and SSE endpoints |
| `orchestration.py` | routing, streaming, prompts, outbound ledger |
| `lanes.py`, `llm.py`, `fallback.py` | provider adapters and daily fallback |
| `memory.py`, `semantic.py`, `embeddings.py` | SQLite store, hybrid recall, local vectors |
| `explicit_memory.py`, `nightly.py` | facts, journal, extraction, corrections |
| `speech.py`, `asr.py`, `recorder.py`, `voices.py` | Piper TTS, faster-whisper, host mic |
| `tools.py`, `web.py`, `images.py`, `selfie.py`, `camera.py` | permission-gated capabilities |
| `perception.py`, `vision.py` | local OCR and Lens image understanding |
| `documents.py`, `workspaces.py` | document RAG and desktop presets |
| `behavior.py`, `wardrobe.py`, `mood.py` | avatar direction and affect |
| `scheduler.py`, `reminders.py`, `nightly.py` | due reminders and nightly work |
| `db_maintenance.py`, `reset.py` | consistent snapshots and memory reset |

The adapter coordinates. It does not re-implement the model loop, memory
extraction or tool execution inside a second runtime.

## Event timeline

One semantic timeline per session, served as SSE. The schema is
`contracts/events.schema.json`.

- Every event carries `type`, `session_id`, `seq`, `ts`; turn events add
  `turn_id`.
- A cancelled turn's late chunks keep the stale `turn_id` and are dropped.
- `turn.stage` reports `thinking`/`speaking`; `turn.status` adds user-facing
  activity such as `web_search` or `image_generate`.
- `avatar.*`, `emotion.changed` and `reminder.due` drive renderers and UI.

Renderers translate events; they never decide.

## Model access

One OpenAI-compatible adapter covers every lane. Differences are configuration,
not code:

| Lane | Provider | Default model | Duty |
| --- | --- | --- | --- |
| `hera` (voice) | NanoGPT | `gemma-4-12b-it-starry-ocean` | tone, feelings, the reply read and heard |
| `hera-brain` | Gemini | `gemini-3.5-flash-lite` | reasoning, decisions, work, extraction |
| `hera-brain` fallback | NanoGPT | `deepseek/deepseek-v4.1-flash` | same-day quota fallback |
| `xeno` | Groq | `openai/gpt-oss-120b` | long technical work |
| `forge` / `sage` / `lens` | Groq | `openai/gpt-oss-120b` | interns, vision |

Lanes are provider-agnostic. A missing lane degrades a turn and sets
`turn.ended.degraded`; it never crashes the client. Legacy OpenRouter lanes
remain available for explicit configs. `GET /api/v1/agents` and `/health`
report the active mapping without secrets.

## Data

- SQLite + FTS5 is the single memory store: facts, aliases, journal, messages,
  commitments, audit, approvals, media, documents and embeddings.
- Embeddings are local (`fastembed`, ONNX, CPU). Keyword recall remains the
  fallback when the embedder is unavailable.
- Documents live in their own tables and FTS index, never in the journal.
- Source checkouts keep state in `server/data/`; installed desktops keep it in
  `${XDG_DATA_HOME:-~/.local/share}/xera-state`; the VM keeps it in
  `<deploy>/server/data`.
- Backups use SQLite's online backup API and are integrity-checked; restore is
  scripted (D-058, `docs/18-operations.md`).

## Voice

```
host recorder (pw-record/parecord/arecord) -> faster-whisper (local)
browser phone mic -> POST /api/v1/speech/transcribe -> faster-whisper

reply text -> sentence buffer -> Piper (local ONNX) -> WAV -> client playback
```

Audio never goes to a paid service. Continuous live mode is host-only and
half-duplex until echo cancellation is proven; browser push-to-talk uploads one
clip per turn.

## Deployment

| Shape | State | Exposure |
| --- | --- | --- |
| Source checkout | `server/data` | localhost |
| Portable desktop install | `xera-state` (external) | localhost |
| Portable desktop in Shared VM mode | local speech state; VM conversation state | localhost proxy to VM HTTPS |
| Oracle VM | `<deploy>/server/data` | Tailscale Serve only |

With `HERA_UPSTREAM_URL`, the desktop service streams sessions, turns, events,
memory, documents, media and approvals to the VM while speech, perception,
workspaces and direct tool endpoints remain local (D-064). This is a transport
proxy, not a second memory store. Model-invoked tools in a proxied turn execute on
the VM, so desktop-host operations still require Local mode.

Secrets come from `server/.env`, which is gitignored, never packaged and never
sent to the VM by the deploy script. The VM `.env` is written from the owner's
protected `~/.config/xera/xera.env`.
