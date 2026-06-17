#!/usr/bin/env python3
"""Cortex→Jira automation: one shot (default) or interval polling until SIGINT/SIGTERM."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.automation.service import run_automation_service  # noqa: E402
from app.config import get_settings  # noqa: E402


def _resolve_interval_seconds(cli_interval: int | None) -> int | None:
    """CLI --interval wins; else SYNC_AUTOMATION_INTERVAL_SECONDS from .env; else one-shot."""
    if cli_interval is not None:
        return cli_interval
    get_settings.cache_clear()
    settings = get_settings()
    if settings.sync_automation_interval_seconds is not None:
        return int(settings.sync_automation_interval_seconds)
    return None


def main() -> None:
    get_settings.cache_clear()
    settings = get_settings()
    min_sec = int(settings.sync_automation_min_interval_seconds)

    p = argparse.ArgumentParser(
        description="Poll Cortex and create Jira issues for new incidents. "
        "Without a polling interval, runs a single cycle (same as poll_cortex_to_jira). "
        "Interval: --interval SEC, or SYNC_AUTOMATION_INTERVAL_SECONDS in .env."
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Do not create Jira issues or advance modification watermark",
    )
    p.add_argument(
        "--interval",
        type=int,
        default=None,
        metavar="SEC",
        help=(
            f"Seconds between cycles (minimum {min_sec}, from SYNC_AUTOMATION_MIN_INTERVAL_SECONDS). "
            "Omit for one-shot unless SYNC_AUTOMATION_INTERVAL_SECONDS is set in .env."
        ),
    )
    args = p.parse_args()
    interval = _resolve_interval_seconds(args.interval)
    if interval is not None and interval < min_sec:
        p.error(
            f"--interval must be at least {min_sec} seconds "
            f"(SYNC_AUTOMATION_MIN_INTERVAL_SECONDS)"
        )
    code = asyncio.run(run_automation_service(interval_seconds=interval, dry_run=args.dry_run))
    raise SystemExit(code)


if __name__ == "__main__":
    main()
