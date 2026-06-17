"""Push Stellar assignee (email) → Jira Ticket Assignee."""

from __future__ import annotations

import logging
from typing import Any

from app.jira.client import JiraAPIError, JiraClient

logger = logging.getLogger(__name__)


def stellar_assignee_email(case: dict[str, Any]) -> str | None:
    """Stellar ``Assigned to`` → email (assignee_name preferred)."""
    for key in ("assignee_name", "assignee"):
        val = case.get(key)
        if val and "@" in str(val):
            return str(val).strip()
    return None


def _jira_assignee_email(fields: dict[str, Any]) -> str | None:
    assignee = fields.get("assignee")
    if not isinstance(assignee, dict):
        return None
    email = assignee.get("emailAddress")
    if email and str(email).strip():
        return str(email).strip()
    return None


async def apply_stellar_assignee_to_jira(
    *,
    jira: JiraClient,
    issue_key: str,
    case: dict[str, Any],
    dry_run: bool = False,
) -> dict[str, Any]:
    """When Stellar assignee email differs from Jira Assignee, update Jira."""
    stellar_email = stellar_assignee_email(case)
    issue = await jira.get_issue(issue_key, fields=["assignee"])
    jira_fields = issue.get("fields") if isinstance(issue.get("fields"), dict) else {}
    jira_email = _jira_assignee_email(jira_fields)

    if not stellar_email:
        return {"skipped": True, "reason": "stellar_unassigned"}

    if jira_email and jira_email.lower() == stellar_email.lower():
        return {
            "skipped": True,
            "reason": "already_in_sync",
            "assignee": stellar_email,
        }

    if dry_run:
        return {
            "dry_run": True,
            "issue_key": issue_key,
            "would_set_assignee": stellar_email,
        }

    try:
        await jira.set_assignee_by_email(issue_key, stellar_email)
    except JiraAPIError as e:
        return {
            "ok": False,
            "issue_key": issue_key,
            "error": str(e),
            "http_status": e.status_code,
            "body": e.body,
        }

    return {"updated": True, "issue_key": issue_key, "assignee": stellar_email}
