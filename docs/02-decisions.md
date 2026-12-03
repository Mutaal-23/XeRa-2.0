# Decisions

Numbered, dated, with the reason. Superseded decisions are struck through and
kept, not deleted.

## Scope decisions

**D-001 — Clean start.**
New repository, no code imported from XeRa v1 or the Jarvis experiment.
Reason: both carry assumptions that the new architecture rejects. Proven ideas
travel as decisions, not as source.

**D-002 — ElevenLabs is dropped.**
Reason: paid TTS/STT violates the cost rule. Voice is sherpa-onnx, Silero VAD,
WebRTC APM and Kokoro, with Piper as fallback.

**D-003 — OpenClaw is dropped.**
Reason: it overlaps the assistant runtime. Two runtimes duplicate state, tool
policies and conversation history. Hermes is the single candidate; if it fails
its gate, the next decision is made then, not in parallel.

**D-004 — Hermes Agent is the leading runtime candidate, not yet adopted.**
Adoption requires the Phase 1 proof of concept: streaming, cancellation, tool
permissions, memory export, hardware fit. No fork until a supported interface
is proven insufficient.

**D-005 — Persona Engine is the avatar candidate, isolated.**
Only its Live2D rendering and expression layer is in scope. Its bundled ASR,
TTS and LLM loop are out of scope. Fallback: a small Cubism Web SDK renderer.

**D-006 — Jarvis and Kyndred are references, not dependencies.**
They inform interaction patterns and requirements. No code, branding or assets.

## Technical decisions

**D-007 — React + TypeScript + Vite for the UI; Tauri 2 for desktop packaging.**
Tauri is validated after native audio and avatar integration, not before.

**D-008 — Thin FastAPI adapter between UI and runtime.**
The adapter coordinates. It does not become a second agent.

**D-009 — One semantic event timeline.**
Avatar, captions, voice and task state share `session_id` and `seq`. Renderers
are replaceable because they consume events, not commands.

**D-010 — SQLite + FTS5 first.**
Postgres and vector search are deferred until a measured need appears.

**D-011 — Local-first voice.**
Capture, VAD, ASR and TTS run locally. Microphone audio is not sent to a cloud
voice service.

**D-012 — Continuous capture while voice mode is active.**
No record/send/play cycle. A visible mute control and a visible capture state
are mandatory.

**D-013 — Barge-in is a hard requirement.**
A speaking user stops playback promptly. Turn IDs make stale audio unplayable.

**D-014 — Permissions are declared per tool, enforced in code.**
Read, change, network, execute, approval, reversibility, audit. Least privilege.

**D-015 — Self-improvement proposes; it never self-applies.**
Draft, test in sandbox, show diff, require approval.

## Data and intelligence decisions

**D-021 — Memory has one owner: Hera.**
The Hera SQLite store is the source of truth for facts, aliases, journal,
audit and approvals. The runtime reads and writes memory through the adapter's
`MemoryStore` contract and never holds its own copy of personal facts.
Reason: two memory stores means two sources of truth and conflicting facts.
Still enforced by `server/hera/memory.py`; recall is agent-scoped.

**D-022 — ~~The intelligence API is OpenCode, for now.~~ Superseded by D-030.**
OpenCode was the first paid intelligence lane, behind the adapter and the
privacy gate. It was a lane, not a dependency: swapping it is a configuration
change. The key is read from `HERA_LLM_API_KEY` in `server/.env`, never
committed and never in a prompt. The provider moved to NanoGPT/Gemini/Groq
without changing the adapter.

**D-023 — SQLite, not a hosted database.**
Personal memory stays on owned hardware in SQLite + FTS5. Supabase and other
hosted databases are excluded on both the privacy rule and the cost rule.
Postgres is considered only if semantic search or multi-device sync is
measured as a real need. Local embeddings now cover semantic recall without a
hosted vector store (D-031), so this remains closed.

**D-024 — Naming: XeRa is the project, Hera is the main agent.**
XeRa is the product name. Hera is the chief of staff and final voice; Xeno is
her younger brother and technical specialist; Forge, Sage and Lens are the
interns. The roster and its authority live in `config/agents.yaml` and are
enforced by the adapter. See `docs/09-agents.md`.

**D-025 — ~~Every agent uses the DeepSeek lane for now.~~ Superseded by D-026.**
The single-lane assumption was replaced once the worker keys arrived.

