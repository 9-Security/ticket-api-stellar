"""SOC email notifications (ticket created)."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.config import NotifySettings, get_notify_settings, get_settings
from app.dates import normalize_epoch_ms
from app.jira.incident_text import format_affected_hosts, format_affected_users
from app.notify.email import parse_email_list, send_email
from app.stellar.jira_draft import _ms_to_iso, _severity_to_jira_option

logger = logging.getLogger(__name__)

_MONTH_ABBR = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


def _format_subject(template: str, ctx: dict[str, str]) -> str:
    fm: defaultdict[str, str] = defaultdict(str, ctx)
    try:
        subject = template.format_map(fm).strip()
        if subject:
            return subject[:200]
        sev = ctx.get("severity", "")
        name = ctx.get("event_name", "")
        cid = ctx.get("case_id", "")
        return f"{sev}{name}-{cid}"[:200]
    except (KeyError, ValueError, IndexError):
        return f"{ctx.get('severity', '')}{ctx.get('event_name', '')}-{ctx.get('case_id', '')}"[:200]


def _display_severity(severity: str) -> str:
    s = str(severity or "").strip()
    if not s:
        return "-"
    if s.isascii() and s.islower():
        return s.capitalize()
    return s


def _list_field_text(val: Any) -> str:
    if isinstance(val, list):
        lines = [str(x).strip() for x in val if x is not None and str(x).strip()]
        return "\n".join(lines) if lines else "-"
    s = str(val or "").strip()
    return s if s else "-"


def _stellar_hosts_text(bundle: dict[str, Any] | None) -> str:
    obs_payload = (bundle or {}).get("observables")
    if not isinstance(obs_payload, dict):
        return "-"
    obs = obs_payload.get("observables")
    if not isinstance(obs, dict):
        return "-"
    names: list[str] = []
    for host in obs.get("host") or []:
        if isinstance(host, dict):
            name = str(host.get("hostname") or host.get("ip") or "").strip()
        else:
            name = str(host).strip()
        if name and name not in names:
            names.append(name)
    return "\n".join(names) if names else "-"


def _stellar_users_text(bundle: dict[str, Any] | None) -> str:
    obs_payload = (bundle or {}).get("observables")
    if not isinstance(obs_payload, dict):
        return "-"
    obs = obs_payload.get("observables")
    if not isinstance(obs, dict):
        return "-"
    names: list[str] = []
    for user in obs.get("user") or []:
        if isinstance(user, dict):
            name = str(user.get("username") or user.get("name") or "").strip()
        else:
            name = str(user).strip()
        if name and name not in names:
            names.append(name)
    return "\n".join(names) if names else "-"


def _stellar_mitre_text(bundle: dict[str, Any] | None) -> str:
    summary_data = (bundle or {}).get("summary")
    if not isinstance(summary_data, dict):
        return "-"
    inner = summary_data.get("data")
    if not isinstance(inner, dict):
        return "-"
    tactics = inner.get("tactics")
    return _list_field_text(tactics)


def _build_soc_notify_body(
    *,
    alert_name: str,
    severity: str,
    created: str,
    host: str,
    user: str,
    mitre_tactics: str,
) -> str:
    sections = (
        ("告警名稱", alert_name),
        ("嚴重程度", severity),
        ("Created", created),
        ("host", host),
        ("user", user),
        ("MITRE Tactics", mitre_tactics),
    )
    blocks: list[str] = []
    for label, value in sections:
        v = (value or "").strip() or "-"
        blocks.append(f"{label}\n{v}")
    return "\n\n".join(blocks)


def _build_stellar_body(*, case: dict[str, Any], bundle: dict[str, Any] | None) -> str:
    alert_name = str(case.get("name") or "").strip() or "-"
    severity = _severity_to_jira_option(str(case.get("severity") or ""))
    created = _ms_to_iso(case.get("created_at"))
    if not str(created).strip():
        created = "-"
    return _build_soc_notify_body(
        alert_name=alert_name,
        severity=severity,
        created=created,
        host=_stellar_hosts_text(bundle),
        user=_stellar_users_text(bundle),
        mitre_tactics=_stellar_mitre_text(bundle),
    )


def _ordinal_day(day: int) -> str:
    if 10 <= day % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"{day}{suffix}"


def _format_detection_time(ms: Any, *, timezone_name: str = "Asia/Taipei") -> str:
    """Cortex SOC email: ``Apr 20th 2026 17:59:56`` in the given timezone."""
    normalized = normalize_epoch_ms(ms)
    if normalized is None:
        return ""
    try:
        tz = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("UTC")
    dt = datetime.fromtimestamp(normalized / 1000.0, tz=tz)
    return f"{_MONTH_ABBR[dt.month - 1]} {_ordinal_day(dt.day)} {dt.year} {dt:%H:%M:%S}"


def _incident_detection_time_ms(incident: dict[str, Any]) -> int | None:
    """Prefer primary alert ``detection_timestamp``, then incident ``creation_time``."""
    for key in ("primary_alert_detection_timestamp", "detection_timestamp", "creation_time"):
        ms = normalize_epoch_ms(incident.get(key))
        if ms is not None:
            return ms
    return None


def _first_line(text: str) -> str:
    for line in text.splitlines():
        s = line.strip()
        if s:
            return s
    return ""


def _xdr_result_text(incident: dict[str, Any]) -> str:
    pretty = str(incident.get("primary_alert_action_pretty") or "").strip()
    if pretty:
        return pretty
    actions = incident.get("alert_actions")
    if isinstance(actions, list):
        for item in actions:
            s = str(item or "").strip()
            if s:
                return s
    return ""


def _mitre_lines_indented(val: Any) -> list[str]:
    if isinstance(val, list):
        items = [str(x).strip() for x in val if str(x).strip()]
    else:
        s = str(val or "").strip()
        items = [s] if s else []
    return [f"\t   {item}" for item in items]


def _build_cortex_body(
    *,
    incident: dict[str, Any],
    case_id: str = "",
    timezone_name: str = "Asia/Taipei",
) -> str:
    alert_name = str(incident.get("event_name") or incident.get("description") or "").strip()
    severity = _display_severity(str(incident.get("severity") or ""))
    xdr_result = _xdr_result_text(incident)
    detection_time = _format_detection_time(
        _incident_detection_time_ms(incident),
        timezone_name=timezone_name,
    )
    file_path = str(incident.get("primary_alert_file_path") or "").strip()

    host = str(incident.get("primary_alert_host") or "").strip()
    if not host:
        host = _first_line(format_affected_hosts(incident))

    os_name = str(incident.get("primary_alert_os") or "").strip()

    user = str(incident.get("primary_alert_user") or "").strip()
    if not user:
        user = _first_line(format_affected_users(incident))

    lines: list[str] = [f"案件編號: {str(case_id or '').strip()}"]
    lines.extend(
        [
            f"告警名稱: {alert_name}",
            f"嚴重程度: {severity}",
            f"XDR結果: {xdr_result}",
            f"偵測時間:  {detection_time}",
            f"檔案路徑: {file_path}",
            "",
            "主機資訊",
            f"\t主機名稱/IP: {host}",
            f"\t作業系統: {os_name}",
            f"\t使用者: {user}",
            "\t事件描述:",
            "",
            "\tMITRE ATT&CK",
        ]
    )
    lines.extend(_mitre_lines_indented(incident.get("mitre_tactics_ids_and_names")))
    lines.extend(["", "建議處置作為:", ""])
    return "\n".join(lines)


async def notify_ticket_created(
    *,
    jira_key: str,
    case_id: str,
    summary: str,
    customer_code: str,
    source_id: str,
    external_id: str,
    severity: str = "",
    event_name: str = "",
    platform: str = "cortex",
    extra_recipients: list[str] | None = None,
    jira_base_url: str | None = None,
    stellar_case: dict[str, Any] | None = None,
    stellar_bundle: dict[str, Any] | None = None,
    cortex_incident: dict[str, Any] | None = None,
    settings: NotifySettings | None = None,
) -> dict[str, Any]:
    """Send SOC email after a ticket is created. Never raises; returns status dict."""
    st = settings or get_notify_settings()
    if not st.soc_notify_enabled:
        return {"skipped": True, "reason": "disabled"}

    to_addrs = parse_email_list(st.soc_notify_to)
    if extra_recipients:
        seen = {a.lower() for a in to_addrs}
        for addr in extra_recipients:
            if addr.lower() not in seen:
                to_addrs.append(addr)
                seen.add(addr.lower())
    if not to_addrs:
        return {"skipped": True, "reason": "no_recipients"}

    if not st.is_configured:
        logger.warning(
            "SOC notify enabled but not configured (set RESEND_API_KEY or SMTP_HOST, and SOC_NOTIFY_FROM)"
        )
        return {"skipped": True, "reason": "not_configured"}

    if platform == "stellar" and isinstance(stellar_case, dict):
        severity = _severity_to_jira_option(str(stellar_case.get("severity") or severity))
        event_name = str(stellar_case.get("name") or event_name).strip()
    else:
        severity = _display_severity(severity)
        event_name = str(event_name or "").strip()

    ctx = {
        "jira_key": jira_key,
        "case_id": case_id,
        "summary": summary,
        "customer_code": customer_code,
        "severity": severity,
        "event_name": event_name,
        "source_id": source_id,
        "external_id": external_id,
        "platform": platform,
    }
    subject = _format_subject(st.soc_notify_subject_template, ctx)

    if platform == "stellar" and isinstance(stellar_case, dict):
        body = _build_stellar_body(case=stellar_case, bundle=stellar_bundle)
    elif isinstance(cortex_incident, dict):
        tz = get_settings().sync_case_id_timezone
        body = _build_cortex_body(incident=cortex_incident, case_id=case_id, timezone_name=tz)
    else:
        body = _build_cortex_body(
            incident={
                "event_name": event_name,
                "severity": severity,
                "creation_time": None,
                "mitre_tactics_ids_and_names": [],
            },
            case_id=case_id,
            timezone_name=get_settings().sync_case_id_timezone,
        )

    cc_addrs = parse_email_list(st.soc_notify_cc) or None

    try:
        provider = await send_email(
            to_addrs=to_addrs,
            subject=subject,
            body_text=body,
            cc_addrs=cc_addrs,
            settings=st,
        )
    except Exception as e:
        logger.warning(
            "SOC notify email failed jira_key=%s case_id=%s recipients=%s: %s",
            jira_key,
            case_id,
            to_addrs,
            e,
        )
        return {"sent": False, "error": str(e), "recipients": to_addrs}

    logger.info("SOC notify email sent jira_key=%s provider=%s recipients=%s", jira_key, provider, to_addrs)
    return {"sent": True, "provider": provider, "recipients": to_addrs, "subject": subject}
