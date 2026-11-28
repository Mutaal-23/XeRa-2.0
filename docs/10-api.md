# API contract

The integration service exposes one contract for every client. Local by
default: it binds to `127.0.0.1`.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | liveness + capability report (no secrets) |
| GET | `/ready` | readiness |
| POST | `/api/v1/sessions` | create a session |
| DELETE | `/api/v1/sessions/{id}` | close a session |
| GET | `/api/v1/sessions` | past conversations, most recent first |
| GET | `/api/v1/sessions/last/{client}` | server-authoritative last chat for a client |
| GET | `/api/v1/sessions/{id}/events` | SSE timeline (avatar, captions, presence) |
| GET | `/api/v1/sessions/{id}/history` | stored transcript; re-opens the chat |
| GET | `/api/v1/sessions/{id}/behavior` | current avatar behavior snapshot |
| POST | `/api/v1/sessions/{id}/behavior` | report listening, transcription or playback facts |
| POST | `/api/v1/turns` | ask a turn, stream the answer as SSE |
| POST | `/api/v1/turns/{id}/cancel` | cooperatively stop an active turn |
| GET | `/api/v1/turns/agents` | list answerable agents |
| POST | `/api/v1/reminders` | create a reminder (natural-language schedule) |
| GET | `/api/v1/reminders` | list open reminders |
| GET | `/api/v1/reminders/due` | reminders due now |
| POST | `/api/v1/perception/screen` | capture + OCR the screen (local) |
| POST | `/api/v1/perception/describe` | describe an image or screen via the Lens lane |
| GET | `/api/v1/tools` | list tools and their permission declarations |
| GET | `/api/v1/documents` | list indexed documents |
| POST | `/api/v1/documents` | raw upload with `X-Filename` and optional `X-Agent` |
| DELETE | `/api/v1/documents/{id}` | delete a document and its chunks |
| GET | `/api/v1/workspaces` | list owner-defined workspace presets |
| POST | `/api/v1/workspaces/{id}/launch` | launch a validated workspace preset |
| POST | `/api/v1/tools/{name}/enable` | enable or disable a registered tool |
| POST | `/api/v1/tools/{name}/run` | run a tool behind the approval gate |
| POST | `/api/v1/approvals/{id}/resolve` | approve or deny a pending approval |
| POST | `/api/v1/speech/synthesize` | render text to WAV locally (Piper) |
| GET | `/api/v1/speech/status` | local ASR/TTS availability |
| GET | `/api/v1/speech/voices` | Piper voices for Hera and Xeno |
| GET | `/api/v1/media` | generated-image gallery metadata |
| GET | `/api/v1/media/{id}` | serve one recorded generated image |
| POST | `/api/v1/speech/listen/start` | open the microphone (host recorder) |
| POST | `/api/v1/speech/listen/stop` | close it and return the transcript |
| POST | `/api/v1/speech/listen/cancel` | discard the recording |
| POST | `/api/v1/speech/transcribe` | transcribe a raw audio body |
| POST | `/api/v1/reactions` | one in-character line for a poke |
| GET | `/api/v1/avatar?agent=` | current outfit and model for an agent |
| GET | `/api/v1/agents` | agent roster with lanes and models |
| GET | `/api/v1/memory/profile` | current facts about the owner |
| POST | `/api/v1/memory/facts/{id}/correct` | retire a wrong fact and store its correction |
| GET | `/api/v1/memory/journal` | recent journal entries |
| GET | `/api/v1/approvals` | pending tool approvals |
| POST | `/api/v1/approvals/{id}/resume` | run an approved tool and continue the interrupted turn |

## Sessions

```http
POST /api/v1/sessions
{"client": "web"}

201
{"session_id": "ses_…", "created_at": "…", "client": "web", "runtime": "none"}
```

## Turns

```http
POST /api/v1/turns
{"session_id": "ses_…", "text": "…", "agent": "hera", "mode": "normal"}
```

`agent` defaults to `hera`; also `xeno`, `forge`, `sage`, `lens`.
`mode` is `normal` | `work` | `gentle`.
`reasoning_effort` is optional (`low` | `high`) and overrides the lane default.
`route` is optional (`auto` | `voice` | `brain`) and overrides Hera's routing:
`auto` sends gentle/normal to the voice lane and work/complex to the brain, whose
brief the voice then renders.

The response is Server-Sent Events:

```
event: turn.started
data: {"type":"turn.started","session_id":"…","seq":2,"turn_id":"…","payload":{}}

event: turn.status
data: {"type":"turn.status",…,"payload":{"stage":"thinking","label":"Thinking…"}}

event: turn.stage
data: {"type":"turn.stage",…,"payload":{"stage":"thinking","model":"deepseek-v4.1-flash"}}

event: turn.token
data: {"type":"turn.token",…,"payload":{"text":"Hello"}}

event: turn.ended
data: {"type":"turn.ended",…,"payload":{"degraded":false}}
```

`turn.stage` flips between `thinking` and `speaking` as Hera moves between her
brain and voice lanes. `turn.status` adds user-facing activity: `thinking`,
`web_search`, `image_generate`, `tool_run` or `speaking`, with a short label.
`turn.ended.degraded` is `true` when a lane was missing and she fell back to the
other.

Consume **either** this stream or the session events stream for the same turn,
not both.

## Events

Every event carries `type`, `session_id`, `seq`, `ts`. Turn events carry
`turn_id`. A consumer drops events whose `turn_id` is stale (an interrupted
turn). See `contracts/events.schema.json` for the full type list.

## Web tools

`POST /api/v1/tools/web.search/run` accepts `{"args":{"query":"…","limit":3}}`.
It returns numbered public sources. `POST /api/v1/tools/web.fetch/run` accepts
`{"args":{"url":"https://…"}}` and returns extracted text plus the final source
URL. Both declare `network` permission, require no approval, and block private
or local destinations.

## Rules

- The client renders and captures; behaviour lives on the server.
- A provider call is recorded in the audit ledger before an answer is shown.
- Personal context is injected only for agents whose privacy scope allows it
  (Hera full, Xeno task, interns scratch).
- Secrets never appear in a response.
