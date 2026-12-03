from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Deque, Dict, List, Optional, Tuple

from app.models.market import (
    AnomalyItem,
    ExchangeStatus,
    FundingOpportunity,
    MarketOverview,
    SpreadOpportunity,
    TickerSnapshot,
)

# Historical point: (timestamp, price, open_interest_usdt)
HistoryPoint = Tuple[datetime, float, Optional[float]]


class MarketAnalyzer:
    """In-memory store & real-time analyzer for anomalies, funding rates, and spreads."""

    def __init__(self, history_window_minutes: int = 60, poll_interval_seconds: int = 15) -> None:
        self.history_window = timedelta(minutes=history_window_minutes)
        self.poll_interval_seconds = poll_interval_seconds

        # Latest snapshots: (exchange, symbol) -> TickerSnapshot
        self._latest: Dict[Tuple[str, str], TickerSnapshot] = {}
        # Ring buffer history per (exchange, symbol)
        self._history: Dict[Tuple[str, str], Deque[HistoryPoint]] = defaultdict(lambda: deque(maxlen=300))
        # Exchange statuses
        self._statuses: Dict[str, ExchangeStatus] = {}

    def update_exchange(self, exchange: str, snapshots: List[TickerSnapshot], status: ExchangeStatus) -> None:
        self._statuses[exchange] = status
        if not status.ok:
            return

        cutoff = datetime.now(timezone.utc) - self.history_window

        # Remove stale symbols for this exchange that dropped below volume filter
        new_keys = {(s.exchange, s.symbol) for s in snapshots}
        stale_keys = [k for k in self._latest if k[0] == exchange and k not in new_keys]
        for k in stale_keys:
            self._latest.pop(k, None)

        for snap in snapshots:
            key = (snap.exchange, snap.symbol)
            self._latest[key] = snap
            hist = self._history[key]
            hist.append((snap.timestamp, snap.price, snap.open_interest_usdt))
            while hist and hist[0][0] < cutoff:
                hist.popleft()

    def get_overview(self) -> MarketOverview:
        unique_symbols = {sym for _, sym in self._latest.keys()}
        any_ok = any(st.ok for st in self._statuses.values())
        return MarketOverview(
            status="ok" if any_ok else "initializing",
            total_pairs_tracked=len(self._latest),
            unique_symbols=len(unique_symbols),
            poll_interval_seconds=self.poll_interval_seconds,
            exchanges=dict(self._statuses),
        )

    def _compute_deltas(
        self,
        key: Tuple[str, str],
        now: datetime,
        current_price: float,
        current_oi: Optional[float],
        minutes: int,
    ) -> Tuple[Optional[float], Optional[float]]:
        hist = self._history.get(key)
        if not hist or len(hist) < 2:
            return None, None

        target_time = now - timedelta(minutes=minutes)
        # Find the oldest point at or after target_time, or closest before it
        ref_point: Optional[HistoryPoint] = None
        for pt in hist:
            if pt[0] <= target_time:
                ref_point = pt
            else:
                if ref_point is None:
                    # Only use earliest point if at least 60 seconds have elapsed
                    if (now - pt[0]).total_seconds() >= 60:
                        ref_point = pt
                break

        if ref_point is None:
            return None, None

        _, ref_price, ref_oi = ref_point
        price_delta = ((current_price - ref_price) / ref_price * 100.0) if ref_price > 0 else None

        oi_delta: Optional[float] = None
        if current_oi is not None and ref_oi is not None and ref_oi > 0:
            oi_delta = (current_oi - ref_oi) / ref_oi * 100.0

        return (
            round(price_delta, 3) if price_delta is not None else None,
            round(oi_delta, 3) if oi_delta is not None else None,
        )

    def get_funding_opportunities(
        self,
        min_volume: float = 1_000_000.0,
        min_abs_rate_pct: float = 0.0,
        exchange: Optional[str] = None,
        limit: int = 50,
    ) -> List[FundingOpportunity]:
        now = datetime.now(timezone.utc)
        items: List[FundingOpportunity] = []

        for snap in self._latest.values():
            if exchange and snap.exchange != exchange.lower():
                continue
            if snap.volume_24h_usdt < min_volume:
                continue
            if snap.funding_rate is None:
                continue

            rate_pct = snap.funding_rate * 100.0
            if abs(rate_pct) < min_abs_rate_pct:
                continue

            apr_pct = rate_pct * 3.0 * 365.0
            mins_to_funding: Optional[int] = None
            if snap.next_funding_time is not None:
                delta_sec = (snap.next_funding_time - now).total_seconds()
                if delta_sec >= 0:
                    mins_to_funding = int(delta_sec // 60)

            hint = "Short earns funding" if rate_pct > 0 else "Long earns funding"
            items.append(
                FundingOpportunity(
                    exchange=snap.exchange,
                    symbol=snap.symbol,
                    price=snap.price,
                    volume_24h_usdt=snap.volume_24h_usdt,
                    funding_rate_pct=round(rate_pct, 5),
                    apr_pct=round(apr_pct, 2),
                    next_funding_time=snap.next_funding_time,
                    minutes_to_funding=mins_to_funding,
                    direction_hint=hint,
                )
            )

        items.sort(key=lambda x: abs(x.funding_rate_pct), reverse=True)
        return items[:limit]

    def get_spread_opportunities(
        self,
        min_volume: float = 1_000_000.0,
        min_spread_pct: float = 0.1,
        max_spread_pct: float = 20.0,
        limit: int = 50,
    ) -> List[SpreadOpportunity]:
        by_symbol: Dict[str, List[TickerSnapshot]] = defaultdict(list)
        for snap in self._latest.values():
            if snap.volume_24h_usdt >= min_volume and snap.price > 0:
                by_symbol[snap.symbol].append(snap)

        opportunities: List[SpreadOpportunity] = []
        round_trip_fee_pct = 0.10  # ~0.05% taker on each leg

        for symbol, snaps in by_symbol.items():
            if len(snaps) < 2:
                continue

            snaps.sort(key=lambda s: s.price)
            low = snaps[0]
            high = snaps[-1]
            if low.exchange == high.exchange or low.price <= 0:
                continue

            spread_pct = (high.price - low.price) / low.price * 100.0
            if spread_pct < min_spread_pct or spread_pct > max_spread_pct:
                continue

            opportunities.append(
                SpreadOpportunity(
                    symbol=symbol,
                    long_exchange=low.exchange,
                    short_exchange=high.exchange,
                    long_price=low.price,
                    short_price=high.price,
                    spread_pct=round(spread_pct, 4),
                    est_net_spread_pct=round(spread_pct - round_trip_fee_pct, 4),
                    min_leg_volume_24h_usdt=round(min(low.volume_24h_usdt, high.volume_24h_usdt), 2),
                    long_funding_pct=round(low.funding_rate * 100.0, 5) if low.funding_rate is not None else None,
                    short_funding_pct=round(high.funding_rate * 100.0, 5) if high.funding_rate is not None else None,
                )
            )

        opportunities.sort(key=lambda x: x.spread_pct, reverse=True)
        return opportunities[:limit]

    def get_anomalies(
        self,
        min_volume: float = 2_000_000.0,
        exchange: Optional[str] = None,
        limit: int = 50,
    ) -> List[AnomalyItem]:
        now = datetime.now(timezone.utc)
        anomalies: List[AnomalyItem] = []

        for key, snap in self._latest.items():
            if exchange and snap.exchange != exchange.lower():
                continue
            if snap.volume_24h_usdt < min_volume:
                continue

            p5, oi5 = self._compute_deltas(key, now, snap.price, snap.open_interest_usdt, 5)
            p15, oi15 = self._compute_deltas(key, now, snap.price, snap.open_interest_usdt, 15)
            funding_pct = round(snap.funding_rate * 100.0, 5) if snap.funding_rate is not None else None

            tags: List[str] = []
            score = 0.0

            if p5 is not None and abs(p5) >= 1.5:
                tags.append("price_impulse_5m")
                score += abs(p5) * 4.0
            if p15 is not None and abs(p15) >= 2.5:
                tags.append("price_impulse_15m")
                score += abs(p15) * 2.5
            if oi5 is not None and abs(oi5) >= 3.0:
                tags.append("oi_spike_5m")
                score += abs(oi5) * 3.5
            if oi15 is not None and abs(oi15) >= 5.0:
                tags.append("oi_spike_15m")
                score += abs(oi15) * 2.0
            if funding_pct is not None and abs(funding_pct) >= 0.05:
                tags.append("extreme_funding")
                score += abs(funding_pct) * 40.0
            if abs(snap.change_24h_pct) >= 10.0:
                tags.append("high_volatility_24h")
                score += abs(snap.change_24h_pct) * 0.5

            # Fallback baseline score so endpoint returns top movers immediately on startup
            if score == 0.0:
                score = abs(snap.change_24h_pct) * 0.4 + (abs(funding_pct) * 20.0 if funding_pct else 0.0)

            anomalies.append(
                AnomalyItem(
                    exchange=snap.exchange,
                    symbol=snap.symbol,
                    price=snap.price,
                    volume_24h_usdt=snap.volume_24h_usdt,
                    price_change_5m_pct=p5,
                    price_change_15m_pct=p15,
                    price_change_24h_pct=snap.change_24h_pct,
                    oi_usdt=snap.open_interest_usdt,
                    oi_change_5m_pct=oi5,
                    oi_change_15m_pct=oi15,
                    funding_rate_pct=funding_pct,
                    anomaly_score=round(score, 2),
                    tags=tags,
                )
            )

        anomalies.sort(key=lambda x: x.anomaly_score, reverse=True)
        return anomalies[:limit]