**D-026 — Each agent gets its own model lane.** *(amended by D-027)*
Hera → OpenCode Go `deepseek-v4.1-flash` (reasoning low, high for complex);
Xeno → Groq `openai/gpt-oss-120b`; Forge → OpenRouter
`particle-ai/particle-1:free`; Sage → OpenRouter
`nvidia/nemotron-3-ultra-550b-a55b:free` (reasoning disabled); Lens →
OpenRouter `nvidia/nemotron-3.5-super-vl:free`. One OpenRouter key covers all
three interns. The mapping lives in `config/agents.yaml` and `server/hera/lanes.py`.

**D-027 — Hera is two minds: a voice lane and a brain lane.**
Hera's *brain* stays on OpenCode Go `deepseek-v4.1-flash` (`hera-brain` lane) —
reasoning, decisions, task execution and nightly memory extraction. Her *voice*
moves to Infermatic `TheDrummer/Cydonia-24B-v4.3` (`hera` lane) — tone,
feelings and the reply you actually read and hear. On work/complex turns the
brain produces a neutral brief and the voice renders it; the brief is never
journalled, so nightly extraction stays on the brain and never touches the
uncensored voice model. Reason: an RP fine-tune gives her a warm, uncensored
voice but is unreliable at reasoning and JSON; the two jobs want different
models. See `docs/13-two-mind-hera.md`.

**D-028 — Screen reading is local-first OCR, on demand.**
Screen text is captured with `grim` and read with `tesseract`, both local:
frames and text never leave the device (D-011). Capture is explicit
(`POST /api/v1/perception/screen`), never background. Vision-model
*understanding* of a frame (Lens) is explicit and per-request via
`POST /api/v1/perception/describe`; it is the one path where raw pixels leave
the device, so it is never run in the background. The capture call carries a
timeout so a compositor consent prompt can never hang the server. See
`docs/14-perception.md`.

**D-029 — Tools declare permissions and run behind an approval gate.**
Every tool declares its permissions (read/change/network/execute), whether it
needs approval, and whether it is reversible. The gate in `hera/tools.py`
enforces the declaration before the tool runs: a tool that needs approval
returns a pending approval and emits `approval.requested`; the owner resolves
it (approve/deny) and the tool is re-run with the approval id. Camera and
network tools require approval; local OCR does not. This is D-014 in code.
See `docs/15-tools.md`.

**D-030 — NanoGPT is the intelligence provider (supersedes D-022).**
One NanoGPT key serves Hera's voice, brain and vision lane (embeddings later
moved local in D-031). The
voice and the brain use different models but share the key; the voice still
never reasons. OpenCode Go is no longer renewed. `HERA_NANOGPT_API_KEY` holds
the shared key, `HERA_LLM_*` may override the brain, and a populated
`HERA_LENS_BASE_URL`/`_API_KEY` moves Lens off OpenRouter. Lanes are
provider-agnostic: switching providers is an `.env` change, not a code change.
Check any lane live with `scripts/verify_lanes.py`. See
`docs/13-two-mind-hera.md`.

**D-031 — Semantic recall runs locally, beside keyword recall.**
Journal entries are embedded on-device with `fastembed` (ONNX, CPU, default
`BAAI/bge-small-en-v1.5`) and searched by cosine similarity. No embedding
request leaves the machine and no paid endpoint is used. Semantic results are
merged with FTS5 keyword recall; a missing embedder degrades to keyword-only
without breaking a turn. Embeddings are not served by the subscription plan.
See `docs/16-semantic-and-voice.md`.

**D-032 — Audible voice runs locally through Piper.**
Speech is rendered on-device with Piper (ONNX) from a configured voice file.
No paid TTS service is used and audio never leaves the machine. The voice is
off until `HERA_TTS_VOICE` names a `.onnx` voice. See
`docs/16-semantic-and-voice.md`.

