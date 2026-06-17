#!/usr/bin/env python3
"""Stellar Cyber Darktrace events report (Cases API → CSV/JSON)."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import get_stellar_settings  # noqa: E402
from app.cortex.incident_range import parse_iso_date  # noqa: E402
from app.stellar.client import StellarAPIError, StellarClient  # noqa: E402
from app.stellar.darktrace_report import fetch_darktrace_events  # noqa: E402

REPO_ROOT = ROOT
DEFAULT_OUT_DIR = REPO_ROOT / "reports"

CSV_COLUMNS = [
    "case_ticket_id",
    "case_id",
    "case_name",
    "case_status",
    "case_severity",
    "case_created_at",
    "case_modified_at",
    "tenant_name",
    "assignee_name",
    "alert_doc_id",
    "anomaly_id",
    "alert_name",
    "cef_severity",
    "event_score",
    "event_source",
    "dev_class",
    "msg_class",
    "hostip",
    "hostip_host",
    "hostname",
    "write_time",
    "darktrace_external_id",
    "darktrace_mitre_id",
    "darktrace_url",
]


def _resolve_out_dir(path: str | None) -> Path:
    if path:
        out = Path(path).expanduser()
        if not out.is_absolute():
            out = REPO_ROOT / out
    else:
        out = DEFAULT_OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    return out.resolve()


def _stamp(*, tz_name: str) -> str:
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")
    return datetime.now(tz).strftime("%Y%m%d_%H%M%S")


def _write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _write_json(path: Path, *, summary: dict, rows: list[dict]) -> None:
    payload = {"summary": summary, "events": rows}
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


async def _run(args: argparse.Namespace) -> int:
    get_stellar_settings.cache_clear()
    settings = get_stellar_settings()
    if not settings.stellar_base_url or not settings.stellar_api_key:
        print("Set STELLAR_BASE_URL and STELLAR_API_KEY in .env", file=sys.stderr)
        return 2

    since_date = parse_iso_date(args.since_date) if args.since_date else None
    until_date = parse_iso_date(args.until_date) if args.until_date else None
    out_dir = _resolve_out_dir(args.out_dir)
    stamp = _stamp(tz_name=args.timezone)
    base_name = f"stellar_darktrace_{stamp}"

    async with StellarClient(
        base_url=str(settings.stellar_base_url).rstrip("/"),
        api_key=settings.stellar_api_key,
        timeout_seconds=settings.stellar_timeout_seconds,
        verify_tls=settings.stellar_tls_verify,
        tenant_id=settings.stellar_tenant_id,
    ) as client:
        try:
            rows, summary = await fetch_darktrace_events(
                client,
                since_date=since_date,
                until_date=until_date,
                timezone_name=args.timezone,
                page_size=args.page_size,
                max_pages=args.max_pages,
                fetch_alerts_mode=args.fetch_mode,
            )
        except StellarAPIError as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1

    written: list[str] = []
    if args.format in ("csv", "both"):
        csv_path = out_dir / f"{base_name}.csv"
        _write_csv(csv_path, rows)
        written.append(str(csv_path))
    if args.format in ("json", "both"):
        json_path = out_dir / f"{base_name}.json"
        _write_json(json_path, summary=summary, rows=rows)
        written.append(str(json_path))

    print(json.dumps({"summary": summary, "output_files": written}, indent=2, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Fetch all Darktrace events from Stellar Cyber (Cases + case alerts API)."
    )
    parser.add_argument("--since-date", help="Inclusive start date YYYY-MM-DD (alert write_time or case created_at)")
    parser.add_argument("--until-date", help="Inclusive end date YYYY-MM-DD")
    parser.add_argument("--timezone", default="Asia/Taipei", help="Display timezone for timestamps (default Asia/Taipei)")
    parser.add_argument("--out-dir", help=f"Output directory (default {DEFAULT_OUT_DIR.relative_to(REPO_ROOT)})")
    parser.add_argument(
        "--format",
        choices=("csv", "json", "both"),
        default="both",
        help="Output format (default both)",
    )
    parser.add_argument(
        "--fetch-mode",
        choices=("all_cases", "name_or_alerts"),
        default="all_cases",
        help="all_cases: scan every case alerts; name_or_alerts: only case name contains darktrace",
    )
    parser.add_argument("--page-size", type=int, default=500, help="Cases API page size (max 500)")
    parser.add_argument("--max-pages", type=int, default=200, help="Max case list pages")
    args = parser.parse_args()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
