"""Quick live smoke test for TradeRadar CollectorManager and API endpoints."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

# Allow running from backend/ or project root
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.collectors.manager import CollectorManager
from app.config import get_settings


async def main() -> None:
    settings = get_settings()
    manager = CollectorManager(settings)
    try:
        print(f"Polling exchanges: {settings.exchange_list} ...")
        await manager.poll_once()

        overview = manager.analyzer.get_overview()
        print("\n=== OVERVIEW ===")
        print(json.dumps(overview.model_dump(mode="json"), indent=2))

        funding = manager.analyzer.get_funding_opportunities(limit=5)
        print("\n=== TOP 5 FUNDING ===")
        for item in funding:
            print(
                f"  {item.exchange:6s} | {item.symbol:14s} | rate={item.funding_rate_pct:+.4f}% "
                f"| APR={item.apr_pct:+.1f}% | vol=${item.volume_24h_usdt:,.0f}"
            )

        spreads = manager.analyzer.get_spread_opportunities(limit=5)
        print("\n=== TOP 5 SPREADS ===")
        for item in spreads:
            print(
                f"  {item.symbol:14s} | LONG {item.long_exchange:6s} ({item.long_price}) "
                f"-> SHORT {item.short_exchange:6s} ({item.short_price}) "
                f"| spread={item.spread_pct:.3f}% (net={item.est_net_spread_pct:+.3f}%)"
            )

        anomalies = manager.analyzer.get_anomalies(limit=5)
        print("\n=== TOP 5 ANOMALIES ===")
        for item in anomalies:
            print(
                f"  {item.exchange:6s} | {item.symbol:14s} | 24h={item.price_change_24h_pct:+.2f}% "
                f"| score={item.anomaly_score:.2f} | tags={item.tags}"
            )
    finally:
        await manager.stop()


if __name__ == "__main__":
    asyncio.run(main())
