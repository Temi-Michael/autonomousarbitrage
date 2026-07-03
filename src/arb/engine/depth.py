"""VWAP depth walker (§13.2): the executable price, not the headline price.

The best ask quotes a price for SOME amount, not any amount. These walkers
consume the ladder level by level and answer the only question that matters:
"if I traded size S right now, what would I actually receive?"

Returns None when the visible book can't absorb the size — the caller treats
that as no opportunity, never as "assume the rest fills at the last price".
"""

from __future__ import annotations

from decimal import Decimal

from arb.models import Level


def walk_buy(asks: tuple[Level, ...], quote_amount: Decimal) -> Decimal | None:
    """Spend `quote_amount` of quote currency into the asks; return base received."""
    if quote_amount <= 0:
        return None
    remaining = quote_amount
    base = Decimal(0)
    for price, amount in asks:
        cost = price * amount
        if cost >= remaining:
            return base + remaining / price
        base += amount
        remaining -= cost
    return None  # book too thin for this size


def walk_sell(bids: tuple[Level, ...], base_amount: Decimal) -> Decimal | None:
    """Sell `base_amount` of base currency into the bids; return quote received."""
    if base_amount <= 0:
        return None
    remaining = base_amount
    quote = Decimal(0)
    for price, amount in bids:
        if amount >= remaining:
            return quote + remaining * price
        quote += amount * price
        remaining -= amount
    return None
