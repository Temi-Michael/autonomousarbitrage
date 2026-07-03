"""Replay logic (§13.5 honesty constraints): episodes not rows, latency filter,
vol-raised bar, entry-row P&L. Pure functions — no DB involved."""

from decimal import Decimal

from arb.analytics.shadow_report import ReplayResult, Row, replay

D = Decimal
KEY = ("triangular", "USDT>BTC>ETH>USDT", "binance", "")


def rows(*specs):
    """specs: (ts_ms, edge_pct) or (ts_ms, edge_pct, vol_pct)."""
    return {KEY: [Row(t, D(e), D("90"), D(v[0]) if v else D("0")) for t, e, *v in specs]}


def test_persistent_episode_is_one_trade_not_many_rows():
    # 5 heartbeat rows over 4s, all above 0.10 → exactly ONE trade
    data = rows((0, "0.20"), (1000, "0.21"), (2000, "0.19"), (3000, "0.22"), (4000, "0.20"))
    res = replay(data, D("0.10"), latency_ms=1000)
    assert res.trades == 1
    # P&L booked at ENTRY row: 0.20% of $90
    assert res.pnl_usd == D("0.20") / 100 * 90


def test_episode_dying_faster_than_latency_does_not_count():
    data = rows((0, "0.30"), (500, "0.30"))  # lived 500ms, latency 1000ms
    res = replay(data, D("0.10"), latency_ms=1000)
    assert res.trades == 0
    assert res.episodes_too_short == 1


def test_gap_splits_into_two_episodes():
    # above-bar rows separated by 10s of silence (edge was below bar between)
    data = rows((0, "0.20"), (2000, "0.20"), (12000, "0.20"), (14000, "0.20"))
    res = replay(data, D("0.10"), latency_ms=1000)
    assert res.trades == 2


def test_below_threshold_row_ends_episode():
    data = rows((0, "0.20"), (1000, "0.05"), (2000, "0.20"), (4000, "0.20"))
    res = replay(data, D("0.10"), latency_ms=1000)
    # first episode is single-row (0ms life) → too short; second lives 2s → trades
    assert res.trades == 1
    assert res.episodes_too_short == 1


def test_vol_term_raises_the_bar():
    # edge 0.20 clears bar 0.10 only when vol term is low
    calm = rows((0, "0.20"), (2000, "0.20"))
    violent = rows((0, "0.20", "0.15"), (2000, "0.20", "0.15"))
    assert replay(calm, D("0.10"), 1000).trades == 1
    assert replay(violent, D("0.10"), 1000).trades == 0


def test_higher_threshold_fewer_trades():
    data = rows((0, "0.12"), (2000, "0.12"), (10000, "0.40"), (12000, "0.40"))
    lo, hi = replay(data, D("0.10"), 1000), replay(data, D("0.30"), 1000)
    assert lo.trades == 2 and hi.trades == 1


def test_money_stays_decimal():
    res = replay(rows((0, "0.20"), (2000, "0.20")), D("0.10"), 1000)
    assert isinstance(res.pnl_usd, Decimal)
    assert isinstance(res.avg_edge_pct, Decimal)


def test_empty_dataset():
    res = replay({}, D("0.10"), 1000)
    assert res.trades == 0 and res.pnl_usd == 0 and res.avg_edge_pct is None
