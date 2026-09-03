"""Poll Cortex for recently modified incidents and create Jira issues once per (source_id, incident_id).

Also provides ``run_cortex_to_jira_sync_creation_range`` for one-shot sync by incident ``creation_time``
window (see ``scripts/sync_cortex_creation_range_to_jira.py``).
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import JiraSettings, Settings, get_jira_settings, get_settings
from app.cortex.client import CortexAPIError, CortexClient
from app.cortex.source_model import CortexSource
from app.cortex.sources import get_source_by_id, load_cortex_sources
from app.cortex.alert_actions import enrich_incidents_parallel
from app.cortex.incident_range import fetch_incidents_creation_time_range
from app.jira.build_issue import FieldMapConfig, build_issue_fields, load_field_map
from app.jira.request_type import resolve_request_type_value
from app.sync.case_id import commit_case_id, peek_next_case_id
from app.jira.client import JiraAPIError, JiraClient
from app.notify.email import parse_email_list
from app.notify.ticket_created import notify_ticket_created
from app.sync.run_meta import (
    append_truncation_error,
    note_watermark_mod,
    persist_aggregate_sync_meta,
    persist_per_source_sync_meta,
    watermark_meta_key,
)
from app.sync.lock import SyncLockError, sync_process_lock
from app.sync.state import PENDING_JIRA_KEY, SyncState

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKOFF_MS = 120_000

logger = logging.getLogger(__name__)


def _incidents_needing_enrich(
    incidents: list[dict[str, Any]],
    *,
    source_id: str,
    state: SyncState,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for inc in incidents:
        if not isinstance(inc, dict):
            continue
        iid = str(inc.get("incident_id") or "").strip()
        if not iid or state.has_incident(source_id, iid):
            continue
        key = state.get_jira_key(source_id, iid)
        if key and key != PENDING_JIRA_KEY:
            continue
        out.append(inc)
    return out


async def _reconcile_pending_jira(
    jira: JiraClient,
    jira_s: JiraSettings,
    *,
    source_id: str,
    incident_id: str,
) -> str | None:
    project = str(jira_s.jira_project_key or "").strip()
    if not project:
        return None
    try:
        return await jira.find_issue_key_for_cortex_incident(project, incident_id)
    except JiraAPIError as e:
        logger.warning(
            "reconcile pending failed source_id=%s incident_id=%s: %s",
            source_id,
            incident_id,
            e,
        )
        return None


async def _apply_incidents_to_jira(
    incidents: list[dict[str, Any]],
    *,
    source: CortexSource,
    window_start_ms: int,
    state: SyncState,
    settings: Settings,
    jira_s: JiraSettings,
    field_map: FieldMapConfig,
    dry_run: bool,
    jira: JiraClient | None,
    update_watermark: bool,
    cortex_client: CortexClient | None = None,
) -> dict[str, Any]:
    """Create Jira issues for incidents not yet in state; optionally advance modification watermark."""
    source_id = source.source_id
    incidents = sorted(incidents, key=lambda x: int(x.get("modification_time") or 0))
    created: list[dict[str, Any]] = []
    would_create: list[dict[str, Any]] = []
    skipped = 0
    errors: list[dict[str, Any]] = []
    watermark_mod_ms = 0
    dry_preview_seq = 0

    request_type_value: str | None = None
    issue_type_id = str(jira_s.jira_issue_type_id or "").strip()
    if issue_type_id:
        try:
            request_type_value = await resolve_request_type_value(jira_s, issue_type_id=issue_type_id)
        except JiraAPIError:
            request_type_value = None

    enrich_failures = 0
    enriched_by_id: dict[str, dict[str, Any]] = {}
    if cortex_client is not None and (
        settings.sync_fetch_alert_actions or settings.sync_fetch_event_name
    ):
        need_enrich = _incidents_needing_enrich(incidents, source_id=source_id, state=state)
        enriched_by_id, enrich_failures = await enrich_incidents_parallel(
            cortex_client,
            need_enrich,
            alerts_limit=settings.sync_alert_actions_limit,
            include_actions=settings.sync_fetch_alert_actions,
            include_event_name=settings.sync_fetch_event_name,
            concurrency=settings.sync_enrich_concurrency,
        )

    for inc in incidents:
        if not isinstance(inc, dict):
            continue
        mid = int(inc.get("modification_time") or 0)
        iid = str(inc.get("incident_id") or "").strip()
        if not iid:
            continue

        if dry_run:
            if state.has_incident(source_id, iid):
                skipped += 1
                continue
        else:
            claim = state.try_claim(source_id, iid)
            if claim == "synced":
                skipped += 1
                watermark_mod_ms = note_watermark_mod(watermark_mod_ms, mid)
                continue
            if claim == "pending" and jira is not None:
                recovered = await _reconcile_pending_jira(jira, jira_s, source_id=source_id, incident_id=iid)
                if recovered:
                    state.record(source_id, iid, recovered)
                    skipped += 1
                    watermark_mod_ms = note_watermark_mod(watermark_mod_ms, mid)
                    continue

        try:
            work_inc = enriched_by_id.get(iid, inc)
            if dry_run:
                dry_preview_seq += 1
                case_id = peek_next_case_id(
                    state,
                    prefix=settings.sync_case_id_prefix,
                    customer_code=source.customer_code,
                    timezone_name=settings.sync_case_id_timezone,
                    seq_offset=dry_preview_seq,
                )
            else:
                case_id = peek_next_case_id(
                    state,
                    prefix=settings.sync_case_id_prefix,
                    customer_code=source.customer_code,
                    timezone_name=settings.sync_case_id_timezone,
                )
            fields = build_issue_fields(
                work_inc,
                settings=settings,
                jira=jira_s,
                field_map=field_map,
                source_id=source_id,
                customer_code=source.customer_code,
                case_id=case_id,
                request_type_value=request_type_value,
            )
            if dry_run:
                would_create.append(
                    {
                        "source_id": source_id,
                        "incident_id": iid,
                        "case_id": case_id,
                        "summary": str(fields.get("summary") or "")[:200],
                    }
                )
                continue
            assert jira is not None
            res = await jira.create_issue(fields)
            key = str(res.get("key") or "")
            if not key:
                if not dry_run:
                    state.release_claim(source_id, iid)
                errors.append(
                    {"source_id": source_id, "incident_id": iid, "error": "no key in Jira response", "body": res}
                )
                continue
            case_id = commit_case_id(
                state,
                prefix=settings.sync_case_id_prefix,
                customer_code=source.customer_code,
                timezone_name=settings.sync_case_id_timezone,
            )
            state.record(source_id, iid, key)
            created_row: dict[str, Any] = {
                "source_id": source_id,
                "incident_id": iid,
                "case_id": case_id,
                "jira_key": key,
            }
            notify_status = await notify_ticket_created(
                jira_key=key,
                case_id=case_id,
                summary=str(fields.get("summary") or ""),
                customer_code=source.customer_code,
                source_id=source_id,
                external_id=iid,
                severity=str(work_inc.get("severity") or ""),
                event_name=str(work_inc.get("event_name") or ""),
                platform="cortex",
                extra_recipients=parse_email_list(source.notify_emails),
                jira_base_url=str(jira_s.jira_base_url) if jira_s.jira_base_url else None,
                cortex_incident=work_inc,
            )
            if notify_status:
                created_row["notify"] = notify_status
            created.append(created_row)
            watermark_mod_ms = note_watermark_mod(watermark_mod_ms, mid)
        except (JiraAPIError, ValueError) as e:
            if not dry_run:
                state.release_claim(source_id, iid)
            if isinstance(e, JiraAPIError):
                errors.append(
                    {
                        "source_id": source_id,
                        "incident_id": iid,
                        "error": str(e),
                        "http_status": e.status_code,
                        "body": e.body,
                    }
                )
            else:
                errors.append({"source_id": source_id, "incident_id": iid, "error": str(e)})

    if watermark_mod_ms > 0 and not dry_run and update_watermark:
        state.set_meta(watermark_meta_key(source_id), str(watermark_mod_ms))

    out: dict[str, Any] = {
        "ok": not errors,
        "source_id": source_id,
        "dry_run": dry_run,
        "watermark_start_ms": window_start_ms,
        "fetched": len(incidents),
        "created": created,
        "skipped_already_synced": skipped,
        "enrich_failures": enrich_failures,
        "errors": errors,
    }
    if dry_run:
        out["would_create"] = would_create
    persist_per_source_sync_meta(state, source_id, dry_run=dry_run, skipped=skipped, out=out)
    return out


async def _sync_one_source(
    *,
    source: CortexSource,
    settings: Settings,
    jira_s: JiraSettings,
    state: SyncState,
    field_map: FieldMapConfig,
    dry_run: bool,
    jira: JiraClient | None,
) -> dict[str, Any]:
    sid = source.source_id
    now_ms = int(time.time() * 1000)
    raw_watermark = state.get_meta(watermark_meta_key(sid))
    if raw_watermark:
        start_ms = int(raw_watermark) - BACKOFF_MS
    else:
        start_ms = now_ms - settings.sync_lookback_minutes * 60 * 1000

    incidents: list[dict[str, Any]] = []
    search_from = 0
    page = settings.sync_page_size
    max_pages = settings.sync_max_pages
    truncated = False

    async with CortexClient(source, timeout_seconds=source.effective_timeout_seconds(settings)) as client:
        for page_idx in range(max_pages):
            try:
                data = await client.get_incidents(
                    modification_time_from_ms=start_ms,
                    search_from=search_from,
                    search_to=search_from + page,
                )
            except CortexAPIError as e:
                out_err: dict[str, Any] = {
                    "ok": False,
                    "source_id": sid,
                    "error": "cortex",
                    "detail": str(e),
                    "http_status": e.status_code,
                    "dry_run": dry_run,
                    "watermark_start_ms": start_ms,
                    "fetched": len(incidents),
                    "created": [],
                    "skipped_already_synced": 0,
                    "errors": [
                        {"source_id": sid, "scope": "cortex", "detail": str(e), "http_status": e.status_code}
                    ],
                }
                persist_per_source_sync_meta(state, sid, dry_run=dry_run, skipped=0, out=out_err)
                return out_err

            reply = data.get("reply") if isinstance(data.get("reply"), dict) else {}
            batch = reply.get("incidents")
            if not isinstance(batch, list):
                batch = []
            total = reply.get("total_count")
            incidents.extend(batch)
            if not batch:
                break
            search_from += page
            if isinstance(total, int) and search_from >= total:
                break
            if len(batch) < page:
                break
            if page_idx == max_pages - 1:
                more = isinstance(total, int) and search_from < total
                if more or len(batch) >= page:
                    truncated = True
                    logger.warning(
                        "source_id=%s hit max_pages=%s (page_size=%s); incident fetch may be incomplete",
                        sid,
                        max_pages,
                        page,
                    )

        out = await _apply_incidents_to_jira(
            incidents,
            source=source,
            window_start_ms=start_ms,
            state=state,
            settings=settings,
            jira_s=jira_s,
            field_map=field_map,
            dry_run=dry_run,
            jira=jira,
            update_watermark=not dry_run,
            cortex_client=client,
        )
    if truncated:
        append_truncation_error(
            out,
            source_id=sid,
            scope="cortex",
            max_pages=max_pages,
            page_size_env_hint="SYNC_PAGE_SIZE",
        )
    return out


async def _run_cortex_to_jira_sync_locked(*, dry_run: bool = False) -> dict[str, Any]:
    get_settings.cache_clear()
    get_jira_settings.cache_clear()
    settings = get_settings()
    jira_s = get_jira_settings()

    if not jira_s.jira_project_key or (
        not (jira_s.jira_issue_type_id and str(jira_s.jira_issue_type_id).strip())
        and not (jira_s.jira_issue_type_name and str(jira_s.jira_issue_type_name).strip())
    ):
        raise ValueError("Set JIRA_PROJECT_KEY and JIRA_ISSUE_TYPE_ID and/or JIRA_ISSUE_TYPE_NAME in .env")

    state_path = REPO_ROOT / settings.sync_state_db
    state = SyncState(state_path)
    state.init(legacy_source_id=settings.cortex_default_source_id)

    field_map = load_field_map(REPO_ROOT, settings.sync_field_map_path)
    sources = load_cortex_sources(settings, REPO_ROOT)
    jira: JiraClient | None = None if dry_run else JiraClient(jira_s)

    per: list[dict[str, Any]] = []
    all_created: list[dict[str, Any]] = []
    all_would: list[dict[str, Any]] = []
    all_errors: list[dict[str, Any]] = []
    total_fetched = 0
    total_skipped = 0

    for source in sources:
        one = await _sync_one_source(
            source=source,
            settings=settings,
            jira_s=jira_s,
            state=state,
            field_map=field_map,
            dry_run=dry_run,
            jira=jira,
        )
        per.append(one)
        total_fetched += int(one.get("fetched") or 0)
        total_skipped += int(one.get("skipped_already_synced") or 0)
        for row in one.get("created") or []:
            if isinstance(row, dict):
                all_created.append(row)
        for row in one.get("would_create") or []:
            if isinstance(row, dict):
                all_would.append(row)
        for row in one.get("errors") or []:
            if isinstance(row, dict):
                all_errors.append(row)

    merged: dict[str, Any] = {
        "ok": all(x.get("ok") for x in per) if per else True,
        "dry_run": dry_run,
        "sources": per,
        "fetched": total_fetched,
        "created": all_created,
        "skipped_already_synced": total_skipped,
        "errors": all_errors,
    }
    if len(per) == 1:
        merged["watermark_start_ms"] = per[0].get("watermark_start_ms")
    else:
        merged["watermark_start_ms"] = None
    if dry_run:
        merged["would_create"] = all_would
    persist_aggregate_sync_meta(state, dry_run=dry_run, skipped_total=total_skipped, out=merged)
    return merged


async def run_cortex_to_jira_sync(*, dry_run: bool = False) -> dict[str, Any]:
    settings = get_settings()
    lock_path = REPO_ROOT / settings.sync_state_db
    lock_path = lock_path.with_suffix(lock_path.suffix + ".lock")
    try:
        with sync_process_lock(lock_path):
            return await _run_cortex_to_jira_sync_locked(dry_run=dry_run)
    except SyncLockError as e:
        return {
            "ok": False,
            "dry_run": dry_run,
            "error": "sync_lock",
            "detail": str(e),
            "sources": [],
            "fetched": 0,
            "created": [],
            "skipped_already_synced": 0,
            "errors": [{"scope": "sync_lock", "detail": str(e)}],
        }


async def _run_cortex_to_jira_sync_creation_range_locked(
    *,
    creation_start_ms: int,
    creation_end_ms: int,
    dry_run: bool = False,
    update_watermark: bool = False,
    source_id_filter: str | None = None,
) -> dict[str, Any]:
    """Fetch incidents by Cortex creation_time window and apply the same Jira create path as poll sync.

    By default does **not** advance ``last_max_mod_ms:<source_id>`` so scheduled modification_time sync
    is unaffected; pass ``update_watermark=True`` to align the watermark with processed incidents.
    """
    if creation_end_ms < creation_start_ms:
        raise ValueError("creation_end_ms must be >= creation_start_ms")

    get_settings.cache_clear()
    get_jira_settings.cache_clear()
    settings = get_settings()
    jira_s = get_jira_settings()

    if not jira_s.jira_project_key or (
        not (jira_s.jira_issue_type_id and str(jira_s.jira_issue_type_id).strip())
        and not (jira_s.jira_issue_type_name and str(jira_s.jira_issue_type_name).strip())
    ):
        raise ValueError("Set JIRA_PROJECT_KEY and JIRA_ISSUE_TYPE_ID and/or JIRA_ISSUE_TYPE_NAME in .env")

    state_path = REPO_ROOT / settings.sync_state_db
    state = SyncState(state_path)
    state.init(legacy_source_id=settings.cortex_default_source_id)

    field_map = load_field_map(REPO_ROOT, settings.sync_field_map_path)
    sources = load_cortex_sources(settings, REPO_ROOT)
    if source_id_filter:
        src = get_source_by_id(sources, source_id_filter)
        if src is None:
            known = ", ".join(sorted(s.source_id for s in sources))
            raise ValueError(f"Unknown source_id {source_id_filter!r}. Configured: {known}")
        sources = [src]

    jira: JiraClient | None = None if dry_run else JiraClient(jira_s)

    per: list[dict[str, Any]] = []
    all_created: list[dict[str, Any]] = []
    all_would: list[dict[str, Any]] = []
    all_errors: list[dict[str, Any]] = []
    total_fetched = 0
    total_skipped = 0

    for source in sources:
        sid = source.source_id
        async with CortexClient(
            source, timeout_seconds=source.effective_timeout_seconds(settings)
        ) as client:
            try:
                incidents = await fetch_incidents_creation_time_range(
                    client,
                    start_ms=creation_start_ms,
                    end_ms=creation_end_ms,
                    page_size=settings.sync_page_size,
                )
            except CortexAPIError as e:
                out_err: dict[str, Any] = {
                    "ok": False,
                    "source_id": sid,
                    "error": "cortex",
                    "detail": str(e),
                    "http_status": e.status_code,
                    "dry_run": dry_run,
                    "watermark_start_ms": creation_start_ms,
                    "creation_time_from_ms": creation_start_ms,
                    "creation_time_to_ms": creation_end_ms,
                    "fetched": 0,
                    "created": [],
                    "skipped_already_synced": 0,
                    "errors": [
                        {"source_id": sid, "scope": "cortex", "detail": str(e), "http_status": e.status_code}
                    ],
                }
                persist_per_source_sync_meta(state, sid, dry_run=dry_run, skipped=0, out=out_err)
                per.append(out_err)
                continue

            one = await _apply_incidents_to_jira(
                incidents,
                source=source,
                window_start_ms=creation_start_ms,
                state=state,
                settings=settings,
                jira_s=jira_s,
                field_map=field_map,
                dry_run=dry_run,
                jira=jira,
                update_watermark=update_watermark,
                cortex_client=client,
            )
        one["creation_time_from_ms"] = creation_start_ms
        one["creation_time_to_ms"] = creation_end_ms
        per.append(one)
        total_fetched += int(one.get("fetched") or 0)
        total_skipped += int(one.get("skipped_already_synced") or 0)
        for row in one.get("created") or []:
            if isinstance(row, dict):
                all_created.append(row)
        for row in one.get("would_create") or []:
            if isinstance(row, dict):
                all_would.append(row)
        for row in one.get("errors") or []:
            if isinstance(row, dict):
                all_errors.append(row)

    merged: dict[str, Any] = {
        "ok": all(x.get("ok") for x in per) if per else True,
        "dry_run": dry_run,
        "sources": per,
        "fetched": total_fetched,
        "created": all_created,
        "skipped_already_synced": total_skipped,
        "errors": all_errors,
        "creation_time_from_ms": creation_start_ms,
        "creation_time_to_ms": creation_end_ms,
        "sync_mode": "creation_time_range",
        "update_watermark": update_watermark,
    }
    if len(per) == 1:
        merged["watermark_start_ms"] = per[0].get("watermark_start_ms")
    else:
        merged["watermark_start_ms"] = None
    if dry_run:
        merged["would_create"] = all_would
    persist_aggregate_sync_meta(state, dry_run=dry_run, skipped_total=total_skipped, out=merged)
    return merged


async def run_cortex_to_jira_sync_creation_range(
    *,
    creation_start_ms: int,
    creation_end_ms: int,
    dry_run: bool = False,
    update_watermark: bool = False,
    source_id_filter: str | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    lock_path = REPO_ROOT / settings.sync_state_db
    lock_path = lock_path.with_suffix(lock_path.suffix + ".lock")
    try:
        with sync_process_lock(lock_path):
            return await _run_cortex_to_jira_sync_creation_range_locked(
                creation_start_ms=creation_start_ms,
                creation_end_ms=creation_end_ms,
                dry_run=dry_run,
                update_watermark=update_watermark,
                source_id_filter=source_id_filter,
            )
    except SyncLockError as e:
        return {
            "ok": False,
            "dry_run": dry_run,
            "error": "sync_lock",
            "detail": str(e),
            "sync_mode": "creation_time_range",
            "sources": [],
            "fetched": 0,
            "created": [],
            "skipped_already_synced": 0,
            "errors": [{"scope": "sync_lock", "detail": str(e)}],
            "creation_time_from_ms": creation_start_ms,
            "creation_time_to_ms": creation_end_ms,
            "update_watermark": update_watermark,
        }
