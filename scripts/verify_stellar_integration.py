#!/usr/bin/env python3
"""Verify Stellar Cyber API + optional Jira AIxSOC project (no issue created)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from app.config import get_jira_settings, get_stellar_settings  # noqa: E402
from app.stellar.client import StellarAPIError, StellarClient  # noqa: E402


async def _stellar_part() -> tuple[bool, str]:
    get_stellar_settings.cache_clear()
    s = get_stellar_settings()
    if not s.stellar_base_url or not s.stellar_api_key:
        return False, "Stellar: set STELLAR_BASE_URL and STELLAR_API_KEY in .env"
    base = str(s.stellar_base_url).rstrip("/")
    async with StellarClient(
        base_url=base,
        api_key=s.stellar_api_key,
        timeout_seconds=s.stellar_timeout_seconds,
        verify_tls=s.stellar_tls_verify,
        tenant_id=s.stellar_tenant_id,
    ) as client:
        try:
            listed = await client.list_cases(limit=1)
            cases = StellarClient.extract_cases_list(listed)
            if not cases:
                return False, "Stellar: GET /cases returned no cases (check STELLAR_TENANT_ID / RBAC)"
            cid = str(cases[0].get("_id") or "")
            bundle = await client.fetch_case_bundle(cid)
            case = bundle.get("case")
            ok_parts = []
            for part in ("alerts", "observables", "activities", "summary"):
                val = bundle.get(part)
                if isinstance(val, dict) and val.get("error"):
                    ok_parts.append(f"{part}=FAIL")
                else:
                    ok_parts.append(f"{part}=OK")
            return True, (
                f"Stellar OK (host={base}, sample case _id={cid}, "
                f"ticket_id={case.get('ticket_id') if isinstance(case, dict) else '?'}, "
                f"{', '.join(ok_parts)})"
            )
        except StellarAPIError as e:
            return False, f"Stellar FAIL: {e} (http={e.status_code})"


def _jira_part() -> tuple[bool, str]:
    get_jira_settings.cache_clear()
    get_stellar_settings.cache_clear()
    j = get_jira_settings()
    st = get_stellar_settings()
    if not j.jira_base_url or not j.jira_user_email or not j.jira_api_token:
        return True, "Jira skipped (JIRA_* not set)"
    base = str(j.jira_base_url).rstrip("/")
    auth = (str(j.jira_user_email), str(j.jira_api_token))
    proj = st.stellar_jira_project_key or "AIXSOC"
    itype = st.stellar_jira_issue_type_id or "10092"
    try:
        r = httpx.get(f"{base}/rest/api/3/project/{proj}", auth=auth, timeout=60.0)
    except httpx.RequestError as e:
        return False, f"Jira project {proj}: request error: {e}"
    if r.status_code != 200:
        return False, f"Jira project {proj}: HTTP {r.status_code}"
    names = [t.get("name") for t in (r.json().get("issueTypes") or []) if t.get("id") == itype]
    itype_name = names[0] if names else "?"
    r2 = httpx.get(
        f"{base}/rest/api/3/issue/createmeta",
        auth=auth,
        params={"projectKeys": proj, "issuetypeIds": itype, "expand": "projects.issuetypes.fields"},
        timeout=60.0,
    )
    if r2.status_code != 200:
        return False, f"Jira createmeta {proj}/{itype}: HTTP {r2.status_code}"
    fields = r2.json()["projects"][0]["issuetypes"][0]["fields"]
    required = [k for k, v in fields.items() if v.get("required")]
    return True, (
        f"Jira OK for Stellar line (project={proj} name={r.json().get('name')!r}, "
        f"issueType id={itype} name={itype_name!r}, required fields={required})"
    )


async def main() -> int:
    s_ok, s_msg = await _stellar_part()
    print(s_msg)
    j_ok, j_msg = _jira_part()
    print(j_msg)
    if s_ok and j_ok:
        print("\nNext: ./Tools/run stellar-jira-dry-run")
        print("      ./Tools/run stellar-jira-dry-run --case-id <_id> --create  # creates one Jira issue")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
