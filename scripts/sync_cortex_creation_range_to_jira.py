#!/usr/bin/env python3
"""
Sync Cortex incidents in a creation_time calendar window to Jira (same path as poll sync).

Unlike modification_time polling, this queries by creation_time range. By default it does **not**
advance ``last_max_mod_ms:<source_id>``; use ``--update-watermark`` only if you intend to align
the scheduled poll watermark with processed incidents.

Requires: .env (see env.example). Use ``--dry-run`` first to inspect ``would_create``.

  ./Tools/run sync-creation-range --date 2026-05-14 --dry-run
  ./Tools/run sync-creation-range --start 2026-05-01 --end 2026-05-14 --timezone Asia/Taipei
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.sync.runner import run_cortex_to_jira_sync_creation_range  # noqa: E402
from app.cortex.incident_range import inclusive_creation_time_range_ms, parse_iso_date  # noqa: E402


async def _async_main(args: argparse.Namespace) -> int:
    if args.date:
        start_d = end_d = parse_iso_date(args.date)
    else:
        start_d = parse_iso_date(args.start)
        end_d = parse_iso_date(args.end)

    try:
        tz = ZoneInfo(args.timezone)
    except ZoneInfoNotFoundError:
        print(f"Unknown IANA timezone: {args.timezone}", file=sys.stderr)
        return 2

    try:
        start_ms, end_ms = inclusive_creation_time_range_ms(start_d, end_d, tz)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2

    try:
        out = await run_cortex_to_jira_sync_creation_range(
            creation_start_ms=start_ms,
            creation_end_ms=end_ms,
            dry_run=args.dry_run,
            update_watermark=args.update_watermark,
            source_id_filter=args.source_id,
        )
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2

    print(json.dumps(out, indent=2, default=str))
    if not out.get("ok"):
        return 1
    return 0


def main() -> None:
    p = argparse.ArgumentParser(
        description="Cortex→Jira: create issues for incidents in a creation_time date range."
    )
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--date", metavar="YYYY-MM-DD", help="Single calendar day (local to --timezone)")
    g.add_argument("--start", metavar="YYYY-MM-DD", help="Range start (inclusive)")
    p.add_argument(
        "--end",
        metavar="YYYY-MM-DD",
        help="Range end (inclusive). Required with --start.",
    )
    p.add_argument(
        "--timezone",
        default="UTC",
        help="IANA zone for interpreting calendar dates (default: UTC). Example: Asia/Taipei",
    )
    p.add_argument(
        "--source-id",
        metavar="ID",
        help="Limit to one Cortex tenant from config/cortex_sources.json (default: all sources)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Do not call Jira create; never advances watermark",
    )
    p.add_argument(
        "--update-watermark",
        action="store_true",
        help="After a non-dry run, advance last_max_mod_ms:<source_id> from fetched incidents",
    )
    args = p.parse_args()
    if args.start and not args.end:
        p.error("--end is required when using --start")
    if args.end and not args.start:
        p.error("--start is required when using --end")

    code = asyncio.run(_async_main(args))
    raise SystemExit(code)


if __name__ == "__main__":
    main()
