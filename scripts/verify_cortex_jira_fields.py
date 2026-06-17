#!/usr/bin/env python3
"""
Cross-check Cortex incident fields vs Jira create screen fields for a project + issue type.

Uses:
  - One Cortex incident sample (get_incidents)
  - Jira Cloud GET /rest/api/3/issue/createmeta and per-issuetype create field metadata

Configure JIRA_PROJECT_KEY and JIRA_ISSUE_TYPE_NAME or JIRA_ISSUE_TYPE_ID in .env (or --project / --issue-type / --issue-type-id).

Optional: --map config/cortex_jira_field_map.json  (cortex incident JSON key -> Jira field id)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import get_jira_settings, get_settings  # noqa: E402
from app.sync.case_id import peek_next_case_id  # noqa: E402
from app.sync.state import SyncState  # noqa: E402
from app.cortex.alert_actions import enrich_incident_from_extra  # noqa: E402
from app.cortex.client import CortexAPIError, CortexClient  # noqa: E402
from app.cortex.sources import get_source_by_id, load_cortex_sources  # noqa: E402
from app.jira.build_issue import format_affected_hosts, format_affected_users  # noqa: E402


def _norm(s: str) -> str:
    return "".join(s.lower().split())


def _format_string_list_field(val: Any) -> str:
    if not isinstance(val, list):
        return str(val).strip() if val else ""
    parts = [str(x).strip() for x in val if x is not None and str(x).strip()]
    return ", ".join(parts)


def _case_id_preview(source_id: str | None) -> str:
    try:
        settings = get_settings()
        sources = load_cortex_sources(settings, ROOT)
        if source_id:
            src = get_source_by_id(sources, source_id)
            if src is None:
                return "(unknown source_id)"
        else:
            src = sources[0]
        state_path = ROOT / settings.sync_state_db
        state = SyncState(state_path)
        state.init(legacy_source_id=settings.cortex_default_source_id)
        nxt = peek_next_case_id(
            state,
            prefix=settings.sync_case_id_prefix,
            customer_code=src.customer_code,
            timezone_name=settings.sync_case_id_timezone,
        )
        return f"(next) {nxt}"
    except Exception as e:
        return f"(preview err: {e})"


def _cortex_sample_display(ckey: str, incident: dict[str, Any], *, source_id: str | None = None) -> str:
    """Human-readable sample; hosts/users use the same formatting as Jira create."""
    if ckey == "hosts":
        text = format_affected_hosts(incident).replace("\n", ", ")
        return text or "(empty)"
    if ckey == "users":
        text = format_affected_users(incident).replace("\n", ", ")
        return text or "(empty)"
    if ckey in ("mitre_tactics_ids_and_names", "mitre_techniques_ids_and_names", "alert_actions"):
        text = _format_string_list_field(incident.get(ckey)).replace("\n", ", ")
        return text or "(empty)"
    v = incident.get(ckey)
    s = repr(v)
    return (s[:37] + "…") if len(s) > 40 else s


def _jira_auth(j) -> tuple[str, str]:
    if not j.jira_base_url or not j.jira_user_email or not j.jira_api_token:
        raise SystemExit("Missing JIRA_BASE_URL, JIRA_USER_EMAIL, or JIRA_API_TOKEN in .env")
    return str(j.jira_user_email), str(j.jira_api_token)


def _fetch_createmeta(j, project: str, issue_type_name: str | None) -> dict[str, Any]:
    base = str(j.jira_base_url).rstrip("/")
    url = f"{base}/rest/api/3/issue/createmeta"
    params: dict[str, Any] = {
        "projectKeys": project,
        "expand": "projects.issuetypes.fields",
    }
    nm = issue_type_name.strip() if isinstance(issue_type_name, str) else ""
    if nm:
        params["issuetypeNames"] = nm
    r = httpx.get(url, auth=_jira_auth(j), params=params, timeout=60.0)
    if r.status_code != 200:
        raise SystemExit(f"Jira createmeta HTTP {r.status_code}: {r.text[:500]}")
    return r.json()


def _print_jira_issue_types(j, project: str, *, types_cache: list[dict[str, Any]] | None = None) -> None:
    """Print issue type name + id cheatsheet for JIRA_ISSUE_TYPE_NAME / *_TYPE_ID."""

    types: list[Any]
    if types_cache is not None:
        types = types_cache
    else:
        base = str(j.jira_base_url).rstrip("/")
        url = f"{base}/rest/api/3/project/{project}"
        r = httpx.get(url, auth=_jira_auth(j), timeout=60.0)
        if r.status_code != 200:
            print(f"Could not list issue types (HTTP {r.status_code}): {r.text[:300]}", file=sys.stderr)
            return
        data = r.json()
        xs = data.get("issueTypes")
        types = xs if isinstance(xs, list) else []
    print(f"\nIssue types in project {project!r} (use exact 'name' in JIRA_ISSUE_TYPE_NAME or --issue-type):\n")
    for it in types:
        if isinstance(it, dict):
            print(f"  name={it.get('name')!r}\t id={it.get('id')!r}")
    if not types:
        print("  (none returned — check project key and permissions)")
    print("\nAdd to .env (exact name, including spaces and /):")
    if types and isinstance(types[0], dict) and types[0].get("name"):
        ex = types[0]["name"]
        ex_id = types[0].get("id")
        print(f'  JIRA_ISSUE_TYPE_NAME="{ex}"')
        if ex_id is not None:
            print(f"  JIRA_ISSUE_TYPE_ID={ex_id}")
    print("Or run:")
    print(f'  ./Tools/run field-map --project {project} --issue-type-id "<paste id>"')


def _stderr_issue_type_name_not_in_project(
    project_key: str, configured_name: str, project_types: list[Any]
) -> None:
    print("", file=sys.stderr)
    print(
        f"jira_issue_type_name_mismatch: {configured_name!r} does not exist under project {project_key!r}.",
        file=sys.stderr,
    )
    print(
        "(Names like Security Alert/Incidents are not global — only the types defined on THIS project work.)",
        file=sys.stderr,
    )
    print("\nIssue types YOU can pick (exact name → id):\n", file=sys.stderr)
    for it in project_types:
        if isinstance(it, dict):
            print(f"  name={it.get('name')!r}\t id={it.get('id')!r}", file=sys.stderr)
    first = next((it for it in project_types if isinstance(it, dict) and it.get("name")), None)
    print("\nUpdate .env, for example:", file=sys.stderr)
    if first and isinstance(first, dict):
        nm, iid = first.get("name"), first.get("id")
        print(f'  JIRA_ISSUE_TYPE_NAME="{nm}"', file=sys.stderr)
        if iid is not None:
            print(f"  JIRA_ISSUE_TYPE_ID={iid}", file=sys.stderr)
    print("Then: ./Tools/run field-map\n", file=sys.stderr)


def _exit_config_help(j, project: str | None, issue_type: str | None, issue_type_id: str | None) -> None:
    print(
        "From .env we have:\n"
        f"  JIRA_PROJECT_KEY={project!r}\n"
        f"  JIRA_ISSUE_TYPE_NAME={issue_type!r}\n"
        f"  JIRA_ISSUE_TYPE_ID={issue_type_id!r}\n",
        file=sys.stderr,
    )
    if not project:
        print(
            "Set JIRA_PROJECT_KEY in /opt/ticket-api/.env (e.g. XSOC), or pass --project XSOC",
            file=sys.stderr,
        )
        raise SystemExit(1)
    if not (issue_type_id and issue_type_id.strip()) and not (issue_type and issue_type.strip()):
        _print_jira_issue_types(j, project)
        raise SystemExit(
            "Set JIRA_ISSUE_TYPE_NAME **or** JIRA_ISSUE_TYPE_ID (recommended if createmeta-by-name fails), "
            "or pass --issue-type / --issue-type-id."
        )


def _fetch_project_issue_types(j, project: str) -> list[dict[str, Any]]:
    base = str(j.jira_base_url).rstrip("/")
    url = f"{base}/rest/api/3/project/{project}"
    r = httpx.get(url, auth=_jira_auth(j), timeout=60.0)
    if r.status_code != 200:
        raise SystemExit(f"Jira GET project HTTP {r.status_code}: {r.text[:400]}")
    data = r.json()
    xs = data.get("issueTypes")
    return xs if isinstance(xs, list) else []


def _issue_type_name_to_id(types: list[Any], wanted: str | None) -> str | None:
    if not wanted or not str(wanted).strip():
        return None
    w = str(wanted).strip()
    wf = w.casefold()
    for it in types:
        if not isinstance(it, dict):
            continue
        nm = str(it.get("name") or "").strip()
        if nm == w or nm.casefold() == wf:
            rid = it.get("id")
            return str(rid) if rid is not None else None
    return None


def _flatten_legacy_fields(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for p in data.get("projects") or []:
        for it in p.get("issuetypes") or []:
            fb = it.get("fields") or {}
            if isinstance(fb, dict):
                for fid, meta in fb.items():
                    if isinstance(meta, dict):
                        out[str(fid)] = meta
    return out


def _flatten_paged_issue_type_fields(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    bucket = payload.get("fields")
    if isinstance(bucket, list):
        for item in bucket:
            if not isinstance(item, dict):
                continue
            fid = str(item.get("fieldId") or item.get("key") or "")
            if fid:
                out[fid] = item
    elif isinstance(bucket, dict):
        for fid, meta in bucket.items():
            if isinstance(meta, dict):
                out[str(fid)] = meta
    return out


def _fetch_create_fields_by_issuetype_id(j, project: str, issue_type_id: str) -> dict[str, dict[str, Any]]:
    """Preferred on Jira Cloud when legacy ``…/issue/createmeta?…`` returns empty ``fields``."""
    base = str(j.jira_base_url).rstrip("/")
    auth = _jira_auth(j)
    out: dict[str, dict[str, Any]] = {}
    start = 0
    page = 200  # Jira Cloud caps maxResults at 200 for this endpoint
    while True:
        url = f"{base}/rest/api/3/issue/createmeta/{project}/issuetypes/{issue_type_id}"
        r = httpx.get(url, auth=auth, params={"startAt": start, "maxResults": page}, timeout=90.0)
        if r.status_code != 200:
            raise SystemExit(f"Jira createmeta by issuetype HTTP {r.status_code}: {r.text[:600]}")
        data = r.json()
        chunk = _flatten_paged_issue_type_fields(data)
        out.update(chunk)
        total_raw = data.get("total")
        raw_fields = data.get("fields")
        n = len(raw_fields) if isinstance(raw_fields, list) else len(chunk)
        if not isinstance(total_raw, int):
            break
        start += n
        if start >= total_raw or n == 0:
            break
    return out


def _resolve_createmeta_fields(j, project: str, issue_type_name: str | None, issue_type_id: str | None) -> dict[str, dict[str, Any]]:
    """Legacy query merged with GET …/issue/createmeta/{project}/issuetypes/{id} (recommended on Jira Cloud)."""
    legacy = _fetch_createmeta(j, project, issue_type_name)
    merged = _flatten_legacy_fields(legacy)

    project_types = _fetch_project_issue_types(j, project)
    wanted_nm = issue_type_name.strip() if isinstance(issue_type_name, str) else ""
    tid = (issue_type_id or "").strip() if isinstance(issue_type_id, str) else ""
    resolved_from_name = _issue_type_name_to_id(project_types, wanted_nm if wanted_nm else None)
    nid = (tid or None) or resolved_from_name

    name_mismatch = bool(wanted_nm and not tid and resolved_from_name is None)
    if name_mismatch:
        _stderr_issue_type_name_not_in_project(project, wanted_nm, project_types)

    if nid:
        by_id = _fetch_create_fields_by_issuetype_id(j, project, nid)
        if by_id:
            return by_id

    if merged:
        return merged

    if not legacy.get("projects"):
        print("", file=sys.stderr)
        print("createmeta returned no projects — check JIRA_PROJECT_KEY and API user permissions.", file=sys.stderr)
    if not name_mismatch:
        print("", file=sys.stderr)
        print("Still no metadata for this issue type. Set JIRA_ISSUE_TYPE_ID (see ``id`` below) or fix the name.", file=sys.stderr)
        _print_jira_issue_types(j, project, types_cache=project_types)
    return {}


_SPLIT_FIELD_LABEL = re.compile(r"[/｜|／]")


def _meta_display_strings(meta: dict[str, Any], *, fid: str) -> list[str]:
    """Labels returned by legacy vs paged createmeta differ; collect all plausible display strings."""
    texts: list[str] = []
    for k in ("name", "label", "customName"):
        v = meta.get(k)
        if isinstance(v, str) and v.strip():
            texts.append(v)
    if isinstance(meta.get("key"), str) and meta["key"].strip():
        texts.append(meta["key"])
    if not texts and fid:
        texts.append(fid)
    return texts


def _find_jira_field_by_names(fields: dict[str, dict[str, Any]], names: list[str]) -> tuple[str | None, str | None]:
    """Match full normalized name or slash-delimited segments (half/fullwidth slash)."""
    targets = {_norm(n) for n in names if n.strip()}
    for fid, meta in fields.items():
        for text in _meta_display_strings(meta, fid=fid):
            nn = _norm(text)
            if nn in targets:
                nm = str(meta.get("name") or meta.get("label") or text)
                return fid, nm
    for fid, meta in fields.items():
        nm_out = str(meta.get("name") or meta.get("label") or fid)
        for text in _meta_display_strings(meta, fid=fid):
            for seg in _SPLIT_FIELD_LABEL.split(text):
                sn = _norm(seg)
                if sn and sn in targets:
                    return fid, nm_out
    return None, None


# (doc label, cortex incident key or None for middleware-only, jira name candidates)
ROWS: list[tuple[str, str | None, list[str]]] = [
    ("Case ID", None, ["Case ID", "Case id", "個案編號", "案件編號"]),
    ("Source", None, ["Source", "來源", "偵測來源"]),
    (
        "XDR Incident ID",
        "incident_id",
        ["XDR Incident ID", "Incident ID", "XDR Incident", "事件編號"],
    ),
    ("Severity", "severity", ["Severity", "XDR Severity", "嚴重程度"]),
    ("Status", "status", ["Status", "XDR Status", "Incident Status", "事件狀態"]),
    (
        "Detection Time",
        "creation_time",
        ["Detection Time", "detection time", "Detection time", "偵測時間"],
    ),
    ("Affected hosts", "hosts", ["受影響主機", "Affected Host", "Affected Hosts"]),
    ("Affected users", "users", ["受影響使用者", "Affected User", "Affected Users"]),
    (
        "MITRE Tactics",
        "mitre_tactics_ids_and_names",
        ["MITRE Tactics", "Mitre Tactics", "MITRE Tactic"],
    ),
    (
        "MITRE Techniques",
        "mitre_techniques_ids_and_names",
        ["MITRE Techniques", "Mitre Techniques", "MITRE Technique"],
    ),
    (
        "Alert name (primary)",
        "event_name",
        ["告警名稱", "Alert Name"],
    ),
    (
        "Containment actions",
        "alert_actions",
        ["遏制行動", "Containment Action", "Containment Actions"],
    ),
]

# Populated via get_incident_extra_data during sync, not on get_incidents sample.
OPTIONAL_ENRICHED_ROW_LABELS = frozenset({"Alert name (primary)", "Containment actions"})

# No matching Jira create field is acceptable; value is written to issue description only.
OPTIONAL_ROW_LABELS = frozenset({"XDR Incident ID"})


def _print_jira_fields_hint(fields: dict[str, dict[str, Any]], *, limit: int = 60) -> None:
    lines: list[tuple[str, str]] = []
    for fid, meta in fields.items():
        label = ""
        for k in ("name", "label"):
            v = meta.get(k)
            if isinstance(v, str) and v.strip():
                label = v.strip()
                break
        lines.append((str(fid), label or fid))
    lines.sort(key=lambda x: x[0])
    print(f"\nJira fields on create screen ({len(lines)} total, showing up to {limit}) — map by customfield_* in cortex_jira_field_map.json:")
    for fid, label in lines[:limit]:
        print(f"  {fid}\t{label}")
    if len(lines) > limit:
        print(f"  … (+{len(lines) - limit} more)")


async def _sample_incident(source_id: str | None) -> dict[str, Any]:
    get_settings.cache_clear()
    s = get_settings()
    sources = load_cortex_sources(s, ROOT)
    if source_id:
        src = get_source_by_id(sources, source_id)
        if src is None:
            known = ", ".join(sorted(x.source_id for x in sources))
            raise SystemExit(f"Unknown --source-id {source_id!r}. Configured: {known}")
    else:
        src = sources[0]
    client = CortexClient(src, timeout_seconds=src.effective_timeout_seconds(s))
    data = await client.get_incidents(search_from=0, search_to=5)
    reply = data.get("reply") if isinstance(data.get("reply"), dict) else {}
    incs = reply.get("incidents")
    if not isinstance(incs, list) or not incs:
        raise SystemExit("Cortex returned no incidents in sample window; widen time or check permissions.")
    first = incs[0]
    if not isinstance(first, dict):
        raise SystemExit("Unexpected Cortex incident shape")
    return first


def _verify_map(fields: dict[str, dict[str, Any]], incident: dict[str, Any], path: Path) -> list[tuple[str, bool, str]]:
    raw = path.read_text(encoding="utf-8")
    mp = json.loads(raw)
    if not isinstance(mp, dict):
        raise SystemExit("--map file must be a JSON object")
    results: list[tuple[str, bool, str]] = []
    for ck, jira_id in mp.items():
        if str(ck).startswith("_"):
            continue
        if not isinstance(jira_id, str):
            results.append((str(ck), False, "value must be string Jira field id"))
            continue
        if jira_id not in fields and jira_id not in (
            "summary",
            "description",
            "priority",
            "issuetype",
            "project",
            "labels",
        ):
            results.append((f"{ck} -> {jira_id}", False, "field id not in createmeta for this issue type"))
            continue
        if ck not in incident:
            results.append((f"{ck} -> {jira_id}", False, "cortex key missing on sample incident"))
            continue
        results.append((f"{ck} -> {jira_id}", True, "ok"))
    return results


async def main() -> int:
    p = argparse.ArgumentParser(description="Verify Cortex vs Jira field alignment")
    p.add_argument("--project", help="Jira project key (default: JIRA_PROJECT_KEY from .env)")
    p.add_argument("--issue-type", help="Jira issue type name (default: JIRA_ISSUE_TYPE_NAME from .env)")
    p.add_argument(
        "--issue-type-id",
        metavar="ID",
        help="Jira issue type numeric id (default: JIRA_ISSUE_TYPE_ID); use when createmeta returns 0 fields",
    )
    p.add_argument(
        "--map",
        type=Path,
        help="Optional JSON map: cortex_incident_key -> jira_field_id (see config/cortex_jira_field_map.example.json)",
    )
    p.add_argument(
        "--source-id",
        metavar="ID",
        help="Cortex tenant id from config/cortex_sources.json (default: first source)",
    )
    args = p.parse_args()

    get_jira_settings.cache_clear()
    j = get_jira_settings()
    project = args.project or j.jira_project_key
    issue_type_name = args.issue_type or j.jira_issue_type_name
    raw_id = (args.issue_type_id or "").strip() or (
        str(j.jira_issue_type_id).strip() if j.jira_issue_type_id else ""
    )
    if not project or (not (issue_type_name or "").strip() and not raw_id):
        _exit_config_help(j, project, issue_type_name, raw_id)

    try:
        incident = await _sample_incident(args.source_id)
        gs = get_settings()
        if gs.sync_fetch_alert_actions or gs.sync_fetch_event_name:
            sources = load_cortex_sources(gs, ROOT)
            if args.source_id:
                src = get_source_by_id(sources, args.source_id)
            else:
                src = sources[0]
            if src is not None:
                client = CortexClient(src, timeout_seconds=src.effective_timeout_seconds(gs))
                incident = await enrich_incident_from_extra(
                    client,
                    incident,
                    alerts_limit=gs.sync_alert_actions_limit,
                    include_actions=gs.sync_fetch_alert_actions,
                    include_event_name=gs.sync_fetch_event_name,
                )
    except ValidationError:
        raise SystemExit("Cortex credentials missing or invalid in .env (CORTEX_*)") from None
    except CortexAPIError as e:
        raise SystemExit(f"Cortex error: {e}") from e

    it_nm_stripped = issue_type_name.strip() if isinstance(issue_type_name, str) else None
    fields = _resolve_createmeta_fields(j, project, it_nm_stripped, raw_id or None)

    disp_parts: list[str] = []
    if it_nm_stripped:
        disp_parts.append(repr(it_nm_stripped))
    if raw_id:
        disp_parts.append(f"id={raw_id!r}")
    disp = " ".join(disp_parts) if disp_parts else repr("")
    print(f"Jira project={project!r} issue_type={disp} — {len(fields)} create fields from createmeta\n")
    if raw_id:
        try:
            from app.jira.request_type import resolve_request_type_value, service_desk_id_for_project

            desk = await service_desk_id_for_project(j)
            print(f"JSM Request Type for issue type id {raw_id}:")
            if desk:
                print(f"  serviceDeskId={desk} (from JIRA_SERVICE_DESK_ID or project {project!r})")
            val = await resolve_request_type_value(j, issue_type_id=raw_id)
            if val:
                print(f"  JIRA_REQUEST_TYPE_VALUE={val!r}  → customfield_10010 at create")
            else:
                print("  (could not resolve — set JIRA_REQUEST_TYPE_VALUE in .env)")
            print()
        except Exception as e:
            print(f"(Could not resolve Request Type: {e})\n")
    print(f"{'Doc label':<22} {'Cortex key':<18} {'Sample (→Jira)':<32} {'Jira field id':<18} {'Jira name':<26} Match")
    print("-" * 128)
    bad = 0
    for label, ckey, jnames in ROWS:
        if ckey:
            sample = _cortex_sample_display(ckey, incident, source_id=args.source_id)
        elif label == "Case ID":
            sample = _case_id_preview(args.source_id)
        else:
            sample = ""
        if ckey and len(sample) > 32:
            sample = sample[:29] + "…"
        fid, jname = _find_jira_field_by_names(fields, [label, *jnames])
        ok = fid is not None
        if not ok and label in OPTIONAL_ROW_LABELS:
            mark = "OK (description)"
        elif not ok and label in OPTIONAL_ENRICHED_ROW_LABELS and not incident.get(ckey or ""):
            mark = "OK (enriched at sync)"
        elif not ok and label in OPTIONAL_ENRICHED_ROW_LABELS and incident.get(ckey):
            ok = fid is not None
            mark = "OK" if ok else "MISSING"
        elif ok:
            mark = "OK"
        else:
            bad += 1
            mark = "MISSING"
        ck = ckey or "(middleware)"
        print(f"{label:<22} {ck:<18} {sample:<32} {str(fid or '-'):<18} {str(jname or '-'):<26} {mark}")

    raw_detail: list[tuple[str, str, str]] = []
    if incident.get("hosts") is not None:
        raw_detail.append(("hosts", json.dumps(incident.get("hosts"), ensure_ascii=False), format_affected_hosts(incident)))
    if incident.get("users") is not None:
        raw_detail.append(("users", json.dumps(incident.get("users"), ensure_ascii=False), format_affected_users(incident)))
    for ck in ("mitre_tactics_ids_and_names", "mitre_techniques_ids_and_names"):
        if incident.get(ck) is not None:
            raw_detail.append((ck, json.dumps(incident.get(ck), ensure_ascii=False), _format_string_list_field(incident.get(ck)).replace(", ", "\n")))
    if raw_detail:
        print("\nCortex raw (incident JSON) vs value written to Jira:")
        for label, raw, jira_val in raw_detail:
            print(f"  {label} (raw):  {raw}")
            print(f"  {label} (Jira): {jira_val!r}")

    if args.map:
        print("\n--map file checks")
        for line, ok, msg in _verify_map(fields, incident, args.map):
            st = "OK" if ok else "FAIL"
            print(f"  [{st}] {line}: {msg}")
            if not ok:
                bad += 1

    print()
    if bad:
        if fields:
            _print_jira_fields_hint(fields)
        print(f"Done: {bad} issue(s) — adjust Jira field names/ids or --map file.")
        return 1
    print("Done: all checked rows matched.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
