"""Darktrace HMAC-SHA1 authentication (DTAPI-* headers)."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timezone
from typing import Any


def utc_api_date() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def build_auth(
    *,
    public_token: str,
    private_token: str,
    request_path: str,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> tuple[dict[str, str], dict[str, Any] | None]:
    """Return (headers, sorted_params) for a Darktrace API request."""
    date = utc_api_date()
    signature_path = request_path
    sorted_params: dict[str, Any] | None = None

    if params:
        sorted_params = dict(sorted((k, v) for k, v in params.items() if v is not None))
        if sorted_params:
            query_string = "&".join(f"{k}={v}" for k, v in sorted_params.items())
            signature_path = f"{request_path}?{query_string}"

    if json_body:
        json_string = json.dumps(json_body, separators=(",", ":"))
        separator = "&" if "?" in signature_path else "?"
        signature_path = f"{signature_path}{separator}{json_string}"

    message = f"{signature_path}\n{public_token}\n{date}"
    signature = hmac.new(
        private_token.encode("ASCII"),
        message.encode("ASCII"),
        hashlib.sha1,
    ).hexdigest()

    headers = {
        "DTAPI-Token": public_token,
        "DTAPI-Date": date,
        "DTAPI-Signature": signature,
        "Content-Type": "application/json",
    }
    return headers, sorted_params
