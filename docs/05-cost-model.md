# Cost model

## The rule

Only the intelligence API may incur a recurring charge. Everything else is
free, open-source, self-hosted, or runs on hardware already owned.

Not acceptable without explicit owner approval:

- paid TTS, STT or voice-agent APIs,
- paid hosted databases or vector stores,
- paid automation platforms,
- paid GPU inference for voice or avatar,
- any core feature that depends on a free tier staying free,
- any framework that is free but needs a paid hosted component to run.

## What actually costs money

| Item | Billing | Notes |
| --- | --- | --- |
| Hera voice (NanoGPT `google/gemma-4-26b-a4b-it`) | per token | measured input about $0.0357/M; sampled output requests billed $0; verify the provider dashboard (D-067) |
| Hera brain (Gemini `gemini-3.5-flash-lite`) | per token | free tier or paid plan; check the provider console |
| Brain fallback (NanoGPT `deepseek/deepseek-v4.1-flash`) | per token | used only after Gemini quota/rate exhaustion, latched for the local day (D-039) |
| Workers (Groq `openai/gpt-oss-120b`) | per token | free tier with rate limits, no SLA |
| Optional OpenRouter lanes | per token | only when explicitly configured |
| Piper TTS, faster-whisper, fastembed | $0 | CPU, on-device |
| Avatar, UI, desktop packaging | $0 | VRM + `three` |
| SQLite storage and backups | $0 | local disk |
| Oracle ARM VM | already owned | electricity and network are real but separate |
| Tailscale Serve | free tier | private tailnet exposure |

The voice output cap is 420 tokens (`HERA_VOICE_MAX_TOKENS`), up from 300. The
current model's measured input rate is about **$0.0357/M**, below the $0.05/M
limit; sampled output-heavy requests billed $0, but the provider dashboard remains
the source of truth. Normal conversation still uses one voice call (D-065/D-067).

## What the service does and does not know

The outbound ledger (`outbound` table) records, for every provider call:

- lane, agent and model,
- a SHA-256 of the question (never the text),
- answer character count,
- success/failure and elapsed seconds.

It does **not** record provider token counts or a dollar amount. There is no
built-in spend cap, budget alert or invoice reconciliation. The honest summary
is:

1. The provider dashboards are the source of truth for spend.
2. The local ledger is useful for "which lane ran, how often, how slow, did it
   fail" — not for billing.
3. Setting a hard spend limit is an owner action in each provider console.

A future change can record usage when a provider returns it, but the current
schema does not pretend to.

## Free-tier limitations

- Free tiers can rate-limit, change price or disappear. Every lane has a fake
  implementation and a fallback so a provider outage degrades a turn rather
  than breaking the app.
- Free image generation (Pollinations, then AI Horde) has no SLA and can queue
  for minutes. It is a fallback, not a promise.
- Embeddings are local, so semantic recall never depends on a paid endpoint.
- The VM has no GPU. Anything that needs CUDA is out of scope.

## Guardrails

- Keep one provider key per function; a leaked key is rotated, not reused
  (`docs/18-operations.md`).
- `GET /health` names the active models; `server/scripts/verify_lanes.py` checks
  they answer.
- When a provider quota is exhausted, the fallback is explicit and visible as
  `turn.ended.degraded` — it is not silently billed to another account.
- Re-measure before changing a model. The price that justified a choice is
  written in `docs/02-decisions.md`.

## Measurement discipline

Cost is measured, not estimated. Before adding a paid dependency, record:

1. the measured latency on this hardware,
2. the price per million input and output tokens,
3. which turns would use it,
4. the fallback if it disappears.

A monthly summary comes from provider dashboards plus the local outbound ledger,
not from memory.