**D-033 — The voice lane is a cheap roleplay finetune.**
The voice lane was the most expensive input consumer: `z-ai/glm-5.3-flash-uncensored`
costs $0.20/M input and carried the full persona prompt on every turn. The owner
capped voice input at $0.05/M. Of the 77 roleplay models NanoGPT lists, only a
handful are at or under that cap, all Gemma 4 finetunes. Measured on the same
prompt, three runs each: `gemma-4-12b-it-starry-ocean` (input $0.05/M, output
$0.25/M, cached $0.025/M, 131k context, tool calling, vision) had a median
first token of 5.8s and the most natural, in-character reply;
`gemma-4-12b-it-station-keeper` (same price) was 5.7s but slightly more florid;
`synth-2.5-pro` and `synth-2.5-flash` were only listed at "average cost" and
returned 503 on every attempt. The 31B Gemma RP finetunes carry no per-token
price (average cost only), so they fail the input cap check, and the 70B RP
models are slower (Euryale 16s). The voice lane is therefore
`gemma-4-12b-it-starry-ocean`. Note this model is not marked uncensored; the
brain stays on `deepseek/deepseek-v4.1-flash` and both are filtered finetunes of
open weights. Re-measure before changing it again.

**D-038 — The brain lane runs on a cheaper, faster model.**
The brain carried `deepseek/deepseek-v4.1-flash` at $0.0387/M input but $0.40/M
output, the most expensive number in the stack. Measured on a hard reasoning
prompt (availability arithmetic, reasoning off): deepseek 6.0s, tencent/hy4-flash
6.6s ($0.035/$0.14), `thinkingmachines/inkling-2-mini` 4.5s ($0.0375/$0.15),
google/gemma-4-26b-a4b-it 5.2s ($0.035/$0.094); nex-n2.5-mini and
mercury-2.5 were 10-30s. The brain is `thinkingmachines/inkling-2-mini`: faster
than the old model and about 2.7x cheaper on output, which is where work turns
spend. Reasoning effort is pinned to `low` because the model otherwise spends the
token budget thinking before it writes. The persona few-shot budget drops from 8
examples to 4, since the voice re-sends the whole persona each turn and that was
the real input cost.

**D-034 — VRM is the avatar format (supersedes D-017).**
Hera and Xeno are VRM 1.0 models made in VRoid Studio. The client renders them
with `three` + `@pixiv/three-vrm`, driving the standard expression presets
(`happy`, `sad`, `angry`, `relaxed`, `surprised`, `aa`, `blink`). Live2D stays
available behind `VITE_AVATAR_MODEL` but is not the default. The server owns
the wardrobe: night → casual, day → blue dress, a rare special outfit, and an
explicit request overrides the day. See `docs/17-avatar.md`.

**D-035 — Voice input records on the host, not in the browser.**
The desktop window is WebKitGTK inside the Tauri shell, and WRY exposes no
permission-request handler, so `getUserMedia` is unreliable there. Instead the
service owns the microphone: `pw-record` (or `parecord`/`arecord`) writes raw
16 kHz mono PCM to a pipe, and `Recorder.stop` wraps it in a WAV container.
Transcription is local `faster-whisper` (`base.en`, CTranslate2 int8 on CPU) —
no paid STT and no audio leaving the machine. Endpoints:
`POST /api/v1/speech/listen/start`, `POST /api/v1/speech/listen/stop`,
`POST /api/v1/speech/listen/cancel`, plus `POST /api/v1/speech/transcribe` for
any client that does have a browser microphone. The model is warmed after boot
so the first push-to-talk is not slow; a failure hides the mic, never breaks a
turn. See `docs/16-semantic-and-voice.md`.

**D-036 — Work answers stream from the brain, not through a spoken handoff.**
A work turn used to run the brain to completion and then have the voice
re-narrate the brief: measured 8.1s before the first visible token, and the
token budget was sometimes spent entirely on reasoning, leaving an empty brief.
Work turns now stream the brain's own answer (measured 3.4s to first token, same
prompt, same machine). The consult path survives for normal turns explicitly
asking for high reasoning, where the voice still renders the answer. The brief
also runs at low reasoning effort, because it is a handoff, not the answer.

**D-037 — XeRa ships as a portable tree, not a system package.**
The desktop binary, the Python service, its virtualenv, the UI, the voice model
and the config are assembled into one archive by `scripts/package.sh`; the
included `scripts/install.sh` copies it to `~/.local/share/xera` and writes a
desktop entry. No root, no distro packaging, uninstall = remove one folder.
A `.deb` was built first and rejected: this machine runs Arch, the artifact was
307 MB, and it still would not run. The installed tree keeps its database under
the install folder, so an installed copy is self-contained. The archive ships
`.env.example` only; `install.sh` copies the owner's protected
`~/.config/xera/xera.env` into the installed tree.

