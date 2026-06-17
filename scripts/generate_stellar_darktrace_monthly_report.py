#!/usr/bin/env python3
"""Stellar Cyber Darktrace monthly Word report (Cortex monthly report layout)."""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import get_stellar_settings  # noqa: E402
from app.cortex.incident_range import parse_iso_date, previous_period_dates  # noqa: E402
from app.jira.client import JiraClient  # noqa: E402
from app.report.monthly_docx import build_monthly_report, make_kpi_chart, setup_cjk_font  # noqa: E402
from app.report.stellar_darktrace_charts import make_model_alerts_stats_panel  # noqa: E402
from app.report.stellar_darktrace_summary import (  # noqa: E402
    build_mitre_summary_from_darktrace_rows,
    overall_risk_level,
    process_darktrace_report_data,
)
from app.stellar.client import StellarAPIError, StellarClient  # noqa: E402
from app.stellar.darktrace_report import fetch_darktrace_events  # noqa: E402

REPO_ROOT = ROOT
DEFAULT_OUT_DIR = REPO_ROOT / "reports"


def _resolve_out_dir(path: str | None) -> Path:
    if path:
        out = Path(path).expanduser()
        if not out.is_absolute():
            out = REPO_ROOT / out
    else:
        out = DEFAULT_OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    return out.resolve()


async def _fetch_mttr(
    *,
    project_key: str,
    start_d: date,
    end_d: date,
) -> str:
    settings = get_stellar_settings()
    if not settings.stellar_base_url:
        return "N/A"
    from app.config import get_jira_settings

    j = get_jira_settings()
    if not j.jira_base_url:
        return "N/A"
    try:
        client = JiraClient(j)
        jql = (
            f"project = {project_key} AND created >= '{start_d}' AND created <= '{end_d}' "
            "AND resolutiondate IS NOT EMPTY"
        )
        issues = await client.search_issues(jql, fields=["created", "resolutiondate"])
    except Exception as exc:
        print(f"Warning: Jira MTTR fetch failed: {exc}", file=sys.stderr)
        return "N/A"

    total_minutes = 0.0
    count = 0
    for issue in issues:
        fields = issue.get("fields", {})
        created_str = fields.get("created")
        resolved_str = fields.get("resolutiondate")
        if not created_str or not resolved_str:
            continue
        try:
            t_c = datetime.fromisoformat(str(created_str).replace("+0000", "+00:00"))
            t_r = datetime.fromisoformat(str(resolved_str).replace("+0000", "+00:00"))
            diff = (t_r - t_c).total_seconds() / 60.0
            if diff >= 0:
                total_minutes += diff
                count += 1
        except Exception:
            pass
    if count > 0:
        return f"{total_minutes / count:.1f}"
    return "N/A"


