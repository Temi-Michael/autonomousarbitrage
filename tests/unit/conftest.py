"""Shared synthetic-market builders for engine tests."""

from decimal import Decimal as D

import pytest

from arb.config import FallbackFees, VenueCfg
from arb.engine.fees import FeeBook
from arb.feeds.books import BookStore
from arb.models import Book, now_ms

DEEP = D("10000")  # enough size that VWAP == top of book (no slippage)


def make_book(venue, symbol, bid=None, ask=None, *, bids=None, asks=None, age_ms: int = 0) -> Book:
    """Simple form: one deep level per side. Ladder form: pass bids=/asks=
    as [(price, amount), ...] strings/decimals for slippage scenarios."""
    to_levels = lambda ladder: tuple((D(str(p)), D(str(a))) for p, a in ladder)
    return Book(
        venue=venue,
        symbol=symbol,
        bids=to_levels(bids if bids is not None else [(bid, DEEP)]),
        asks=to_levels(asks if asks is not None else [(ask, DEEP)]),
        exchange_ts_ms=None,
        local_ts_ms=now_ms() - age_ms,
    )


@pytest.fixture
def fees():
    cfg = VenueCfg(fallback_fees=FallbackFees(maker_pct=D("0.10"), taker_pct=D("0.10")))
    return FeeBook({"binance": cfg, "bybit": cfg})


@pytest.fixture
def store():
    return BookStore(absurd_spread_pct=D("5"))
