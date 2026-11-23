# Roamies — what to borrow

Analysis of https://github.com/KenKaiii/Roamies (441★, Tauri + Rust, gg-framework
Node sidecar, AGPL-3.0). "A little buddy that lives on your screen and keeps you
on track."

## License warning (read first)

**AGPL-3.0.** We must not copy code: AGPL would require us to release our whole
source under AGPL. We take ideas and requirements only, same as the CyberVerse
GPL decision in the reference history.

## What it does

- Always-on-top pixel creature by your cursor, talks in its own voice.
- Remembers commitments ("what you said you'd do") and nudges when due, with
  natural-language recurrence ("every weekday at 9", "every 2 hours").
- Draws on screen: rings the button to click, walks you through steps, sketches
  answer cards beside what you're reading.
- Does the clicking: opens apps, types in other apps.
- Skills: install by asking, "remember how to do this", learns a skill after a
  long task. MCP connections ("connect my Linear").
- Safe by default: file/command/app control off until enabled, risky steps ask.
- BYO model: Claude/ChatGPT/Gemini/API keys/local (Ollama, LM Studio, llama.cpp).
- Keys in the OS keychain/DPAPI/keyring, never in a settings file.

## What maps onto XeRa

| Roamies idea | XeRa status |
| --- | --- |
| Remembers what you said you'd do, nudges when due | **gap — implementing now** |
| Natural-language recurrence | **implementing now** |
| Safe by default, risky steps ask | already have (D-014 permissions) |
| Skills + "learn a skill after a task" | Phase 8, D-015 — same shape |
| MCP connections | planned |
| Desktop presence / cursor-riding | Phase 5, frontend |
| Screen drawing + GUI grounding | future: needs a grounding-capable vision model |
| Keys in OS keyring, not a settings file | improvement over our `.env` (defer) |
| "What a model needs" rubric | useful for model selection |

## The two things worth taking now

1. **Commitments + recurrence** — the "keeps you on track" core. It is
   "memory of the future": she stores what you said you'd do and surfaces it
   when due. This complements the memory loop we already have.
2. **Skills that can be captured, not just installed** — "remember how to do
   this" writes a skill draft for review. That is our Phase 8 loop, restated.

## The model rubric (keep for later)

Roamies refuses models that don't pass: sees images, calls tools, points
precisely (GUI grounding), 32k+ context. GUI grounding is where small models
fail. This is a concrete checklist for when we evaluate Lens/vision candidates.

## What we deliberately skip

- Copying any code (AGPL).
- Screen drawing/clicking and GUI grounding — a large vision feature, not now.
- The pixel-creature renderer — frontend, and the user owns the frontend.
