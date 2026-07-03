"""§13.4 threshold math: the vol×latency rent and the final verdict."""

from decimal import Decimal as D

from arb.engine.thresholds import RollingVol, is_above_threshold, vol_term_pct


def test_flat_market_has_zero_vol():
    v = RollingVol(window_sec=60)
    for i in range(30):
        v.observe(i * 300, D("61000"))
    assert v.per_sqrt_sec() == 0


def test_insufficient_samples_returns_none():
    v = RollingVol()
    v.observe(0, D("61000"))
    assert v.per_sqrt_sec() is None


def test_moving_market_has_positive_vol_and_burst_throttle():
    v = RollingVol(window_sec=60, min_gap_ms=250)
    prices = ["61000", "61050", "60990", "61080", "60940", "61020"] * 5
    for i, p in enumerate(prices):
        v.observe(i * 300, D(p))
        v.observe(i * 300 + 10, D("1"))  # burst sample inside min_gap: ignored
    vol = v.per_sqrt_sec()
    assert vol is not None and vol > 0


def test_vol_term_scales_with_latency():
    slow = vol_term_pct(0.0005, 1000)
    fast = vol_term_pct(0.0005, 250)
    assert slow > fast > 0
    assert vol_term_pct(None, 1000) == 0  # unknown vol: recorded as 0, auditable


def test_verdict_boundary():
    assert is_above_threshold(D("0.20"), D("0.15"), D("0.05"))
    assert not is_above_threshold(D("0.199"), D("0.15"), D("0.05"))
