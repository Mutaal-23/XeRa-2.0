# Two-mind Hera

One agent, two lanes, one identity. Hera reasons with one model and feels with
another.

| Lane | Provider | Default model | Sees | Duty |
| --- | --- | --- | --- | --- |
| `hera` (voice) | NanoGPT | `gemma-4-12b-it-starry-ocean` | persona + category-balanced few-shot + facts + recall + recent messages | tone, feelings, the reply read and heard |
| `hera-brain` | Gemini | `gemini-3.5-flash-lite` | neutral prompt + facts + recall + shorter history | reasoning, decisions, task work, memory extraction |
| `hera-brain-fallback` | NanoGPT | `deepseek/deepseek-v4.1-flash` | same as brain | after Gemini quota/rate exhaustion, latched for the local day |

The rule: **the brain never speaks, and the voice never decides facts.** On a
consult turn the voice renders a *brief* the brain produced; it is told not to
contradict it, not to add facts, and to reproduce code verbatim.

## Routing

`POST /api/v1/turns` accepts `route: auto | voice | brain`.

- `auto`:
  - `work` → brain only, streaming the brain's own answer (D-036);
  - high-reasoning or complex → brain brief, then the voice renders it;
  - `gentle`/`normal` → voice only (one call).
- `voice`: the voice lane only.
- `brain`: the brain lane only (neutral, no persona).

The decision is `hera.orchestration.resolve_routing`, unit-tested in
`server/tests/test_orchestration.py`.

## Fallbacks (no dead air)

| Lane state | Result | `turn.ended.degraded` |
| --- | --- | --- |
| both ready | normal | `false` |
| brain missing on a consult/work turn | voice only | `true` |
| voice missing | brain only | `true` |
| neither ready | `503` | — |

The brain fallback is not a second identity: it is the same neutral brief lane
on another provider, used only after Gemini reports quota or rate exhaustion.
The latch resets on the next owner-local day.

## Events

`turn.stage` (`thinking` → `speaking`) lets the frontend show activity while the
brain works, so the delay reads as her thinking rather than a stall.
`turn.status` adds the human label.

## Bookkeeping

- The brief is never journalled. Nightly fact extraction runs on the brain lane,
  so the uncensored voice model never touches memory.
- The outbound ledger records lane, model, answer size and latency for every
  call. It does not record provider token counts (`docs/05-cost-model.md`).
- Voice input and output stay local: faster-whisper in, Piper out (D-032,
  D-035). Only text reaches the intelligence lanes.

## Why not one model

Measured on the same prompt (D-033, D-036): the warm roleplay finetune is good
at tone and unreliable at JSON/reasoning, while the reasoning model is the
opposite. Splitting the jobs lets the voice stay inexpensive on input and the
brain stay cheap on output, without one model pretending to do both. Re-measure
before changing either lane.
