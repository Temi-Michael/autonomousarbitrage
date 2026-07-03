"""Triangle scanner: loop product, both rotations, fees in-kind, slippage."""

from decimal import Decimal as D

import pytest

from arb.engine.triangular import Leg, TriangleScanner, resolve_legs
from conftest import make_book

MARKETS = {"BTC/USDT", "ETH/BTC", "ETH/USDT"}


def load_market(store):
    # ETH/USDT bid (2452) rich vs implied ETH/BTC×BTC/USDT ask (0.04×61000=2440):
    # the USDT>BTC>ETH>USDT rotation carries a real gross edge, reverse loses.
    store.update(make_book("binance", "BTC/USDT", "60999", "61000"))
    store.update(make_book("binance", "ETH/BTC", "0.03999", "0.04"))
    store.update(make_book("binance", "ETH/USDT", "2452", "2453"))


def make_scanner(store, fees):
    return TriangleScanner(
        venue="binance",
        triangles=[("USDT", "BTC", "ETH")],
        markets=MARKETS,
        books=store,
        fees=fees,
        scan_notional_usd=D("90"),
        staleness_ms=1500,
    )


def test_resolve_legs_buy_and_sell_hops():
    legs = resolve_legs(("USDT", "BTC", "ETH"), MARKETS)
    assert legs == [Leg("BTC/USDT", "buy"), Leg("ETH/BTC", "buy"), Leg("ETH/USDT", "sell")]
    legs_rev = resolve_legs(("USDT", "ETH", "BTC"), MARKETS)
    assert legs_rev == [Leg("ETH/USDT", "buy"), Leg("ETH/BTC", "sell"), Leg("BTC/USDT", "sell")]


def test_resolve_legs_unlisted_hop_is_none():
    assert resolve_legs(("USDT", "BTC", "XYZ"), MARKETS) is None


def test_both_rotations_scanned_and_edges_are_exact(store, fees):
    load_market(store)
    opps = {o.path: o for o in make_scanner(store, fees).scan()}
    assert set(opps) == {"USDT>BTC>ETH>USDT", "USDT>ETH>BTC>USDT"}

    fwd = opps["USDT>BTC>ETH>USDT"]
    expected_gross = (D("2452") / (D("0.04") * D("61000")) - 1) * 100
    assert fwd.gross_edge_pct == pytest.approx(expected_gross)
    # fees in-kind: three legs compound (1-f)^3
    expected_net = ((1 + expected_gross / 100) * (1 - D("0.001")) ** 3 - 1) * 100
    assert fwd.net_edge_pct == pytest.approx(expected_net)
    assert fwd.fees_pct == fwd.gross_edge_pct - fwd.net_edge_pct
    assert fwd.est_slippage_pct == 0  # deep books: executable == headline

    rev = opps["USDT>ETH>BTC>USDT"]
    assert rev.net_edge_pct < 0  # the imbalance only pays one way


def test_thin_book_slippage_is_positive(store, fees):
    load_market(store)
    # Restack BTC/USDT asks so our 90 USDT must walk past a tiny first level
    store.update(
        make_book(
            "binance", "BTC/USDT",
            bids=[("60999", "10000")],
            asks=[("61000", "0.0001"), ("61500", "10000")],
        )
    )
    fwd = next(o for o in make_scanner(store, fees).scan() if o.path == "USDT>BTC>ETH>USDT")
    assert fwd.est_slippage_pct > 0
    assert fwd.gross_edge_pct < (D("2452") / (D("0.04") * D("61000")) - 1) * 100


def test_stale_book_yields_no_verdict(store, fees):
    load_market(store)
    store.update(make_book("binance", "ETH/BTC", "0.03999", "0.04", age_ms=5000))
    assert make_scanner(store, fees).scan() == []  # both rotations touch ETH/BTC


def test_trigger_symbol_filters_paths(store, fees):
    load_market(store)
    assert make_scanner(store, fees).scan("SOL/USDT") == []
    assert len(make_scanner(store, fees).scan("ETH/BTC")) == 2
