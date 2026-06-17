"""Bidirectional status: Jira Ticket Status (workflow) ↔ Stellar case.status."""

from __future__ import annotations

from typing import Any

from app.stellar.jira_draft import _stellar_status_to_jira_option
from app.stellar.workflow_status_map import (
    WorkflowStatusMap,
    load_workflow_status_map,
    map_jira_workflow_to_stellar,
)

_STELLAR_STATUSES = frozenset({"New", "Escalated", "In Progress", "Resolved", "Cancelled"})


def normalize_status_label(label: str | None) -> str | None:
    if not label or not str(label).strip():
        return None
    mapped = _stellar_status_to_jira_option(str(label).strip())
    if mapped and mapped in _STELLAR_STATUSES:
        return mapped
    return None


def jira_workflow_status_name(fields: dict[str, Any]) -> str | None:
    """Jira built-in Ticket Status (workflow ``fields.status.name``)."""
    raw = fields.get("status")
    if isinstance(raw, dict):
        name = raw.get("name")
        if name and str(name).strip():
            return str(name).strip()
    return None


def stellar_status_from_jira_workflow(
    fields: dict[str, Any],
    *,
    workflow_map: WorkflowStatusMap | None = None,
) -> str | None:
    """Jira Ticket Status → Stellar ``status`` via ``stellar_jira_workflow_status_map.json``."""
    wmap = workflow_map or load_workflow_status_map()
    wf_name = jira_workflow_status_name(fields)
    if not wf_name:
        return None
    mapped = map_jira_workflow_to_stellar(wf_name, wmap)
    if mapped and mapped in _STELLAR_STATUSES:
        return mapped
    return normalize_status_label(wf_name)


# Back-compat alias (workflow only; 事件狀態 custom field is not used for sync)
def stellar_status_from_jira_fields(
    fields: dict[str, Any],
    *,
    status_field_id: str = "",
    prefer_workflow: bool = True,
    workflow_map: WorkflowStatusMap | None = None,
) -> str | None:
    return stellar_status_from_jira_workflow(fields, workflow_map=workflow_map)
