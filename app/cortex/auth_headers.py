"""Build Cortex XDR public API auth headers (Standard and Advanced key types)."""

from __future__ import annotations

import hashlib
import secrets
import string
from datetime import datetime, timezone

from app.config import CortexAuthType


def cortex_auth_headers(
    *,
    api_key_id: str,
    api_key: str,
    auth_type: CortexAuthType,
) -> dict[str, str]:
    if auth_type == CortexAuthType.standard:
        return {
            "x-xdr-auth-id": str(api_key_id),
            "Authorization": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    nonce = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(64))
    timestamp_ms = int(datetime.now(timezone.utc).timestamp()) * 1000
    raw = f"{api_key}{nonce}{timestamp_ms}".encode("utf-8")
    api_key_hash = hashlib.sha256(raw).hexdigest()
    return {
        "x-xdr-timestamp": str(timestamp_ms),
        "x-xdr-nonce": nonce,
        "x-xdr-auth-id": str(api_key_id),
        "Authorization": api_key_hash,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
