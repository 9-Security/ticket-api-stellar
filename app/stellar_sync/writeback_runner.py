"""Poll linked Jira AIxSOC issues and push field changes to Stellar (batch)."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import get_stellar_settings
from app.stellar.writeback import apply_jira_to_stellar_writeback
from app.sync.state import SyncState

REPO_ROOT = Path(__file__).resolve().parents[2]
logger = logging.getLogger(__name__)


def _persist_writeback_summary(state: SyncState, source_id: str, out: dict[str, Any]) -> None:
    sfx = f":{source_id}"
    state.set_meta("last_writeback_finished_at" + sfx, datetime.now(timezone.utc).isoformat())
    state.set_meta("last_writeback_ok" + sfx, "1" if out.get("ok") else "0")
    state.set_meta("last_writeback_total" + sfx, str(int(out.get("total") or 0)))
    state.set_meta("last_writeback_updated" + sfx, str(int(out.get("updated") or 0)))
    state.set_meta("last_writeback_skipped" + sfx, str(int(out.get("skipped") or 0)))
    state.set_meta("last_writeback_errors" + sfx, str(len(out.get("errors") or [])))


async def run_jira_to_stellar_writeback_cycle(*, dry_run: bool = False) -> dict[str, Any]:
    """
    For each ``(case_id, jira_key)`` in stellar sync SQLite, read Jira fields and
    PUT Stellar case when assignee / status / severity / resolution tag differ.
    """
    get_stellar_settings.cache_clear()
    st = get_stellar_settings()
    source_id = (st.stellar_poll_source_id or "stellar").strip() or "stellar"
    state_path = REPO_ROOT / st.stellar_sync_state_db
    state = SyncState(state_path)
    state.init(legacy_source_id=source_id)

    linked = state.list_linked_jira_keys(source_id)
    max_n = int(st.stellar_writeback_max_issues_per_cycle)
    if max_n > 0 and len(linked) > max_n:
        linked = linked[:max_n]

    updated = 0
    skipped = 0
    errors: list[dict[str, Any]] = []
    per: list[dict[str, Any]] = []

    for case_id, jira_key in linked:
        t0 = time.monotonic()
        try:
            one = await apply_jira_to_stellar_writeback(
                issue_key=jira_key,
                stellar_case_id=case_id,
                dry_run=dry_run,
                sync_fields=True,
            )
        except Exception as e:
            logger.exception("writeback failed jira_key=%s case_id=%s", jira_key, case_id)
            errors.append({"jira_key": jira_key, "case_id": case_id, "error": str(e)})
            continue

        fields = one.get("fields") if isinstance(one.get("fields"), dict) else {}
        if not one.get("ok"):
            errors.append(
                {
                    "jira_key": jira_key,
                    "case_id": case_id,
                    "error": one.get("error"),
                    "http_status": one.get("http_status"),
                }
            )
        elif one.get("skipped") or fields.get("skipped"):
            skipped += 1
        elif dry_run and fields.get("would_update"):
            updated += 1
        elif fields.get("updated"):
            updated += 1

        per.append(
            {
                "jira_key": jira_key,
                "case_id": case_id,
                "ok": one.get("ok"),
                "skipped": bool(one.get("skipped") or fields.get("skipped")),
                "elapsed_ms": int((time.monotonic() - t0) * 1000),
            }
        )

    out: dict[str, Any] = {
        "ok": not errors,
        "source_id": source_id,
        "dry_run": dry_run,
        "total": len(linked),
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
        "results": per,
    }
    _persist_writeback_summary(state, source_id, out)
    return out
