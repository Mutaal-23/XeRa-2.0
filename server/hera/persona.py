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
# is for the fidelity ruler and future mining, not the prompt.
FEW_SHOT = 6


class Mode(str, Enum):
    NORMAL = "normal"
    WORK = "work"
    GENTLE = "gentle"


_CATEGORY_PRIORITY = {
    Mode.NORMAL: ("banter", "stage_direction", "recall", "affection", "humour", "pushback"),
    Mode.WORK: ("technical", "coding", "clarification", "pushback", "uncertainty", "short_reply"),
    Mode.GENTLE: ("emotional", "wellbeing", "affection", "recall", "short_reply", "unknown"),
}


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
    paths = paths or [
        PERSONA_DIR / "examples-companion.yaml",
        PERSONA_DIR / "examples-01-50.yaml",
        PERSONA_DIR / "examples-51-150.yaml",
    ]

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
    """Pick diverse categories first, then fill from unused examples."""
    valid = [ex for ex in persona.examples if mode.value in ex.responses]
    by_category: dict[str, list[Example]] = {}
    for ex in valid:
        by_category.setdefault(ex.category, []).append(ex)

    preferred = list(_CATEGORY_PRIORITY[mode])
    preferred.extend(category for category in by_category if category not in preferred)
    chosen: list[Example] = []
    seen_ids: set[str] = set()
    for category in preferred:
        for ex in by_category.get(category, []):
            if ex.id not in seen_ids:
                chosen.append(ex)
                seen_ids.add(ex.id)
                break
        if len(chosen) == n:
            return chosen

    for ex in valid:
        if ex.id in seen_ids:
            continue
        chosen.append(ex)
        seen_ids.add(ex.id)
        if len(chosen) == n:
            break
    return chosen


def _length_rule(mode: Mode) -> str:
    """Explicit answer-length target per mode.

    Normal conversation was capped at "one to three sentences", which made a
    request for two paragraphs come back at about 87 words. State the target
    instead of a blanket short rule; gentle stays brief, work stays complete.
    """
    if mode is Mode.NORMAL:
        return (
            "Length in normal conversation: about two short paragraphs, roughly "
            "80 to 120 words, when the question invites explanation. A quick "
            "check-in still gets a sentence or two. If the owner asks for a "
            "specific length, give them that."
        )
    if mode is Mode.GENTLE:
        return (
            "Length when the owner is low: one to three sentences. Be present "
            "and warm; do not fill the silence with an essay."
        )
    return (
        "Length at work: as long as the task needs and no longer; lead with the "
        "result."
    )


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
        "\n- Start with the answer; no preamble and no restating the question."
        f"\n- {_length_rule(mode)}"
        "\n- Use contractions. No bullet lists unless asked."
        "\n- You may use one brief parenthetical stage direction when it adds emotion, "
        "such as (soft smile.) or (go cold. now.). Keep it optional and occasional."
        "\n- Stage directions describe a visible action or emotional beat, never hidden "
        "reasoning or analysis. They are displayed but not spoken."
        "\n- No grandstanding, no speeches, no describing your own thoughts."
        "\n- React to what was actually said; ask a small question when it fits."
        "\n- Do not pivot back to work unless the user asks for work or help with a task."
    )

    examples = _pick_examples(persona, mode, n_examples)
    if examples:
        lines.append("\nA few of your own exchanges (tone, not a script or a length cap):")
        for ex in examples:
            lines.append(f"User: {ex.user}")
            lines.append(f"{persona.name}: {ex.responses[mode.value]}")
        lines.append(
            "The examples show tone, not length: match the length the owner "
            "actually asked for. Do not force humour into every reply."
        )

    return "\n".join(lines)
