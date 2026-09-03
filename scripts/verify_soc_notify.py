#!/usr/bin/env python3
"""Send a test SOC notification email (verify SMTP / recipient list)."""

from __future__ import annotations

import argparse
import asyncio
import sys
import time

from app.config import get_notify_settings
from app.notify.ticket_created import notify_ticket_created


async def _run() -> int:
    p = argparse.ArgumentParser(description="Send a test SOC ticket-created notification email")
    p.add_argument("--jira-key", default="AIXSOC-TEST", help="Sample Jira key in the test message")
    p.add_argument(
        "--platform",
        choices=("cortex", "stellar"),
        default="stellar",
        help="Notification format (default: stellar)",
    )
    args = p.parse_args()

    st = get_notify_settings()
    if not st.soc_notify_enabled:
        print("SOC_NOTIFY_ENABLED is false — set to true in .env", file=sys.stderr)
        return 2
    if not st.is_configured:
        print("Notify incomplete — set RESEND_API_KEY (or SMTP_HOST) and SOC_NOTIFY_FROM", file=sys.stderr)
        return 2
    if not (st.soc_notify_to or "").strip():
        print("Set SOC_NOTIFY_TO (comma-separated SOC emails)", file=sys.stderr)
        return 2

    case_id = "XSOC-JJ-260623-001"
    kwargs: dict = {
        "jira_key": args.jira_key,
        "case_id": case_id,
        "summary": "[High][Test Alert][JJ] SOC notify test",
        "customer_code": "JJ",
        "source_id": "test",
        "external_id": "test-incident-001",
        "severity": "high",
        "event_name": "SOC notify connectivity test",
        "platform": args.platform,
    }
    if args.platform == "stellar":
        kwargs["external_id"] = "stellar-case-test-id"
        kwargs["stellar_case"] = {
            "_id": "stellar-case-test-id",
            "name": "Suspicious PowerShell Execution",
            "severity": "High",
            "status": "New",
            "ticket_id": 10042,
            "created_at": 1719000000000,
            "modified_at": 1719003600000,
            "assignee_name": "soc-analyst@jjnet.com.tw",
            "tenant_name": "JJNET",
        }
        kwargs["stellar_bundle"] = {
            "case_id": "stellar-case-test-id",
            "alerts": {
                "data": {
                    "docs": [
                        {"_source": {"name": "Malicious PowerShell"}},
                        {"_source": {"name": "Lateral Movement Detected"}},
                    ]
                }
            },
            "observables": {
                "observables": {
                    "host": [{"hostname": "WORKSTATION-01"}],
                    "user": [{"username": "jdoe"}],
                }
            },
            "summary": {"data": {"tactics": ["TA0002 Execution", "TA0008 Lateral Movement"]}},
        }
    else:
        now_ms = int(time.time() * 1000)
        kwargs["event_name"] = "Process requests the deletion of Windows Shadowcopies"
        kwargs["severity"] = "high"
        kwargs["cortex_incident"] = {
            "incident_id": "test-incident-001",
            "event_name": kwargs["event_name"],
            "severity": "high",
            "creation_time": now_ms,
            "primary_alert_detection_timestamp": now_ms,
            "mitre_tactics_ids_and_names": ["TA0040 - Impact"],
            "hosts": ["desktop-tsbpsh2:agent-001"],
            "users": ["DESKTOP-TSBPSH2\\administrator"],
            "primary_alert_action_pretty": "Prevented (Blocked)",
            "primary_alert_file_path": "",
            "primary_alert_host": "desktop-tsbpsh2",
            "primary_alert_os": "Windows 10",
            "primary_alert_user": "administrator",
        }

    result = await notify_ticket_created(**kwargs)
    print(result)
    return 0 if result.get("sent") else 1


def main() -> None:
    raise SystemExit(asyncio.run(_run()))


if __name__ == "__main__":
    main()
