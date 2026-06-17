"""Extract alert fields from Cortex get_incident_extra_data for Jira mapping."""

from __future__ import annotations

from typing import Any

from app.cortex.client import CortexAPIError, CortexClient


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
    seen: set[str] = set()
    for a in alerts:
        raw = a.get("name")
        if raw is None:
            continue
        s = str(raw).strip()
        if not s or s in seen:
            continue
        seen.add(s)
        return s
    return ""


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
) -> list[dict[str, Any]]:
    try:
        extra = await client.get_incident_extra_data(incident_id, alerts_limit=alerts_limit)
    except CortexAPIError:
        return []
    return _alert_rows(extra)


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
    out = dict(incident)
    if not iid:
        if include_event_name:
            out["event_name"] = ""
        if include_actions:
            out["alert_actions"] = []
        return out

    rows = await _fetch_alert_rows(client, iid, alerts_limit=alerts_limit)
    if include_event_name:
        out["event_name"] = primary_alert_name(rows)
    if include_actions:
        text = format_alert_actions_text(rows)
        out["alert_actions"] = [ln for ln in text.split("\n") if ln] if text else []
    return out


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
