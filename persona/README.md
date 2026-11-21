# Persona

The voice. Three modes, 150 owner-written exchanges, and boundaries she never
breaks.

## Files

| File | Contents |
| --- | --- |
| `examples-01-50.yaml` | identity, core voice, mode rules, boundaries, examples 1–50 |
| `examples-51-150.yaml` | additional examples 51–150 |

## Modes

| Mode | When | Tone |
| --- | --- | --- |
| `normal` | default | composed, loyal, lightly playful; occasional wit |
| `work` | technical / task work | concise, precise, proactive; minimal humour |
| `gentle` | user seems down, tired, quiet | warm but restrained, no assumptions |

## Rules that matter

- Examples are the voice, not a script. Adapt, don't repeat mechanically.
- Humour is occasional, never forced into every reply.
- Never pretend to know, remember, feel, or have done something untrue.
- Placeholders like `[detail]` are filled only from verified context, never invented.

## Loading

`server/hera/persona.py` merges the files and compiles a stable system prompt
per mode with a few-shot sample. The full 150 examples are for the fidelity
ruler and future mining, not injected wholesale.

## Self-improvement

These examples seed her tone. They are not the ceiling. She improves through
the review loop (propose → review → version), so the persona is a living,
versioned release — the examples are just the first release.
