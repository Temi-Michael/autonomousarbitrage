"""VWAP walker (§13.2): the executable price, level by level."""

from decimal import Decimal as D

from arb.engine.depth import walk_buy, walk_sell

ASKS = ((D("61000"), D("0.5")), (D("61001"), D("1.0")), (D("61002"), D("0.3")))
BIDS = ((D("60999"), D("0.4")), (D("60998"), D("1.0")), (D("60990"), D("2.0")))


def test_buy_within_first_level():
    base = walk_buy(ASKS, D("6100"))  # 0.1 BTC worth
    assert base == D("6100") / D("61000")


def test_buy_spans_levels_pays_vwap_not_best_ask():
    # 0.8 BTC: 0.5 @ 61000 + 0.3 @ 61001 → costs more than 0.8 × best ask
    spend = D("0.5") * D("61000") + D("0.3") * D("61001")
    base = walk_buy(ASKS, spend)
    assert base == D("0.8")
    assert spend / base > D("61000")  # slippage is real


def test_buy_insufficient_depth_returns_none():
    assert walk_buy(ASKS, D("1000000000")) is None


def test_sell_within_first_level():
    assert walk_sell(BIDS, D("0.2")) == D("0.2") * D("60999")


def test_sell_spans_levels():
    quote = walk_sell(BIDS, D("1.0"))
    assert quote == D("0.4") * D("60999") + D("0.6") * D("60998")


def test_sell_insufficient_depth_returns_none():
    assert walk_sell(BIDS, D("100")) is None


def test_zero_and_negative_sizes_rejected():
    assert walk_buy(ASKS, D("0")) is None
    assert walk_sell(BIDS, D("-1")) is None
