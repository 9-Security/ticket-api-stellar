"""Stellar Cyber ↔ Jira only (no Cortex routes). Used in stellar-only GitHub export."""

from fastapi import FastAPI

from app.routers import stellar_webhook as stellar_webhook_router

app = FastAPI(
    title="ticket-api-stellar",
    version="0.1.0",
    description="Stellar Cyber → Jira AIxSOC middleware.",
)

app.include_router(stellar_webhook_router.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
