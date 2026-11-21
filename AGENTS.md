# Agent guide — Project Hera 2.0

## What this repo is

A private personal AI companion. Read `docs/00-vision.md` and
`docs/02-decisions.md` before changing anything structural.

## Hard constraints

- Only the intelligence API may be paid. No paid TTS, STT, database, vector
  store, automation platform or GPU hosting without explicit owner approval.
- The integration service stays thin. It coordinates; it does not become a
  second agent runtime.
- Every client is replaceable. Behaviour lives in the service, not the UI.
- Secrets never enter a prompt, a log, or a commit.
- No component is adopted because a demo looked good.

## Working style

- Read before editing; keep diffs small and focused.
- One capability, one contract. Add a protocol before adding a vendor.
- Every new provider or renderer gets a fake implementation for tests.
- Measure, write the number down, change one thing, measure again.
- Do not promise a latency figure that was not measured on the target hardware.

## Do not

- Import or copy code from ZeRa v1, Jarvis, or the OpenClaw experiments.
- Add a dependency without saying why in `docs/02-decisions.md`.
- Commit models, audio, databases or `.env` files.
- Introduce a second memory system beside the one selected at Phase 1.

## Commands

```bash
cd server && .venv/bin/pytest        # backend tests
cd app && npm run build              # type-check and build UI
```
