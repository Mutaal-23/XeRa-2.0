#!/usr/bin/env python3
"""Check for due reminders and roll recurring ones forward.

Intended for a cron/timer. Delivery (a nudge, a notification, a voice line) is
the frontend's job; this prints what is due. Run by hand to check.

Usage:
    cd <repo root> && server/.venv/bin/python scripts/scheduler.py
"""

from __future__ import annotations

from hera.reminders import fire_due
from hera.state import get_memory


def main() -> None:
    due = fire_due(get_memory())
    for row in due:
        print(f"DUE: {row['text']}")
    if not due:
        print("nothing due")


if __name__ == "__main__":
    main()
