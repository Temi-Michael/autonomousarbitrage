#!/usr/bin/env python3
"""Capture live WebSocket order books into a replay fixture (structure.md).

    python scripts/record_fixture.py [seconds] [outfile]

Defaults: 20 seconds → tests/replay/fixtures/books.jsonl. Uses the same
config + stream code as the bot, so what replay tests exercise is exactly
what production ingests. Public streams, no keys.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from arb import config as config_mod
from arb.feeds import stream
from arb.feeds.books import BookStore
from arb.feeds.health import FeedHealth
from arb.main import Bot
from arb.models import Book
from arb.util import log


async def record(seconds: int, outfile: Path) -> None:
    cfg = config_mod.load()
    bot = Bot(cfg)
    exchanges = {v: stream.make_exchange(v, c) for v, c in cfg.venues.items() if c.enabled}
    markets = await stream.load_markets(exchanges)
    subs = bot.build_scanners(markets)

    outfile.parent.mkdir(parents=True, exist_ok=True)
    count = 0

    with outfile.open("w") as fh:

        async def on_book(book: Book) -> None:
            nonlocal count
            fh.write(
                json.dumps(
                    {
                        "venue": book.venue,
                        "symbol": book.symbol,
                        "bids": [[str(p), str(a)] for p, a in book.bids],
                        "asks": [[str(p), str(a)] for p, a in book.asks],
                        "exchange_ts_ms": book.exchange_ts_ms,
                        "local_ts_ms": book.local_ts_ms,
                    }
                )
                + "\n"
            )
            count += 1

        task = asyncio.create_task(
            stream.run_streams(
                exchanges, subs, cfg.settings.feeds.book_depth_levels,
                BookStore(cfg.settings.feeds.absurd_spread_pct),
                FeedHealth(list(exchanges)), on_book,
            )
        )
        await asyncio.sleep(seconds)
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass

    print(f"recorded {count} book updates over {seconds}s -> {outfile}")


if __name__ == "__main__":
    log.setup("WARNING")
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("tests/replay/fixtures/books.jsonl")
    asyncio.run(record(secs, out))
