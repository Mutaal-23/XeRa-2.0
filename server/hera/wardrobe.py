"""Wardrobe: each agent chooses what to wear.

Rules:
- Night (22:00–07:00) → casual.
- Day default → Hera's navy blue dress, Xeno's suit.
- Roughly one day in seven Hera picks a special outfit, chosen deterministically
  from the date so it never flickers within a day.
- An explicit request from the owner ("wear the red dress") overrides the rest
  of that day.

The UI never decides; it renders whatever the service reports.
"""

from __future__ import annotations

import random
import re
from datetime import datetime

from hera.clock import now as owner_now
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

XENO_OUTFITS: dict[str, tuple[str, str]] = {
    "casual": ("black hoodie", "/models/xeno/black-hoodie.vrm"),
    "suited": ("black suit", "/models/xeno/suited.vrm"),
}

WARDROBES: dict[str, dict[str, tuple[str, str]]] = {"hera": OUTFITS, "xeno": XENO_OUTFITS}
DEFAULTS: dict[str, str] = {"hera": DAY_DEFAULT, "xeno": "suited"}
SPECIALS: dict[str, tuple[str, ...]] = {"hera": SPECIAL, "xeno": ()}

_VERB = re.compile(
    r"\b(wear|wearing|put on|change into|switch to|dress in|get dressed|try on)\b"
)


def is_night(now: datetime) -> bool:
    return now.hour >= NIGHT_START or now.hour < NIGHT_END


def _wardrobe(agent: str) -> dict[str, tuple[str, str]]:
    return WARDROBES.get(agent, OUTFITS)


def _default(agent: str) -> str:
    return DEFAULTS.get(agent, DAY_DEFAULT)


def _key(name: str, agent: str) -> str:
    """Meta key. Hera keeps the original unprefixed names."""
    return name if agent == "hera" else f"{agent}_{name}"


def label(key: str, agent: str = "hera") -> str:
    return _wardrobe(agent).get(key, _wardrobe(agent)[_default(agent)])[0]


def url(key: str, agent: str = "hera") -> str:
    return _wardrobe(agent).get(key, _wardrobe(agent)[_default(agent)])[1]


def pick_day(now: datetime, agent: str = "hera") -> str:
    """Deterministic per date: stable all day, sometimes special."""
    specials = SPECIALS.get(agent, ())
    rng = random.Random(f"{agent}:{now.date().isoformat()}")
    if specials and rng.random() < SPECIAL_CHANCE:
        return rng.choice(specials)
    return _default(agent)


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
    if "suit" in said:
        return "suited"
    return None


def resolve(memory: MemoryStore, now: datetime | None = None, agent: str = "hera") -> str:
    """The outfit the agent is wearing right now."""
    now = now or owner_now()
    today = now.date().isoformat()
    wardrobe = _wardrobe(agent)

    override = memory.meta_get(_key("outfit_override", agent))
    if override in wardrobe and memory.meta_get(_key("outfit_override_date", agent)) == today:
        return override

    day = memory.meta_get(_key("outfit_day", agent))
    if memory.meta_get(_key("outfit_date", agent)) != today or day not in wardrobe:
        day = pick_day(now, agent)
        memory.meta_set(_key("outfit_day", agent), day)
        memory.meta_set(_key("outfit_date", agent), today)

    return "casual" if is_night(now) else day


def set_override(memory: MemoryStore, key: str, agent: str = "hera", now: datetime | None = None) -> bool:
    """Set an explicit outfit for today. Returns False for an invalid key."""
    now = now or owner_now()
    if key not in _wardrobe(agent):
        return False
    memory.meta_set(_key("outfit_override", agent), key)
    memory.meta_set(_key("outfit_override_date", agent), now.date().isoformat())
    return True


def sync(
    memory: MemoryStore,
    now: datetime | None = None,
    text: str | None = None,
    agent: str = "hera",
) -> tuple[str, bool]:
    """Apply any request, resolve, and say whether the outfit changed."""
    now = now or owner_now()
    requested = detect_request(text)
    if requested and requested in _wardrobe(agent):
        memory.meta_set(_key("outfit_override", agent), requested)
        memory.meta_set(_key("outfit_override_date", agent), now.date().isoformat())

    key = resolve(memory, now, agent)
    changed = memory.meta_get(_key("outfit_effective", agent)) != key
    if changed:
        memory.meta_set(_key("outfit_effective", agent), key)
    return key, changed


def payload(key: str, now: datetime | None = None, agent: str = "hera") -> dict:
    now = now or owner_now()
    return {
        "agent": agent,
        "outfit": key,
        "label": label(key, agent),
        "url": url(key, agent),
        "night": is_night(now),
    }
