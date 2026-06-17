#!/usr/bin/env python3
"""Verify Cortex + Jira credentials from repo .env (prints no secrets)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from app.config import get_jira_settings, get_settings  # noqa: E402
from app.cortex.client import CortexAPIError, CortexClient  # noqa: E402
from app.cortex.sources import load_cortex_sources  # noqa: E402


def _jira_ok() -> tuple[bool, str, bool]:
    """Returns (success, message, intended). intended=False means Jira vars not set (skip)."""
    get_jira_settings.cache_clear()
    s = get_jira_settings()
    base = s.jira_base_url
    email = s.jira_user_email
    token = s.jira_api_token
    if not base or not email or not token:
        return True, "Jira skipped (JIRA_* not fully set in .env)", False
    url = f"{str(base).rstrip('/')}/rest/api/3/myself"
    try:
        r = httpx.get(url, auth=(email, token), timeout=60.0)
    except httpx.RequestError as e:
        return False, f"Jira request error: {e}", True
    if r.status_code != 200:
        return False, f"Jira HTTP {r.status_code}: {r.text[:200]}", True
    try:
        j = r.json()
    except ValueError:
        return False, "Jira: invalid JSON response", True
    name = j.get("displayName", "?")
    aid = j.get("accountId", "?")
    em = j.get("emailAddress", "?")
    return True, f"Jira OK (displayName={name!r}, accountId={aid!r}, emailAddress={em!r})", True


async def _cortex_ok() -> tuple[bool, str, bool]:
    get_settings.cache_clear()
    try:
        s = get_settings()
    except ValidationError:
        return True, "Cortex skipped (set CORTEX_* or a non-empty config/cortex_sources.json)", False
    try:
        sources = load_cortex_sources(s, ROOT)
    except ValueError as e:
        return False, f"Cortex sources config invalid: {e}", True
    lines: list[str] = []
    all_ok = True
    for src in sources:
        client = CortexClient(src, timeout_seconds=src.effective_timeout_seconds(s))
        try:
            data = await client.get_incidents(search_from=0, search_to=1)
        except CortexAPIError as e:
            all_ok = False
            lines.append(f"  {src.source_id}: FAIL {e} (http={e.status_code})")
            continue
        reply = data.get("reply") if isinstance(data.get("reply"), dict) else {}
        total = reply.get("total_count")
        n = len(reply.get("incidents") or []) if isinstance(reply.get("incidents"), list) else 0
        lines.append(f"  {src.source_id}: OK (sample incidents={n}, total_count={total!r})")
    msg = "Cortex sources:\n" + "\n".join(lines) if lines else "Cortex: no sources"
    return all_ok, msg, True


async def main() -> int:
    jira_ok, jira_msg, jira_try = _jira_ok()
    print(jira_msg)
    c_ok, c_msg, c_try = await _cortex_ok()
    print(c_msg)

    if not jira_try and not c_try:
        print("Nothing to verify: set JIRA_* and/or Cortex (.env or config/cortex_sources.json)", file=sys.stderr)
        return 1
    if jira_try and not jira_ok:
        return 1
    if c_try and not c_ok:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
