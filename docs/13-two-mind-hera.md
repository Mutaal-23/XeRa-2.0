# Two-mind Hera

One agent, two lanes, one identity. Hera reasons with one model and feels with
another.

| Lane | Provider | Model | Sees | Duty |
| --- | --- | --- | --- | --- |
| `hera` (voice) | Infermatic | `TheDrummer/Cydonia-24B-v4.3` | persona + 6 category-balanced few-shot examples + facts + recall + 20 msgs | tone, feelings, the reply you read/hear |
| `hera-brain` | OpenCode Go | `deepseek-v4.1-flash` | neutral prompt + facts + recall + 6 msgs | reasoning, decisions, task work, memory extraction |

The rule: **the brain never speaks, and the voice never decides facts.** The
voice renders a *brief* the brain produced; it is told not to contradict it,
not to add facts, and to reproduce code verbatim.

## Routing

`POST /api/v1/turns` accepts `route: auto | voice | brain`.

- `auto` (default): `gentle|normal|simple → voice only` (one call);
  `work|complex → brain brief → voice` (two calls).
- `voice`: the voice lane only.
- `brain`: the brain lane only (neutral, no persona).

The decision is `hera.orchestration.resolve_routing`, unit-tested.

## Fallbacks (no dead air)

| Lane state | Result | `turn.ended.degraded` |
| --- | --- | --- |
| both ready | normal | `false` |
| brain missing on a consult turn | voice only | `true` |
| voice missing | brain only | `true` |
| neither ready | `503` | — |

## Events

`turn.stage` (`thinking` → `speaking`) lets the frontend show activity while the
brain works, so the delay reads as her thinking rather than a stall.

## Bookkeeping

- The user's message is recorded once, before any lane runs.
- The spoken reply is the only thing persisted to `messages` and the journal.
- The brief is recorded in the outbound ledger (`lane=hera-brain`) and audit
  trail, never in messages or the journal — the journal feeds nightly
  extraction, and a brief is not a conversation fact.
- Nightly extraction and the scheduler are pinned to `hera-brain`; the
  uncensored voice model is never asked to produce JSON facts.

## Configuration

`server/.env`:

```
HERA_NANOGPT_API_KEY=…
HERA_NANOGPT_BASE_URL=https://api.nano-gpt.com/api/v1
HERA_VOICE_MODEL=<voice model id>
HERA_LLM_MODEL=<brain model id>
```

The brain shares the NanoGPT key and defaults to `HERA_NANOGPT_BASE_URL`;
`HERA_LLM_BASE_URL` / `HERA_LLM_API_KEY` override it. Verify the base URL and
exact served model ids with the provider, then run
`scripts/verify_lanes.py` — it checks every configured lane and prints no keys.
