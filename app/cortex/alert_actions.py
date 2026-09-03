"""Extract alert fields from Cortex get_incident_extra_data for Jira mapping."""

from __future__ import annotations

import asyncio
from typing import Any

from app.cortex.client import CortexAPIError, CortexClient
from app.dates import normalize_epoch_ms


def _alert_rows(extra: dict[str, Any]) -> list[dict[str, Any]]:
    reply = extra.get("reply")
    if not isinstance(reply, dict):
        return []
    alerts = reply.get("alerts")
    if isinstance(alerts, dict):
        data = alerts.get("data")
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
    if isinstance(alerts, list):
        return [x for x in alerts if isinstance(x, dict)]
    return []


def primary_alert_name(alerts: list[dict[str, Any]]) -> str:
    """First non-empty unique alert ``name`` (Cortex rule title)."""
    row = primary_alert_row(alerts)
    if not row:
        return ""
    return str(row.get("name") or "").strip()


def primary_alert_row(alerts: list[dict[str, Any]]) -> dict[str, Any] | None:
    """First alert row used for ``event_name`` / SOC email (same pick as ``primary_alert_name``)."""
    seen: set[str] = set()
    for a in alerts:
        raw = a.get("name")
        if raw is None:
            continue
        s = str(raw).strip()
        if not s or s in seen:
            continue
        seen.add(s)
        return a
    return alerts[0] if alerts else None


def _alert_scalar(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, dict):
        for key in ("value", "name", "path", "version", "os_version"):
            nested = val.get(key)
            if nested is not None and str(nested).strip():
                return str(nested).strip()
        return ""
    s = str(val).strip()
    if not s or s.upper() in ("VALUE_NA", "N/A", "NONE"):
        return ""
    return s


def format_agent_os(alert: dict[str, Any]) -> str:
    """Human-readable OS from alert ``agent_os_type`` / ``agent_os_sub_type``."""
    os_type = _alert_scalar(alert.get("agent_os_type"))
    sub = _alert_scalar(alert.get("agent_os_sub_type"))
    if os_type and sub:
        if sub.lower() in os_type.lower():
            return os_type
        return f"{os_type} {sub}".strip()
    return os_type or sub


def primary_alert_notify_fields(alert: dict[str, Any]) -> dict[str, Any]:
    """Fields from one alert row for SOC Cortex email body."""
    action = alert.get("action_pretty") or alert.get("action")
    action_s = _alert_scalar(action)
    host = _alert_scalar(alert.get("host_name")) or _alert_scalar(alert.get("host_ip"))
    file_path = _alert_scalar(alert.get("action_file_path")) or _alert_scalar(alert.get("action_file_name"))
    out: dict[str, Any] = {
        "primary_alert_action_pretty": action_s,
        "primary_alert_file_path": file_path,
        "primary_alert_host": host,
        "primary_alert_os": format_agent_os(alert),
        "primary_alert_user": _alert_scalar(alert.get("user_name")),
    }
    detection_ms = normalize_epoch_ms(alert.get("detection_timestamp"))
    if detection_ms is not None:
        out["primary_alert_detection_timestamp"] = detection_ms
    return out


_EMPTY_PRIMARY_ALERT_NOTIFY: dict[str, str] = {
    "primary_alert_action_pretty": "",
    "primary_alert_file_path": "",
    "primary_alert_host": "",
    "primary_alert_os": "",
    "primary_alert_user": "",
}


def format_alert_actions_text(alerts: list[dict[str, Any]]) -> str:
    """Prefer human-readable ``action_pretty``; fallback to ``action``."""
    lines: list[str] = []
    seen: set[str] = set()
    for a in alerts:
        raw = a.get("action_pretty") or a.get("action")
        if raw is None:
            continue
        s = str(raw).strip()
        if not s or s.upper() in ("VALUE_NA", "N/A", "NONE"):
            continue
        if s not in seen:
            seen.add(s)
            lines.append(s)
    return "\n".join(lines)


async def _fetch_alert_rows(
    client: CortexClient,
    incident_id: str,
    *,
    alerts_limit: int = 100,
) -> tuple[list[dict[str, Any]], bool]:
    try:
        extra = await client.get_incident_extra_data(incident_id, alerts_limit=alerts_limit)
    except CortexAPIError:
        return [], False
    return _alert_rows(extra), True


def _enrich_copy(
    incident: dict[str, Any],
    rows: list[dict[str, Any]],
    *,
    include_actions: bool,
    include_event_name: bool,
) -> dict[str, Any]:
    out = dict(incident)
    if include_event_name:
        out["event_name"] = primary_alert_name(rows)
    if include_actions:
        text = format_alert_actions_text(rows)
        out["alert_actions"] = [ln for ln in text.split("\n") if ln] if text else []
    row = primary_alert_row(rows)
    if row:
        out.update(primary_alert_notify_fields(row))
    else:
        out.update(_EMPTY_PRIMARY_ALERT_NOTIFY)
    return out


async def enrich_incident_from_extra(
    client: CortexClient,
    incident: dict[str, Any],
    *,
    alerts_limit: int = 100,
    include_actions: bool = True,
    include_event_name: bool = True,
) -> dict[str, Any]:
    """Shallow copy with ``event_name`` (primary alert name) and/or ``alert_actions`` list."""
    iid = str(incident.get("incident_id") or "").strip()
    if not iid:
        out = dict(incident)
        if include_event_name:
            out["event_name"] = ""
        if include_actions:
            out["alert_actions"] = []
        out.update(_EMPTY_PRIMARY_ALERT_NOTIFY)
        return out

    rows, _ = await _fetch_alert_rows(client, iid, alerts_limit=alerts_limit)
    return _enrich_copy(
        incident,
        rows,
        include_actions=include_actions,
        include_event_name=include_event_name,
    )


async def enrich_incidents_parallel(
    client: CortexClient,
    incidents: list[dict[str, Any]],
    *,
    alerts_limit: int = 100,
    include_actions: bool = True,
    include_event_name: bool = True,
    concurrency: int = 5,
) -> tuple[dict[str, dict[str, Any]], int]:
    """Enrich multiple incidents concurrently. Returns ``(incident_id → copy, failure_count)``."""
    if not incidents:
        return {}, 0

    sem = asyncio.Semaphore(max(1, concurrency))
    enriched: dict[str, dict[str, Any]] = {}
    failures = 0

    async def one(inc: dict[str, Any]) -> None:
        nonlocal failures
        iid = str(inc.get("incident_id") or "").strip()
        if not iid:
            return
        async with sem:
            rows, ok = await _fetch_alert_rows(client, iid, alerts_limit=alerts_limit)
            if not ok:
                failures += 1
            enriched[iid] = _enrich_copy(
                inc,
                rows,
                include_actions=include_actions,
                include_event_name=include_event_name,
            )

    await asyncio.gather(*(one(inc) for inc in incidents if isinstance(inc, dict)))
    return enriched, failures


async def enrich_incident_alert_actions(
    client: CortexClient,
    incident: dict[str, Any],
    *,
    alerts_limit: int = 100,
) -> dict[str, Any]:
    """Backward-compatible alias: one extra_data call for actions + primary alert name."""
    return await enrich_incident_from_extra(
        client,
        incident,
        alerts_limit=alerts_limit,
        include_actions=True,
        include_event_name=True,
    )
