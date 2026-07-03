"""Cross-exchange spread scanner (§2.2, §13.1): same pair, two venues.

Pre-funded model: both venues already hold both assets, so the two legs are
simultaneous and there is no transfer in the loop. Both directions are
evaluated every scan — there is no "cheap venue" to assume in advance; the
lean flips constantly (verified live in Phase 1: the gap oscillated around
fee noise in both directions).

Same-quote rule (§13.1) is structural here: one symbol string is priced on
both venues, so USDT is only ever compared with USDT.
"""

from __future__ import annotations

from decimal import Decimal

from arb.engine import depth
from arb.engine.fees import FeeBook
from arb.feeds.books import BookStore
from arb.models import Opportunity


class CrossScanner:
    def __init__(
        self,
        symbol: str,
        venues: tuple[str, str],
        books: BookStore,
        fees: FeeBook,
        scan_notional_usd: Decimal,
        staleness_ms: int,
    ):
        self.symbol = symbol
        self.venues = venues
        self.books = books
        self.fees = fees
        self.scan_notional = scan_notional_usd
        self.staleness_ms = staleness_ms
        self.symbols = {symbol}

    def scan(self, trigger_symbol: str | None = None) -> list[Opportunity]:
        if trigger_symbol and trigger_symbol != self.symbol:
            return []
        a, b = self.venues
        out = []
        for buy_venue, sell_venue in ((a, b), (b, a)):
            opp = self._eval(buy_venue, sell_venue)
            if opp is not None:
                out.append(opp)
        return out

    def _eval(self, buy_venue: str, sell_venue: str) -> Opportunity | None:
        buy_book = self.books.get(buy_venue, self.symbol, self.staleness_ms)
        sell_book = self.books.get(sell_venue, self.symbol, self.staleness_ms)
        if buy_book is None or sell_book is None:
            return None

        start = self.scan_notional
        hundred = Decimal(100)

        # Leg 1: quote -> base on the buy venue (fee in-kind on base received)
        base_vwap = depth.walk_buy(buy_book.asks, start)
        if base_vwap is None:
            return None
        base_net = base_vwap * self.fees.keep_after_fee(buy_venue)
        # Leg 2: base -> quote on the sell venue (sell what we'd actually hold)
        quote_vwap = depth.walk_sell(sell_book.bids, base_vwap)
        quote_net_raw = depth.walk_sell(sell_book.bids, base_net)
        if quote_vwap is None or quote_net_raw is None:
            return None
        quote_net = quote_net_raw * self.fees.keep_after_fee(sell_venue)

        top = start / buy_book.best_ask * sell_book.best_bid
        gross = (quote_vwap / start - 1) * hundred
        net_edge = (quote_net / start - 1) * hundred
        return Opportunity(
            strategy="cross",
            venue=buy_venue,
            venue_sell=sell_venue,
            path=self.symbol,
            gross_edge_pct=gross,
            fees_pct=gross - net_edge,
            est_slippage_pct=(top / start - 1) * hundred - gross,
            net_edge_pct=net_edge,
            size_usd=start,
            above_threshold=False,  # decided by the caller with the live vol term
            book_age_ms=max(buy_book.age_ms(), sell_book.age_ms()),
            detail={
                "buy": {"venue": buy_venue, "best_ask": str(buy_book.best_ask)},
                "sell": {"venue": sell_venue, "best_bid": str(sell_book.best_bid)},
            },
        )
