"""Fetch Model Breaches and AI Analyst data from on-prem Darktrace API."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from darktrace_report.client import DarktraceClient


def _date_range_ms(start_d: date, end_d: date, tz: ZoneInfo) -> tuple[int, int]:
    start_ms = int(datetime.combine(start_d, time.min, tzinfo=tz).timestamp() * 1000)
    end_ms = int(datetime.combine(end_d, time.max.replace(microsecond=0), tzinfo=tz).timestamp() * 1000) + 999
    return start_ms, end_ms


def _as_list(payload: Any, *keys: str) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if not isinstance(payload, dict):
        return []
    for key in keys:
        val = payload.get(key)
        if isinstance(val, list):
            return [x for x in val if isinstance(x, dict)]
    return []


def fetch_model_breaches(
    client: DarktraceClient,
    *,
    start_ms: int,
    end_ms: int,
    include_acknowledged: bool = True,
) -> list[dict[str, Any]]:
    raw = client.get(
        "/modelbreaches",
        params={
            "starttime": start_ms,
            "endtime": end_ms,
            "includeacknowledged": str(include_acknowledged).lower(),
            "includebreachurl": "true",
            "expandenums": "true",
            "deviceattop": "true",
        },
    )
    return _as_list(raw, "modelbreaches", "breaches", "data")


def fetch_ai_incident_events(
    client: DarktraceClient,
    *,
    start_ms: int,
    end_ms: int,
    include_acknowledged: bool = True,
) -> list[dict[str, Any]]:
    raw = client.get(
        "/aianalyst/incidentevents",
        params={
            "starttime": start_ms,
            "endtime": end_ms,
            "includeacknowledged": str(include_acknowledged).lower(),
            "includeincidenteventurl": "true",
            "groupcritical": "true",
            "groupsuspicious": "true",
            "groupcompliance": "true",
        },
    )
    return _as_list(raw, "incidentEvents", "incidentevents", "events", "data")


def fetch_ai_groups(
    client: DarktraceClient,
    *,
    start_ms: int,
    end_ms: int,
    include_acknowledged: bool = True,
) -> list[dict[str, Any]]:
    raw = client.get(
        "/aianalyst/groups",
        params={
            "starttime": start_ms,
            "endtime": end_ms,
            "includeacknowledged": str(include_acknowledged).lower(),
            "includegroupurl": "true",
            "critical": "true",
            "suspicious": "true",
            "compliance": "true",
        },
    )
    return _as_list(raw, "groups", "incidentGroups", "data")


def fetch_period_bundle(
    client: DarktraceClient,
    *,
    start_d: date,
    end_d: date,
    timezone_name: str,
) -> dict[str, Any]:
    tz = ZoneInfo(timezone_name)
    start_ms, end_ms = _date_range_ms(start_d, end_d, tz)
    breaches = fetch_model_breaches(client, start_ms=start_ms, end_ms=end_ms)
    incidents = fetch_ai_groups(client, start_ms=start_ms, end_ms=end_ms)
    investigations = fetch_ai_incident_events(client, start_ms=start_ms, end_ms=end_ms)
    return {
        "start_date": start_d.isoformat(),
        "end_date": end_d.isoformat(),
        "start_ms": start_ms,
        "end_ms": end_ms,
        "timezone": timezone_name,
        "model_breaches": breaches,
        "ai_incidents": incidents,
        "ai_investigations": investigations,
    }
