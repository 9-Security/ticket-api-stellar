"""Build Word report payload from Darktrace API bundle."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from docx.shared import RGBColor

from darktrace_report.stats import (
    build_ai_incident_stats,
    build_investigation_stats,
    build_model_alert_stats,
    normalize_score,
)

RGB_RED = RGBColor(0xD8, 0x31, 0x27)
RGB_AMBER = RGBColor(0xF5, 0xA6, 0x23)
RGB_GREEN = RGBColor(0x4C, 0xAF, 0x50)
RGB_PRIMARY = RGBColor(0x29, 0x33, 0x3A)

TOP_N = 10


def _overall_risk(model_stats: dict[str, Any]) -> str:
    cats = model_stats.get("categories") or {}
    if cats.get("Critical", 0) > 10:
        return "高"
    if cats.get("Critical", 0) > 0 or cats.get("Suspicious", 0) > 0:
        return "中"
    return "低"


def _ms_to_display(ms: Any) -> str:
    try:
        n = int(ms)
    except (TypeError, ValueError):
        return "-"
    return datetime.fromtimestamp(n / 1000.0, tz=timezone.utc).strftime("%m/%d %H:%M")


def build_report_data(
    bundle: dict[str, Any],
    *,
    client_name: str,
    start_d: date,
    end_d: date,
    prev_model_total: int | str = "N/A",
    prev_ai_total: int | str = "N/A",
) -> dict[str, Any]:
    model_stats = build_model_alert_stats(bundle.get("model_breaches") or [])
    ai_stats = build_ai_incident_stats(bundle.get("ai_incidents") or [])
    inv_stats = build_investigation_stats(bundle.get("ai_investigations") or [])
    overall = _overall_risk(model_stats)

    sorted_rows = sorted(
        model_stats.get("rows") or [],
        key=lambda r: (r.get("score") or 0, r.get("time_ms") or 0),
        reverse=True,
    )
    top_rows: list[tuple[str, str, str, str, str, str]] = []
    for i, row in enumerate(sorted_rows[:TOP_N], 1):
        score = int(row.get("score") or 0)
        risk = "高" if score >= 75 else ("中" if score >= 50 else "低")
        top_rows.append(
            (
                str(i),
                _ms_to_display(row.get("time_ms")),
                str(row.get("category") or "-"),
                str(row.get("model_name") or "-")[:100],
                str(row.get("hostname") or row.get("ip") or "-"),
                risk,
            )
        )
    while len(top_rows) < TOP_N:
        top_rows.append((str(len(top_rows) + 1), "-", "-", "無資料", "-", "低"))

    model_total = int(model_stats.get("total") or 0)
    ai_total = int(ai_stats.get("total") or 0)
    inv_total = int(inv_stats.get("total") or 0)

    return {
        "client_name": client_name,
        "period": f"{start_d} – {end_d}",
        "period_short": start_d.strftime("%Y-%m"),
        "service_owner": "MDR SOC Team",
        "version": f"v1.0 / {datetime.now().strftime('%Y-%m-%d')}",
        "platform": "Darktrace Threat Visualizer API",
        "overall_risk": overall,
        "confidential_line": "Confidential — Darktrace MDR Monthly Report",
        "cover": {
            "title": "Darktrace NDR 託管式偵測與回應服務",
            "subtitle": "月度資安營運報告",
            "subtitle_en": "Monthly Security Operations Report",
            "tagline": "Model Breaches  ·  Cyber AI Analyst  ·  Investigations",
        },
        "executive_summary_runs": [
            ("本期 Darktrace Model Alerts ", False, None),
            (f"{model_total:,}", True, RGB_RED),
            (" 筆、AI Incidents ", False, None),
            (f"{ai_total:,}", True, RGB_PRIMARY),
            (" 起、Investigations ", False, None),
            (f"{inv_total:,}", True, RGB_AMBER),
            (" 筆。整體風險評等 ", False, None),
            (f"「{overall}」", True, RGB_AMBER),
            ("。", False, None),
        ],
        "kpi": [
            ("Model Alerts", model_total, prev_model_total, True, "GET /modelbreaches"),
            ("AI Incidents", ai_total, prev_ai_total, True, "GET /aianalyst/groups"),
            ("Investigations", inv_total, "N/A", True, "GET /aianalyst/incidentevents"),
            ("整體風險\nOverall Risk", overall, "N/A", False, "依 Critical 數量"),
        ],
        "model_alerts_stats": model_stats,
        "model_alerts_heading": "二、事件等級類別及事件分數統計",
        "ai_investigation_heading": "三、AI 事件等級類別及調查成果類別統計",
        "ai_incident_stats": ai_stats,
        "investigation_stats": inv_stats,
        "top_section_title": f"四、本月重點 Model Breaches Top {TOP_N}",
        "top_columns": ["#", "時間", "等級", "模型名稱", "主機/IP", "風險"],
        "top_col_widths_cm": [0.8, 2.0, 2.0, 6.8, 2.8, 1.2],
        "incidents": top_rows,
        "footer_note": "— 本報告由地端 Darktrace Report 工具自動產生 —",
    }
