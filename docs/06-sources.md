# Sources

The stack is small on purpose. Every entry is either a paid intelligence lane
the owner chose, a free local component, or a reference that supplied no code.

## Intelligence lanes (the only paid surface)

| Source | Role | Notes |
| --- | --- | --- |
| [NanoGPT](https://api.nano-gpt.com) | voice, brain fallback, vision, embeddings key | one key, different models (D-030) |
| [Gemini API](https://ai.google.dev) | Hera's brain | quota exhaustion latches the NanoGPT fallback for the day (D-039) |
| [Groq](https://console.groq.com) | Xeno and intern workers | free tier with rate limits |
| [OpenRouter](https://openrouter.ai) | optional worker/vision lanes | only when explicitly configured |

## Local components

| Source | Role |
| --- | --- |
| [Piper](https://github.com/rhasspy/piper) | local TTS, ONNX voices (D-032) |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | local speech-to-text (D-035) |
| [fastembed](https://github.com/qdrant/fastembed) | local journal embeddings (D-031) |
| [SQLite](https://sqlite.org) + FTS5 | the single memory store (D-010, D-023) |
| [FastAPI](https://fastapi.tiangolo.com) | integration service |
| [React](https://react.dev), [TypeScript](https://www.typescriptlang.org), [Vite](https://vite.dev) | web client |
| [Tauri 2](https://tauri.app) | desktop shell |
| [Flutter](https://flutter.dev) | Android client |
| [three.js](https://threejs.org), [@pixiv/three-vrm](https://github.com/pixiv/three-vrm) | VRM renderer (D-034) |
| [Tailscale](https://tailscale.com) | private HTTPS exposure for the VM |
| [AI Horde](https://aihorde.net), [Pollinations](https://pollinations.ai) | free image generation and fallback (D-050, D-051) |
| `grim`, `tesseract` | local screen OCR (D-028) |

## Reference only (no code, no dependency)

| Source | What was taken |
| --- | --- |
| [Jarvis](https://github.com/isair/jarvis) | companion presence, desktop/core separation, UX patterns |
| [Kyndred 1.0](https://getkyndred.com/updates/kyndred-1-0) | presence, captions, cross-device continuity as testable requirements |
| [Ray Fu video](https://www.youtube.com/watch?v=xvquJW5zgmQ) | perceived responsiveness of a voice assistant |
| [Persona Engine](https://github.com/Arcevalis/persona-engine) | isolation study only; rejected (D-005, D-017) |

## Removed

| Source | Reason |
| --- | --- |
| [ElevenLabs](https://elevenlabs.io/) | paid voice service; violates the cost rule (D-002) |
| [OpenClaw](https://github.com/openclaw/openclaw) | overlapping second runtime (D-003) |
| Hermes Agent | not adopted; the service remains the orchestrator (D-016) |
| Kokoro and sherpa-onnx | planned voice path, replaced by Piper + faster-whisper (D-032, D-035) |

Tools are candidates only after name, licence, local requirement and latency
are verified. A demo is not a source.
