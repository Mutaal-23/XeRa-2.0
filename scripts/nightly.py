#!/usr/bin/env python3
"""Run nightly memory extraction.

Mines durable facts from the journal into the fact table, behind a cursor, so
it is safe to run repeatedly (idempotent). Intended for a cron/timer; run by
hand for a quick check.

Usage:
    cd <repo root> && server/.venv/bin/python scripts/nightly.py
"""

from __future__ import annotations

from hera.lanes import build
from hera.nightly import extract_facts
from hera.state import get_memory


def main() -> None:
    memory = get_memory()
    provider = build("hera-brain")
    result = extract_facts(memory, provider)
    print(
        f"scanned={result.scanned} written={result.written} cursor={result.cursor}"
    )


if __name__ == "__main__":
    main()
