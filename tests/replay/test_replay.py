"""Replay recorded real market data through guards + scanners (structure.md).

Unit tests prove the math on books we invented; this proves the pipeline
survives books the real world actually sent — odd tick sizes, thin levels,
bursts — and that the invariants hold on every single real update.
"""

import json
from decimal import Decimal as D
from pathlib import Path

import pytest

from arb.config import FallbackFees, VenueCfg
from arb.engine.cross import CrossScanner
from arb.engine.fees import FeeBook
from arb.engine.triangular import TriangleScanner
from arb.feeds.books import BookStore, GuardReject
from arb.models import Book, now_ms

FIXTURE = Path(__file__).parent / "fixtures" / "books.jsonl"

pytestmark = pytest.mark.skipif(
    not FIXTURE.exists(), reason="no fixture — run scripts/record_fixture.py first"
)


def load_books():
    fresh = now_ms()  # replay as if every update just arrived
    for line in FIXTURE.read_text().splitlines():
        r = json.loads(line)
        yield Book(
            venue=r["venue"],
            symbol=r["symbol"],
            bids=tuple((D(p), D(a)) for p, a in r["bids"]),
            asks=tuple((D(p), D(a)) for p, a in r["asks"]),
            exchange_ts_ms=r["exchange_ts_ms"],
            local_ts_ms=fresh,
        )


def test_full_pipeline_on_real_data():
    store = BookStore(absurd_spread_pct=D("5"))
    vcfg = VenueCfg(fallback_fees=FallbackFees(maker_pct=D("0.10"), taker_pct=D("0.10")))
    fees = FeeBook({"binance": vcfg, "bybit": vcfg})
    symbols = {r["symbol"] for r in map(json.loads, FIXTURE.read_text().splitlines()) if r["venue"] == "binance"}
    tri = TriangleScanner(
        venue="binance", triangles=[("USDT", "BTC", "ETH"), ("USDT", "BTC", "SOL"), ("USDT", "ETH", "SOL")],
        markets=symbols, books=store, fees=fees, scan_notional_usd=D("90"), staleness_ms=60_000,
    )
    cross = CrossScanner(
        symbol="BTC/USDT", venues=("binance", "bybit"), books=store, fees=fees,
        scan_notional_usd=D("90"), staleness_ms=60_000,
    )

    updates = rejects = opps = 0
    for book in load_books():
        try:
            store.update(book)
        except GuardReject:
            rejects += 1
            continue
        updates += 1
        for opp in (*tri.scan(book.symbol), *cross.scan(book.symbol)):
            opps += 1
            # invariants that must hold on EVERY real book, not just synthetic ones
            assert opp.net_edge_pct == opp.gross_edge_pct - opp.fees_pct
            assert opp.fees_pct > 0
            assert opp.est_slippage_pct >= 0
            assert opp.size_usd == D("90")

    assert updates > 0, "fixture contained no clean books"
    assert opps > 0, "real data produced zero scans — wiring is broken"
    # Real venues virtually never emit crossed/absurd books; a flood means OUR ingestion is wrong
    assert rejects < updates * 0.05
