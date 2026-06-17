from fastapi import FastAPI

from app.routers import cortex as cortex_router
from app.routers import stellar_webhook as stellar_webhook_router
from app.routers import sync as sync_router

app = FastAPI(
    title="ticket-api",
    version="0.1.0",
    description="SOC middleware: Cortex XDR and Stellar Cyber ↔ Jira.",
)

app.include_router(cortex_router.router)
app.include_router(sync_router.router)
app.include_router(stellar_webhook_router.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
