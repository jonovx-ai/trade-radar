from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class TickerSnapshot(BaseModel):
    exchange: str
    symbol: str  # Normalized base/quote, e.g. "BTC/USDT"
    raw_symbol: str  # CCXT swap symbol, e.g. "BTC/USDT:USDT"
    price: float
    change_24h_pct: float = 0.0
    volume_24h_usdt: float = 0.0
    funding_rate: Optional[float] = None  # Decimal, e.g. 0.0001 = 0.01%
    next_funding_time: Optional[datetime] = None
    open_interest_usdt: Optional[float] = None
    timestamp: datetime


class ExchangeStatus(BaseModel):
    exchange: str
    ok: bool
    pairs_count: int = 0
    funding_count: int = 0
    oi_count: int = 0
    last_updated: Optional[datetime] = None
    latency_ms: Optional[int] = None
    error: Optional[str] = None


class MarketOverview(BaseModel):
    status: str
    total_pairs_tracked: int
    unique_symbols: int
    poll_interval_seconds: int
    exchanges: Dict[str, ExchangeStatus]


class FundingOpportunity(BaseModel):
    exchange: str
    symbol: str
    price: float
    volume_24h_usdt: float
    funding_rate_pct: float = Field(description="Funding rate in percent, e.g. 0.05 means 0.05%")
    apr_pct: float = Field(description="Annualized funding rate assuming 3 payouts/day")
    next_funding_time: Optional[datetime] = None
    minutes_to_funding: Optional[int] = None
    direction_hint: str  # "Short earns funding" or "Long earns funding"


class SpreadOpportunity(BaseModel):
    symbol: str
    long_exchange: str
    short_exchange: str
    long_price: float
    short_price: float
    spread_pct: float
    est_net_spread_pct: float = Field(
        description="Estimated spread after ~0.10% combined round-trip taker fees"
    )
    min_leg_volume_24h_usdt: float
    long_funding_pct: Optional[float] = None
    short_funding_pct: Optional[float] = None


class AnomalyItem(BaseModel):
    exchange: str
    symbol: str
    price: float
    volume_24h_usdt: float
    price_change_5m_pct: Optional[float] = None
    price_change_15m_pct: Optional[float] = None
    price_change_24h_pct: float = 0.0
    oi_usdt: Optional[float] = None
    oi_change_5m_pct: Optional[float] = None
    oi_change_15m_pct: Optional[float] = None
    funding_rate_pct: Optional[float] = None
    anomaly_score: float = Field(description="Composite anomaly score for sorting")
    tags: List[str] = Field(default_factory=list)
