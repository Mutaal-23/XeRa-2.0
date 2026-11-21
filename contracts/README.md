# Contracts

The interfaces every replaceable part must satisfy. A capability is swapped by
implementing a contract, never by editing its consumers.

## Files

- `events.schema.json` — the single semantic event timeline shared by the UI,
  avatar, voice and task surfaces.

## Event rules

1. Every event carries `type`, `session_id`, `seq`, `ts`.
2. Turn-scoped events carry `turn_id`. Consumers drop events from stale turns.
3. `seq` is monotonic per session. Gaps are visible, not silently tolerated.
4. Renderers translate events into engine state. They never decide behaviour.
5. A new event type is a schema change and requires a reason in the decision log.

## Planned contracts

These are declared before their first implementation, so the seams exist from
day one.

| Contract | Consumer | Implementations expected |
| --- | --- | --- |
| `AgentRuntime` | adapter | Hermes adapter, fake runtime for tests |
| `SpeechToText` | voice runtime | sherpa-onnx streaming, fake |
| `TextToSpeech` | voice runtime | Kokoro, Piper fallback, fake |
| `AvatarRenderer` | UI | Persona Engine bridge, Cubism Web SDK, fake |
| `MemoryStore` | adapter | SQLite store, fake |
| `ToolPermission` | adapter | policy engine, fake |

## Rule

Every contract ships with a fake implementation in tests. If a contract cannot
be faked, it is not a contract yet — it is a dependency.
