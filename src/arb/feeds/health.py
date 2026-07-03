"""Per-venue feed health (structure.md feeds/health.py): the numbers the
dashboard and the §11.1 metrics read. Pure bookkeeping — no policy here."""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass, field

from arb.models import now_ms


@dataclass
class VenueHealth:
    updates: int = 0
    reconnects: int = 0
    guard_rejects: Counter = field(default_factory=Counter)
    last_update_ms: int = 0
    # exchange-stamp -> local-receipt lag; None-stamped venues just don't sample
    lag_samples_ms: deque = field(default_factory=lambda: deque(maxlen=500))

    def record_update(self, exchange_ts_ms: int | None, local_ts_ms: int) -> None:
        self.updates += 1
        self.last_update_ms = local_ts_ms
        if exchange_ts_ms:
            self.lag_samples_ms.append(local_ts_ms - exchange_ts_ms)

    def lag_percentiles(self) -> dict[str, int] | None:
        if len(self.lag_samples_ms) < 20:
            return None
        s = sorted(self.lag_samples_ms)
        pick = lambda q: s[min(int(len(s) * q), len(s) - 1)]
        return {"p50": pick(0.50), "p95": pick(0.95), "p99": pick(0.99)}

    def silent_for_ms(self) -> int:
        return now_ms() - self.last_update_ms if self.last_update_ms else -1


class FeedHealth:
    def __init__(self, venues: list[str]):
        self.venues = {v: VenueHealth() for v in venues}

    def snapshot(self) -> dict:
        out = {}
        for name, vh in self.venues.items():
            out[name] = {
                "updates": vh.updates,
                "reconnects": vh.reconnects,
                "guard_rejects": dict(vh.guard_rejects),
                "silent_for_ms": vh.silent_for_ms(),
                "lag_ms": vh.lag_percentiles(),
            }
        return out
