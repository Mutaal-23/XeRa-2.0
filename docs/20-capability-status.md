# Capability status — 100-feature baseline

Audited **2026-11-30** against `6eeeb0c` plus the verified hardening and
authentication batches in this update. This is a fresh, evidence-based baseline.
The original 100-row list was not preserved, so the counts below are not a
row-by-row diff from the earlier 24/27/24/25 summary.

## Summary

| Status | Count | Meaning |
| --- | ---: | --- |
| Working | 43 | Implemented and validated by tests, build, live smoke, or a recorded target-host check |
| Partial | 48 | Implemented, but a material limitation, environment dependency, or missing acceptance check remains |
| Broken/degraded | 3 | The path exists but is unusable or unreachable in the current target configuration |
| Missing/planned | 6 | Not implemented |
| **Total** | **100** | |

“Partial” is not a euphemism for broken. It means the capability does something
real, but it is not production-complete under the stated constraints.

## What changed since the earlier summary

- Most former broken reliability paths are now working: deterministic selfies,
  approval resume, image/history persistence, event replay/backpressure,
  scheduler isolation, health reporting, vision routing, safe deployment and
  backup/restore.
- CI was found red during this recount and fixed. Run
  [`46378373324`](https://github.com/Mutaal-23/XeRa-2.0/actions/runs/46378373324)
  passes backend, web, Flutter, Cargo, gitleaks and docs/ops.
- Optional application auth now protects API routes with signed web cookies or
  native bearer tokens, login throttling and client login/settings UI. The live
  VM token remains an owner action.
- Optional Shared VM mode gives desktop and Android one conversation history
  while keeping local speech available; model-invoked desktop-host tools still
  require Local mode until a client-tool bridge exists.
- The stricter audit exposes many partials that were previously counted as
  “working”: process-local limits, non-durable event replay/reminders, unmeasured
  ASR/phone behavior, incomplete input bounds and separate desktop/VM state.
- Three paths are genuinely degraded: unreachable Live2D, VM screen capture and
  VM camera capture. Workspace launch now has verified owner presets.
- Six capabilities remain absent, including full-duplex voice, production
  signing and external MCP/automatic delegation. WebXR is implemented but
  unverified on a headset. Application auth, semantic document retrieval, graph
  memory, mobile Stop and local skills are implemented; the live VM token remains
  an owner action.

## Core runtime, providers and security

| ID | Capability | Status | Evidence / limitation |
| --- | --- | --- | --- |
| CORE-01 | Service lifespan and session restoration | Working | `server/hera/main.py`, `server/hera/api/sessions.py`; `test_sessions.py`, `test_history.py`; live health recorded. |
| CORE-02 | Turn admission, rate and concurrency limits | Partial | `server/hera/limits.py`, `server/hera/api/turns.py`; process-local, new sessions bypass the per-session window, and approval resume bypasses both controls. |
| CORE-03 | Request validation and input bounds | Partial | `server/hera/api/turns.py`, `server/hera/api/sessions.py`, `server/hera/api/speech.py`, `server/hera/api/perception.py`; turn/audio/vision sizes and session/history limits are bounded, but reasoning effort and tool-argument envelopes remain loose. |
| CORE-04 | Provider lane configuration and routing | Partial | `server/hera/lanes.py`, `test_lanes.py`; credentials are not checked before readiness, fallback lanes may have empty keys, and roster `Agent.lane` is not used for routing. |
| CORE-05 | Daily quota/rate fallback latch | Working | `server/hera/fallback.py`, `test_fallback.py`; persistent same-day latch, pre-token fallback and cancellation suppression. |
| CORE-06 | Provider streaming transport and timeouts | Partial | `server/hera/llm.py`, `test_llm.py`; lane construction does not apply the configured timeout, and early clean EOF can look like a successful partial answer. |
| CORE-07 | Turn routing and tool-round orchestration | Partial | `server/hera/orchestration.py`, `test_turns.py`; main routes work, but only one tool round is allowed and a second tool-call JSON can leak as the final answer. |
| CORE-08 | Cooperative turn and provider cancellation | Partial | `test_cancellation.py`, `test_resume.py`; token streaming stops, but blocking consult completion and tool/subprocess execution cannot be aborted immediately. |
| CORE-09 | Terminal errors and turn finalization | Partial | `test_turns.py::test_turn_stream_emits_terminal_error_and_end`; disconnect cancellation lacks a shared terminal event, and some non-ok tool results still record outbound success. |
| CORE-10 | Approval argument binding and one-time consumption | Working | `server/hera/tools.py`, `test_tools.py`, `test_resume.py`; full canonical-argument SHA-256 binding, readable audit subjects and atomic one-time consumption, including long-argument mismatch tests. |
| CORE-11 | Approval decision, expiry and audit state | Working | `server/hera/memory.py`, `server/hera/api/tools.py`, `test_tools.py`; expiry/deny/consumed re-resolution returns truthful state, and direct/turn paths clear stale pending metadata. |
| CORE-12 | Approval resume and continuation | Working | `server/hera/api/tools.py`, `test_resume.py`; same-turn continuation, cancellation, metadata cleanup, rate limiting and concurrency slots all apply to direct resume. |
| CORE-13 | Event envelope and per-session sequencing | Working | `server/hera/events.py`, `contracts/events.schema.json`, `test_events.py`, `test_contract.py`. |
| CORE-14 | SSE reconnect replay | Partial | `server/hera/api/events.py`, `test_events.py`; bounded `Last-Event-ID` replay works, but history is memory-only, gap loss is not signalled, and replay/live overlap is possible. |
| CORE-15 | Shared SSE subscriber backpressure | Working | `server/hera/events.py`, `test_events.py`; full queues drop oldest events instead of blocking producers. Direct response-stream queues remain unbounded. |
| CORE-16 | Scheduler task-failure isolation | Working | `server/hera/scheduler.py`, `test_scheduler.py`; maintenance runs independently of reminder ticks, embedding work is single-flight, failures are isolated and nonpositive intervals disable cleanly. |
| CORE-17 | Reminder parsing, recurrence and due delivery | Partial | `server/hera/reminders.py`, `test_reminders.py`; recurrence works, but delivery is marked before an in-memory broadcast and is not durable. |
| CORE-18 | Health and readiness probes | Working | `server/hera/api/health.py`, `test_health.py`, `test_upstream.py`; readiness requires usable local lanes or a reachable upstream, plus SQLite access, with empty-key, DB and upstream-failure tests. |
| CORE-19 | Backend authentication and authorization | Partial | `server/hera/auth.py`, `server/hera/api/auth.py`, `test_auth.py`; optional signed-cookie/bearer auth and throttling are implemented, but the live VM has no `HERA_API_TOKEN`, so network perimeter remains the active control. |
| CORE-20 | Tool, filesystem and network security boundaries | Partial | `server/hera/web.py`, `server/hera/tools.py`, `test_web.py`, `test_code_tools.py`; path confinement, exact diagnostic commands and web SSRF guards exist, but DNS rebinding remains possible. |

## Memory, recall and documents

| ID | Capability | Status | Evidence / limitation |
| --- | --- | --- | --- |
| MEM-01 | Durable facts, entities and aliases | Working | `server/hera/memory.py`, `test_memory.py`; canonical entities, aliases, current/retired facts, corrections and deletion. |
| MEM-02 | Transactional write coverage | Partial | `server/hera/memory.py`; audit/fact/document batches transact, but message/media writes and higher-level fact+audit or extraction+cursor sequences use separate commits. |
| MEM-03 | Additive migration and FTS backfill | Partial | `server/hera/memory.py`, `test_memory.py`; journal migration/backfill is tested, document-FTS backfill lacks a direct regression test. |
| MEM-04 | Deterministic immediate explicit memory | Working | `server/hera/explicit_memory.py`, `test_explicit_memory.py`; immediate “remember” parsing, conflict retirement and secret-like content rejection. |
| MEM-05 | Confidence and correction precedence | Working | `server/hera/memory.py`, `test_memory.py`, `test_nightly.py`; weaker nightly facts cannot retire stronger explicit/correction facts. |
| MEM-06 | Turn journal and dated keyword recall | Working | `server/hera/orchestration.py`, `server/hera/memory.py`, `test_memory.py`; atomic journal/FTS insertion, scoping, dates and recall counts. |
| MEM-07 | Nightly extraction and cursor safety | Partial | `server/hera/nightly.py`, `test_nightly.py`; scratch filtering and malformed-output cursor safety work, but fact batch and cursor are not one transaction and event mining is absent. |
| MEM-08 | Hybrid recall ranking | Working | `server/hera/semantic.py`, `test_hybrid_recall.py`; RRF fusion, recency/importance weighting, dedupe and MMR. |
| MEM-09 | Local embedding runtime and journal indexing | Partial | `server/hera/embeddings.py`, `server/hera/semantic.py`; local fastembed works with fakes in tests, but real target quality/latency is unmeasured. |
| MEM-10 | Scratch-agent privacy boundaries | Partial | `server/hera/semantic.py`, `server/hera/nightly.py`, `server/hera/memory.py`; recall/mining/export exclusions exist, but chat export and some inspection surfaces are not uniformly scratch-filtered. |
| MEM-11 | Local document extraction | Partial | `server/hera/documents.py`, `test_documents.py`; bounded TXT/MD/CSV/JSON/LOG/PDF/DOCX extraction, but PDF needs host `pdftotext` and scanned PDFs have no OCR path. |
| MEM-12 | Boundary-aware chunking and atomic indexing | Working | `server/hera/documents.py`, `server/hera/memory.py`, `test_documents.py`; overlap, caps, truncation reporting and atomic document/chunk/FTS writes. |
| MEM-13 | Agent-scoped document retrieval and prompt-injection labeling | Working | `server/hera/memory.py`, `server/hera/api/turns.py`, `test_documents.py`; scoped lexical retrieval with ID/title/filename/chunk and untrusted labels. |
| MEM-14 | Semantic document retrieval | Working | `server/hera/memory.py`, `server/hera/semantic.py`, `server/hera/api/turns.py`, `test_document_embeddings.py`; separate local-vector index, atomic upload indexing, hybrid FTS/vector RRF, agent scope, dedupe and keyword fallback. |
| MEM-15 | Owner export, correction and deletion controls | Partial | `server/hera/api/inspect.py`, `server/hera/api/documents.py`, `test_inspect.py`; controls exist, but export is not audited, omits binaries/document text and has no media deletion. |
| MEM-16 | Protected journal compaction and full runtime reset | Working | `server/hera/memory.py`, `server/hera/scheduler.py`, `server/hera/reset.py`, `test_memory.py`, `test_reset.py`. |
| MEM-17 | Conversation history persistence and continuity | Partial | `server/hera/api/turns.py`, `server/hera/orchestration.py`, `test_history.py`; history survives restarts, but writes are separate commits and previous-session context is a raw excerpt, not a generated summary. |
| MEM-18 | Generated media persistence and history linkage | Partial | `server/hera/media.py`, `server/hera/api/media.py`, `test_media.py`; allowlisted persistence works, but file/row/message operations can orphan media and deletion leaves files. |
| MEM-19 | Graph and relationship memory | Working | `server/hera/memory.py`, `server/hera/api/inspect.py`, `test_relations.py`; transactional, agent-scoped relation add/retire/list/delete with confidence precedence, owner APIs, export and bounded lexical graph recall. |
| MEM-20 | Persona-rule mining and fidelity releases | Missing/planned | `docs/08-persona-and-memory.md`, `server/hera/persona.py`; owner YAML/prompt compilation exists, but mining, fidelity scoring and versioned releases do not. |

## Voice, avatar and perception

| ID | Capability | Status | Evidence / limitation |
| --- | --- | --- | --- |
| VOICE-01 | Desktop host push-to-talk capture | Working | `server/hera/recorder.py`, `test_asr.py`; live desktop health reports recorder configured. VM has no physical recorder. |
| VOICE-02 | Local ASR and browser/Android clip transcription | Partial | `server/hera/asr.py`, `server/hera/api/speech.py`, `test_asr.py`; local faster-whisper works with fakes, but owner-speech WER and ARM target performance are unmeasured. |
| VOICE-03 | Continuous half-duplex live listening | Partial | `server/hera/recorder.py`, `app/src/components/ChatPanel.tsx`, `app/tests/*`; segmentation and pre-synthesis/queue-tail mute exist, but acoustic echo behavior is untested and VM has no recorder. |
| VOICE-04 | True barge-in / full-duplex interruption | Missing/planned | `docs/03-roadmap.md`, `docs/02-decisions.md`; current live mode mutes capture during playback instead of listening for interruption. |
| VOICE-05 | Local Piper TTS, voice selection and sentence streaming | Working | `server/hera/main.py`, `server/hera/speech.py`, `config/voices.yaml`, `app/src/lib/speech.ts`, `app/tests/*`, `test_speech.py`; eight local voices, immediate warmup, early first-clause playback and cancellable exactly-once queues; live synthesis count matched speech parts. |
| VOICE-06 | VRM rendering, expressions and renderer-failure fallback | Working | `app/src/components/VrmAvatar.tsx`, `app/src/components/Presence.tsx`; live VRM assets return 200 and renderer failures fall back to portrait. |
| VOICE-07 | PCM-amplitude lip-sync and gesture animation | Partial | `app/src/lib/speech.ts`, `app/src/components/VrmAvatar.tsx`; RMS-driven mouth movement is not phoneme/viseme sync and lacks dedicated tests. |
| VOICE-08 | Server-owned wardrobe and live outfit swapping | Working | `server/hera/wardrobe.py`, `app/src/App.tsx`, `test_wardrobe.py`; stable selection, overrides and live model swaps. |
| VOICE-09 | Affect/behavior direction and touch reactions | Partial | `server/hera/behavior.py`, `server/hera/mood.py`, `test_behavior.py`; policy works, but mood inference is a keyword heuristic and affective accuracy is unvalidated. |
| VOICE-10 | Floating/WebView avatar bound to session and agent | Working | `app/src-tauri/src/main.rs`, `app/src/components/Presence.tsx`, `mobile/lib/app_state.dart`; URL/title binding and backend-close isolation. |
| VOICE-11 | Optional Live2D/Cubism renderer | Broken/degraded | `app/src/components/AvatarStage.tsx` exists, but `Presence.tsx` never imports it and no source selects `VITE_AVATAR_MODEL`. |
| VOICE-12 | WebXR immersive avatar | Partial | `app/src/components/VrmAvatar.tsx`, `app/src/styles.css`, `app/tests/*`; optional immersive-vr button, setAnimationLoop and session framing exist; no headset was available to verify, and Tauri/Webkit generally has no WebXR. |
| VOICE-13 | Camera-based face tracking | Missing/planned | `app/src/components/VrmAvatar.tsx`, `mobile/pubspec.yaml`; pointer `lookAt` only, with no face-landmark/blendshape pipeline. |
| VOICE-14 | Free prompt-to-image generation with provider fallback | Partial | `server/hera/images.py`, `test_images.py`; Pollinations then anonymous AI Horde, but network/quota availability can still prevent delivery. |
| VOICE-15 | Face-reference-conditioned Hera selfies | Partial | `server/hera/selfie.py`, `test_selfie.py`; reference img2img is first and live flow passed, but identity fidelity is unmeasured and queue failure drops to text-only generation. |
| VOICE-16 | Deterministic selfie intent and approval flow | Working | `server/hera/classify.py`, `server/hera/api/turns.py`, `test_turns.py`, `test_orchestration.py`; explicit phrases force the real approved tool. |
| VOICE-17 | Persistent, allowlisted image gallery and history restore | Working | `server/hera/media.py`, `server/hera/api/media.py`, `test_media.py`; web/Android restore and live image-history smoke passed. |
| VOICE-18 | Server-side screen capture and local OCR | Broken/degraded | `server/hera/perception.py`, `test_perception.py`; desktop path exists, but the authoritative VM has no display, `grim` or `tesseract`. |
| VOICE-19 | Server-side camera still capture | Broken/degraded | `server/hera/camera.py`, `test_tools.py`; approved local capture exists, but the VM has no physical camera. |
| VOICE-20 | Direct multimodal image description via Lens | Working | `server/hera/vision.py`, `server/hera/lanes.py`, `test_vision.py`; independent vision lane and live synthetic-image request passed. |

## Desktop and Android clients

| ID | Capability | Status | Evidence / limitation |
| --- | --- | --- | --- |
| CLIENT-01 | Desktop chat streaming and cooperative Stop | Working | `app/src/components/ChatPanel.tsx`, `app/src/lib/api.ts`, `test_cancellation.py`, `test_resume.py`; installed desktop smoke passed. |
| CLIENT-02 | Android chat streaming and message UI | Partial | `mobile/lib/api.dart`, `mobile/lib/app_state.dart`; APK builds/launches, but tests do not exercise real chat/API interaction and phone behavior is under-validated. |
| CLIENT-03 | Mobile Stop/cancel control | Working | `mobile/lib/app_state.dart`, `mobile/lib/api.dart`, `mobile/lib/chat_screen.dart`, `mobile/test/widget_test.dart`, `mobile/test/api_test.dart`; active turn IDs drive Stop, server cancel, local abort and late-event suppression. |
| CLIENT-04 | Desktop history and session restoration | Working | `app/src/App.tsx`, `app/src/components/ChatPanel.tsx`, `scripts/ops-selftest.sh`; server-authoritative restore, cache merge and external-state migration. |
| CLIENT-05 | Android history and session restoration | Partial | `mobile/lib/app_state.dart`; server-first restore/cache fallback exists, but live phone restore and bootstrap/history tests are missing. |
| CLIENT-06 | Chat lists, search and new-chat navigation | Partial | `app/src/App.tsx`, `mobile/lib/chat_screen.dart`; desktop search exists, but no rename/delete UI; Android lacks search and a durable offline session index. |
| CLIENT-07 | Desktop timeline reducer and SSE reconnect handling | Working | `app/src/lib/useTimeline.ts`, `test_events.py`, `test_turns.py`; session reset, sequence dedupe, cancellation suppression and terminal errors. |
| CLIENT-08 | Android timeline and event handling | Partial | `mobile/lib/app_state.dart`; individual turn SSE works, but no shared session timeline, `Last-Event-ID` replay, sequence dedupe or reducer tests. |
| CLIENT-09 | Desktop approvals and resumed-turn handling | Partial | `app/src/App.tsx`, `app/src/components/ChatPanel.tsx`, `app/src/components/Sections.tsx`; inline and Tools approvals now both stream real resume, but a Tools approval from another session cannot render into the current transcript. |
| CLIENT-10 | Android approvals, expiry, denial and resume | Partial | `mobile/lib/app_state.dart`, `mobile/lib/models.dart`, `mobile/test/widget_test.dart`; flow exists, but only expiry state is tested and live phone approval is unverified. |
| CLIENT-11 | Desktop voice capture, playback and mic lifecycle | Partial | `app/src/lib/playbackLease.ts`, `app/src/lib/speech.ts`, `app/src/components/ChatPanel.tsx`, `app/tests/*`; one speaker per browser engine, replay dedupe and pre-synthesis mute work, but cross-engine tabs still need coordination and acoustic AEC is unverified. |
| CLIENT-12 | Android voice/mic and audio lifecycle | Partial | `mobile/lib/app_state.dart`, `mobile/lib/chat_screen.dart`, `mobile/test/speech_ownership_test.dart`; one native playback owner, silent avatar WebView, unique temp files and audio controls exist, but physical echo/AEC behavior and ASR remain unverified. |
| CLIENT-13 | Desktop/web offline cache, drafts and retry | Partial | `app/src/components/ChatPanel.tsx`, `app/src/App.tsx`; cold offline reload now renders cached transcripts with retry, but there is no app-shell cache or send outbox. |
| CLIENT-14 | Android offline cache, drafts and retry | Partial | `mobile/lib/app_state.dart`; cache/draft/retry exist, but no durable outbox, offline New Chat leaves no session and session summaries are memory-only. |
| CLIENT-15 | Desktop VRM avatar and floating-window lifecycle | Working | `app/src/components/VrmAvatar.tsx`, `app/src-tauri/src/main.rs`, `app/src/App.tsx`; rendering/binding work and an existing floating avatar follows session/agent changes without being created unexpectedly. |
| CLIENT-16 | Android avatar WebView | Partial | `mobile/lib/chat_screen.dart`, `mobile/lib/app_state.dart`; bound WebView exists, but hiding keeps it alive and native audio does not drive WebView lip-sync. |
| CLIENT-17 | Desktop and Android settings | Partial | `app/src/App.tsx`, `mobile/lib/app_state.dart`, `mobile/lib/settings_screen.dart`, `mobile/android/app/src/main/AndroidManifest.xml`; settings persist, bearer auth is app-private with backup disabled/HTTPS required, and server switches clear stale chats, but desktop has no server-URL setting and Android remains dark-only. |
| CLIENT-18 | Responsive UI, drawer keyboard behavior and Android TV coverage | Partial | `app/src/styles.css`, `app/src/components/Drawer.tsx`, `mobile/android/app/src/main/AndroidManifest.xml`; responsive layouts exist, but chat drawer lacks Escape/focus trap and Android TV is absent. |
| CLIENT-19 | Release signing and packaging | Partial | `mobile/android/app/build.gradle.kts`, `scripts/package.sh`; artifacts build, but Android release uses the debug certificate and desktop is unsigned. |
| CLIENT-20 | Cross-client state and database topology | Partial | `server/hera/upstream.py`, `app/src/App.tsx`, `mobile/lib/app_state.dart`; installed desktop proxied the real VM and loaded shared history, but Local mode remains separate and model-invoked host tools still execute upstream. |

## Tools, automation and operations

| ID | Capability | Status | Evidence / limitation |
| --- | --- | --- | --- |
| OPS-01 | Tool registry and declarations | Working | `server/hera/tools.py`, `test_tools.py`; registration, schemas, enablement and public declarations. |
| OPS-02 | Permission gate, approvals and auditing | Partial | `server/hera/tools.py`, `test_resume.py`; argument/approval/audit flow works, but declared permissions are not enforced and no application auth exists. |
| OPS-03 | Code inspection, editing and execution tools | Working | `server/hera/tools.py`, `test_code_tools.py`; scoped read/exact edit and an exact read-only diagnostic allowlist reject arbitrary interpreter, package-script and mutating Git commands. |
| OPS-04 | Public web search, fetch and owner browser control | Partial | `server/hera/web.py`, `server/hera/browser.py`, `test_web.py`, `test_browser.py`; live search/fetch and live CDP smoke passed, but DNS validation and connection are separate (rebinding TOCTOU gap) and browser control needs the owner's Chromium started with `--remote-debugging-port`. |
| OPS-05 | Workspace preset launch | Working | `server/hera/workspaces.py`, `config/workspaces.yaml`, `test_workspaces.py`; two verified desktop presets use installed Chromium/Foot/Nautilus IDs, valid directories and exact shell-free argv. |
| OPS-06 | Reminders and background scheduling | Partial | `server/hera/reminders.py`, `server/hera/scheduler.py`, `test_reminders.py`; parsing/recurrence work, but in-memory delivery is not durable. |
| OPS-07 | Safe Oracle deployment and state preservation | Working | `scripts/deploy-oracle.sh`, `server/hera/db_maintenance.py`, `test_db_maintenance.py`; live deploy preserved state and fixed the UI path. |
| OPS-08 | External desktop state and legacy migration | Working | `scripts/install.sh`, `app/src-tauri/src/main.rs`, `scripts/ops-selftest.sh`; migration/permissions work, and the installer now refuses to replace state while a backend answers on the configured port. |
| OPS-09 | x86_64 portable package build | Working | `scripts/package.sh`, `scripts/ops-selftest.sh`, `docs/19-reliability-checklist.md`; full package build and reinstall passed. |
| OPS-10 | Daily backup, integrity and retention | Working | `config/systemd/xera-backup.*`, `scripts/backup-db.sh`; live timer active, newest snapshot valid and integrity-checked. |
| OPS-11 | Restore drill and recovery | Partial | `scripts/restore-db.sh`, `docs/18-operations.md`; real VM drill passed, but RTO under ten minutes is unmeasured and drills are not recurring. |
| OPS-12 | CI pipeline | Working | `.github/workflows/ci.yml`; run `46378373324` passes backend, web, Flutter, Cargo, gitleaks and docs/ops. |
| OPS-13 | Gitleaks secret scanning | Working | `.github/workflows/ci.yml`; full-history secret scan passed in CI. |
| OPS-14 | Documentation and drift checks | Partial | `scripts/check-docs.sh`; structural checks pass, but semantic drift remains, including stale latency wording in `docs/03-roadmap.md`. |
| OPS-15 | Key rotation runbook and lane verification | Working | `docs/18-operations.md`, `server/scripts/verify_lanes.py`, `server/hera/api/health.py`; create/verify/deploy/confirm/revoke runbook without printing keys. |
| OPS-16 | Spend caps and token-cost governance | Missing/planned | `docs/05-cost-model.md`, `docs/18-operations.md`; no built-in dollar cap, token accounting, budget alert or invoice reconciliation. |
| OPS-17 | Production signing for Android and desktop | Missing/planned | `mobile/android/app/build.gradle.kts`, `scripts/package.sh`, `docs/18-operations.md`; debug Android certificate and unsigned desktop artifact. |
| OPS-18 | Encrypted off-box backup | Missing/planned | `config/systemd/xera-backup.service`, `docs/03-roadmap.md`; snapshots stay beside the VM database, with no encrypted off-box copy/restore. |
| OPS-19 | Health, readiness and operations diagnostics | Working | `server/hera/api/health.py`, `test_health.py`; live diagnostics remain secret-free and readiness now rejects empty credentials or inaccessible SQLite. |
| OPS-20 | MCP, skill lifecycle and automatic task delegation | Partial | `config/skills.yaml`, `config/opencode.yaml`, `server/hera/skills.py`, `server/hera/opencode.py`, `server/hera/tools.py`, `test_skills.py`, `test_opencode.py`; owner-defined local skills and approval-gated exact-argv execution exist, and `opencode.run` delegates multi-file coding to the local OpenCode CLI with model/directory allowlists and reported cost; external MCP clients and sandboxing remain absent. |

## Re-audit triggers

Update this document whenever any row changes status, a target host gains or
loses a dependency, a provider/model changes, or a new client ships. A status
may move to **Working** only with a test, build, live smoke, or recorded
target-host measurement—not because code was added.
