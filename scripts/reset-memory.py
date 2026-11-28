#!/usr/bin/env python3
"""Back up and clear XeRa runtime memory without touching persona training."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from hera.reset import reset_runtime_memory


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=ROOT / "server" / "data" / "hera.db")
    parser.add_argument("--backup-dir", type=Path, default=ROOT / "server" / "data" / "reset-backups")
    parser.add_argument("--delete-images", action="store_true")
    args = parser.parse_args()
    backup = reset_runtime_memory(args.db, args.backup_dir, delete_images=args.delete_images)
    print(f"Runtime memory cleared. Backup: {backup}")


if __name__ == "__main__":
    main()
