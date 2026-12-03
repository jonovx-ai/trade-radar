from __future__ import annotations

from functools import lru_cache
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Server
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: str = "*"

    # Market Data Collector
    enabled_exchanges: str = "bybit,okx,bitget,bingx,mexc"
    poll_interval_seconds: int = 15
    min_volume_24h_usdt: float = 1_000_000.0
    max_oi_symbols_per_exchange: int = 30
    history_window_minutes: int = 60

    @property
    def exchange_list(self) -> List[str]:
        return [
            e.strip().lower()
            for e in self.enabled_exchanges.split(",")
            if e.strip()
        ]

    @property
    def cors_origin_list(self) -> List[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
