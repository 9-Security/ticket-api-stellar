from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.config import Settings, get_settings
from app.cortex.client import CortexAPIError, CortexClient
from app.cortex.incident_range import (
    fetch_incidents_creation_time_range,
    inclusive_creation_time_range_ms,
    incident_range_response,
    parse_iso_date,
)
from app.cortex.sources import get_source_by_id, load_cortex_sources
from app.http.upstream_errors import upstream_error_detail
from app.routers.auth import require_api_token

router = APIRouter(prefix="/v1/cortex", tags=["cortex"])

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _fresh_settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()


async def resolve_cortex_client(
    source_id: str | None = Query(
        default=None, description="Cortex tenant id from cortex_sources.json; default first"
    ),
) -> AsyncIterator[CortexClient]:
    settings = _fresh_settings()
    sources = load_cortex_sources(settings, _REPO_ROOT)
    if not sources:
        raise HTTPException(status_code=500, detail="No Cortex sources configured")
    if source_id is None:
        src = sources[0]
    else:
        src = get_source_by_id(sources, source_id)
        if src is None:
            known = ", ".join(sorted(s.source_id for s in sources))
            raise HTTPException(
                status_code=404,
                detail=f"Unknown source_id={source_id!r}. Configured: {known or '(none)'}",
            )
    client = CortexClient(src, timeout_seconds=src.effective_timeout_seconds(settings))
    try:
        yield client
    finally:
        await client.aclose()


class IncidentDateRangeBody(BaseModel):
    start_date: date = Field(..., description="Inclusive start (calendar day in timezone)")
    end_date: date = Field(..., description="Inclusive end (calendar day in timezone)")
    timezone: str = Field(default="UTC", description="IANA timezone, e.g. Asia/Taipei")
    page_size: int = Field(default=100, ge=1, le=1000)


async def _incidents_by_date_range(body: IncidentDateRangeBody, client: CortexClient) -> dict:
    try:
        tz = ZoneInfo(body.timezone)
    except ZoneInfoNotFoundError as e:
        raise HTTPException(status_code=400, detail=f"Unknown timezone: {body.timezone}") from e
    try:
        start_ms, end_ms = inclusive_creation_time_range_ms(body.start_date, body.end_date, tz)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    try:
        incidents = await fetch_incidents_creation_time_range(
            client,
            start_ms=start_ms,
            end_ms=end_ms,
            page_size=body.page_size,
        )
    except CortexAPIError as e:
        raise HTTPException(status_code=502, detail=upstream_error_detail(e)) from e

    return incident_range_response(
        timezone_name=body.timezone,
        start_d=body.start_date,
        end_d=body.end_date,
        start_ms=start_ms,
        end_ms=end_ms,
        incidents=incidents,
    )


@router.post("/incidents/by-date-range")
async def incidents_by_creation_date_range_post(
    body: IncidentDateRangeBody,
    client: CortexClient = Depends(resolve_cortex_client),
    x_sync_token: str | None = Header(default=None, alias="X-Sync-Token"),
) -> dict:
    require_api_token(_fresh_settings(), x_sync_token)
    return await _incidents_by_date_range(body, client)


@router.get("/incidents/by-date-range")
async def incidents_by_creation_date_range_get(
    start_date: str,
    end_date: str,
    timezone: str = "UTC",
    page_size: int = Query(default=100, ge=1, le=1000),
    client: CortexClient = Depends(resolve_cortex_client),
    x_sync_token: str | None = Header(default=None, alias="X-Sync-Token"),
) -> dict:
    require_api_token(_fresh_settings(), x_sync_token)
    try:
        body = IncidentDateRangeBody(
            start_date=parse_iso_date(start_date),
            end_date=parse_iso_date(end_date),
            timezone=timezone,
            page_size=page_size,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Invalid date: {e}") from e
    return await _incidents_by_date_range(body, client)
