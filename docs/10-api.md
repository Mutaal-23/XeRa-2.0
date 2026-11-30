# API contract

The service exposes one contract for every client. It binds to `127.0.0.1` by
default. Authentication is optional for local development and enforced for every
`/api/**` route when `HERA_API_TOKEN` is configured. LAN or Tailscale exposure
remains the owner's explicit choice; application auth adds a second boundary.

## Authentication

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/auth/status` | public; returns `required` and `authenticated` |
| POST | `/api/v1/auth/login` | verify a token and set the web session cookie |
| POST | `/api/v1/auth/logout` | clear the web session cookie |

Browser clients use the HttpOnly `xera_session` cookie. Native clients may send
`Authorization: Bearer <token>`; Android also exchanges the token for a signed
in-memory cookie for its avatar WebView and sends bearer headers on media loads.
The cookie contains a signed expiry payload,
not the raw token; it is HttpOnly, SameSite=Strict, path `/`, valid for 12 hours,
and Secure on HTTPS. Login failures are rate-limited. `/health`, `/ready` and
static UI assets remain public and secret-free.

## Sessions and events

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/v1/sessions` | create a session |
| GET | `/api/v1/sessions` | past conversations, most recent first |
| GET | `/api/v1/sessions/last/{client}` | server-authoritative last chat for a client |
| GET | `/api/v1/sessions/{id}/exists` | whether a stored session still exists |
| GET | `/api/v1/sessions/{id}/history` | stored transcript; re-opens the chat |
| DELETE | `/api/v1/sessions/{id}` | close a session |
| GET | `/api/v1/sessions/{id}/events` | SSE timeline (avatar, captions, voice, reminders) |
| POST | `/api/v1/sessions/{id}/events` | append a client-reported event |
| GET | `/api/v1/sessions/{id}/events/schema` | event schema served by the service |
| GET | `/api/v1/sessions/{id}/behavior` | current avatar behavior snapshot |
| POST | `/api/v1/sessions/{id}/behavior` | report listening, transcription or playback facts |

## Turns

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/v1/turns` | ask a turn, stream the answer as SSE |
| POST | `/api/v1/turns/{id}/cancel` | cooperatively stop an active turn |
| GET | `/api/v1/turns/agents` | list answerable agents |

`POST /api/v1/turns` accepts:

```json
{"session_id": "ses_…", "text": "…", "agent": "hera", "mode": "normal"}
```

- `agent`: `hera` (default), `xeno`, `forge`, `sage`, `lens`.
- `mode`: `normal`, `work`, `gentle`.
- `reasoning_effort` (optional): `low` | `high`, overrides the lane default.
- `route` (optional): `auto` | `voice` | `brain`, overrides Hera's routing.

The response is Server-Sent Events:

```
event: turn.started
data: {"type":"turn.started","session_id":"…","seq":2,"turn_id":"…","payload":{}}

event: turn.status
data: {"type":"turn.status",…,"payload":{"stage":"thinking","label":"Thinking…"}}

event: turn.stage
data: {"type":"turn.stage",…,"payload":{"stage":"thinking","model":"gemini-3.5-flash-lite"}}

event: turn.token
data: {"type":"turn.token",…,"payload":{"text":"Hello"}}

event: turn.ended
data: {"type":"turn.ended",…,"payload":{"degraded":false}}
```

`turn.stage` flips between `thinking` and `speaking` as Hera moves between her
brain and voice lanes. `turn.status` adds user-facing activity: `thinking`,
`web_search`, `image_generate`, `tool_run` or `speaking`, with a short label.
`turn.ended.degraded` is `true` when a lane was missing and the turn fell back.

Consume **either** this stream or the session events stream for the same turn,
not both.

## Memory and documents

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/memory/profile` | current facts about the owner |
| GET | `/api/v1/memory/journal` | recent journal entries |
| POST | `/api/v1/memory/facts/{id}/correct` | retire a wrong fact and store its correction |
| GET | `/api/v1/agents` | agent roster with lanes and models |
| GET | `/api/v1/documents` | list indexed documents |
| POST | `/api/v1/documents` | raw upload with `X-Filename` and optional `X-Agent` |
| DELETE | `/api/v1/documents/{id}` | delete a document and its chunks |

