"""Push Stellar case.status → Jira Ticket Status (workflow transition only)."""

from __future__ import annotations

import logging
from typing import Any

from app.config import StellarSettings
from app.jira.client import JiraAPIError, JiraClient
from app.stellar.status_sync import jira_workflow_status_name, normalize_status_label
from app.stellar.workflow_status_map import load_workflow_status_map, map_stellar_to_jira_workflow

logger = logging.getLogger(__name__)


async def _transition_to_workflow_name(jira: JiraClient, issue_key: str, workflow_target: str) -> str | None:
    want = str(workflow_target or "").strip()
    if not want:
        return None
    transitions = await jira.get_transitions(issue_key)
    for tr in transitions:
        to = tr.get("to") if isinstance(tr.get("to"), dict) else {}
        to_name = str(to.get("name") or "").strip()
        if to_name.lower() == want.lower():
            tid = str(tr.get("id") or "").strip()
            if tid:
                await jira.transition_issue(issue_key, tid)
                return tid
    return None


def _needs_jira_workflow_status_update(jira_fields: dict[str, Any], *, stellar_status: str) -> bool:
    target = normalize_status_label(stellar_status)
    if not target:
        return False
    wmap = load_workflow_status_map()
    wf_target = map_stellar_to_jira_workflow(target, wmap)
    if not wf_target:
        return False
    current_wf = str(jira_workflow_status_name(jira_fields) or "")
    return current_wf.lower() != wf_target.lower()


async def apply_stellar_status_to_jira(
    *,
    jira: JiraClient,
    issue_key: str,
    stellar_status: str,
    st: StellarSettings,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Stellar ``status`` → Jira Ticket Status (workflow transition)."""
    if not st.stellar_sync_jira_workflow_status:
        return {"skipped": True, "reason": "workflow_sync_disabled"}

    target = normalize_status_label(stellar_status)
    if not target:
        return {"skipped": True, "reason": "unmapped_stellar_status", "stellar_status": stellar_status}

    issue = await jira.get_issue(issue_key, fields=["status"])
    jira_fields = issue.get("fields") if isinstance(issue.get("fields"), dict) else {}
    if not _needs_jira_workflow_status_update(jira_fields, stellar_status=target):
        return {
            "skipped": True,
            "reason": "already_in_sync",
            "stellar_status": target,
            "jira_ticket_status": jira_workflow_status_name(jira_fields),
        }

    wmap = load_workflow_status_map()
    workflow_target = map_stellar_to_jira_workflow(target, wmap)
    if not workflow_target:
        return {"skipped": True, "reason": "no_workflow_mapping", "stellar_status": target}

    actions: dict[str, Any] = {"stellar_status": target, "workflow_target": workflow_target}
    if dry_run:
        return {"dry_run": True, "issue_key": issue_key, "actions": actions}

    try:
        tid = await _transition_to_workflow_name(jira, issue_key, workflow_target)
        if tid:
            actions["transition_id"] = tid
            return {"updated": True, "issue_key": issue_key, "actions": actions}
        actions["transition_warning"] = f"no transition to {workflow_target!r}"
        logger.warning("no Jira transition to %s for %s (Stellar %s)", workflow_target, issue_key, target)
        return {"skipped": True, "reason": "no_transition", "issue_key": issue_key, "actions": actions}
    except JiraAPIError as e:
        return {
            "ok": False,
            "issue_key": issue_key,
            "error": str(e),
            "http_status": e.status_code,
            "body": e.body,
        }
