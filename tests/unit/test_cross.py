"""Cross-exchange scanner: both directions, fees on both legs, thin books."""

from decimal import Decimal as D

import pytest

from arb.engine.cross import CrossScanner
from conftest import make_book


def make_scanner(store, fees):
    return CrossScanner(
        symbol="BTC/USDT",
        venues=("binance", "bybit"),
        books=store,
        fees=fees,
        scan_notional_usd=D("90"),
        staleness_ms=1500,
    )


def test_both_directions_and_exact_edge(store, fees):
    # Bybit bid (61100) above Binance ask (61000): buy binance, sell bybit pays.
    store.update(make_book("binance", "BTC/USDT", "60998", "61000"))
    store.update(make_book("bybit", "BTC/USDT", "61100", "61102"))
    opps = {(o.venue, o.venue_sell): o for o in make_scanner(store, fees).scan()}
    assert set(opps) == {("binance", "bybit"), ("bybit", "binance")}

    win = opps[("binance", "bybit")]
    expected_gross = (D("61100") / D("61000") - 1) * 100
    assert win.gross_edge_pct == pytest.approx(expected_gross)
    # two legs of in-kind fees: (1-f)^2
    expected_net = ((1 + expected_gross / 100) * (1 - D("0.001")) ** 2 - 1) * 100
    assert win.net_edge_pct == pytest.approx(expected_net)
    assert win.est_slippage_pct == 0

    lose = opps[("bybit", "binance")]
    assert lose.net_edge_pct < 0  # buy 61102, sell 60998: negative both ways


def test_phase1_reality_gap_is_below_fees(store, fees):
    # The live-verified 0.011% gap (Phase 1): must come out negative after fees.
    store.update(make_book("binance", "BTC/USDT", "61560.11", "61562.11"))
    store.update(make_book("bybit", "BTC/USDT", "61555.30", "61557.30"))
    assert all(o.net_edge_pct < 0 for o in make_scanner(store, fees).scan())


def test_missing_venue_book_yields_nothing(store, fees):
    store.update(make_book("binance", "BTC/USDT", "60998", "61000"))
    assert make_scanner(store, fees).scan() == []


def test_trigger_symbol_filter(store, fees):
    store.update(make_book("binance", "BTC/USDT", "60998", "61000"))
    store.update(make_book("bybit", "BTC/USDT", "61100", "61102"))
    assert make_scanner(store, fees).scan("ETH/USDT") == []
    assert len(make_scanner(store, fees).scan("BTC/USDT")) == 2