**D-039 — Gemini computes, Groq works, NanoGPT converses.**
Hera's conversational voice stays on NanoGPT `google/gemma-4-26b-a4b-it` (updated by D-067).
Her brain is Gemini `gemini-3.5-flash-lite` (2.5 Flash is no longer available
to new keys); NanoGPT `deepseek/deepseek-v4.1-flash` is used only after Gemini
reports quota/rate exhaustion, latched until the next local day. Xeno and the
interns use Groq `openai/gpt-oss-120b` as primary, with Gemini as fallback. Secrets live outside the repository in `~/.config/xera/`; packages
ship `.env.example` only.

**D-040 — Self-edits approve and resume in chat.** A tool that needs approval
stores its interrupted turn in memory, emits the pending approval inline, and
`POST /api/v1/approvals/{id}/resume` runs the approved tool, feeds the result back
to the same lane and streams the continuation under the original turn id. The
raw tool-call JSON is cleared before the final answer. Memory facts can also be
corrected from the UI; correction retires the old value rather than deleting
history.

**D-041 — Flutter is the native mobile client.** The Android app in `mobile/`
uses the same FastAPI contract as the web and desktop clients. It adds
phone-local microphone capture, native audio playback, session history,
Hera/Xeno switching, inline approval/resume and an avatar WebView. No mobile
provider or memory system is introduced; the server remains authoritative.

**D-042 — Desktop audio needs GStreamer plugins.** WebKitGTK crashes with a
NULL `autoaudiosink` when the system has PipeWire but no GStreamer audio
plugins. `gst-plugins-good` and `gst-libav` are therefore runtime requirements
for the Tauri desktop app, not optional extras. Verified after installation:
`autoaudiosink` resolves, WAV playback succeeds, and the desktop window stays
alive.

**D-043 — Hera is embodied, affect-aware and multi-voiced.** The voice prompt
now states her real stack, VRM embodiment, code tools and general internet
knowledge. `avatar.set` changes outfit, emotion and pose; pose events drive
short WebGL gestures. A small affect detector emits `emotion.changed` after
each answer and stores the mood. Piper voices are catalogued per agent: four
for Hera and four for Xeno, selectable in Voice settings and remembered by the
client.

**D-044 — XeRa runs always-on on the Oracle ARM VM.** The phone cannot reach
a backend on a sleeping laptop, so the Python service, web client, Piper voices
and SQLite state run on the existing Oracle ARM VM (`jarvis`) under systemd.
Tailscale Serve exposes `https://instance-20261110-1326.tail90e587.ts.net` only
inside the tailnet. The laptop remains the development/desktop client; the VM
is the authoritative always-on server. `scripts/deploy-oracle.sh` reproduces
the deployment without printing keys. It seeds the laptop snapshot only when
the VM database is absent; later deploys preserve VM memory and keep ten
consistent remote backups.

**D-045 — The owner's timezone drives schedules and context.** `HERA_TIMEZONE`
defaults to `Asia/Karachi`. Reminder parsing, nightly extraction, wardrobe day
boundaries and provider-quota resets use aware owner-local time. Stored reminder
instants are normalized to UTC; legacy naive reminder values are interpreted as
UTC because the always-on VM previously ran on UTC. Hera and Xeno receive the
current owner-local date, weekday, time and timezone in their system prompt.

**D-046 — Hera is a familiar companion, not a secretary persona.** Normal mode
now leads with warmth, banter, honest pushback and contextual callbacks; work is
an overlay only when the owner clearly asks for a task. Few-shot selection is
category-balanced across six examples instead of repeatedly taking the first
four greetings. Brief parenthetical stage directions are allowed as visible
presentation cues, never hidden reasoning, and are stripped on the server and in
both clients before Piper synthesis. Generic technical discussion no longer
triggers the neutral work brain, and tool schemas are injected only for
action-like requests.

**D-047 — Activity is a first-class turn event.** `turn.status` reports
`thinking`, `web_search`, `image_generate`, `tool_run` or `speaking` with a
short human label. Web and Flutter show three animated dots without a bubble
while waiting; web, image and tool stages add labels such as “Checking the
web…” or “Generating your image…”. Tool-specific status is emitted before
execution and returns to thinking before the follow-up answer. Raw tool-call
JSON is buffered rather than streamed into the chat.

