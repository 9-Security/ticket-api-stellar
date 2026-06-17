#!/usr/bin/env python3
"""Verify Darktrace API connectivity and token permissions."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from darktrace_report.client import DarktraceAPIError, DarktraceClient
from darktrace_report.settings import get_settings


def main() -> int:
    settings = get_settings()
    if not settings.darktrace_public_token or not settings.darktrace_private_token:
        print("FAIL: missing DARKTRACE_PUBLIC_TOKEN or DARKTRACE_PRIVATE_TOKEN", file=sys.stderr)
        return 2
    print(f"Base URL: {settings.darktrace_base_url}")
    try:
        with DarktraceClient(
            base_url=settings.darktrace_base_url,
            public_token=settings.darktrace_public_token,
            private_token=settings.darktrace_private_token,
            verify_tls=settings.darktrace_tls_verify,
        ) as client:
            for path, label in (
                ("/modelbreaches", "modelbreaches"),
                ("/aianalyst/groups", "ai groups"),
                ("/aianalyst/incidentevents", "ai incident events"),
            ):
                raw = client.get(path, params={"minimal": "true"})
                if isinstance(raw, list):
                    count = len(raw)
                elif isinstance(raw, dict):
                    count = len(next((v for v in raw.values() if isinstance(v, list)), []) or [])
                else:
                    count = 0
                print(f"OK {label}: HTTP 200, sample count={count}")
    except DarktraceAPIError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        if exc.body:
            print(json.dumps(exc.body, indent=2) if isinstance(exc.body, dict) else exc.body, file=sys.stderr)
        return 1
    print("Darktrace API verification passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
