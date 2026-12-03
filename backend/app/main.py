from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router as market_router
from app.collectors.manager import CollectorManager
from app.config import get_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    manager = CollectorManager(settings)
    app.state.collector_manager = manager
    manager.start()
    try:
        yield
    finally:
        await manager.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="TradeRadar API",
        description="Cross-exchange crypto anomalies, funding rates, and arbitrage spreads radar.",
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health", tags=["System"])
    async def health() -> dict:
        return {"status": "ok", "service": "traderadar-backend"}

    app.include_router(market_router)
    return app


app = create_app()
