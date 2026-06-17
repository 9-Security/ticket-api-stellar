#!/usr/bin/env python3
"""
Fetch Cortex XDR incidents within a calendar day or date range (by incident creation_time).

Requires: .env in repo root or CORTEX_* environment variables (see env.example).

  One-shot (auto venv on first run):

    /opt/ticket-api/fetch_incidents_range --date 2026-05-14

    /opt/ticket-api/fetch_incidents_range --start 2026-05-01 --end 2026-05-14 -o incidents.json

  Optional reset: bash Tools/setup_env.sh

  Same logic as HTTP POST /v1/cortex/incidents/by-date-range (see serve_api).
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

from app.config import get_settings  # noqa: E402
from app.cortex.client import CortexAPIError, CortexClient  # noqa: E402
from app.cortex.sources import get_source_by_id, load_cortex_sources  # noqa: E402
from app.cortex.incident_range import (  # noqa: E402
    fetch_incidents_creation_time_range,
    inclusive_creation_time_range_ms,
    incident_range_response,
    parse_iso_date,
)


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

    get_settings.cache_clear()
    settings = get_settings()
    sources = load_cortex_sources(settings, ROOT)
    if args.source_id:
        src = get_source_by_id(sources, args.source_id)
        if src is None:
            known = ", ".join(sorted(s.source_id for s in sources))
            print(f"Unknown --source-id {args.source_id!r}. Configured: {known}", file=sys.stderr)
            return 2
    else:
        src = sources[0]
    client = CortexClient(src, timeout_seconds=src.effective_timeout_seconds(settings))

    try:
        incidents = await fetch_incidents_creation_time_range(
            client,
            start_ms=start_ms,
            end_ms=end_ms,
            page_size=args.page_size,
        )
    except CortexAPIError as e:
        err = {"error": str(e), "http_status": e.status_code, "body": e.body}
        print(json.dumps(err, indent=2, default=str), file=sys.stderr)
        return 1

    payload = incident_range_response(
        timezone_name=args.timezone,
        start_d=start_d,
        end_d=end_d,
        start_ms=start_ms,
        end_ms=end_ms,
        incidents=incidents,
    )

    text = json.dumps(payload, indent=2, default=str)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"Wrote {len(incidents)} incidents to {args.output}", file=sys.stderr)
    else:
        print(text)
    return 0


def main() -> None:
    p = argparse.ArgumentParser(
        description="Fetch Cortex XDR incidents for a date or inclusive date range (creation_time)."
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
    p.add_argument("--page-size", type=int, default=100, help="Cortex search window size per request")
    p.add_argument(
        "--source-id",
        metavar="ID",
        help="Cortex tenant id from config/cortex_sources.json (default: first source)",
    )
    p.add_argument("-o", "--output", metavar="FILE", help="Write JSON to file instead of stdout")

    args = p.parse_args()
    if args.start and not args.end:
        p.error("--end is required when using --start")
    if args.end and not args.start:
        p.error("--start is required when using --end")

    code = asyncio.run(_async_main(args))
    raise SystemExit(code)


if __name__ == "__main__":
    main()