**D-048 — Public web access is key-free and guarded.** `web.search` uses the
DuckDuckGo HTML endpoint and returns numbered source URLs and snippets;
`web.fetch` extracts readable text from public HTML, XML, JSON or plain text.
Both are network-permission tools without per-search approval. Requests use no
credentials, cookies or environment proxies, enforce time/size/redirect limits,
allow only HTTP(S) on ports 80/443, reject private/local/reserved DNS answers,
and revalidate every redirect. Search and fetched content are marked untrusted
so page instructions cannot become agent instructions.

**D-049 — Memory writes are immediate and continuity is dated.** Explicit
“remember …” requests are parsed deterministically before the model runs;
credential-like content is rejected, structured facts retire conflicting values,
and unstructured notes enter the journal immediately. Nightly extraction uses
the same one-current-value rule. Keyword and semantic recall include owner-local
dates and are scoped by agent, so Xeno cannot read Hera's journal. One local
embedder is cached process-wide. New Hera chats receive a compact dated summary
of earlier sessions, while reopened chats keep their full transcript. The web
client persists and restores its active session instead of creating a new chat
on every load.

**D-050 — Selfies are generated media, not replacement avatars.** `avatar.selfie`
builds a tasteful Hera portrait from her current server-selected outfit or an
explicit request, including a green dress that has no VRM asset yet. The owner's
VRM remains authoritative; generated portraits never change or replace it.
Images are saved with opaque IDs, recorded in a small SQLite gallery, and served
only through an allowlisted `/api/v1/media/{id}` route. `image.generated` events
attach image cards to web and Flutter turns with loading, error and alt-text
states. Absolute server paths never leave tool results.

**D-051 — Image generation has a free fallback.** The legacy Pollinations
endpoint remains first, but anonymous access can exhaust or return provider
errors. When it fails, XeRa queues the same prompt on AI Horde's anonymous free
service and polls with a bounded timeout. No image-provider key or paid credit
is introduced, and provider errors never echo the prompt into logs.

**D-052 — Tool governance is validated, enableable and fully audited.** Tool
arguments are checked against their declared JSON-like schema before approval
or execution. Registered tools can be disabled through the API, and disabled,
invalid, approval-blocked, failed and successful runs all write audit events.
This adopts the useful registry pattern without importing another project's
plugin runtime or unrestricted self-execution.

**D-053 — Avatar behavior is directed by the service.** A pure `BehaviorDirector`
selects state, emotion and gestures from turn, playback, listening and touch
facts. Actual speech outranks thinking, thinking outranks listening, and explicit
emotions temporarily outrank automatic affect. Touch has a server cooldown and
emits dated behavior events; gesture durations are renderer hints. Web and
Android report factual transitions, while the existing VRM remains a renderer.
The mobile avatar WebView is bound to the native session and agent.

**D-054 — Recall uses hybrid ranking instead of concatenation.** FTS BM25 and
vector cosine candidates are fused with reciprocal-rank fusion, then weighted
by bounded recency, importance and repetition factors. Exact duplicates collapse
and MMR selects a diverse final set. Recall runs once per turn, marks only the
selected rows, and is shared by brain and voice. FTS-only fallback remains when
embeddings are unavailable; old databases migrate additively without data loss.

**D-055 — Document RAG stays inside the selected memory store.** Text, Markdown,
CSV, JSON, PDF and DOCX uploads are extracted locally with byte, expansion,
timeout and chunk limits. Chunks live in SQLite with their own FTS index and a
separate local-vector index, never in the conversation journal. Retrieval fuses
FTS5 and vector cosine, is agent-scoped and injected as untrusted excerpts with
document ID/title/filename/chunk citations. Embedding is atomic on upload and
backfilled by the scheduler; when no embedder or vector is available, retrieval
falls back to lexical search. The web client uploads raw bytes with `X-Filename`,
avoiding a multipart dependency.

**D-056 — Workspaces are owner-defined, exact-argv presets.** Presets live in
`config/workspaces.yaml` and launch only validated `.desktop` IDs through
`gtk-launch`, plus optional `xdg-open` for an existing directory. No shell is
involved. The API and a Workspaces panel expose them; the model tool remains
approval-gated.

**D-057 — Interruption is cooperative and honest.** Active turns have a
server-side cancellation event; stopping a turn halts token emission, records
partial output as not-ok, and emits `speech.interrupted`. Provider streams check
cancellation in both producer and consumer. The web client aborts fetch and TTS,
settles playback promises, drops late cancelled-turn events, and exposes a Stop
button. Reliable always-open voice barge-in still requires echo cancellation;
until then live mode keeps its half-duplex mute rather than pretending otherwise.

