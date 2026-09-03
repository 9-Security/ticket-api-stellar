"""Stellar Cyber ↔ Jira only (no Cortex routes)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException

from app.config import get_stellar_settings
from app.routers import stellar_webhook as stellar_webhook_router
from app.sync.state import SyncState

logger = logging.getLogger(__name__)
_REPO_ROOT = Path(__file__).resolve().parent.parent


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    get_stellar_settings.cache_clear()
    st = get_stellar_settings()
    if not st.sync_api_token and not st.stellar_webhook_token:
        logger.warning(
            "STELLAR_WEBHOOK_TOKEN / SYNC_API_TOKEN not set; POST /v1/webhooks/jira-stellar is unauthenticated"
        )
    yield


app = FastAPI(
    title="stellar-jira",
    version="0.1.0",
    description="Stellar Cyber → Jira AIxSOC middleware.",
    lifespan=_lifespan,
)

app.include_router(stellar_webhook_router.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready")
def health_ready() -> dict[str, object]:
    """Process + local state DB writable (does not call Stellar Cases LIST)."""
    issues: list[str] = []
    get_stellar_settings.cache_clear()
    st = get_stellar_settings()
    if not st.stellar_base_url or not st.stellar_api_key:
        issues.append("STELLAR_BASE_URL or STELLAR_API_KEY not configured")
    db_path = _REPO_ROOT / st.stellar_sync_state_db
    try:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        state = SyncState(db_path)
        state.init(legacy_source_id=st.stellar_poll_source_id or "stellar")
    except OSError as e:
        issues.append(f"state_db: {e}")
    if issues:
        raise HTTPException(status_code=503, detail={"ready": False, "issues": issues})
    return {"ready": True, "state_db": str(db_path)}
