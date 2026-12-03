from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Query, Request

from app.models.market import (
    AnomalyItem,
    FundingOpportunity,
    MarketOverview,
    SpreadOpportunity,
)

router = APIRouter(prefix="/api", tags=["Market Radar"])


@router.get("/overview", response_model=MarketOverview)
async def get_overview(request: Request) -> MarketOverview:
    manager = request.app.state.collector_manager
    return manager.analyzer.get_overview()


@router.get("/anomalies", response_model=List[AnomalyItem])
async def get_anomalies(
    request: Request,
    min_volume: float = Query(default=2_000_000.0, ge=0, description="Min 24h USDT volume"),
    exchange: Optional[str] = Query(default=None, description="Filter by exchange id (bybit, okx, etc.)"),
    limit: int = Query(default=30, ge=1, le=200),
) -> List[AnomalyItem]:
    manager = request.app.state.collector_manager
    return manager.analyzer.get_anomalies(
        min_volume=min_volume,
        exchange=exchange,
        limit=limit,
    )


@router.get("/funding", response_model=List[FundingOpportunity])
async def get_funding(
    request: Request,
    min_volume: float = Query(default=1_000_000.0, ge=0, description="Min 24h USDT volume"),
    min_rate: float = Query(default=0.0, ge=0, description="Min absolute funding rate in %"),
    exchange: Optional[str] = Query(default=None, description="Filter by exchange id"),
    limit: int = Query(default=30, ge=1, le=200),
) -> List[FundingOpportunity]:
    manager = request.app.state.collector_manager
    return manager.analyzer.get_funding_opportunities(
        min_volume=min_volume,
        min_abs_rate_pct=min_rate,
        exchange=exchange,
        limit=limit,
    )


@router.get("/spreads", response_model=List[SpreadOpportunity])
async def get_spreads(
    request: Request,
    min_volume: float = Query(default=1_000_000.0, ge=0, description="Min 24h USDT volume on both legs"),
    min_spread_pct: float = Query(default=0.1, ge=0, description="Min price spread in %"),
    limit: int = Query(default=30, ge=1, le=200),
) -> List[SpreadOpportunity]:
    manager = request.app.state.collector_manager
    return manager.analyzer.get_spread_opportunities(
        min_volume=min_volume,
        min_spread_pct=min_spread_pct,
        limit=limit,
    )