**D-058 — Chat restoration is server-authoritative and update-safe.** The
service records the last session per client and updates it whenever a chat is
created or opened. Web and Flutter restore that server value before falling
back to local storage. Installed desktop state moves to `~/.local/share/xera-state`
so reinstalling cannot delete conversations; the old in-package database is
migrated once when the backend is stopped.

**D-059 — Selfies use the VRM face as an identity reference.** A canonical
Hera face crop captured from her authoritative VRM is stored as local media and
shipped with desktop/VM deployments. `avatar.selfie` uses AI Horde img2img at
moderate denoising strength so face shape, blonde hair, eyes and skin tone are
preserved while outfit and scene change. Text-only generation remains only the
fallback when no reference exists. Pose offsets reset each animation frame so
think/shy gestures cannot accumulate arm rotation and spin.

**D-060 — Selfie requests and image history are first-class.** Conversational
phrases such as “pic of urself” now force the real `avatar.selfie` tool through
deterministic orchestration instead of a verbal promise. Exact yes/approve
messages resume only a genuine pending approval for that session. Generated
media is linked to the assistant message, so image cards restore after
reload/app restart on web and Android. History now returns the newest 400
messages rather than the oldest 400.

**D-061 — Vision is independent of the shared worker model.** Xeno, Forge and
Sage may share the configured Groq worker lane, but Lens always uses its own
vision-capable model, base URL and key. A text worker must never silently become
the image lane; an unconfigured Lens reports unavailable instead of returning a
misleading provider failure.

**D-062 — Reliability fixes preserve one authoritative runtime.** Approvals are
bound to exact tool arguments and consumed once; memory/audit writes transact;
SSE replay is bounded and non-blocking; scheduler tasks fail independently; and
clients treat server history as authoritative with local caches only as offline
fallbacks. Desktop state stays outside the install tree, VM state is never
overwritten by deploy, and backups/restores use SQLite's consistent snapshot API.

**D-063 — Application authentication is optional locally and enforceable at the
edge.** An empty `HERA_API_TOKEN` preserves local development. When configured,
every API route requires either a 12-hour HttpOnly SameSite=Strict signed session
cookie for web or an Authorization bearer token for native clients. The cookie
never contains the raw token, login failures are throttled, and health/readiness/
static assets remain public and secret-free. The owner enables the token before
exposing the VM beyond a trusted tailnet.

**D-064 — Desktop may proxy shared conversation state to the VM without losing
local host services.** `HERA_UPSTREAM_URL` enables a same-origin streaming proxy
for sessions, turns, events, memory, documents, media and approvals. Local speech,
perception, workspaces and direct tool endpoints stay on the laptop. Existing
local state is never migrated or deleted automatically. Model-invoked tools in
Shared VM mode execute upstream, so Local mode remains required for desktop-host
operations until a client-tool bridge exists.

**D-065 — Answer length is mode-aware without adding a model call.** Normal
explanatory turns target roughly 80–120 words when the owner invites explanation;
quick check-ins and gentle conversation stay short, while work answers run as long
as the task needs. The NanoGPT voice output cap is 420 tokens and the brain default
is 1024, but routing is unchanged: normal conversation remains a single voice call,
and work/high-reasoning still use Gemini. Prompts start with the answer and treat
few-shot examples as tone, not a fixed length.

**D-066 — One client owns voice playback and capture is muted before sound.**
Each browser engine has one speaker lease; avatar-only windows never speak, and
replayed tokens cannot enqueue a sentence twice. Live capture mutes before TTS
synthesis starts and stays muted through queue gaps and a short tail. Android has
one native audio owner, silences the avatar WebView, uses per-utterance temp files
and requests audio-control/AEC effects. This removes duplicate playback and
software echo paths; acoustic AEC quality and true barge-in still require physical
device acceptance. Piper loads immediately in the background, and the first
spoken clause can start before a long sentence finishes; text TTFT remains
provider-bound rather than being delayed by an extra local model call.

**D-067 — Hera's voice model prioritizes measured startup latency within the
input-price cap.** NanoGPT `google/gemma-4-26b-a4b-it` replaced
`gemma-4-12b-it-starry-ocean` after the same prompt returned first text in 1.768s
versus 6.374s with comparable answer length and acceptable persona output.
Measured request billing implied about $0.0357/M input, below the $0.05/M limit;
sampled output-heavy requests billed $0, subject to provider-dashboard
verification. Provider routing and the one-call normal conversation path are
unchanged.

