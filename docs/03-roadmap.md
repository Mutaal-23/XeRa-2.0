# Roadmap

The original plan gated each phase on a proof. This page records which gates
were met, which were replaced by a decision, and what is actually left.

## Where the phases stand

| Phase | Original gate | State |
| --- | --- | --- |
| 0 — repository and hardware audit | stack locked after audit | Done. Target is this laptop (Arch, Intel Iris Xe) plus the Oracle ARM VM |
| 1 — runtime proof of concept | cancellation and per-tool permissions verified in code | Done without an external runtime: the service is the orchestrator (D-008, D-016) |
| 2 — voice latency prototype | conversational on real hardware | Done with host capture + local ASR + Piper (D-011, D-032, D-035); barge-in is still half-duplex (D-057) |
| 3 — avatar prototype | renderer driven only by the event contract | Done with VRM (D-034); Live2D stays optional |
| 4 — Hera UI | usable desktop prototype | Done: web, Tauri window, section rail, restored chat |
| 5 — integration and continuity | end-to-end alpha | Done: identity, memory, events, approvals, scheduling, documents, workspaces |
| 6 — security and reliability | proven restore, failure handling | Partial: permission gate and audit done; backup/restore is now scripted and needs an executed drill; offline/outage drills are thin |
| 7 — Android and multi-device | multi-device without duplicated state | Partial: Flutter client ships (D-041); approved-state sync and pairing are not built |
| 8 — controlled self-improvement | safe reviewable learning loop | Partial: approval/resume (D-040) and the persona commit trail exist; sandboxed skill proposals do not |

## Done and measured

- Two-mind Hera with routing, fallbacks and `turn.ended.degraded` (D-027, D-036).
- Streaming work answers from the brain: 3.4s to first token on this machine
  (D-036). Voice first token was measured at 5.8s median for the selected voice
  model (D-033). These are local measurements, not VM or phone guarantees.
- Immediate memory writes, dated recall, agent-scoped journals (D-049).
- Hybrid recall with RRF and MMR, keyword fallback (D-031, D-054).
- Local OCR, Lens, camera, web search/fetch, document RAG, workspaces
  (D-028, D-048, D-055, D-056).
- Selfies with a VRM face reference and an AI Horde fallback (D-050, D-051, D-059).
- Server-authoritative chat restoration and external desktop state (D-058).
- Portable install and an always-on VM deployment (D-037, D-044).
- Daily SQLite backup timer with retention, restore script and documented drill
  (`docs/18-operations.md`).

## Not done

- **True barge-in.** Continuous voice mode mutes while speaking. Echo
  cancellation is unproven, so the system refuses to pretend otherwise (D-057).
- **Multi-device state sync.** Each client restores a server-held session, but
  there is no pairing, conflict resolution or approved-state replication.
- **Self-improvement proposals.** Skills cannot be drafted, sandboxed and
  versioned from the UI; only tool approvals resume a turn.
- **Production signing.** Android release builds and a signed desktop release
  pipeline are not configured.
- **Off-box encrypted backups.** Backups live beside the database; there is no
  encrypted copy on independent storage.
- **Token-level cost accounting.** The outbound ledger records lane, model,
  answer size, outcome and latency, not provider token usage (D-030).
- **Acceptance numbers on the VM and phone.** VM first-token latency was measured
  at 1.832s over Tailscale on 2026-11-29; phone latency, ASR accuracy and restore
  RTO remain unmeasured.

## Next milestones

1. **Recurring restore drills.** The first VM drill passed on 2026-11-29; schedule
   the next one and record restore time.
2. **Encrypted off-box backup.** Send the daily snapshot to owner-controlled
   storage and test a restore from it.
3. **Barge-in measurement.** Record echo-cancellation behaviour on the target
   mic/speaker pair before enabling always-open input.
4. **Signed releases.** Android release keystore and a signed desktop artifact,
   documented in `docs/18-operations.md`.
5. **Acceptance pass.** Measure first-token latency, ASR word error rate and
   backup restore time on the VM and the phone, and replace the local numbers
   above with those measurements.
6. **Multi-device pairing.** One approved identity, server-authoritative
   sessions, no duplicated stores.

## Standing rule

A gate is met when a test, a script or a recorded measurement proves it. A demo
that looked good is not a gate.
