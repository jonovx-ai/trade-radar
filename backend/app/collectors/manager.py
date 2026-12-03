from __future__ import annotations

import asyncio
import logging
from typing import Dict, Optional

from app.collectors.analyzer import MarketAnalyzer
from app.collectors.exchange_collector import ExchangeCollector
from app.config import Settings

logger = logging.getLogger(__name__)


class CollectorManager:
    """Orchestrates periodic polling across all configured exchanges."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.analyzer = MarketAnalyzer(
            history_window_minutes=settings.history_window_minutes,
            poll_interval_seconds=settings.poll_interval_seconds,
        )
        self.collectors: Dict[str, ExchangeCollector] = {
            ex: ExchangeCollector(ex, min_volume_24h_usdt=settings.min_volume_24h_usdt)
            for ex in settings.exchange_list
        }
        self._task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()

    async def poll_once(self) -> None:
        async def _poll_single(ex_id: str, collector: ExchangeCollector) -> None:
            snapshots, status = await collector.fetch_snapshot()
            self.analyzer.update_exchange(ex_id, snapshots, status)
            if status.ok:
                logger.info(
                    "[%s] updated %d pairs (funding=%d, oi=%d) in %dms",
                    ex_id,
                    status.pairs_count,
                    status.funding_count,
                    status.oi_count,
                    status.latency_ms or 0,
                )

        await asyncio.gather(
            *(_poll_single(ex_id, col) for ex_id, col in self.collectors.items()),
            return_exceptions=True,
        )

    async def _run_loop(self) -> None:
        logger.info("CollectorManager started for exchanges: %s", list(self.collectors.keys()))
        while not self._stop_event.is_set():
            await self.poll_once()
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=float(self.settings.poll_interval_seconds),
                )
            except asyncio.TimeoutError:
                continue

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._run_loop(), name="market-collector-loop")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

        await asyncio.gather(
            *(col.close() for col in self.collectors.values()),
            return_exceptions=True,
        )
        logger.info("CollectorManager stopped cleanly.")
