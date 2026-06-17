from fastapi import APIRouter, Header, HTTPException, Query

from app.config import get_settings
from app.routers.auth import require_api_token
from app.sync.runner import run_cortex_to_jira_sync
from app.sync.status import build_cortex_jira_sync_status

router = APIRouter(prefix="/v1/sync", tags=["sync"])


@router.get("/cortex-to-jira/status")
async def cortex_to_jira_status(x_sync_token: str | None = Header(default=None, alias="X-Sync-Token")) -> dict:
    get_settings.cache_clear()
    settings = get_settings()
    require_api_token(settings, x_sync_token)
    return build_cortex_jira_sync_status(settings)


@router.post("/cortex-to-jira/run")
async def cortex_to_jira_run(
    dry_run: bool = Query(default=False, description="If true, do not create Jira issues or advance watermark"),
    x_sync_token: str | None = Header(default=None, alias="X-Sync-Token"),
) -> dict:
    get_settings.cache_clear()
    settings = get_settings()
    require_api_token(settings, x_sync_token)
    try:
        return await run_cortex_to_jira_sync(dry_run=dry_run)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
