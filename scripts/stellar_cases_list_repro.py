#!/usr/bin/env python3
"""
Minimal repro for Stellar Cases LIST API issue (safe to share with Stellar support).

Does NOT print API keys or JWT. Reads repo-root .env or environment variables.

  python scripts/stellar_cases_list_repro.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import get_stellar_settings  # noqa: E402
from app.stellar.auth import fetch_access_token  # noqa: E402


def _env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    if v and str(v).strip():
        return str(v).strip()
    return default


def _load_settings() -> tuple[str, str, float, bool]:
    base = _env("STELLAR_BASE_URL")
    api_key = _env("STELLAR_API_KEY")
    timeout = float(_env("STELLAR_TIMEOUT_SECONDS", "30") or "30")
    verify_tls = (_env("STELLAR_TLS_VERIFY", "true") or "true").lower() not in ("0", "false", "no")
    if base and api_key:
        return base.rstrip("/"), api_key, timeout, verify_tls
    get_stellar_settings.cache_clear()
    s = get_stellar_settings()
    if not s.stellar_base_url or not s.stellar_api_key:
        raise ValueError(
            f"Missing STELLAR_BASE_URL / STELLAR_API_KEY. "
            f"Copy env.example to {ROOT / '.env'} or export variables."
        )
    return (
        str(s.stellar_base_url).rstrip("/"),
        str(s.stellar_api_key),
        float(s.stellar_timeout_seconds),
        bool(s.stellar_tls_verify),
    )


async def _probe(
    client: httpx.AsyncClient,
    *,
    method: str,
    url: str,
    headers: dict[str, str],
    label: str,
) -> None:
    t0 = time.monotonic()
    print(f"\n[{label}]")
    print(f"  {method} {url}")
    try:
        r = await client.request(method, url, headers=headers)
        dt = time.monotonic() - t0
        preview = (r.text or "")[:120].replace("\n", " ")
        print(f"  -> HTTP {r.status_code} in {dt:.2f}s, {len(r.content)} bytes")
        print(f"  -> body preview: {preview!r}")
    except Exception as e:
        dt = time.monotonic() - t0
        print(f"  -> {type(e).__name__} after {dt:.2f}s: {e}")


async def main() -> int:
    try:
        base, api_key, timeout, verify_tls = _load_settings()
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    case_id = _env("STELLAR_CASE_ID", "6a17c4323538f9b27060fefb")

    print("Stellar Cases LIST repro")
    print(f"  host: {base}")
    print(f"  timeout: {timeout}s")
    print(f"  api_key length: {len(api_key)} chars (not printed)")

    t0 = time.monotonic()
    try:
        jwt = await fetch_access_token(
            base_url=base,
            api_key=api_key,
            timeout_seconds=timeout,
            verify_tls=verify_tls,
        )
    except Exception as e:
        print(f"\n[access_token] FAIL after {time.monotonic()-t0:.2f}s: {e}")
        return 1
    print(f"\n[access_token] OK in {time.monotonic()-t0:.2f}s, JWT length={len(jwt)} (not printed)")

    headers = {"Authorization": f"Bearer {jwt}"}
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout), verify=verify_tls) as client:
        await _probe(
            client,
            method="GET",
            url=f"{base}/connect/api/v1/tenants",
            headers=headers,
            label="tenants (expect 200)",
        )
        await _probe(
            client,
            method="GET",
            url=f"{base}/connect/api/v1/cases?limit=1&sort=modified_at&order=desc",
            headers=headers,
            label="cases LIST (reported: timeout / 500)",
        )
        if case_id:
            await _probe(
                client,
                method="GET",
                url=f"{base}/connect/api/v1/cases/{case_id}",
                headers=headers,
                label="cases by id (expect 200)",
            )

    print("\nDone.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
