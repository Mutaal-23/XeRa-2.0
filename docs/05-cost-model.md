# Cost model

## The rule

Only the intelligence API may incur a recurring charge. Everything else is
free, open-source, self-hosted, or runs on hardware already owned.

Not acceptable without explicit owner approval:

- paid TTS, STT or voice-agent APIs (this is why ElevenLabs is out),
- paid hosted databases or vector stores,
- paid automation platforms,
- paid GPU inference for voice or avatar,
- any core feature that depends on a free tier staying free,
- any framework that is free but needs a paid hosted component to run.

## Current recurring spend

| Item | Cost |
| --- | --- |
| Intelligence API | paid, provider TBD (Phase 1) |
| Voice (sherpa-onnx, Silero, Kokoro, Piper) | $0 |
| Avatar renderer | $0, subject to licence |
| UI and desktop packaging | $0 |
| Storage (SQLite) | $0 |
| Orchestration and adapter | $0 |
| **Total infrastructure** | **$0** |

## What money can buy

| Spend | What it unlocks |
| --- | --- |
| Intelligence API subscription | the companion's actual intelligence |
| GPU session, on demand | fast local inference, if ever required |
| GPU hardware, owned | only after the rental math is measured |

Hardware, electricity and network are real costs and are recorded separately
from software costs.

## Measurement discipline

Cost is measured, not estimated. Every paid call is logged with model, token
count and timestamp. A monthly summary is produced from the log, not from
memory.
