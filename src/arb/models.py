"""Domain types shared across layers (structure.md).

Money discipline: every price/amount is Decimal. Floats from ccxt die at the
feeds boundary (`Book.from_ccxt`) — nothing downstream ever touches one.
CyclePlan / Intent / Fill arrive with Phase 4 (execution); Phase 2 needs only
the market-data and detection types.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from decimal import Decimal

Level = tuple[Decimal, Decimal]  # (price, amount)


def now_ms() -> int:
    return int(time.time() * 1000)


@dataclass(frozen=True, slots=True)
class Book:
    """One venue's order book for one symbol, at one instant."""

    venue: str
    symbol: str
    bids: tuple[Level, ...]  # price descending
    asks: tuple[Level, ...]  # price ascending
    exchange_ts_ms: int | None  # venue's own stamp; None if venue omits it
    local_ts_ms: int  # when WE received it — staleness is measured from this

    @classmethod
    def from_ccxt(cls, venue: str, symbol: str, raw: dict, depth: int) -> "Book":
        """The float→Decimal boundary. str() first: Decimal(0.1) would inherit
        the float's binary error; Decimal(str(0.1)) is exact."""
        to_levels = lambda side: tuple(
            (Decimal(str(p)), Decimal(str(a))) for p, a, *_ in side[:depth]
        )
        return cls(
            venue=venue,
            symbol=symbol,
            bids=to_levels(raw["bids"]),
            asks=to_levels(raw["asks"]),
            exchange_ts_ms=raw.get("timestamp"),
            local_ts_ms=now_ms(),
        )

    @property
    def best_bid(self) -> Decimal:
        return self.bids[0][0]

    @property
    def best_ask(self) -> Decimal:
        return self.asks[0][0]

    @property
    def mid(self) -> Decimal:
        return (self.best_bid + self.best_ask) / 2

    def age_ms(self) -> int:
        return now_ms() - self.local_ts_ms


@dataclass(frozen=True, slots=True)
class Opportunity:
    """One detection — the row that feeds the shadow dataset (§13.5).

    Edge fields are percentages (0.19 == 0.19%). Invariant:
    net_edge_pct == gross_edge_pct - fees_pct, where gross is already
    depth-aware (VWAP, §13.2) and est_slippage_pct records what depth cost
    versus the top-of-book fantasy.
    """

    strategy: str  # 'triangular' | 'cross'
    venue: str  # triangular: the one venue; cross: buy venue
    venue_sell: str | None  # cross only
    path: str  # 'USDT>BTC>ETH>USDT' or 'BTC/USDT'
    gross_edge_pct: Decimal
    fees_pct: Decimal
    est_slippage_pct: Decimal
    net_edge_pct: Decimal
    size_usd: Decimal
    above_threshold: bool
    book_age_ms: int
    detail: dict = field(default_factory=dict)

    def detail_json(self) -> str:
        return json.dumps(self.detail, default=str)
