"""Persona: identity, directives, examples and the compiled voice.

The examples are the voice. They are a starting tone, not a script, and not a
cap. She keeps improving beyond them through the review loop (Phase 8): mined
rules, owner approval, versioned releases, fidelity scoring.

The persona files live in ``persona/``. A persona block holds identity, core
voice, per-mode rules and boundaries; ``examples`` hold real exchanges across
the ``normal``, ``work`` and ``gentle`` modes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import yaml

PERSONA_DIR = Path(__file__).resolve().parents[2] / "persona"

# How many example exchanges are injected as few-shot context. The full set
# (150) is for the fidelity ruler and future mining, not the prompt.
FEW_SHOT = 8


class Mode(str, Enum):
    NORMAL = "normal"
    WORK = "work"
    GENTLE = "gentle"


@dataclass
class Example:
    id: str
    category: str
    user: str
    responses: dict[str, str]


@dataclass
class Persona:
    name: str
    role: str
    core_voice: list[str] = field(default_factory=list)
    mode_rules: dict[str, list[str]] = field(default_factory=dict)
    boundaries: list[str] = field(default_factory=list)
    examples: list[Example] = field(default_factory=list)


def load_persona(paths: list[Path] | None = None) -> Persona:
    """Merge the persona block (from whichever file has it) and all examples."""
    paths = paths or [PERSONA_DIR / "examples-01-50.yaml", PERSONA_DIR / "examples-51-150.yaml"]

    persona = Persona(name="", role="")
    for path in paths:
        data = yaml.safe_load(Path(path).read_text()) or {}
        block = data.get("persona")
        if block:
            persona.name = block.get("name", persona.name)
            persona.role = block.get("role", persona.role)
            persona.core_voice = list(block.get("core_voice", persona.core_voice))
            persona.mode_rules = {
                str(k): [str(line) for line in v]
                for k, v in (block.get("mode_rules") or {}).items()
            }
            persona.boundaries = [str(line) for line in block.get("boundaries", [])]
        for raw in data.get("examples", []):
            persona.examples.append(
                Example(
                    id=str(raw["id"]),
                    category=str(raw["category"]),
                    user=str(raw["user"]),
                    responses={str(k): str(v) for k, v in raw["responses"].items()},
                )
            )
    return persona


def _pick_examples(persona: Persona, mode: Mode, n: int) -> list[Example]:
    """One example per category first, then a second pass, up to ``n``."""
    chosen: list[Example] = []
    seen_ids: set[str] = set()
    for ex in persona.examples:
        if mode.value not in ex.responses or ex.id in seen_ids:
            continue
        chosen.append(ex)
        seen_ids.add(ex.id)
        if len(chosen) == n:
            return chosen
    # Second pass: categories may be exhausted; add any remaining valid ones.
    for ex in persona.examples:
        if mode.value not in ex.responses or ex.id in seen_ids:
            continue
        chosen.append(ex)
        seen_ids.add(ex.id)
        if len(chosen) == n:
            break
    return chosen


def compile_system(persona: Persona, mode: Mode = Mode.NORMAL, n_examples: int = FEW_SHOT) -> str:
    """Build the system prompt for a turn. Stable, so it can sit in the cache."""
    lines: list[str] = [f"You are {persona.name}. {persona.role}."]
    if persona.core_voice:
        lines.append("\nYour voice:")
        lines.extend(f"- {line}" for line in persona.core_voice)

    rules = persona.mode_rules.get(mode.value, [])
    if rules:
        lines.append(f"\nMode — {mode.value}:")
        lines.extend(f"- {line}" for line in rules)

    if persona.boundaries:
        lines.append("\nBoundaries (never break):")
        lines.extend(f"- {line}" for line in persona.boundaries)

    lines.append(
        "\nHow you speak:"
        "\n- Like a real person, not a narrator or an essayist."
        "\n- Short and warm: usually one to three sentences."
        "\n- Use contractions. No bullet lists unless asked."
        "\n- No stage directions in asterisks unless the user uses them first."
        "\n- No grandstanding, no speeches, no describing your own thoughts."
        "\n- React to what was actually said; ask a small question when it fits."
    )

    examples = _pick_examples(persona, mode, n_examples)
    if examples:
        lines.append("\nA few of your own exchanges (tone, not a script):")
        for ex in examples:
            lines.append(f"User: {ex.user}")
            lines.append(f"{persona.name}: {ex.responses[mode.value]}")
        lines.append("Adapt naturally to context. Do not force humour into every reply.")

    return "\n".join(lines)
