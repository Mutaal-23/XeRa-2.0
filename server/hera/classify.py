"""Lightweight mode and reasoning classification.

Deterministic and free: no model call on the hot path. The caller can always
override with an explicit ``mode`` or ``reasoning_effort``.
"""

from __future__ import annotations

import re

from hera.persona import Mode

_GENTLE = [
    "tired", "exhausted", "rough day", "hard day", "bad day", "sad", "depressed",
    "anxious", "overwhelmed", "stressed", "barely slept", "didn't sleep",
    "cant sleep", "can't sleep", "feeling down", "feeling low", "not in the mood",
    "no motivation", "falling behind", "not good enough", "i failed", "im sad",
    "i'm sad", "down today", "i feel like i'm falling", "exhausted",
]

_WORK = [
    "bug", "debug", "stack trace", "stacktrace", "compile error", "compilation error",
    "build failed", "build is failing", "runtime error", "exception", "fix this", "fix my",
    "fix the", "refactor", "pull request", "code review", "review this code", "review my code",
    "write a function", "implement this", "deploy", "git commit", "commit this",
    "database schema", "sql query", "api endpoint", "unit test", "integration test",
    "code not working", "code won't", "code doesn't", "code doesnt",
]

_TOOL_HINTS = [
    "wear ", "put on", "change into", "switch to", "pose with", "pose for",
    "strike a pose", "can you pose", "do a wave", "wave for", "wave please",
    "can you wave", "smile for", "smile please", "can you smile",
    "change your expression", "show emotion", "selfie", "pic of yourself",
    "picture of yourself", "photo of yourself", "pic of u", "picture of u",
    "photo of u", "image of u", "how would you look", "how'd you look",
    "what would you look like",
    "generate an image", "generate a picture", "draw ", "take a picture",
    "take a selfie", "screenshot", "read my screen", "look at my screen", "open camera",
    "edit the code", "change the code", "run the tests", "list files",
    "search the web", "search internet", "look up", "browse", "fetch ",
    "read this link", "open this url", "latest news", "latest version",
    "current price", "weather", "who won", "http://", "https://",
    "workspace", "launch my", "open my workspace",
    "gimme", "give me a", "make me a", "do everything", "set up", "automate",
    "install", "download", "render", "clip", "video", "edit the video",
    "opencode", "delegate", "hand this to", "coding agent", "refactor the repo",
    "implement across", "multiple files", "whole feature",
    "browser", "my tabs", "open tabs", "tab open", "in chrome", "my chrome",
    "my device", "my desktop", "click on", "click the button", "type into",
    "fill in the form", "open a tab", "new tab",
    "not hearing", "can't hear", "cant hear", "voice service", "piper service",
    "server status", "check status", "audio engine",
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


def requested_selfie_outfit(text: str) -> str | None:
    """Return an explicit selfie outfit, empty for current outfit, or None."""
    low = text.lower()
    if not any(
        phrase in low
        for phrase in (
            "selfie", "pic of u", "picture of u", "photo of u", "image of u",
            "pic of urself", "picture of urself", "photo of urself", "image of urself",
            "pic of yourself", "picture of yourself", "photo of yourself", "image of yourself",
        )
    ):
        return None
    for pattern in (
        r"\bwearing\s+(.+?)(?:\s+(?:lol|please|can|could|would|and)\b|[.!?]|$)",
        r"\bin\s+(.+?)(?:\s+(?:can|could|would|please|and|lol)\b|[.!?]|$)",
    ):
        match = re.search(pattern, low, re.IGNORECASE)
        if match:
            outfit = re.sub(r"\s+", " ", match.group(1)).strip()[:120]
            if outfit not in {"it", "that", "this", "them"}:
                return outfit
    return ""


def needs_tool_context(text: str) -> bool:
    """Whether a conversational turn should see the tool registry."""
    return requested_selfie_outfit(text) is not None or _contains_any(text, _TOOL_HINTS)


_ACTION_STARTS = (
    "do", "make", "build", "create", "set up", "setup", "start", "get", "give",
    "gimme", "find", "open", "send", "install", "download", "render", "edit",
    "fix", "try", "run", "launch", "generate", "write", "search", "check",
    "show", "help", "use", "book", "order", "apply", "wire", "add", "clean",
)
_ACTION_PHRASES = (
    "i want you to", "i wan u to", "i want u to", "can you", "could you",
    "would you", "will you", "please ", "go ahead", "do it", "do everything",
    "help me", "for me", "on my", "in my", "with my",
)


def wants_action(text: str) -> bool:
    """Whether the owner is asking Hera to *do* something, not discuss it.

    Deliberately narrow: an imperative first word or an explicit request
    phrase. It drives one tool-first retry, so a false positive costs a single
    extra generation and nothing else.
    """
    low = " ".join(text.lower().split())
    if not low:
        return False
    first = low.split(" ", 1)[0].strip(",.!?")
    if first in _ACTION_STARTS:
        return True
    return any(phrase in low for phrase in _ACTION_PHRASES)


_URL = re.compile(r"https?://[^\s<>\"'`]+")
_OPEN_HINTS = (
    "open", "go to", "goto", "visit", "load", "navigate", "pull up", "bring up",
)


_VAGUE_ACTION = (
    "everything", "do it all", "all of it", "handle it", "just do",
    "figure it out", "take care of", "make it happen", "go wild", "surprise me",
)


_CHANGE_WORDS = (
    "fix", "add", "implement", "refactor", "write", "create", "update",
    "change", "remove", "rename", "migrate", "optimi", "test", "build",
)


def opencode_mode_for(text: str) -> str:
    """``build`` when the task asks for a change, otherwise read-only ``plan``."""
    low = text.lower()
    return "build" if any(word in low for word in _CHANGE_WORDS) else "plan"


def needs_capability_scan(text: str) -> bool:
    """A vague "just do it" request, where she must check before promising.

    Such a message names no tool and no target, so the honest first step is to
    read her real capability state instead of guessing or refusing.
    """
    low = " ".join(text.lower().split())
    if not wants_action(text):
        return False
    if "http://" in low or "https://" in low:
        return False
    return _contains_any(low, _VAGUE_ACTION)


_PROGRESS_PHRASES = (
    "update", "status", "how far", "progress", "what's new", "whats new",
    "done yet", "where are we", "how's it going", "hows it going",
    "what happened", "any news", "good news",
)


def needs_progress_check(text: str) -> bool:
    """A question about work already promised: answer it from the task record."""
    low = " ".join(text.lower().split())
    return any(phrase in low for phrase in _PROGRESS_PHRASES)


def requested_browser_open(text: str) -> str | None:
    """Return an explicit URL the owner asked to open, if any.

    Only an explicit http(s) URL counts: guessing a destination from a site
    name would put the wrong page in the owner's browser.
    """
    match = _URL.search(text)
    if match is None:
        return None
    low = text.lower()
    if not any(hint in low for hint in _OPEN_HINTS):
        return None
    return match.group(0).rstrip(".,);:")
