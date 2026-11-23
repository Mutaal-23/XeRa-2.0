"""Lightweight mode and reasoning classification.

Deterministic and free: no model call on the hot path. The caller can always
override with an explicit ``mode`` or ``reasoning_effort``.
"""

from __future__ import annotations

from hera.persona import Mode

_GENTLE = [
    "tired", "exhausted", "rough day", "hard day", "bad day", "sad", "depressed",
    "anxious", "overwhelmed", "stressed", "barely slept", "didn't sleep",
    "cant sleep", "can't sleep", "feeling down", "feeling low", "not in the mood",
    "no motivation", "falling behind", "not good enough", "i failed", "im sad",
    "i'm sad", "down today", "i feel like i'm falling", "exhausted",
]

_WORK = [
    "code", "bug", "error", "exception", "function", "class", "python", "javascript",
    "typescript", "react", "api", "database", "sql", "deploy", "debug", "refactor",
    "test", "tests", "build", "commit", "review", "architecture", "performance",
    "stack trace", "stacktrace", "terminal", "compile", "dependency", "server",
    "endpoint", "git", "docker", "documentation", "docs", "explain this code",
    "fix this", "write a function", "pull request",
]

_COMPLEX = [
    "explain why", "why does", "how does", "architecture", "step by step",
    "step-by-step", "analyze", "analyse", "compare", "evaluate", "design a",
    "deep dive", "reason through", "think through", "optimize", "optimise",
    "trade-off", "trade off", "pros and cons", "prove", "proof", "algorithm",
    "from first principles", "multi-step", "complex", "difficult problem",
]


def _contains_any(text: str, terms: list[str]) -> bool:
    low = text.lower()
    return any(term in low for term in terms)


def detect_mode(text: str) -> Mode:
    """Emotional state wins over task type: a down user gets gentleness first."""
    if _contains_any(text, _GENTLE):
        return Mode.GENTLE
    if _contains_any(text, _WORK):
        return Mode.WORK
    return Mode.NORMAL


def detect_reasoning(text: str) -> str:
    return "high" if _contains_any(text, _COMPLEX) else "low"
