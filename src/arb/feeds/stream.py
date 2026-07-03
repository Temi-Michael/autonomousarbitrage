"""ccxt.pro WebSocket order-book streams (structure.md feeds/stream.py).

One task per (venue, symbol). ccxt.pro maintains the book internally —
snapshot + diffs, nonce-checked, resnapshot on gap — and raises when its
state is unrecoverable; our loop treats ANY exception as "book unknown":
count a reconnect, back off with jitter-free doubling (1s → 32s cap), retry.
The stale book left behind ages out via the staleness guard within
staleness_ms, so a dead stream silently poisons nothing.

Every clean update is guard-checked into the BookStore and then fanned out
to the engine callback — event-driven end to end (§12.1), no polling.
"""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

import ccxt.pro as ccxtpro

from arb.config import VenueCfg
from arb.feeds.books import BookStore, GuardReject
from arb.feeds.health import FeedHealth
from arb.models import Book
from arb.util import log

OnBook = Callable[[Book], Awaitable[None]]

CCXT_CLASSES = {"binance": ccxtpro.binance, "bybit": ccxtpro.bybit}
BACKOFF_START_S, BACKOFF_CAP_S = 1, 32

# Venues only accept certain depth limits on their WS (learned live 2026-07-03:
# bybit spot allows [1,50,200,1000]). Request the smallest valid >= desired,
# slice to desired locally in Book.from_ccxt.
VALID_WS_LIMITS = {"bybit": (1, 50, 200, 1000)}


def request_limit(venue: str, desired: int) -> int:
    valid = VALID_WS_LIMITS.get(venue)
    if valid is None:
        return desired
    return next((v for v in valid if v >= desired), valid[-1])


def make_exchange(venue: str, cfg: VenueCfg) -> ccxtpro.Exchange:
    if venue not in CCXT_CLASSES:
        raise ValueError(f"no ccxt.pro class mapped for venue {venue!r}")
    return CCXT_CLASSES[venue]({"newUpdates": True, "options": {"defaultType": "spot"}})


async def load_markets(exchanges: dict[str, ccxtpro.Exchange]) -> dict[str, set[str]]:
    """Public call, no keys. Returns venue -> set of active spot symbols."""
    out = {}
    for venue, ex in exchanges.items():
        markets = await ex.load_markets()
        out[venue] = {s for s, m in markets.items() if m.get("spot") and m.get("active") is not False}
    return out


async def stream_book(
    ex: ccxtpro.Exchange,
    venue: str,
    symbol: str,
    depth_levels: int,
    books: BookStore,
    health: FeedHealth,
    on_book: OnBook,
) -> None:
    logger = log.get("feeds.stream", venue=venue, symbol=symbol)
    vh = health.venues[venue]
    backoff = BACKOFF_START_S
    while True:
        try:
            raw = await ex.watch_order_book(symbol, limit=request_limit(venue, depth_levels))
            backoff = BACKOFF_START_S
            book = Book.from_ccxt(venue, symbol, raw, depth_levels)
            try:
                books.update(book)
            except GuardReject as g:
                vh.guard_rejects[g.reason] += 1
                continue
            vh.record_update(book.exchange_ts_ms, book.local_ts_ms)
            await on_book(book)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            vh.reconnects += 1
            logger.warning("stream_error", error=str(e), retry_in_s=backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, BACKOFF_CAP_S)


async def run_streams(
    exchanges: dict[str, ccxtpro.Exchange],
    subscriptions: dict[str, set[str]],  # venue -> symbols
    depth_levels: int,
    books: BookStore,
    health: FeedHealth,
    on_book: OnBook,
) -> None:
    """Run every stream until cancelled; exchanges are closed on the way out."""
    tasks = [
        asyncio.create_task(
            stream_book(exchanges[v], v, sym, depth_levels, books, health, on_book),
            name=f"stream:{v}:{sym}",
        )
        for v, symbols in subscriptions.items()
        for sym in sorted(symbols)
    ]
    try:
        await asyncio.gather(*tasks)
    finally:
        for t in tasks:
            t.cancel()
        for ex in exchanges.values():
            await ex.close()