Recall is scoped by agent: Xeno cannot read Hera's journal.

## Tools and approvals

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/tools` | tools and their permission declarations |
| POST | `/api/v1/tools/{name}/enable` | enable or disable a registered tool |
| POST | `/api/v1/tools/{name}/run` | run a tool behind the approval gate |
| GET | `/api/v1/approvals` | pending tool approvals |
| POST | `/api/v1/approvals/{id}/resolve` | approve or deny a pending approval |
| POST | `/api/v1/approvals/{id}/resume` | run an approved tool and continue the interrupted turn |

Arguments are validated against the declared schema before approval or
execution. Disabled, invalid, blocked, failed and successful runs all write
audit events (D-052).

## Voice and media

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/speech/status` | local ASR/TTS availability |
| GET | `/api/v1/speech/voices` | Piper voices for Hera and Xeno |
| POST | `/api/v1/speech/synthesize` | render text to WAV locally (Piper) |
| POST | `/api/v1/speech/listen/start` | open the host microphone |
| POST | `/api/v1/speech/listen/stop` | close it and return the transcript |
| POST | `/api/v1/speech/listen/cancel` | discard the recording |
| POST | `/api/v1/speech/transcribe` | transcribe a raw audio body |
| POST | `/api/v1/speech/live/start` | start continuous host capture |
| POST | `/api/v1/speech/live/stop` | stop continuous capture |
| POST | `/api/v1/speech/live/mute` | mute/unmute during playback |
| GET | `/api/v1/speech/live/events` | SSE live-capture events |
| GET | `/api/v1/media` | generated-image gallery metadata |
| GET | `/api/v1/media/{id}` | serve one recorded generated image |

## Perception, reminders and workspaces

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/v1/perception/screen` | capture + OCR the screen (local) |
| POST | `/api/v1/perception/describe` | describe an image or frame via the Lens lane |
| POST | `/api/v1/reminders` | create a reminder (natural-language schedule) |
| GET | `/api/v1/reminders` | list open reminders |
| GET | `/api/v1/reminders/due` | reminders due now |
| POST | `/api/v1/reminders/{id}/complete` | mark a reminder complete |
| GET | `/api/v1/workspaces` | list owner-defined workspace presets |
| POST | `/api/v1/workspaces/{id}/launch` | launch a validated preset |
| POST | `/api/v1/reactions` | one in-character line for a poke |
| GET | `/api/v1/avatar?agent=` | current outfit and model for an agent |

## System

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | liveness + capability report (no secrets) |
| GET | `/ready` | readiness |

`/health` reports `voice`, `asr`, `llm_model`, `brain_fallback_model` and the
runtime state. A lane that is not configured says so; it is never implied.

## Web tools

`POST /api/v1/tools/web.search/run` accepts `{"args":{"query":"…","limit":3}}`
and returns numbered public sources. `POST /api/v1/tools/web.fetch/run` accepts
`{"args":{"url":"https://…"}}` and returns extracted text plus the final URL.
Both declare `network` permission, need no per-search approval, send no
credentials or cookies, and reject private/local destinations (D-048).

## Event envelope

Every event carries `type`, `session_id`, `seq`, `ts`. Turn events carry
`turn_id`; a consumer drops events whose `turn_id` is stale. The full type list
is in `contracts/events.schema.json`.

## Rules

- The client renders and captures; behaviour lives on the server.
- A provider call is recorded in the outbound ledger before an answer is shown.
- Personal context is injected only for agents whose privacy scope allows it.
- Secrets never appear in a response, a log or an error body.
