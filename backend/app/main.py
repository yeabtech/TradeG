from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.auth import router as auth_router
from app.config import settings
from app.manager_settings import router as manager_settings_router
from app.mt5_monitor import router as mt5_monitor_router
from app.execution import router as execution_router
from app.paper_api import router as paper_trading_router
from app.trader import router as trader_router

app = FastAPI(title="TradeGuardian API", description="Role-controlled Exness MT5 XAUUSD execution for demo and real accounts, with centralized risk checks, a local MT5 bridge, and separate PAPER trading.", version="0.6.0")
app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_origin], allow_credentials=True, allow_methods=["GET", "POST", "PUT", "OPTIONS"], allow_headers=["Content-Type", "X-CSRF-Token", "Idempotency-Key"])
app.include_router(auth_router)
app.include_router(manager_settings_router)
app.include_router(mt5_monitor_router)
app.include_router(execution_router)
app.include_router(trader_router)
app.include_router(paper_trading_router)


class HealthResponse(BaseModel):
    status: str
    service: str


@app.get("/health", response_model=HealthResponse, tags=["health"])
def health_check() -> HealthResponse:
    """Report that the API process is responding; this does not indicate broker status."""
    return HealthResponse(status="ok", service="tradeguardian-api")
