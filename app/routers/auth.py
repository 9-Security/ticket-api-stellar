"""Shared API token check for HTTP routes when SYNC_API_TOKEN is set."""

from __future__ import annotations

import secrets

from fastapi import Header, HTTPException

from app.config import Settings


def require_api_token(settings: Settings, x_sync_token: str | None) -> None:
    token = settings.sync_api_token
    if not token:
        return
    if not x_sync_token or not secrets.compare_digest(x_sync_token, token):
        raise HTTPException(status_code=403, detail="Invalid or missing X-Sync-Token header")
