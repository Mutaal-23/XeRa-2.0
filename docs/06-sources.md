# Sources

The finalised research set. Two shortlisted items from the earlier draft were
removed by decision D-002 and D-003.

## Active

| Source | Role | Status |
| --- | --- | --- |
| [Hermes Agent](https://github.com/NousResearch/hermes-agent) | Assistant runtime | Leading candidate, Phase 1 gate |
| [Persona Engine](https://github.com/Arcevalis/persona-engine) | Live2D renderer and expressions | Rejected after isolation test (D-017) |

## Reference only (no code, no dependency)

| Source | What is taken |
| --- | --- |
| [Jarvis](https://github.com/isair/jarvis) | Companion presence, desktop/core separation, UX patterns |
| [Kyndred 1.0](https://getkyndred.com/updates/kyndred-1-0) | Presence, captions, cross-device continuity as testable requirements |
| [Ray Fu video](https://www.youtube.com/watch?v=xvquJW5zgmQ) | Perceived responsiveness of a voice assistant |

Tools shown in the video are candidates only after name, licence, local
requirement and latency are verified.

## Removed

| Source | Reason |
| --- | --- |
| [ElevenLabs](https://elevenlabs.io/) | Paid voice service; violates the cost rule (D-002) |
| [OpenClaw](https://github.com/openclaw/openclaw) | Overlapping second runtime; one runtime only (D-003) |

## Own stack

| Component | Link |
| --- | --- |
| Frontend | https://react.dev, https://www.typescriptlang.org, https://vite.dev |
| Desktop | https://tauri.app |
| Integration service | https://fastapi.tiangolo.com |
| Streaming ASR | https://github.com/k2-fsa/sherpa-onnx |
| VAD | https://github.com/snakers4/silero-vad |
| TTS | https://github.com/hexgrad/Kokoro-82M |
| TTS fallback | https://github.com/rhasspy/piper |
| Live2D SDK | https://www.live2d.com/en/sdk/ |
| Live2D licensing | https://www.live2d.com/en/sdk/license/ |
| Tool interoperability | https://modelcontextprotocol.io |
| Testing | https://playwright.dev |

## Verification rule

A source earns a place in the build only after integration, latency, hardware,
licensing, privacy and cost have been checked. A good demo is not evidence.