async def _async_main(args: argparse.Namespace) -> int:
    if args.date:
        start_d = end_d = parse_iso_date(args.date)
    else:
        start_d = parse_iso_date(args.start)
        end_d = parse_iso_date(args.end)

    try:
        ZoneInfo(args.timezone)
    except ZoneInfoNotFoundError:
        print(f"Unknown IANA timezone: {args.timezone}", file=sys.stderr)
        return 2

    get_stellar_settings.cache_clear()
    settings = get_stellar_settings()
    if not settings.stellar_base_url or not settings.stellar_api_key:
        print("Set STELLAR_BASE_URL and STELLAR_API_KEY in .env", file=sys.stderr)
        return 2

    base = str(settings.stellar_base_url).rstrip("/")
    async with StellarClient(
        base_url=base,
        api_key=settings.stellar_api_key,
        timeout_seconds=settings.stellar_timeout_seconds,
        verify_tls=settings.stellar_tls_verify,
        tenant_id=settings.stellar_tenant_id,
    ) as client:
        print(f"Fetching Darktrace events from {start_d} to {end_d}...")
        try:
            rows, summary = await fetch_darktrace_events(
                client,
                since_date=start_d,
                until_date=end_d,
                timezone_name=args.timezone,
                page_size=args.page_size,
                max_pages=args.max_pages,
                fetch_alerts_mode="all_cases",
            )
        except StellarAPIError as exc:
            print(f"FAIL: {exc}", file=sys.stderr)
            return 1

    print(
        f"Fetched {summary.get('darktrace_event_count', len(rows))} Darktrace alerts "
        f"from {summary.get('cases_scanned', '?')} cases."
    )

    tenant_label = settings.stellar_default_customer_code or settings.stellar_tenant_id or "Stellar Tenant"
    if rows:
        tn = str(rows[0].get("tenant_name") or "").strip()
        if tn:
            tenant_label = tn

    prev_alerts: int | str = "N/A"
    prev_cases: int | str = "N/A"
    prev_overall_risk: str | None = None
    prev_start, prev_end = previous_period_dates(start_d, end_d)
    print(f"Fetching prior period {prev_start} – {prev_end} for MoM...")
    async with StellarClient(
        base_url=base,
        api_key=settings.stellar_api_key,
        timeout_seconds=settings.stellar_timeout_seconds,
        verify_tls=settings.stellar_tls_verify,
        tenant_id=settings.stellar_tenant_id,
    ) as client:
        try:
            prev_rows, prev_summary = await fetch_darktrace_events(
                client,
                since_date=prev_start,
                until_date=prev_end,
                timezone_name=args.timezone,
                page_size=args.page_size,
                max_pages=args.max_pages,
                fetch_alerts_mode="all_cases",
            )
            prev_alerts = len(prev_rows)
            prev_case_ids = {str(r.get("case_id") or "") for r in prev_rows if r.get("case_id")}
            prev_cases = len(prev_case_ids)
            prev_critical = 0
            seen_critical: set[str] = set()
            for r in prev_rows:
                cid = str(r.get("case_id") or "")
                if not cid or cid in seen_critical:
                    continue
                seen_critical.add(cid)
                if str(r.get("case_severity") or "").strip().lower() == "critical":
                    prev_critical += 1
            prev_overall_risk = overall_risk_level(prev_rows, critical_cases=prev_critical)
            print(
                f"  Prior period: alerts={prev_alerts}, cases={prev_cases}, "
                f"overall risk={prev_overall_risk}"
            )
        except StellarAPIError as exc:
            print(f"Warning: prior period fetch failed: {exc}", file=sys.stderr)

    mttr_str = await _fetch_mttr(
        project_key=settings.stellar_jira_project_key,
        start_d=start_d,
        end_d=end_d,
    )
    if mttr_str != "N/A":
        print(f"Calculated MTTR from Jira {settings.stellar_jira_project_key}: {mttr_str} min")

    mitre_summary = build_mitre_summary_from_darktrace_rows(rows)
    data = process_darktrace_report_data(
        rows,
        start_d,
        end_d,
        tenant_label=f"客戶: {tenant_label}",
        mttr_val=mttr_str,
        prev_alerts=prev_alerts,
        prev_cases=prev_cases,
        prev_overall_risk=prev_overall_risk,
        mitre_summary=mitre_summary,
    )

    out_dir = _resolve_out_dir(args.output_dir)
    chart_kpi = out_dir / "chart_kpi_darktrace.png"
    chart_model_alerts = out_dir / "chart_model_alerts_darktrace.png"

    print("Generating Word report...")
    setup_cjk_font()
    make_kpi_chart(data["kpi"], chart_kpi)
    stats = data.get("model_alerts_stats") or {}
    if stats:
        make_model_alerts_stats_panel(stats, chart_model_alerts)
        data["model_alerts_panel_chart"] = chart_model_alerts
        cats = stats.get("categories") or {}
        print(
            f"  Model Alerts stats: total={stats.get('total', 0)} "
            f"Critical={cats.get('Critical', 0)} "
            f"Suspicious={cats.get('Suspicious', 0)} "
            f"Informational={cats.get('Informational', 0)}"
        )

    safe_tenant = "".join(c if c.isalnum() or c in "-_" else "_" for c in tenant_label)[:32]
    out_docx = out_dir / f"Darktrace_Monthly_Report_{data['period_short']}_{safe_tenant}.docx"
    logo_path = Path(args.logo).expanduser() if args.logo else None
    if logo_path and not logo_path.is_absolute():
        logo_path = REPO_ROOT / logo_path

    build_monthly_report(data, chart_kpi, None, out_docx, logo_path=logo_path, repo_root=REPO_ROOT)
    size_kb = out_docx.stat().st_size / 1024.0 if out_docx.is_file() else 0.0
    print(f"WROTE {out_docx} ({size_kb:.1f} KiB)")
    print(f"Report output directory: {out_dir}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="產生 Stellar Darktrace 月報 Word（版型同 Cortex 月報）")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--date", metavar="YYYY-MM-DD", help="單一日期（依 --timezone）")
    group.add_argument("--start", metavar="YYYY-MM-DD", help="區間開始日期")
    parser.add_argument("--end", metavar="YYYY-MM-DD", help="區間結束日期（搭配 --start）")
    parser.add_argument("--timezone", default="Asia/Taipei", help="時區（預設 Asia/Taipei）")
    parser.add_argument(
        "--output-dir",
        metavar="DIR",
        default=None,
        help=f"輸出目錄（預設 {DEFAULT_OUT_DIR.relative_to(REPO_ROOT)}）",
    )
    parser.add_argument("--logo", metavar="PATH", default=None, help="底圖 Logo（全頁浮水印）")
    parser.add_argument("--page-size", type=int, default=500, help="Cases API 分頁大小")
    parser.add_argument("--max-pages", type=int, default=200, help="Cases 列表最大頁數")
    args = parser.parse_args()
    if args.start and not args.end:
        parser.error("--end is required when using --start")
    if args.end and not args.start:
        parser.error("--start is required when using --end")
    return asyncio.run(_async_main(args))


if __name__ == "__main__":
    raise SystemExit(main())
