"""Build Jira issue fields from a Cortex incident + optional field map JSON."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import JiraSettings, Settings
from app.jira.adf import plain_text_to_adf


def _fmt_map(incident: dict[str, Any]) -> defaultdict[str, str]:
    def _s(v: Any) -> str:
        if v is None:
            return ""
        return str(v)

    return defaultdict(str, {k: _s(v) for k, v in incident.items()})


def _severity_to_priority(sev: str | None) -> str:
    s = (sev or "").lower()
    return {
        "critical": "Highest",
        "high": "High",
        "medium": "Medium",
        "low": "Low",
        "informational": "Lowest",
        "info": "Lowest",
    }.get(s, "Medium")


def _unique_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for x in items:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def format_affected_hosts(incident: dict[str, Any]) -> str:
    """Cortex ``hosts`` entries are often ``hostname:agent_id``; Jira shows hostnames only."""
    raw = incident.get("hosts")
    if not isinstance(raw, list):
        return str(raw).strip() if raw else ""
    names: list[str] = []
    for h in raw:
        if h is None:
            continue
        s = str(h).strip()
        if not s:
            continue
        name = s.split(":", 1)[0].strip() if ":" in s else s
        if name:
            names.append(name)
    return "\n".join(_unique_preserve_order(names))


def _user_display_name(entry: str) -> str:
    """Cortex often returns both ``HOST\\account`` and bare ``account``; prefer the account."""
    s = entry.strip()
    if not s:
        return ""
    if "\\" in s:
        return s.split("\\", 1)[-1].strip()
    if "/" in s:
        return s.rsplit("/", 1)[-1].strip()
    return s


def format_affected_users(incident: dict[str, Any]) -> str:
    raw = incident.get("users")
    if not isinstance(raw, list):
        return str(raw).strip() if raw else ""
    names: list[str] = []
    for u in raw:
        if u is None:
            continue
        name = _user_display_name(str(u))
        if name:
            names.append(name)
    return "\n".join(_unique_preserve_order(names))


def _description_markdown(incident: dict[str, Any], *, source_id: str = "") -> str:
    """Issue Description (ADF). Structured fields (案件編號、嚴重程度、主機、MITRE 等) use custom fields only."""
    lines: list[str] = []
    if source_id:
        lines.append(f"Cortex XDR source: {source_id}")
    lines.append(f"XDR Incident ID: {incident.get('incident_id', '')}")
    desc = str(incident.get("description") or "").strip()
    if desc:
        lines.extend(["", desc])
    url = str(incident.get("xdr_url") or "").strip()
    if url:
        lines.extend(["", f"Cortex console: {url}"])
    return "\n".join(lines)


def _frozenset_of_strs(raw: Any) -> frozenset[str]:
    if not isinstance(raw, list):
        return frozenset()
    return frozenset(str(x) for x in raw if x is not None)


def _jira_single_select_literal(raw: object) -> str:
    """Cortex often sends ascii lowercase enums; many Jira options use Title-case English labels."""
    s = str(raw).strip()
    if not s:
        return ""
    if "_" in s or not s.isascii():
        return s
    return s.capitalize()


def _epoch_to_iso8601_z(val: Any) -> str:
    """Jira date/time custom fields expect a string; Cortex often uses epoch ms."""
    if isinstance(val, str):
        s = val.strip()
        if s:
            return s
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        n = float(val)
        # Heuristic: Cortex XDR commonly uses milliseconds.
        if n > 1e15:
            n = n / 1e6
        elif n > 1e12:
            pass  # ms
        elif n > 1e9:
            n = n * 1000.0  # seconds → ms
        else:
            n = n * 1000.0
        dt = datetime.fromtimestamp(n / 1000.0, tz=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    return str(val)


@dataclass(frozen=True)
class FieldMapConfig:
    """Optional keys in JSON (all ignored as mappings if they start with ``_``):

    * ``_jira_option_by_name`` — value sent as ``{"name": "<label>"}`` (some Cloud fields).
    * ``_jira_option_by_value`` — value sent as ``{"value": "<label>"}`` (many single-select /
      radios; error *Specify a valid value* usually means use this shape, not ``name``).
    * ``_jira_datetime_string_ms`` — list of field ids that must receive an ISO-like date string;
      Cortex numeric values are treated as epoch milliseconds.
    * ``_jira_plain_string_value`` — list of field ids that must receive **str(value)** even when
      Cortex sends a number (Jira short text / paragraph fields).
    * ``_jira_multiline_from_list`` — Cortex list keys formatted as newline-separated text, sent as
      **ADF** (Jira Cloud ``textarea`` fields on create often reject plain strings).
    """

    mappings: dict[str, str] = field(default_factory=dict)
    jira_option_by_name: frozenset[str] = field(default_factory=frozenset)
    jira_option_by_value: frozenset[str] = field(default_factory=frozenset)
    jira_datetime_string_ms: frozenset[str] = field(default_factory=frozenset)
    jira_plain_string_value: frozenset[str] = field(default_factory=frozenset)
    jira_multiline_from_list: frozenset[str] = field(default_factory=frozenset)


def load_field_map(repo_root: Path, relative_path: str) -> FieldMapConfig:
    path = repo_root / relative_path
    if not path.is_file():
        return FieldMapConfig()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return FieldMapConfig()
    mappings = {str(k): str(v) for k, v in data.items() if not str(k).startswith("_")}
    opt_n = data.get("_jira_option_by_name") or data.get("_option_by_name_fields")
    opt_v = data.get("_jira_option_by_value") or data.get("_option_by_value_fields")
    dtm = data.get("_jira_datetime_string_ms") or data.get("_datetime_ms_fields")
    psv = data.get("_jira_plain_string_value") or data.get("_plain_string_value_fields")
    mlf = data.get("_jira_multiline_from_list") or data.get("_multiline_list_fields")
    return FieldMapConfig(
        mappings=mappings,
        jira_option_by_name=_frozenset_of_strs(opt_n),
        jira_option_by_value=_frozenset_of_strs(opt_v),
        jira_datetime_string_ms=_frozenset_of_strs(dtm),
        jira_plain_string_value=_frozenset_of_strs(psv),
        jira_multiline_from_list=_frozenset_of_strs(mlf),
    )


def _multiline_list_text(cortex_key: str, val: Any) -> str:
    if cortex_key == "hosts":
        return format_affected_hosts({"hosts": val})
    if cortex_key == "users":
        return format_affected_users({"users": val})
    if isinstance(val, list):
        parts = [str(x).strip() for x in val if x is not None and str(x).strip()]
        return "\n".join(_unique_preserve_order(parts))
    return str(val).strip() if val is not None else ""


def build_issue_fields(
    incident: dict[str, Any],
    *,
    settings: Settings,
    jira: JiraSettings,
    field_map: FieldMapConfig,
    source_id: str = "",
    customer_code: str = "",
    case_id: str | None = None,
    request_type_value: str | None = None,
) -> dict[str, Any]:
    if not jira.jira_project_key:
        raise ValueError("JIRA_PROJECT_KEY must be set")

    tid = str(jira.jira_issue_type_id).strip() if jira.jira_issue_type_id else ""
    tname = str(jira.jira_issue_type_name).strip() if jira.jira_issue_type_name else ""
    if not tid and not tname:
        raise ValueError("Set JIRA_ISSUE_TYPE_ID and/or JIRA_ISSUE_TYPE_NAME (issuetype)")

    fm = _fmt_map(incident)
    fm["source_id"] = source_id or ""
    cc = (customer_code or "").strip().upper()
    fm["customer_code"] = cc
    fm["客戶代號"] = cc
    summary = settings.sync_summary_template.format_map(fm)
    description_md = _description_markdown(incident, source_id=source_id or "")

    fields: dict[str, Any] = {
        "project": {"key": jira.jira_project_key},
        "issuetype": ({"id": tid} if tid else {"name": tname}),
        "summary": summary[:254],
        "description": plain_text_to_adf(description_md),
    }

    case_field = (settings.sync_case_id_jira_field or "").strip()
    if case_id and case_field:
        fields[case_field] = case_id

    rt_field = (jira.jira_request_type_field or "").strip()
    rt_val = (request_type_value or jira.jira_request_type_value or "").strip()
    if rt_field and rt_val:
        fields[rt_field] = rt_val

    jira_opt_n = field_map.jira_option_by_name
    jira_opt_v = field_map.jira_option_by_value
    jira_dt = field_map.jira_datetime_string_ms
    jira_strval = field_map.jira_plain_string_value
    jira_ml = field_map.jira_multiline_from_list

    for cortex_key, jira_field in field_map.mappings.items():
        if jira_field in ("summary", "description", "project", "issuetype"):
            continue
        if cortex_key == "severity" and jira_field == "priority":
            fields["priority"] = {"name": _severity_to_priority(str(incident.get("severity")))}
            continue
        if cortex_key not in incident:
            continue
        val = incident[cortex_key]
        if val is None:
            continue
        if jira_field == "priority":
            fields["priority"] = {"name": str(val)}
            continue
        if jira_field in jira_dt:
            fields[jira_field] = _epoch_to_iso8601_z(val)
            continue
        if jira_field in jira_opt_v:
            s = _jira_single_select_literal(val)
            if not s:
                continue
            fields[jira_field] = {"value": s}
            continue
        if jira_field in jira_opt_n:
            s = _jira_single_select_literal(val)
            if not s:
                continue
            fields[jira_field] = {"name": s}
            continue
        if jira_field in jira_strval:
            fields[jira_field] = str(val).strip()
            continue
        if jira_field in jira_ml:
            text = _multiline_list_text(cortex_key, val)
            if not text:
                continue
            fields[jira_field] = plain_text_to_adf(text)
            continue
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            fields[jira_field] = val
        else:
            fields[jira_field] = str(val)

    if "priority" not in fields:
        fields["priority"] = {"name": _severity_to_priority(str(incident.get("severity")))}

    return fields
