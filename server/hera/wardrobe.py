"""Wardrobe: Hera chooses what to wear.

Rules:
- Night (22:00–07:00) → casual.
- Day default → the navy blue dress.
- Roughly one day in seven she picks a special outfit, chosen deterministically
  from the date so it never flickers within a day.
- An explicit request from the owner ("wear the red dress") overrides the rest
  of that day.

The UI never decides; it renders whatever the service reports.
"""

from __future__ import annotations

import random
import re
from datetime import datetime

from hera.memory import MemoryStore

NIGHT_START = 22
NIGHT_END = 7
DAY_DEFAULT = "blue-dress"
SPECIAL = ("red-dress", "formal-pink", "white-shirt")
SPECIAL_CHANCE = 0.14  # about one day in seven

OUTFITS: dict[str, tuple[str, str]] = {
    "casual": ("casual hoodie", "/models/hera/casual.vrm"),
    "blue-dress": ("navy blue dress", "/models/hera/blue-dress.vrm"),
    "red-dress": ("red dress", "/models/hera/red-dress.vrm"),
    "formal-pink": ("formal pink dress", "/models/hera/formal-pink.vrm"),
    "white-shirt": ("white shirt and patterned skirt", "/models/hera/white-shirt.vrm"),
}

_VERB = re.compile(
    r"\b(wear|wearing|put on|change into|switch to|dress in|get dressed|try on)\b"
)


def is_night(now: datetime) -> bool:
    return now.hour >= NIGHT_START or now.hour < NIGHT_END


def label(key: str) -> str:
    return OUTFITS.get(key, OUTFITS[DAY_DEFAULT])[0]


def url(key: str) -> str:
    return OUTFITS.get(key, OUTFITS[DAY_DEFAULT])[1]


def pick_day(now: datetime) -> str:
    """Deterministic per date: stable all day, sometimes special."""
    rng = random.Random(now.date().isoformat())
    if rng.random() < SPECIAL_CHANCE:
        return rng.choice(SPECIAL)
    return DAY_DEFAULT


def detect_request(text: str | None) -> str | None:
    """An explicit outfit request in the owner's message, or None."""
    if not text or not _VERB.search(text.lower()):
        return None
    said = text.lower()
    if "red" in said and "dress" in said:
        return "red-dress"
    if "pink" in said or "formal" in said:
        return "formal-pink"
    if "white" in said or "skirt" in said:
        return "white-shirt"
    if "blue" in said:
        return "blue-dress"
    if "casual" in said or "hoodie" in said or "comfortable" in said:
        return "casual"
    return None


def resolve(memory: MemoryStore, now: datetime | None = None) -> str:
    """The outfit she is wearing right now."""
    now = now or datetime.now()
    today = now.date().isoformat()

    override = memory.meta_get("outfit_override")
    if override in OUTFITS and memory.meta_get("outfit_override_date") == today:
        return override

    day = memory.meta_get("outfit_day")
    if memory.meta_get("outfit_date") != today or day not in OUTFITS:
        day = pick_day(now)
        memory.meta_set("outfit_day", day)
        memory.meta_set("outfit_date", today)

    return "casual" if is_night(now) else day


def sync(
    memory: MemoryStore, now: datetime | None = None, text: str | None = None
) -> tuple[str, bool]:
    """Apply any request, resolve, and say whether the outfit changed."""
    now = now or datetime.now()
    requested = detect_request(text)
    if requested:
        memory.meta_set("outfit_override", requested)
        memory.meta_set("outfit_override_date", now.date().isoformat())

    key = resolve(memory, now)
    changed = memory.meta_get("outfit_effective") != key
    if changed:
        memory.meta_set("outfit_effective", key)
    return key, changed


def payload(key: str, now: datetime | None = None) -> dict:
    now = now or datetime.now()
    return {"outfit": key, "label": label(key), "url": url(key), "night": is_night(now)}
