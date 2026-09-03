"""Build Jira issue fields from a Stellar Cyber case bundle (AIxSOC line)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.jira.adf import plain_text_to_adf
from app.stellar.resolution_tag import (
    jira_field_payload_for_resolution_tag,
    jira_resolution_tag_from_case,
    load_resolution_tag_map,
)


def _severity_to_jira_option(sev: str) -> str:
    """Map Stellar severity to Jira 嚴重程度 option (customfield_10057: Low/Medium/High/Critical)."""
    s = str(sev or "Medium").strip()
    if not s:
        return "Medium"
    low = s.lower()
    for label in ("Critical", "High", "Medium", "Low"):
        if low == label.lower():
            return label
    return s.capitalize() if s.isascii() else s


_STELLAR_STATUS_LABELS = ("New", "Escalated", "In Progress", "Resolved", "Cancelled")


def _stellar_status_to_jira_option(status: str) -> str | None:
    """Map Stellar ``status`` → Jira 事件狀態 (same option labels on AIxSOC)."""
    s = str(status or "").strip()
    if not s:
        return None
    low = s.lower()
    for label in _STELLAR_STATUS_LABELS:
        if low == label.lower():
            return label
    return s if s in _STELLAR_STATUS_LABELS else None


def _ms_to_iso(ms: Any) -> str:
    try:
        n = int(ms)
    except (TypeError, ValueError):
        return str(ms)
    return datetime.fromtimestamp(n / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _alert_names(alerts_payload: Any, *, limit: int = 5) -> list[str]:
    if not isinstance(alerts_payload, dict):
        return []
    data = alerts_payload.get("data")
    docs: list[Any] = []
    if isinstance(data, dict) and isinstance(data.get("docs"), list):
        docs = data["docs"]
    elif isinstance(data, list):
        docs = data
    names: list[str] = []
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        src = doc.get("_source") if isinstance(doc.get("_source"), dict) else doc
        name = src.get("name") or src.get("display_name") or src.get("title")
        if name and str(name).strip() and str(name).strip() not in names:
            names.append(str(name).strip())
        if len(names) >= limit:
            break
    return names


def _observable_lines(obs_payload: Any, *, limit: int = 8) -> list[str]:
    if not isinstance(obs_payload, dict):
        return []
    obs = obs_payload.get("observables")
    if not isinstance(obs, dict):
        return []
    lines: list[str] = []
    for host in (obs.get("host") or [])[:limit]:
        if isinstance(host, dict):
            lines.append(f"host: {host.get('hostname') or host.get('ip') or host}")
    for user in (obs.get("user") or [])[:limit]:
        if isinstance(user, dict):
            lines.append(f"user: {user.get('username') or user}")
    return lines[:limit]


def stellar_case_detail_lines(
    case: dict[str, Any],
    bundle: dict[str, Any] | None = None,
    *,
    middleware_case_id: str | None = None,
    customer_code: str = "",
) -> list[str]:
    """Plain-text lines describing a Stellar case (Jira description + SOC email body)."""
    bundle = bundle or {}
    severity = str(case.get("severity") or "Medium")
    severity_option = _severity_to_jira_option(severity)
    stellar_case_id = str(case.get("_id") or bundle.get("case_id") or "")
    ticket_id = case.get("ticket_id")
    status = case.get("status")
    case_name = str(case.get("name") or "Stellar Case").strip()
    cc = customer_code.strip().upper()
    alert_names = _alert_names(bundle.get("alerts"))

    lines = [
        "Detection Source: Stellar Cyber",
        f"Stellar Case ID: {stellar_case_id}",
        f"Stellar Ticket ID: {ticket_id}",
        f"客戶代號: {cc}",
        f"事件狀態 (Stellar status): {status}",
        f"告警名稱 (Stellar name): {case_name[:500]}",
        f"嚴重程度: {severity_option}",
        f"Created: {_ms_to_iso(case.get('created_at'))}",
        f"Modified: {_ms_to_iso(case.get('modified_at'))}",
        f"Assignee: {case.get('assignee_name') or case.get('assignee') or 'Unassigned'}",
    ]
    if middleware_case_id:
        lines.insert(2, f"案件編號: {middleware_case_id}")
    if alert_names:
        lines.append("Alerts (sample):")
        lines.extend(f"  - {n}" for n in alert_names)
    obs_lines = _observable_lines(bundle.get("observables"))
    if obs_lines:
        lines.append("Observables (sample):")
        lines.extend(f"  - {x}" for x in obs_lines)
    summary_data = bundle.get("summary")
    if isinstance(summary_data, dict):
        inner = summary_data.get("data")
        if isinstance(inner, dict):
            tactics = inner.get("tactics")
            if isinstance(tactics, list) and tactics:
                lines.append("MITRE Tactics: " + ", ".join(str(t) for t in tactics[:12]))
    return lines


def build_jira_issue_fields(
    *,
    project_key: str,
    issue_type_id: str,
    severity_field_id: str = "customfield_10057",
    status_field_id: str = "customfield_10061",
    alert_name_field_id: str = "customfield_10122",
    resolution_tag_field_id: str | None = "customfield_10201",
    case_id_jira_field: str = "customfield_10060",
    summary_template: str = "[{severity}][{event_name}][{customer_code}]",
    customer_code: str,
    middleware_case_id: str | None = None,
    case: dict[str, Any],
    bundle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create-issue fields for Stellar → Jira (same 案件編號 / summary 慣例 as Cortex line)."""
    bundle = bundle or {}
    severity = str(case.get("severity") or "Medium")
    severity_option = _severity_to_jira_option(severity)
    stellar_case_id = str(case.get("_id") or bundle.get("case_id") or "")
    status = case.get("status")
    status_option = _stellar_status_to_jira_option(str(status or ""))
    case_name = str(case.get("name") or "Stellar Case").strip()
    cc = customer_code.strip().upper()
    event_name = case_name[:80]

    fm = {
        "severity": severity_option,
        "event_name": event_name,
        "customer_code": cc,
        "客戶代號": cc,
    }
    summary = summary_template.format_map(fm)[:254]

    lines = stellar_case_detail_lines(
        case,
        bundle,
        middleware_case_id=middleware_case_id,
        customer_code=cc,
    )

    description_adf = plain_text_to_adf("\n".join(lines))
    fields: dict[str, Any] = {
        "project": {"key": project_key},
        "issuetype": {"id": issue_type_id},
        "summary": summary,
        "description": description_adf,
    }
    if severity_field_id:
        fields[severity_field_id] = {"value": severity_option}
    if status_field_id and status_option:
        fields[status_field_id] = {"value": status_option}
    if alert_name_field_id and case_name:
        fields[alert_name_field_id] = plain_text_to_adf(case_name[:32000])
    if resolution_tag_field_id:
        rmap = load_resolution_tag_map()
        res_label = jira_resolution_tag_from_case(case, rmap)
        if res_label:
            fields[resolution_tag_field_id] = jira_field_payload_for_resolution_tag(
                res_label, rmap
            )
    if middleware_case_id and case_id_jira_field:
        fields[case_id_jira_field] = middleware_case_id
    labels = ["stellar-cyber", "aixsoc"]
    if stellar_case_id:
        labels.append(f"stellar-case-{stellar_case_id[:12]}")
    fields["labels"] = labels
    return fields
