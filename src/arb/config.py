"""Config loader: .env (secrets) + config/*.yaml (tunables), validated at boot.

Split rule (structure.md): secrets only ever come from the environment;
YAML files hold everything we tune and are safe to commit. A config error
must kill the process at startup with a readable message — never surface
mid-trade.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Strategy(BaseModel):
    execute: Literal["triangular", "cross", "both", "shadow-only"] = "shadow-only"


class CrossPair(BaseModel):
    symbol: str
    venues: list[str] = Field(min_length=2, max_length=2)

    @field_validator("symbol")
    @classmethod
    def unified_symbol(cls, v: str) -> str:
        if "/" not in v:
            raise ValueError(f"cross pair symbol must be BASE/QUOTE, got {v!r}")
        return v


class Markets(BaseModel):
    triangles: list[tuple[str, str, str]] = []
    cross_pairs: list[CrossPair] = []

    @field_validator("triangles")
    @classmethod
    def three_distinct_assets(cls, v):
        for t in v:
            if len(set(t)) != 3:
                raise ValueError(f"triangle needs 3 distinct assets, got {t}")
        return v


class Thresholds(BaseModel):
    min_net_edge_pct: Decimal
    max_trade_usd: Decimal
    daily_loss_halt_pct: Decimal
    capital_buffer_pct: Decimal = Decimal("10")

    @property
    def scan_notional_usd(self) -> Decimal:
        """What a live cycle would actually deploy (§8.5) — shadow measures
        with the same number so its answer transfers to live unchanged."""
        return self.max_trade_usd * (1 - self.capital_buffer_pct / 100)


class Feeds(BaseModel):
    book_depth_levels: int = 20
    staleness_ms: int = 1500  # §13.3 guard: books older than this don't get scanned
    absurd_spread_pct: Decimal = Decimal("5")  # §13.3: wider than this = broken data
    assumed_order_latency_ms: int = 1000  # §13.4 vol×latency term; Phase 1 measured 750–1500


class LoggingCfg(BaseModel):
    edge_band_pct: Decimal = Decimal("0.02")  # §11.3 throttle
    heartbeat_sec: int = 1


class Retention(BaseModel):
    opportunities_days: int = 90


class Settings(BaseModel):
    strategy: Strategy
    markets: Markets
    thresholds: Thresholds
    feeds: Feeds = Feeds()
    logging: LoggingCfg = LoggingCfg()
    retention: Retention = Retention()


class FallbackFees(BaseModel):
    maker_pct: Decimal
    taker_pct: Decimal


class VenueCfg(BaseModel):
    enabled: bool = True
    role: str = ""
    mode: Literal["testnet", "live"] = "testnet"
    rest: str = ""
    ws: str = ""
    testnet_rest: str = ""
    testnet_ws: str = ""
    rate_budget: dict = {}
    fallback_fees: FallbackFees

    @property
    def taker_fee(self) -> Decimal:
        """As a fraction (0.001), not a percent — internal math never mixes units."""
        return self.fallback_fees.taker_pct / 100


class Env(BaseSettings):
    """Secrets + run mode, from .env / environment only."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    arb_env: Literal["testnet", "live"] = "testnet"
    database_url: str = "postgresql://arb:arb@localhost:5433/arb"


class AppConfig(BaseModel):
    settings: Settings
    venues: dict[str, VenueCfg]
    env: Env

    @model_validator(mode="after")
    def cross_pair_venues_exist(self):
        for cp in self.settings.markets.cross_pairs:
            for v in cp.venues:
                if v not in self.venues or not self.venues[v].enabled:
                    raise ValueError(f"cross pair {cp.symbol} names venue {v!r} which is missing/disabled")
        return self


def load(config_dir: str | Path = "config") -> AppConfig:
    config_dir = Path(config_dir)
    settings = Settings(**yaml.safe_load((config_dir / "settings.yaml").read_text()))
    raw_venues = yaml.safe_load((config_dir / "venues.yaml").read_text())
    venues = {name: VenueCfg(**cfg) for name, cfg in raw_venues.items() if isinstance(cfg, dict)}
    return AppConfig(settings=settings, venues=venues, env=Env())
