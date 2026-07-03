"""In-memory book store + data-integrity guards (§13.3).

Guards run at WRITE time (reject broken books before anyone sees them) and
at READ time (staleness is a property of when the reader looks, not when the
book arrived). A book that fails a guard leaves the previous good book in
place but marked unusable via its age — the engine simply skips paths whose
inputs aren't trustworthy this instant. Missing an opportunity is free;
trading on broken data is not.
"""

from __future__ import annotations

from decimal import Decimal

from arb.models import Book

Key = tuple[str, str]  # (venue, symbol)


class GuardReject(Exception):
    """Raised at write time so the caller can count and log the reason."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


class BookStore:
    def __init__(self, absurd_spread_pct: Decimal):
        self._books: dict[Key, Book] = {}
        self._absurd = absurd_spread_pct / 100

    def update(self, book: Book) -> None:
        if not book.bids or not book.asks:
            raise GuardReject("empty_side")
        if book.best_bid >= book.best_ask:
            # Venue sent nonsense or we assembled a partial snapshot (§13.3)
            raise GuardReject("crossed_book")
        if (book.best_ask - book.best_bid) / book.best_bid > self._absurd:
            # A "spread" this wide is broken data, not free money (§13.3)
            raise GuardReject("absurd_spread")
        self._books[(book.venue, book.symbol)] = book

    def get(self, venue: str, symbol: str, max_age_ms: int) -> Book | None:
        """The staleness guard: never hand out a book older than max_age_ms."""
        book = self._books.get((venue, symbol))
        if book is None or book.age_ms() > max_age_ms:
            return None
        return book
