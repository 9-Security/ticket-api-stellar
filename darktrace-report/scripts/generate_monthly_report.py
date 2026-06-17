#!/usr/bin/env python3
"""On-prem Darktrace monthly report (Word + charts + CSV)."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from darktrace_report.charts import (  # noqa: E402
    make_ai_investigation_panel,
    make_kpi_chart,
    make_model_alerts_panel,
)
from darktrace_report.client import DarktraceAPIError, DarktraceClient  # noqa: E402
from darktrace_report.docx_report import build_word_report  # noqa: E402
from darktrace_report.fetch import fetch_period_bundle  # noqa: E402
from darktrace_report.settings import get_settings  # noqa: E402
from darktrace_report.stats import build_model_alert_stats  # noqa: E402
from darktrace_report.summary import build_report_data  # noqa: E402


def parse_iso_date(s: str) -> date:
    return date.fromisoformat(s.strip())


def previous_period(start_d: date, end_d: date) -> tuple[date, date]:
    days = (end_d - start_d).days + 1
    prev_end = start_d.fromordinal(start_d.toordinal() - 1)
    prev_start = prev_end.fromordinal(prev_end.toordinal() - (days - 1))
    return prev_start, prev_end


def _resolve_out(settings) -> Path:
    out = Path(settings.report_output_dir)
    if not out.is_absolute():
        out = ROOT / out
    out.mkdir(parents=True, exist_ok=True)
    return out.resolve()


def _write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8-sig")
        return
    fields = list(rows[0].keys())
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="地端 Darktrace 月報（直連 Threat Visualizer API）")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--date", metavar="YYYY-MM-DD")
    group.add_argument("--start", metavar="YYYY-MM-DD")
    parser.add_argument("--end", metavar="YYYY-MM-DD")
    parser.add_argument("--timezone", default=None, help="預設 REPORT_TIMEZONE / Asia/Taipei")
    parser.add_argument("--no-docx", action="store_true", help="只輸出 JSON/CSV/圖表")
    args = parser.parse_args()
    if args.start and not args.end:
        parser.error("--end is required with --start")
    if args.end and not args.start:
        parser.error("--start is required with --end")

    settings = get_settings()
    if not settings.darktrace_public_token or not settings.darktrace_private_token:
        print("Set DARKTRACE_PUBLIC_TOKEN and DARKTRACE_PRIVATE_TOKEN in .env", file=sys.stderr)
        return 2

    tz_name = args.timezone or settings.report_timezone
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        print(f"Unknown timezone: {tz_name}", file=sys.stderr)
        return 2

    if args.date:
        start_d = end_d = parse_iso_date(args.date)
    else:
        start_d = parse_iso_date(args.start)
        end_d = parse_iso_date(args.end)

    out_dir = _resolve_out(settings)
    client_name = f"客戶: {settings.report_client_name}"

    try:
        with DarktraceClient(
            base_url=settings.darktrace_base_url,
            public_token=settings.darktrace_public_token,
            private_token=settings.darktrace_private_token,
            timeout_seconds=settings.darktrace_timeout_seconds,
            verify_tls=settings.darktrace_tls_verify,
        ) as client:
            print(f"Fetching Darktrace data {start_d} – {end_d} ...")
            bundle = fetch_period_bundle(client, start_d=start_d, end_d=end_d, timezone_name=tz_name)
            prev_start, prev_end = previous_period(start_d, end_d)
            prev_bundle = fetch_period_bundle(
                client, start_d=prev_start, end_d=prev_end, timezone_name=tz_name
            )
    except DarktraceAPIError as exc:
        print(f"API error: {exc}", file=sys.stderr)
        if exc.body:
            print(exc.body, file=sys.stderr)
        return 1

    prev_model = len(prev_bundle.get("model_breaches") or [])
    prev_ai = len(prev_bundle.get("ai_incidents") or [])
    data = build_report_data(
        bundle,
        client_name=client_name,
        start_d=start_d,
        end_d=end_d,
        prev_model_total=prev_model,
        prev_ai_total=prev_ai,
    )

    stamp = data["period_short"]
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in settings.report_client_name)[:32]
    json_path = out_dir / f"darktrace_raw_{stamp}_{safe}.json"
    json_path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False, default=str), encoding="utf-8")

    model_rows = (data.get("model_alerts_stats") or {}).get("rows") or []
    _write_csv(out_dir / f"darktrace_model_breaches_{stamp}_{safe}.csv", model_rows)

    chart_kpi = out_dir / "chart_kpi.png"
    chart_model = out_dir / "chart_model_alerts.png"
    chart_ai = out_dir / "chart_ai_investigation.png"

    make_kpi_chart(data["kpi"], chart_kpi)
    make_model_alerts_panel(data["model_alerts_stats"], chart_model)
    make_ai_investigation_panel(data["ai_incident_stats"], data["investigation_stats"], chart_ai)

    print(
        f"Model Alerts: {data['model_alerts_stats']['total']} | "
        f"AI Incidents: {data['ai_incident_stats']['total']} | "
        f"Investigations: {data['investigation_stats']['total']}"
    )

    if not args.no_docx:
        docx_path = out_dir / f"Darktrace_Monthly_Report_{stamp}_{safe}.docx"
        build_word_report(
            data,
            kpi_chart=chart_kpi,
            model_panel_chart=chart_model,
            ai_panel_chart=chart_ai,
            out_path=docx_path,
        )
        print(f"WROTE {docx_path}")

    print(f"Output directory: {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
