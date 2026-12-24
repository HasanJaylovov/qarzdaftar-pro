from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.core.config import settings
from app.db import engine
from app.routers.auth import router as auth_router
from app.routers.cash import router as cash_router
from app.routers.cash_registers import router as cash_registers_router
from app.routers.clients import router as clients_router
from app.routers.inventory import router as inventory_router
from app.routers.members import router as members_router
from app.routers.reports import router as reports_router
from app.routers.pos import router as pos_router
from app.routers.sync import router as sync_router
from app.routers.sms_gateway import router as sms_gateway_router
from app.routers.transactions import router as transactions_router

app = FastAPI(title=settings.app_name, version="0.5.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
)
app.include_router(auth_router, prefix=settings.api_v1_prefix)
app.include_router(clients_router, prefix=settings.api_v1_prefix)
app.include_router(members_router, prefix=settings.api_v1_prefix)
app.include_router(transactions_router, prefix=settings.api_v1_prefix)
app.include_router(inventory_router, prefix=settings.api_v1_prefix)
app.include_router(cash_router, prefix=settings.api_v1_prefix)
app.include_router(cash_registers_router, prefix=settings.api_v1_prefix)
app.include_router(reports_router, prefix=settings.api_v1_prefix)
app.include_router(pos_router, prefix=settings.api_v1_prefix)
app.include_router(sync_router, prefix=settings.api_v1_prefix)
app.include_router(sms_gateway_router, prefix=settings.api_v1_prefix)


@app.get("/health", tags=["health"])
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "qarzfy-v25-api"}


@app.get("/ready", tags=["health"])
async def readiness() -> dict[str, str]:
    """Readiness probe that verifies the API can execute a real database query."""
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(status_code=503, detail="database unavailable")
    return {"status": "ready", "database": "connected"}


@app.get(f"{settings.api_v1_prefix}/health", tags=["health"])
async def api_health() -> dict[str, str]:
    return {"status": "ok", "version": "v1"}
