"""One-shot live check for every configured lane.

Sends one tiny prompt per lane and prints model + pass/fail. Never prints a key.
Unconfigured lanes are skipped, not failed.

    .venv/bin/python scripts/verify_lanes.py            # all lanes
    .venv/bin/python scripts/verify_lanes.py hera lens  # selected lanes
"""

from __future__ import annotations

import asyncio
import sys

from hera.lanes import configured
from hera.llm import Message

PROMPT = "Reply with the single word: ok"


async def check(name: str, lane) -> tuple[str, str, str, str]:
    if not lane.base_url or not lane.model or not lane.api_key:
        return name, lane.model or "-", "skip", "not configured"
    try:
        provider = lane.build()
        reply = await asyncio.to_thread(provider.complete, [Message("user", PROMPT)])
        text = " ".join(reply.content.split())[:48] or "(empty)"
        return name, provider.model, "ok", text
    except Exception as exc:  # noqa: BLE001 - report, never raise
        return name, lane.model, "FAIL", type(exc).__name__


async def main(names: list[str]) -> int:
    lanes = configured()
    unknown = [n for n in names if n not in lanes]
    if unknown:
        print(f"unknown lanes: {', '.join(unknown)}")
        return 2

    target = names or list(lanes)
    rows = await asyncio.gather(*(check(n, lanes[n]) for n in target))
    width = max(len(r[0]) for r in rows)
    failures = 0
    for name, model, status, detail in rows:
        if status == "FAIL":
            failures += 1
        print(f"{name:<{width}}  {status:<5}  {model:<32}  {detail}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
