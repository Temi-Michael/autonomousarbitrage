"""Triangle scanner (§2.1, §12.3): loop product on executable prices.

A triangle (USDT, BTC, ETH) is scanned in BOTH rotations — USDT→BTC→ETH→USDT
and USDT→ETH→BTC→USDT — because an imbalance profitable one way is usually a
loss the other way, and which way it leans flips constantly.

Each hop is resolved against the venue's real market list at construction:
 A→B is either a BUY on market B/A (spend quote A at the asks) or a SELL on
 market A/B (spend base A into the bids). Resolution failing = config error,
 caught at startup, never mid-scan.

Three parallel accumulations through the same books (one walk each):
  top    — top-of-book price, no depth, no fees   (the headline fantasy)
  vwap   — depth-walked, no fees                  (gross, §13.2)
  net    — depth-walked, ×(1-fee) per leg in-kind (what a live cycle keeps)
so slippage (top−vwap) and fees (vwap−net) are measured, not assumed.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from arb.engine import depth
from arb.engine.fees import FeeBook
from arb.feeds.books import BookStore
from arb.models import Opportunity


@dataclass(frozen=True, slots=True)
class Leg:
    symbol: str  # market, e.g. 'ETH/BTC'
    side: str  # 'buy': spend quote, receive base | 'sell': spend base, receive quote


def resolve_legs(assets: tuple[str, str, str], markets: set[str]) -> list[Leg] | None:
    """Map asset rotation A→B→C→A onto real markets, or None if any hop is unlisted."""
    a, b, c = assets
    legs: list[Leg] = []
    for src, dst in ((a, b), (b, c), (c, a)):
        if f"{dst}/{src}" in markets:
            legs.append(Leg(f"{dst}/{src}", "buy"))
        elif f"{src}/{dst}" in markets:
            legs.append(Leg(f"{src}/{dst}", "sell"))
        else:
            return None
    return legs


class TriangleScanner:
    def __init__(
        self,
        venue: str,
        triangles: list[tuple[str, str, str]],
        markets: set[str],
        books: BookStore,
        fees: FeeBook,
        scan_notional_usd: Decimal,
        staleness_ms: int,
    ):
        self.venue = venue
        self.books = books
        self.fees = fees
        self.scan_notional = scan_notional_usd
        self.staleness_ms = staleness_ms
        # path label -> legs, both rotations of every triangle
        self.paths: dict[str, list[Leg]] = {}
        for tri in triangles:
            a, b, c = tri
            for rotation in ((a, b, c), (a, c, b)):
                legs = resolve_legs(rotation, markets)
                if legs is None:
                    raise ValueError(f"triangle {rotation} on {venue}: no market for some hop")
                self.paths[">".join((*rotation, rotation[0]))] = legs
        self.symbols: set[str] = {leg.symbol for legs in self.paths.values() for leg in legs}

    def scan(self, trigger_symbol: str | None = None) -> list[Opportunity]:
        """Re-evaluate every path touching trigger_symbol (all paths if None)."""
        out = []
        for path, legs in self.paths.items():
            if trigger_symbol and all(leg.symbol != trigger_symbol for leg in legs):
                continue
            opp = self._eval(path, legs)
            if opp is not None:
                out.append(opp)
        return out

    def _eval(self, path: str, legs: list[Leg]) -> Opportunity | None:
        keep = self.fees.keep_after_fee(self.venue)
        start = self.scan_notional  # USDT; §8.5 buffer already applied by config
        top = vwap = net = start
        max_age = 0
        leg_detail = []

        for leg in legs:
            book = self.books.get(self.venue, leg.symbol, self.staleness_ms)
            if book is None:
                return None  # stale/missing/guarded-out book — no verdict, no row
            max_age = max(max_age, book.age_ms())
            if leg.side == "buy":
                top = top / book.best_ask
                vwap_next = depth.walk_buy(book.asks, vwap)
                net_next = depth.walk_buy(book.asks, net)
                touched = book.best_ask
            else:
                top = top * book.best_bid
                vwap_next = depth.walk_sell(book.bids, vwap)
                net_next = depth.walk_sell(book.bids, net)
                touched = book.best_bid
            if vwap_next is None or net_next is None:
                return None  # book too thin for our size at this instant
            vwap, net = vwap_next, net_next * keep
            leg_detail.append({"symbol": leg.symbol, "side": leg.side, "price": str(touched)})

        hundred = Decimal(100)
        gross = (vwap / start - 1) * hundred
        net_edge = (net / start - 1) * hundred
        return Opportunity(
            strategy="triangular",
            venue=self.venue,
            venue_sell=None,
            path=path,
            gross_edge_pct=gross,
            fees_pct=gross - net_edge,
            est_slippage_pct=(top / start - 1) * hundred - gross,
            net_edge_pct=net_edge,
            size_usd=start,
            above_threshold=False,  # decided by the caller with the live vol term
            book_age_ms=max_age,
            detail={"legs": leg_detail},
        )
