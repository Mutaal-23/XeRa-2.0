# Roadmap

Gated phases. A gate must pass before the next phase starts. No stack lock until
Phase 0 is complete.

## Phase 0 — Repository and hardware audit

- Inspect Hermes and Persona Engine: language, licence, dependencies,
  maintenance, extension points, platform requirements.
- Record the target machine: OS, CPU, RAM, GPU, audio devices.
- Produce a requirements traceability checklist.
- Create the privacy, permission and audit skeleton.

**Deliverable:** comparison report plus hardware capability report.
**Gate:** stack locked only after this.

## Phase 1 — Assistant runtime proof of concept

- Run Hermes against the paid intelligence API.
- Connect a minimal external client.
- Stream text and tool status.
- Cancel an active response; prove no stale output continues.
- Run a small approved tool workflow.
- Persist a fact, retrieve it in a new session, export and delete it.

**Deliverable:** selected runtime and the reasons.
**Gate:** cancellation and per-action permissions verified in code.

## Phase 2 — Voice latency prototype

- Microphone capture and WebRTC processing.
- Silero VAD, sherpa-onnx streaming ASR.
- Streaming model response.
- Kokoro chunked TTS.
- Immediate playback cancellation and barge-in.

**Deliverable:** measurable voice prototype with a latency and resource report.
**Gate:** it feels conversational on the actual hardware.

## Phase 3 — Avatar prototype

- Run Persona Engine, inspect internal boundaries.
- Isolate Live2D rendering and drive it from an external event simulator.
- Synchronise mouth movement with a known audio clip.
- Verify model and SDK licensing.

**Deliverable:** independently controllable animated avatar.
**Gate:** renderer driven entirely by the event contract; licence confirmed.

## Phase 4 — Hera UI

- Companion home, conversation, live captions, state display.
- Avatar panel, voice controls, interruption feedback.
- Task and activity view, approvals.
- Responsive layouts, then Tauri packaging.

**Deliverable:** usable desktop web prototype.

## Phase 5 — Integration and continuity

- Connect UI, voice, avatar and runtime.
- Identity, settings, memory viewer, export.
- Task status, approvals, cancellation.
- Scheduling and selected MCP integrations.

**Deliverable:** end-to-end alpha.

## Phase 6 — Security and reliability

- Permission and sandbox tests.
- Backup and restore, proven restore.
- Offline and failure handling, device changes, recovery.
- Rate-limit and outage handling.
- Long-session and repeated-interruption tests.

**Deliverable:** reliable private beta.

## Phase 7 — Android and multi-device

- Responsive PWA first; measure browser limits.
- Native wrapper only when a limit is demonstrated.
- Secure pairing and approved-state sync.

**Deliverable:** multi-device without duplicated state.

## Phase 8 — Controlled self-improvement

- Skill proposals, draft and version history.
- Sandboxed evaluation, approval and rollback.
- Usage and failure feedback.

**Deliverable:** safe, reviewable learning loop.

## Today

Past the prototypes: the service, the UI, the avatar, voice in both directions
and a portable install all work. What is left is depth, not scaffolding.

- Chat history is stored and restored server-side (D-035 follows).
- Work turns answer straight from the brain, 3.4s to first token (D-036).
- Packaging is a portable tree with `install.sh` (D-037).
- Open: which runtime wins (D-016), Android vs native (D-019), and whether the
  self-improvement loop needs more than the persona commit trail (D-020).