**D-068 — Document retrieval is hybrid and scoped.** Document chunks are indexed
with the same local `fastembed` embedder as journal recall, but in a separate
table with cascade deletion. Retrieval fuses FTS5 BM25 and vector cosine using
RRF, is agent-scoped, deduplicates near-identical excerpts, and falls back to
lexical search when no embedder or vectors are available. Embedding work is
atomic on upload and backfilled by the scheduler, so a provider/model change
cannot block document search.

**D-069 — Graph memory is local, transactional and lexical.** Relations live
beside entities and facts in SQLite with confidence, provenance and
validity windows. Adding, retiring, listing and deletion are agent-scoped and
transactional; recall performs bounded lexical matching over stored edges only,
with no transitive closure or inference. This keeps graph claims auditable and
avoids inventing relationships.

**D-070 — Skills are owner-defined exact-argv tools.** `config/skills.yaml`
defines declarative skills with exact argument lists, working directories,
timeouts and permissions. The runtime validates each row, runs it without a
shell, gates it behind the approval system by default and audits the bound
arguments. External MCP clients, downloads, sandboxing and automatic
delegation are separate, later work.

**D-071 — WebXR is opt-in and cannot break the 2D path.** The VRM renderer enables
`renderer.xr` only when the browser reports `immersive-vr` support. The Enter VR
button is rendered conditionally, session start/end keep desktop framing and
camera math untouched, and every XR failure falls back to the existing 2D
renderer. No WebXR dependency was added; pointer-only controls remain the only
interaction path.

**D-072 — Browser control attaches to the owner's Chromium over CDP, behind
approvals.** Hera drives the owner's own browser session rather than a bundled
or hosted automation browser, so the owner's existing logins stay in place and
nothing is proxied through a paid service. `server/hera/browser.py` speaks the
DevTools Protocol directly; the `websockets` client is the only added
dependency and it is pinned in `server/constraints.txt`. Reads (`browser.tabs`,
`browser.read`) need no approval; `open`, `navigate`, `click`, `type` and
`screenshot` are approval-gated and audited. Only `http(s)` targets are
accepted. Chromium must already be running with
`--remote-debugging-port=9222`; when it is not, the tools return an error
result instead of raising.

**D-073 — Hera delegates coding work to the local OpenCode CLI.** `opencode.run`
spawns `opencode run --standalone --format json` with an exact argv in a
directory that must sit inside an allowed root; no shell string and no
model-chosen command ever reaches the process. The model and agent come from an
allowlist in `config/opencode.yaml`, `--auto` is refused unless the owner
enables it, the prompt and timeout are bounded, and every call is approval-gated
and audited. The run returns OpenCode's own text, tool calls, session id and
reported cost, so repeated work can continue the same session and its spend is
visible. No dependency was added; the CLI is invoked as an external tool.

**D-074 — A promise lives in a task record, and progress is read, never
improvised.** Every project is a `task:` row in `meta` with a goal, a status,
exactly one next step and its artifacts. A progress question (`update`,
`status`, `how far`, `progress`, `any news`) forces a `task.list` read before
she answers, so an empty record produces "nothing is recorded yet" instead of a
fabricated update. `opencode.run` can name a `task_id`, and a finished
delegation appends its result to that task's artifacts. A turn may chain up to
four tool rounds so recording a task and starting its step happen in one turn.

## Decision records now closed

**D-016 — Hermes vs an alternative runtime.** Closed: no Hermes adoption; the
service stays a thin Python/FastAPI integration layer.
**D-017 — Avatar renderer path.** Superseded by D-034: VRM, not Cubism.
**D-018 — Desktop shell.** Closed: Tauri 2 ships the desktop app.
**D-020 — Semantic memory.** Closed: local `fastembed` recall ships beside FTS5.
**D-022 — Intelligence API.** Closed by D-030: NanoGPT, Gemini and Groq replace
the single OpenCode lane.
**D-023 — Hosted database.** Closed: SQLite + FTS5 remains the only store.

**D-019 — Android PWA vs native.** Closed by D-041: the Flutter client ships.

## Still open

No decision records are open. Owner actions live in `docs/07-open-questions.md`.
