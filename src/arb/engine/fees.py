"""Fee book (§7): what each leg actually costs.

Phase 2 (shadow, no keys) serves the fallback rates from venues.yaml.
Phase 4 upgrades `refresh()` to the authenticated fetch_trading_fees call —
callers never know the difference. Fees are FRACTIONS here (0.001), applied
in-kind per leg exactly like the exchange does (§12.3): what you receive is
multiplied by (1 - fee), so three legs compound rather than merely add.
"""

from __future__ import annotations

from decimal import Decimal

from arb.config import VenueCfg

ONE = Decimal(1)


class FeeBook:
    def __init__(self, venues: dict[str, VenueCfg]):
        self._taker: dict[str, Decimal] = {name: cfg.taker_fee for name, cfg in venues.items()}

    def taker(self, venue: str) -> Decimal:
        return self._taker[venue]

    def keep_after_fee(self, venue: str) -> Decimal:
        """Multiplier applied to every leg's proceeds."""
        return ONE - self._taker[venue]

    async def refresh(self) -> None:
        """Phase 4: authenticated per-account fee fetch (VIP tiers, BNB discount)."""
