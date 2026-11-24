"""Tools and the permission gate.

Every tool declares its permissions (read/change/network/execute), whether it
needs approval, and whether it is reversible. The gate enforces the declaration
before the tool runs — this is D-014 in code, not convention.

The registry is separate from the built-ins: ``register_builtin`` wires the
real tools, while tests register fakes under their own names.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from hera.memory import MemoryStore
from hera.settings import settings

PERMISSIONS = ("read", "change", "network", "execute")


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    permissions: frozenset[str]
    requires_approval: bool
    reversible: bool = True
    run: Callable[..., Awaitable[dict]] | None = None

    def public(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "permissions": sorted(self.permissions),
            "requires_approval": self.requires_approval,
            "reversible": self.reversible,
        }


_REGISTRY: dict[str, Tool] = {}


def register(tool: Tool) -> None:
    _REGISTRY[tool.name] = tool


def get(name: str) -> Tool:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError(f"unknown tool: {name}") from None


def all_tools() -> list[Tool]:
    return list(_REGISTRY.values())


def _subject(args: dict) -> str:
    try:
        return json.dumps(args, sort_keys=True)[:200]
    except (TypeError, ValueError):
        return str(args)[:200]


async def run_tool(
    name: str,
    args: dict,
    memory: MemoryStore,
    *,
    approval_id: int | None = None,
) -> dict:
    """Enforce a tool's declaration, then run it.

    Returns ``{"status": "ok", …}`` on execution, ``{"status": "pending",
    "approval_id": …}`` when approval is required and not yet granted, or
    ``{"status": "denied"|"expired", …}`` when a resolution blocks it.
    """
    tool = get(name)

    if tool.requires_approval:
        if approval_id is None:
            aid = memory.approval_request(
                tool.name, _subject(args), ttl_seconds=settings.approval_ttl_seconds
            )
            return {"status": "pending", "approval_id": aid, "tool": tool.name}

        status = memory.approval_status(approval_id)
        if status is None:
            return {
                "status": "pending",
                "approval_id": approval_id,
                "tool": tool.name,
                "detail": "unknown approval",
            }
        if status != "approved":
            return {"status": status, "approval_id": approval_id, "tool": tool.name}

    if tool.run is None:
        raise RuntimeError(f"tool {tool.name} has no run function")

    result = await tool.run(args)
    memory.audit_append("tool", f"{tool.name}.run", _subject(args))
    return {"status": "ok", "tool": tool.name, **result}


def register_builtin() -> None:
    """Register the built-in tools. Safe to call repeatedly."""
    from hera.camera import capture_frame
    from hera.images import generate
    from hera.media import save_bytes
    from hera.perception import read_screen

    async def screen_read(args: dict) -> dict:
        text = await asyncio.to_thread(read_screen, args.get("region"))
        return {"text": text}

    async def camera_capture(args: dict) -> dict:
        png = await asyncio.to_thread(capture_frame, args.get("device"))
        path = save_bytes(png, "captures", "png")
        return {"path": path, "bytes": len(png)}

    async def image_generate(args: dict) -> dict:
        prompt = str(args.get("prompt", "")).strip()
        if not prompt:
            raise ValueError("prompt is required")
        png = await asyncio.to_thread(generate, prompt)
        path = save_bytes(png, "images", "png")
        return {"path": path, "bytes": len(png)}

    register(Tool(
        "screen.read",
        "Read the screen as text (local OCR).",
        frozenset({"read"}),
        requires_approval=False,
        run=screen_read,
    ))
    register(Tool(
        "camera.capture",
        "Capture one frame from the camera.",
        frozenset({"read"}),
        requires_approval=True,
        run=camera_capture,
    ))
    register(Tool(
        "image.generate",
        "Generate an image from a prompt (network).",
        frozenset({"network", "change"}),
        requires_approval=True,
        run=image_generate,
    ))
