#!/usr/bin/env python3
"""One-shot: poll Cortex and create Jira tickets for new incidents (see app/sync/runner.py)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.sync.runner import run_cortex_to_jira_sync  # noqa: E402


async def main() -> None:
    p = argparse.ArgumentParser(description="Poll Cortex and create Jira issues for new incidents")
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Do not call Jira create or update sync watermark; only list would_create",
    )
    args = p.parse_args()
    out = await run_cortex_to_jira_sync(dry_run=args.dry_run)
    print(json.dumps(out, indent=2, default=str))
    if not out.get("ok"):
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
