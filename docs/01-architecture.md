# Architecture — Rev 0.1

Logical architecture. Not every box is a process on day one. Start with the
fewest moving parts that keep the boundaries clean.

```
              XE RA EXPERIENCE
   React + TypeScript UI / conversation / captions
        Desktop: Tauri 2    Mobile: PWA first
                       |
            Hera Experience Adapter
   session state / events / permissions / UI API
                       |
     +-----------------+-------------------+
     |                 |                   |
 Voice Runtime     Avatar Runtime      Assistant Runtime
 local capture     Persona Engine      Hermes Agent
 VAD / streaming   Live2D rendering     tools / skills
 ASR / local TTS   expressions          tasks / subagents
 interruption      lip-sync             model API
     |                 |                   |
     +-----------------+-------------------+
                       |
              Hera-owned data layer
   identity / settings / conversation index
   memory export / permissions / audit
   SQLite + FTS5 first; Postgres only if justified
```

## Ownership boundary

Hera owns the experience, identity, permissions and continuity. Repositories
supply replaceable capabilities.

- Runtime handles agent execution.
- Local voice handles speech.
- Renderer handles expression.
- The adapter coordinates.
- The paid model API supplies intelligence only.

## The adapter

A thin FastAPI service. It is not an agent. It:

- owns session identity and the event timeline,
- brokers permissions and approvals,
- adapts the runtime's streaming interface to Hera's events,
- persists Hera-owned state,
- enforces the privacy gate and the outbound audit.

It must not re-implement the agent loop, memory extraction or skill execution.

## Event contract

Every surface — UI, avatar, voice, logs — consumes one timeline. Semantic
events, not engine commands. The schema lives in
`contracts/events.schema.json`.

Core event types:

```
session.started      avatar.state        caption.updated
turn.started         speech.started      speech.audio_chunk
turn.token           speech.ended        speech.interrupted
turn.ended           emotion.changed     gesture.requested
task.updated         approval.requested  approval.resolved
error
```

Rules:

- Every event carries `session_id`, `seq`, `ts`.
- Late chunks from a cancelled turn carry a stale `turn_id` and are dropped.
- Renderers translate; they never decide.

## Voice pipeline

```
mic -> WebRTC APM (AEC/NS/AGC) -> Silero VAD -> sherpa-onnx streaming ASR
    -> turn finalisation -> adapter -> runtime (stream)
    -> sentence buffer -> Kokoro TTS -> playback
    -> captions + avatar events
```

Interruption is a first-class path:

```
speech during playback -> confirm not echo -> stop audio now
    -> cancel TTS + stale stream -> keep finished context -> transcribe next turn
```

Streaming ASR, streaming tokens and chunked TTS are insufficient alone. They
must be pipelined and cancellable as one coordinated session with turn IDs.

## Model access

One OpenAI-compatible adapter covers the paid intelligence API and any free
workers. Differences are configuration, not code.

The adapter never imports a vendor SDK or a vendor-specific response type.

## Data

- SQLite + FTS5 for settings, identity, conversation index, audit, approvals.
- No second vector store until retrieval is measured as insufficient.
- Backups nightly; restore is tested, not assumed.
- Export and deletion exist from the first schema, not after the first incident.

## Deployment shape

Desktop first. Local services bind to localhost. Remote access is an explicit
configuration, not a default. Additional devices pair and authenticate.
