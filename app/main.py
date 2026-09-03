import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.routers import cortex as cortex_router
from app.routers import stellar_webhook as stellar_webhook_router
from app.routers import sync as sync_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    get_settings.cache_clear()
    settings = get_settings()
    if not settings.sync_api_token:
        logger.warning(
            "SYNC_API_TOKEN is not set; /v1/sync/* and /v1/cortex/* HTTP endpoints accept requests "
            "without X-Sync-Token. Set SYNC_API_TOKEN in production."
        )
    yield


app = FastAPI(
    title="ticket-api",
    version="0.1.0",
    description="SOC middleware: Cortex XDR and Stellar Cyber ↔ Jira.",
    lifespan=_lifespan,
)

app.include_router(cortex_router.router)
app.include_router(sync_router.router)
app.include_router(stellar_webhook_router.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
