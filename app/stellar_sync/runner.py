"""Poll Stellar Cyber cases by modified_at and create Jira issues once per case_id."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from app.config import StellarSettings, get_jira_settings, get_stellar_settings
from app.jira.client import JiraAPIError, JiraClient
from app.notify.ticket_created import notify_ticket_created
from app.stellar.client import StellarAPIError, StellarClient
from app.stellar.http_errors import inbound_stellar_unreachable, stellar_error_dict
from app.stellar.jira_draft import build_jira_issue_fields
from app.stellar.jira_assignee_update import apply_stellar_assignee_to_jira
from app.stellar.jira_status_update import apply_stellar_status_to_jira
from app.stellar.tenant_code import customer_code_from_case
from app.sync.case_id import commit_case_id, peek_next_case_id
from app.sync.lock import SyncLockError, sync_process_lock
from app.sync.run_meta import (
    append_truncation_error,
    note_watermark_mod,
    persist_per_source_sync_meta,
    watermark_meta_key,
)
from app.sync.state import SyncState

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKOFF_MS = 120_000

logger = logging.getLogger(__name__)


async def _reconcile_pending_jira(
    jira: JiraClient,
    st: StellarSettings,
    *,
    source_id: str,
    case_id: str,
) -> str | None:
    project = str(st.stellar_jira_project_key or "").strip()
    if not project:
        return None
    try:
        return await jira.find_issue_key_for_stellar_case(project, case_id)
    except JiraAPIError as e:
        logger.warning(
            "reconcile pending failed source_id=%s case_id=%s: %s",
            source_id,
            case_id,
            e,
        )
        return None


def _validate_stellar_jira_config(st: StellarSettings) -> None:
    if not st.stellar_base_url or not st.stellar_api_key:
        raise ValueError("Set STELLAR_BASE_URL and STELLAR_API_KEY in .env")
    jira = get_jira_settings()
    if not jira.jira_base_url or not jira.jira_user_email or not jira.jira_api_token:
        raise ValueError("Set JIRA_BASE_URL, JIRA_USER_EMAIL, and JIRA_API_TOKEN for Stellar→Jira create")
    if not (st.stellar_jira_project_key or "").strip():
        raise ValueError("Set STELLAR_JIRA_PROJECT_KEY (e.g. AIXSOC)")
    if not (st.stellar_jira_issue_type_id or "").strip():
        raise ValueError("Set STELLAR_JIRA_ISSUE_TYPE_ID")


async def _apply_cases_to_jira(
    cases: list[dict[str, Any]],
    *,
    source_id: str,
    window_start_ms: int,
    state: SyncState,
    st: StellarSettings,
    dry_run: bool,
    jira: JiraClient | None,
    client: StellarClient,
    update_watermark: bool,
) -> dict[str, Any]:
    created: list[dict[str, Any]] = []
    would_create: list[dict[str, Any]] = []
    status_updated: list[dict[str, Any]] = []
    assignee_updated: list[dict[str, Any]] = []
    skipped = 0
    errors: list[dict[str, Any]] = []
    watermark_mod_ms = 0
    dry_preview_seq = 0

    proj = st.stellar_jira_project_key or "AIXSOC"
    itype_id = st.stellar_jira_issue_type_id or "10092"
    sev_field = st.stellar_jira_severity_field or "customfield_10057"
    status_field = st.stellar_jira_status_field or "customfield_10061"
    alert_field = st.stellar_jira_alert_name_field or "customfield_10122"
    res_tag_field = (st.stellar_jira_resolution_tag_field or "").strip() or None
    case_field = st.stellar_case_id_jira_field or "customfield_10060"

    for case in cases:
        if not isinstance(case, dict):
            continue
        cid = str(case.get("_id") or "").strip()
        if not cid:
            continue
        mid = int(case.get("modified_at") or 0)

        if dry_run:
            if state.has_incident(source_id, cid):
                skipped += 1
                watermark_mod_ms = note_watermark_mod(watermark_mod_ms, mid)
                continue
        else:
            claim = state.try_claim(source_id, cid)
            if claim == "synced":
                watermark_mod_ms = note_watermark_mod(watermark_mod_ms, mid)
                jkey = state.get_jira_key(source_id, cid) if jira is not None else None
                if jira is not None and jkey:
                    if st.stellar_sync_stellar_to_jira_status and str(case.get("status") or "").strip():
                        try:
                            one = await apply_stellar_status_to_jira(
                                jira=jira,
                                issue_key=jkey,
                                stellar_status=str(case.get("status") or ""),
                                st=st,
                                dry_run=False,
                            )
                            if one.get("updated"):
                                status_updated.append(
                                    {
                                        "source_id": source_id,
                                        "case_id": cid,
                                        "jira_key": jkey,
                                        "stellar_status": one.get("actions", {}).get("stellar_status"),
                                        "actions": one.get("actions"),
                                    }
                                )
                            elif one.get("skipped") and one.get("reason") == "no_transition":
                                logger.warning(
                                    "stellar→jira status: no workflow transition case_id=%s jira=%s stellar_status=%s %s",
                                    cid,
                                    jkey,
                                    case.get("status"),
                                    one.get("actions"),
                                )
                            elif one.get("skipped") and one.get("reason") not in (
                                "already_in_sync",
                                "workflow_sync_disabled",
                                "unmapped_stellar_status",
                            ):
                                logger.info(
                                    "stellar→jira status skipped case_id=%s jira=%s reason=%s",
                                    cid,
                                    jkey,
                                    one.get("reason"),
                                )
                        except JiraAPIError as e:
                            errors.append(
                                {
                                    "source_id": source_id,
                                    "case_id": cid,
                                    "jira_key": jkey,
                                    "scope": "stellar_to_jira_status",
                                    "error": str(e),
                                    "http_status": e.status_code,
                                    "body": e.body,
                                }
                            )
                    if st.stellar_sync_stellar_to_jira_assignee:
                        try:
                            aone = await apply_stellar_assignee_to_jira(
                                jira=jira,
                                issue_key=jkey,
                                case=case,
                                dry_run=False,
                            )
                            if aone.get("updated"):
                                assignee_updated.append(
                                    {
                                        "source_id": source_id,
                                        "case_id": cid,
                                        "jira_key": jkey,
                                        "assignee": aone.get("assignee"),
                                    }
                                )
                            elif aone.get("skipped") and aone.get("reason") not in (
                                "already_in_sync",
                                "stellar_unassigned",
                            ):
                                logger.info(
                                    "stellar→jira assignee skipped case_id=%s jira=%s reason=%s",
                                    cid,
                                    jkey,
                                    aone.get("reason"),
                                )
                        except JiraAPIError as e:
                            errors.append(
                                {
                                    "source_id": source_id,
                                    "case_id": cid,
                                    "jira_key": jkey,
                                    "scope": "stellar_to_jira_assignee",
                                    "error": str(e),
                                    "http_status": e.status_code,
                                    "body": e.body,
                                }
                            )
                skipped += 1
                continue
            if claim == "pending" and jira is not None:
                recovered = await _reconcile_pending_jira(
                    jira, st, source_id=source_id, case_id=cid
                )
                if recovered:
                    state.record(source_id, cid, recovered)
                    skipped += 1
                    watermark_mod_ms = note_watermark_mod(watermark_mod_ms, mid)
                    continue

        try:
            customer_code = customer_code_from_case(case, default=st.stellar_default_customer_code)
            bundle: dict[str, Any] = {"case_id": cid, "case": case}
            if not dry_run:
                bundle = await client.fetch_case_bundle(cid)

            if dry_run:
                dry_preview_seq += 1
                middleware_case_id = peek_next_case_id(
                    state,
                    prefix=st.stellar_case_id_prefix,
                    customer_code=customer_code,
                    timezone_name=st.stellar_case_id_timezone,
                    seq_offset=dry_preview_seq,
                )
            else:
                middleware_case_id = peek_next_case_id(
                    state,
                    prefix=st.stellar_case_id_prefix,
                    customer_code=customer_code,
                    timezone_name=st.stellar_case_id_timezone,
                )

            fields = build_jira_issue_fields(
                project_key=proj,
                issue_type_id=itype_id,
                severity_field_id=sev_field,
                status_field_id=status_field,
                alert_name_field_id=alert_field,
                resolution_tag_field_id=res_tag_field,
                case_id_jira_field=case_field,
                summary_template=st.stellar_summary_template,
                customer_code=customer_code,
                middleware_case_id=middleware_case_id,
                case=case,
                bundle=bundle,
            )

            if dry_run:
                would_create.append(
                    {
                        "source_id": source_id,
                        "case_id": cid,
                        "middleware_case_id": middleware_case_id,
                        "summary": str(fields.get("summary") or "")[:200],
                    }
                )
                continue

            assert jira is not None
            res = await jira.create_issue(fields)
            key = str(res.get("key") or "")
            if not key:
                state.release_claim(source_id, cid)
                errors.append({"source_id": source_id, "case_id": cid, "error": "no key in Jira response"})
                continue

            middleware_case_id = commit_case_id(
                state,
                prefix=st.stellar_case_id_prefix,
                customer_code=customer_code,
                timezone_name=st.stellar_case_id_timezone,
            )
            state.record(source_id, cid, key)
            jira_s = get_jira_settings()
            created_row: dict[str, Any] = {
                "source_id": source_id,
                "case_id": cid,
                "middleware_case_id": middleware_case_id,
                "jira_key": key,
            }
            notify_status = await notify_ticket_created(
                jira_key=key,
                case_id=middleware_case_id,
                summary=str(fields.get("summary") or ""),
                customer_code=customer_code,
                source_id=source_id,
                external_id=cid,
                severity=str(case.get("severity") or ""),
                event_name=str(case.get("name") or ""),
                platform="stellar",
                jira_base_url=str(jira_s.jira_base_url) if jira_s.jira_base_url else None,
                stellar_case=case,
                stellar_bundle=bundle,
            )
            if notify_status:
                created_row["notify"] = notify_status
            created.append(created_row)
            watermark_mod_ms = note_watermark_mod(watermark_mod_ms, mid)
        except (JiraAPIError, StellarAPIError, ValueError) as e:
            if not dry_run:
                state.release_claim(source_id, cid)
            extra: dict[str, Any] = {"source_id": source_id, "case_id": cid, "error": str(e)}
            if isinstance(e, JiraAPIError):
                extra["http_status"] = e.status_code
                extra["body"] = e.body
            errors.append(extra)

    if watermark_mod_ms > 0 and not dry_run and update_watermark:
        state.set_meta(watermark_meta_key(source_id), str(watermark_mod_ms))

    out: dict[str, Any] = {
        "ok": not errors,
        "source_id": source_id,
        "dry_run": dry_run,
        "watermark_start_ms": window_start_ms,
        "fetched": len(cases),
        "created": created,
        "skipped_already_synced": skipped,
        "status_updated": status_updated,
        "assignee_updated": assignee_updated,
        "errors": errors,
    }
    if dry_run:
        out["would_create"] = would_create
    persist_per_source_sync_meta(state, source_id, dry_run=dry_run, skipped=skipped, out=out)
    return out


async def _run_stellar_to_jira_sync_locked(*, dry_run: bool = False) -> dict[str, Any]:
    get_stellar_settings.cache_clear()
    get_jira_settings.cache_clear()
    st = get_stellar_settings()
    _validate_stellar_jira_config(st)

    source_id = (st.stellar_poll_source_id or "stellar").strip() or "stellar"
    state_path = REPO_ROOT / st.stellar_sync_state_db
    state = SyncState(state_path)
    state.init(legacy_source_id=source_id)

    now_ms = int(time.time() * 1000)
    raw_watermark = state.get_meta(watermark_meta_key(source_id))
    if raw_watermark:
        start_ms = int(raw_watermark) - BACKOFF_MS
    else:
        start_ms = now_ms - st.stellar_sync_lookback_minutes * 60 * 1000

    jira: JiraClient | None = None if dry_run else JiraClient(get_jira_settings())
    max_pages = st.stellar_sync_max_pages
    truncated = False

    async with StellarClient(
        base_url=str(st.stellar_base_url).rstrip("/"),
        api_key=st.stellar_api_key or "",
        timeout_seconds=st.stellar_timeout_seconds,
        verify_tls=st.stellar_tls_verify,
        tenant_id=st.stellar_tenant_id,
        http_max_retries=st.stellar_http_max_retries,
    ) as client:
        try:
            cases, truncated = await client.fetch_cases_modified_since(
                start_ms,
                page_size=st.stellar_sync_page_size,
                max_pages=max_pages,
            )
        except StellarAPIError as e:
            err_entry = stellar_error_dict(e, source_id=source_id)
            out_err: dict[str, Any] = {
                "ok": False,
                "source_id": source_id,
                "error": "stellar",
                "detail": str(e),
                "http_status": e.status_code,
                "error_type": e.error_type,
                "dry_run": dry_run,
                "watermark_start_ms": start_ms,
                "fetched": 0,
                "created": [],
                "skipped_already_synced": 0,
                "errors": [err_entry],
            }
            persist_per_source_sync_meta(state, source_id, dry_run=dry_run, skipped=0, out=out_err)
            return out_err

        out = await _apply_cases_to_jira(
            cases,
            source_id=source_id,
            window_start_ms=start_ms,
            state=state,
            st=st,
            dry_run=dry_run,
            jira=jira,
            client=client,
            update_watermark=not dry_run,
        )

    if truncated:
        append_truncation_error(
            out,
            source_id=source_id,
            scope="stellar",
            max_pages=max_pages,
            page_size_env_hint="STELLAR_SYNC_PAGE_SIZE",
        )
    return out


async def run_stellar_to_jira_sync(*, dry_run: bool = False) -> dict[str, Any]:
    get_stellar_settings.cache_clear()
    st = get_stellar_settings()
    lock_path = REPO_ROOT / st.stellar_sync_state_db
    lock_path = lock_path.with_suffix(lock_path.suffix + ".lock")
    try:
        with sync_process_lock(lock_path):
            return await _run_stellar_to_jira_sync_locked(dry_run=dry_run)
    except SyncLockError as e:
        return {
            "ok": False,
            "dry_run": dry_run,
            "error": "sync_lock",
            "detail": str(e),
            "source_id": st.stellar_poll_source_id or "stellar",
            "fetched": 0,
            "created": [],
            "skipped_already_synced": 0,
            "errors": [{"scope": "sync_lock", "detail": str(e)}],
        }
