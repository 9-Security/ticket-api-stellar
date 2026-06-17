"""Cortex Issues / Cases counts for reporting (issue/search, case/search)."""

from __future__ import annotations

from typing import Any

from app.cortex import filters as F
from app.cortex.client import CortexClient


def _total_count(reply: dict[str, Any]) -> int:
    for key in ("TOTAL_COUNT", "total_count", "FILTER_COUNT", "filter_count"):
        val = reply.get(key)
        if isinstance(val, int):
            return val
        if isinstance(val, str) and val.isdigit():
            return int(val)
    return 0


async def count_issues_observation_time_range(
    client: CortexClient,
    *,
    start_ms: int,
    end_ms: int,
) -> int:
    """Issues (原始告警) with ``observation_time`` in [start_ms, end_ms]."""
    flt = [
        F.filter_gte_lte("observation_time", start_ms, gte=True),
        F.filter_gte_lte("observation_time", end_ms, gte=False),
    ]
    body = F.build_request_data(filters=flt, search_from=0, search_to=1)
    data = await client.search_issues(body)
    reply = data.get("reply") if isinstance(data.get("reply"), dict) else {}
    return _total_count(reply)


async def _fetch_paginated(
    client: CortexClient,
    *,
    search_fn,
    filters: list[dict[str, Any]],
    page_size: int = 100,
) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    search_from = 0
    page_size = min(max(page_size, 1), 100)
    while True:
        body = F.build_request_data(
            filters=filters,
            search_from=search_from,
            search_to=search_from + page_size,
        )
        data = await search_fn(body)
        reply = data.get("reply") if isinstance(data.get("reply"), dict) else {}
        batch = reply.get("DATA")
        if not isinstance(batch, list):
            batch = []
        collected.extend(x for x in batch if isinstance(x, dict))
        total = _total_count(reply)
        search_from += page_size
        if search_from >= total or not batch:
            break
    return collected


async def fetch_issues_observation_time_range(
    client: CortexClient,
    *,
    start_ms: int,
    end_ms: int,
    page_size: int = 100,
) -> list[dict[str, Any]]:
    """Issues (原始告警) with ``observation_time`` in [start_ms, end_ms]."""
    flt = [
        F.filter_gte_lte("observation_time", start_ms, gte=True),
        F.filter_gte_lte("observation_time", end_ms, gte=False),
    ]
    return await _fetch_paginated(
        client,
        search_fn=client.search_issues,
        filters=flt,
        page_size=page_size,
    )


async def fetch_cases_creation_time_range(
    client: CortexClient,
    *,
    start_ms: int,
    end_ms: int,
    severities: list[str] | None = None,
    page_size: int = 100,
) -> list[dict[str, Any]]:
    """Cases (聚合事件) with ``creation_time`` in [start_ms, end_ms]."""
    flt: list[dict[str, Any]] = [
        F.filter_gte_lte("creation_time", start_ms, gte=True),
        F.filter_gte_lte("creation_time", end_ms, gte=False),
    ]
    if severities:
        flt.append(F.filter_item("severity", "in", severities))
    return await _fetch_paginated(
        client,
        search_fn=client.search_cases,
        filters=flt,
        page_size=page_size,
    )


async def count_cases_creation_time_range(
    client: CortexClient,
    *,
    start_ms: int,
    end_ms: int,
    severities: list[str] | None = None,
) -> int:
    """Cases (聚合事件) with ``creation_time`` in [start_ms, end_ms]."""
    flt: list[dict[str, Any]] = [
        F.filter_gte_lte("creation_time", start_ms, gte=True),
        F.filter_gte_lte("creation_time", end_ms, gte=False),
    ]
    if severities:
        flt.append(F.filter_item("severity", "in", severities))
    body = F.build_request_data(filters=flt, search_from=0, search_to=1)
    data = await client.search_cases(body)
    reply = data.get("reply") if isinstance(data.get("reply"), dict) else {}
    return _total_count(reply)
