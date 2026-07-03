"""§13.3 data-integrity guards: broken data never reaches a scanner."""

from decimal import Decimal as D

import pytest

from arb.feeds.books import BookStore, GuardReject
from conftest import make_book


@pytest.fixture
def store():
    return BookStore(absurd_spread_pct=D("5"))


def test_good_book_stored_and_readable(store):
    store.update(make_book("binance", "BTC/USDT", "60999", "61000"))
    assert store.get("binance", "BTC/USDT", 1500) is not None


def test_crossed_book_rejected(store):
    with pytest.raises(GuardReject) as e:
        store.update(make_book("binance", "BTC/USDT", "61001", "61000"))
    assert e.value.reason == "crossed_book"


def test_absurd_spread_rejected(store):
    with pytest.raises(GuardReject) as e:
        store.update(make_book("binance", "BTC/USDT", "50000", "61000"))
    assert e.value.reason == "absurd_spread"


def test_empty_side_rejected(store):
    book = make_book("binance", "BTC/USDT", "60999", "61000")
    broken = type(book)(
        venue=book.venue, symbol=book.symbol, bids=(), asks=book.asks,
        exchange_ts_ms=None, local_ts_ms=book.local_ts_ms,
    )
    with pytest.raises(GuardReject) as e:
        store.update(broken)
    assert e.value.reason == "empty_side"


def test_rejected_book_leaves_previous_good_book(store):
    store.update(make_book("binance", "BTC/USDT", "60999", "61000"))
    with pytest.raises(GuardReject):
        store.update(make_book("binance", "BTC/USDT", "61001", "61000"))
    good = store.get("binance", "BTC/USDT", 1500)
    assert good is not None and good.best_ask == D("61000")


def test_staleness_guard_at_read_time(store):
    store.update(make_book("binance", "BTC/USDT", "60999", "61000", age_ms=2000))
    assert store.get("binance", "BTC/USDT", 1500) is None
    assert store.get("binance", "BTC/USDT", 3000) is not None
