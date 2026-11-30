# Open questions

Owner decisions that still block a milestone. Superseded questions are recorded
as closed, not deleted.

## Closed

- **Target hardware?** This laptop (Arch, Intel Iris Xe) plus the Oracle ARM VM.
- **Runtime?** No external runtime; the FastAPI service is the orchestrator
  (D-016).
- **Intelligence provider?** NanoGPT for voice, Gemini for the brain, Groq for
  workers (D-030, D-039).
- **Secret storage?** Protected `~/.config/xera` files plus a gitignored
  `server/.env`; no secret in a prompt, log or commit.
- **Voice stack?** Local Piper out and faster-whisper in (D-032, D-035).
- **Avatar?** VRM 1.0 (D-034); Live2D optional.
- **Desktop shell?** Tauri 2 (D-018).
- **Android?** Flutter client on the same contract (D-041).
- **Memory ownership?** One store: Hera's SQLite (D-021, D-049).
- **Semantic recall?** Local `fastembed` beside FTS5 (D-031, D-054).
- **Hosted database?** No (D-023).

## Waiting on the owner

1. **Spend caps.** Set a hard monthly limit per provider console. The service
   cannot enforce a dollar budget (`docs/05-cost-model.md`).
2. **Off-box backup destination.** Choose owner-controlled encrypted storage
   and run one restore from it.
3. **API token.** Generate and set `HERA_API_TOKEN` before broader VM exposure;
   share it with Android through a password manager (`docs/18-operations.md`).
4. **Android release key.** Create and store the upload keystore; document the
   signing steps (`docs/18-operations.md`).
5. **Barge-in acceptance.** Provide the target mic/speaker pair and accept or
   reject always-open input after echo-cancellation measurements.
6. **Xeno VRM.** A second licence-cleared model, or keep his avatar text-only.
7. **Multi-device pairing.** Shared VM mode now shares desktop/Android
   conversations; decide whether it becomes the default and when desktop-host
   tools need a client-tool bridge.
8. **Release cadence.** Decide how often the VM is redeployed and who runs the
   acceptance pass.

## Not blocking, but unmeasured

- ASR word error rate on code-switched Urdu/English.
- First-token latency on the phone over Tailscale (VM measurement is recorded).
- Real disk and memory cost of local models on the VM.
