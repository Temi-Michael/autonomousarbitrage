"""Threshold decision (§13.4): edge > min_edge + volatility×latency rent.

The static part (fees + slippage) is already inside net_edge_pct by the time
an Opportunity reaches us. What's left is the dynamic part: how much can the
price move during our order's flight time? A fast market must clear a higher
bar than a sleepy one — that is the vol_term.

RollingVol is a risk ESTIMATE, not money math, so it uses floats internally
(statistics on Decimals buys nothing); the result crosses back to Decimal at
the boundary. Money-path modules (depth/fees/triangular/cross) stay
float-free — enforced by tests/unit/test_money_discipline.py.
"""

from __future__ import annotations

import math
from collections import deque
from decimal import Decimal


class RollingVol:
    """Per-second return volatility from a rolling window of mid prices.

    Samples are throttled to >= min_gap_ms apart so a burst of book updates
    doesn't masquerade as low volatility.
    """

    def __init__(self, window_sec: float = 60.0, min_gap_ms: int = 250):
        self._window_ms = int(window_sec * 1000)
        self._min_gap_ms = min_gap_ms
        self._samples: deque[tuple[int, float]] = deque()  # (ts_ms, mid)

    def observe(self, ts_ms: int, mid: Decimal) -> None:
        if self._samples and ts_ms - self._samples[-1][0] < self._min_gap_ms:
            return
        self._samples.append((ts_ms, float(mid)))
        cutoff = ts_ms - self._window_ms
        while self._samples and self._samples[0][0] < cutoff:
            self._samples.popleft()

    def per_sqrt_sec(self) -> float | None:
        """Stdev of log returns, normalized to a 1-second horizon.
        None until the window has enough samples to mean anything."""
        if len(self._samples) < 10:
            return None
        rets, dts = [], []
        prev_ts, prev_mid = self._samples[0]
        for ts, mid in list(self._samples)[1:]:
            if prev_mid > 0 and mid > 0:
                rets.append(math.log(mid / prev_mid))
                dts.append((ts - prev_ts) / 1000)
            prev_ts, prev_mid = ts, mid
        mean_dt = sum(dts) / len(dts)
        if mean_dt <= 0:
            return None
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / max(len(rets) - 1, 1)
        return math.sqrt(var / mean_dt)


def vol_term_pct(vol_per_sqrt_sec: float | None, latency_ms: int) -> Decimal:
    """Expected 1-sigma price move (in %) during the order's flight time.
    Unknown volatility → 0: shadow keeps collecting rather than freezing,
    and the stored vol_term makes the assumption auditable per row."""
    if vol_per_sqrt_sec is None:
        return Decimal(0)
    move = vol_per_sqrt_sec * math.sqrt(latency_ms / 1000) * 100
    return Decimal(str(round(move, 6)))


def is_above_threshold(net_edge_pct: Decimal, min_edge_pct: Decimal, vol_pct: Decimal) -> bool:
    return net_edge_pct >= min_edge_pct + vol_pct
