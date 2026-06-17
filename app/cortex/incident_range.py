"""Shared logic: incident creation_time date range in ms + paginated fetch (used by CLI and API)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from zoneinfo import ZoneInfo

from app.cortex.client import CortexClient


def parse_iso_date(s: str) -> date:
    return date.fromisoformat(s.strip())


def previous_period_dates(start_d: date, end_d: date) -> tuple[date, date]:
    """Same-length window immediately before ``start_d`` (for MoM)."""
    days = (end_d - start_d).days + 1
    prev_end = start_d - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)
    return prev_start, prev_end


def inclusive_creation_time_range_ms(start_d: date, end_d: date, tz: ZoneInfo) -> tuple[int, int]:
    if end_d < start_d:
        raise ValueError("end_date must be on or after start_date")
    start_local = datetime.combine(start_d, datetime.min.time(), tzinfo=tz)
    end_exclusive_local = datetime.combine(end_d + timedelta(days=1), datetime.min.time(), tzinfo=tz)
    end_inclusive_ms = int(end_exclusive_local.timestamp() * 1000) - 1
    start_ms = int(start_local.timestamp() * 1000)
    return start_ms, end_inclusive_ms


async def fetch_incidents_creation_time_range(
    client: CortexClient,
    *,
    start_ms: int,
    end_ms: int,
    page_size: int = 100,
) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    search_from = 0
    while True:
        search_to = search_from + page_size
        data = await client.get_incidents(
            creation_time_from_ms=start_ms,
            creation_time_to_ms=end_ms,
            search_from=search_from,
            search_to=search_to,
        )
        reply = data.get("reply") if isinstance(data.get("reply"), dict) else {}
        batch = reply.get("incidents")
        if not isinstance(batch, list):
            batch = []
        total = reply.get("total_count")
        collected.extend(batch)
        if not batch:
            break
        search_from = search_to
        if isinstance(total, int) and search_from >= total:
            break
    return collected


def incident_range_response(
    *,
    timezone_name: str,
    start_d: date,
    end_d: date,
    start_ms: int,
    end_ms: int,
    incidents: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "timezone": timezone_name,
        "start_date": start_d.isoformat(),
        "end_date": end_d.isoformat(),
        "creation_time_from_ms": start_ms,
        "creation_time_to_ms": end_ms,
        "count": len(incidents),
        "incidents": incidents,
    }
