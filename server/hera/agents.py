"""Agent roster.

Loaded from ``config/agents.yaml``. The roster encodes name, relation, role,
privacy scope, lane and model. The adapter reads scopes from here to enforce
the privacy gate, and lanes are resolved from ``hera.lanes``.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "agents.yaml"


@dataclass(frozen=True)
class Agent:
    name: str
    relation: str
    role: str
    privacy_scope: str
    lane: str
    model: str


@lru_cache(maxsize=1)
def load() -> dict[str, Agent]:
    data = yaml.safe_load(CONFIG_PATH.read_text()) or {}
    agents: dict[str, Agent] = {}
    for key, spec in (data.get("agents") or {}).items():
        members = spec.get("members")
        if members:
            for member in members:
                name = str(member["name"]).lower()
                agents[name] = Agent(
                    name=str(member["name"]),
                    relation=str(spec.get("relation", "intern")),
                    role=str(member["role"]),
                    privacy_scope=str(spec["privacy_scope"]),
                    lane=str(member["lane"]),
                    model=str(member["model"]),
                )
        else:
            name = key.lower()
            agents[name] = Agent(
                name=str(spec["name"]),
                relation=str(spec.get("relation", "")),
                role=str(spec["role"]),
                privacy_scope=str(spec["privacy_scope"]),
                lane=str(spec["lane"]),
                model=str(spec["model"]),
            )
    return agents


def get(name: str) -> Agent:
    try:
        return load()[name.lower()]
    except KeyError:
        raise KeyError(f"unknown agent: {name}") from None
