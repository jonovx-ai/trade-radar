from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import ccxt.async_support as ccxt

from app.models.market import ExchangeStatus, TickerSnapshot

logger = logging.getLogger(__name__)


def _safe_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        num = float(value)
        if num != num:  # NaN check
            return None
        return num
    except (TypeError, ValueError):
        return None


def _safe_datetime_ms(value: Any) -> Optional[datetime]:
    num = _safe_float(value)
    if num is None or num <= 0:
        return None
    # Handle seconds vs milliseconds
    ts = num / 1000.0 if num > 1e11 else num
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


class ExchangeCollector:
    """Async collector for a single crypto exchange (USDT-M perpetual swaps)."""

    def __init__(self, exchange_id: str, min_volume_24h_usdt: float = 1_000_000.0) -> None:
        self.exchange_id = exchange_id.lower()
        self.min_volume_24h_usdt = min_volume_24h_usdt
        self.client: Optional[ccxt.Exchange] = None
        self._markets_loaded = False

    async def init_client(self) -> None:
        if self.client is not None:
            return
        exchange_cls = getattr(ccxt, self.exchange_id, None)
        if exchange_cls is None:
            raise ValueError(f"Unsupported exchange: {self.exchange_id}")

        exchange_options: Dict[str, Any] = {"defaultType": "swap"}
        if self.exchange_id in {"okx", "bitget"}:
            exchange_options["fetchMarkets"] = ["swap"]
        elif self.exchange_id == "bybit":
            exchange_options["fetchMarkets"] = ["linear"]

        options: Dict[str, Any] = {
            "enableRateLimit": True,
            "timeout": 20000,
            "options": exchange_options,
        }
        self.client = exchange_cls(options)

    async def close(self) -> None:
        if self.client is not None:
            try:
                await self.client.close()
            except Exception as exc:
                logger.debug("Error closing %s: %s", self.exchange_id, exc)
            finally:
                self.client = None
                self._markets_loaded = False

    async def _ensure_markets(self) -> None:
        assert self.client is not None
        if not self._markets_loaded:
            await self.client.load_markets()
            self._markets_loaded = True

    def _is_usdt_linear_swap(self, raw_symbol: str) -> bool:
        if not raw_symbol.endswith(":USDT"):
            return False
        assert self.client is not None
        market = self.client.markets.get(raw_symbol)
        if not market:
            return True
        return bool(market.get("swap") and market.get("linear", True) and market.get("active", True))

    def _extract_funding_from_info(self, info: Dict[str, Any]) -> Tuple[Optional[float], Optional[datetime]]:
        rate = (
            _safe_float(info.get("fundingRate"))
            or _safe_float(info.get("funding_rate"))
            or _safe_float(info.get("lastFundingRate"))
        )
        next_time = (
            _safe_datetime_ms(info.get("nextFundingTime"))
            or _safe_datetime_ms(info.get("nextFundingRateTime"))
            or _safe_datetime_ms(info.get("fundingTime"))
        )
        return rate, next_time

    def _extract_oi_from_info(self, info: Dict[str, Any], price: float) -> Optional[float]:
        # Direct USDT open interest fields (Bybit, Bitget, etc.)
        for key in ("openInterestValue", "open_interest_value", "oiValue", "holdingAmountUsdt"):
            val = _safe_float(info.get(key))
            if val is not None and val > 0:
                return val

        # Coin-denominated open interest * price
        for key in ("openInterest", "holdingAmount", "holdVol"):
            val = _safe_float(info.get(key))
            if val is not None and val > 0 and price > 0:
                return val * price

        return None

    async def _fetch_bulk_funding(self) -> Dict[str, Tuple[Optional[float], Optional[datetime]]]:
        assert self.client is not None
        result: Dict[str, Tuple[Optional[float], Optional[datetime]]] = {}
        if not self.client.has.get("fetchFundingRates"):
            return result

        try:
            params: Dict[str, Any] = {}
            if self.exchange_id == "okx":
                params = {"instType": "SWAP"}
            elif self.exchange_id == "bitget":
                params = {"productType": "USDT-FUTURES"}
            rates = await self.client.fetch_funding_rates(params=params)
            for sym, item in (rates or {}).items():
                rate = _safe_float(item.get("fundingRate"))
                next_dt = _safe_datetime_ms(item.get("nextFundingTimestamp") or item.get("fundingTimestamp"))
                if rate is not None:
                    result[sym] = (rate, next_dt)
        except Exception as exc:
            logger.debug("[%s] bulk fetch_funding_rates skipped: %s", self.exchange_id, exc)
        return result

    async def _fetch_bulk_open_interest(self, prices: Dict[str, float]) -> Dict[str, float]:
        assert self.client is not None
        result: Dict[str, float] = {}
        if not self.client.has.get("fetchOpenInterests"):
            return result

        try:
            params: Dict[str, Any] = {}
            if self.exchange_id == "okx":
                params = {"instType": "SWAP"}
            ois = await self.client.fetch_open_interests(params=params)
            for sym, item in (ois or {}).items():
                oi_val = _safe_float(item.get("openInterestValue"))
                if oi_val is None:
                    oi_amt = _safe_float(item.get("openInterestAmount"))
                    px = prices.get(sym, 0.0)
                    if oi_amt is not None and px > 0:
                        oi_val = oi_amt * px
                if oi_val is not None and oi_val > 0:
                    result[sym] = oi_val
        except Exception as exc:
            logger.debug("[%s] bulk fetch_open_interests skipped: %s", self.exchange_id, exc)
        return result

    async def fetch_snapshot(self) -> Tuple[List[TickerSnapshot], ExchangeStatus]:
        started = time.perf_counter()
        now = datetime.now(timezone.utc)

        try:
            await self.init_client()
            assert self.client is not None
            await self._ensure_markets()

            ticker_params: Dict[str, Any] = {}
            if self.exchange_id == "bybit":
                ticker_params = {"category": "linear"}
            elif self.exchange_id == "okx":
                ticker_params = {"instType": "SWAP"}
            elif self.exchange_id == "bitget":
                ticker_params = {"productType": "USDT-FUTURES"}

            raw_tickers = await self.client.fetch_tickers(params=ticker_params)

            # Filter USDT-M linear swaps and build price map
            prices: Dict[str, float] = {}
            filtered_tickers: Dict[str, Dict[str, Any]] = {}
            for raw_sym, ticker in (raw_tickers or {}).items():
                if not self._is_usdt_linear_swap(raw_sym):
                    continue
                price = _safe_float(ticker.get("last")) or _safe_float(ticker.get("close"))
                if not price or price <= 0:
                    continue

                vol = _safe_float(ticker.get("quoteVolume"))
                if vol is None:
                    base_vol = _safe_float(ticker.get("baseVolume"))
                    vol = (base_vol * price) if base_vol else 0.0

                if vol < self.min_volume_24h_usdt:
                    continue

                prices[raw_sym] = price
                filtered_tickers[raw_sym] = ticker

            funding_map = await self._fetch_bulk_funding()
            oi_map = await self._fetch_bulk_open_interest(prices)

            snapshots: List[TickerSnapshot] = []
            funding_count = 0
            oi_count = 0

            for raw_sym, ticker in filtered_tickers.items():
                price = prices[raw_sym]
                info = ticker.get("info") or {}
                vol = _safe_float(ticker.get("quoteVolume"))
                if vol is None:
                    base_vol = _safe_float(ticker.get("baseVolume"))
                    vol = (base_vol * price) if base_vol else 0.0

                change_24h = _safe_float(ticker.get("percentage")) or 0.0

                # Funding rate: prefer bulk funding map, fallback to ticker info
                funding_rate, next_funding_time = funding_map.get(raw_sym, (None, None))
                if funding_rate is None:
                    info_rate, info_next = self._extract_funding_from_info(info)
                    funding_rate = info_rate
                    if next_funding_time is None:
                        next_funding_time = info_next
                if funding_rate is not None:
                    funding_count += 1

                # Open Interest: prefer bulk OI map, fallback to ticker info
                oi_usdt = oi_map.get(raw_sym)
                if oi_usdt is None:
                    oi_usdt = self._extract_oi_from_info(info, price)
                if oi_usdt is not None:
                    oi_count += 1

                normalized_symbol = raw_sym.split(":")[0]
                snapshots.append(
                    TickerSnapshot(
                        exchange=self.exchange_id,
                        symbol=normalized_symbol,
                        raw_symbol=raw_sym,
                        price=price,
                        change_24h_pct=round(change_24h, 4),
                        volume_24h_usdt=round(vol, 2),
                        funding_rate=funding_rate,
                        next_funding_time=next_funding_time,
                        open_interest_usdt=round(oi_usdt, 2) if oi_usdt is not None else None,
                        timestamp=now,
                    )
                )

            latency_ms = int((time.perf_counter() - started) * 1000)
            status = ExchangeStatus(
                exchange=self.exchange_id,
                ok=True,
                pairs_count=len(snapshots),
                funding_count=funding_count,
                oi_count=oi_count,
                last_updated=now,
                latency_ms=latency_ms,
                error=None,
            )
            return snapshots, status

        except Exception as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            logger.warning("[%s] poll failed: %s", self.exchange_id, exc)
            status = ExchangeStatus(
                exchange=self.exchange_id,
                ok=False,
                last_updated=now,
                latency_ms=latency_ms,
                error=str(exc)[:300],
            )
            return [], status
