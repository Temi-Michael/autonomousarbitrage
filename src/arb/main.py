"""Bot entrypoint: config → feeds → engine → database.

    python -m arb.main [--config-dir config] [--i-mean-it]

Architecture rule made physical (structure.md rule 1): scanners emit
Opportunity objects and this file decides where they flow. In Phase 2 they
flow to exactly one place — the opportunities table. The executor is not an
option that is off; it is a wire that does not exist yet. It gets soldered
in at Phase 4, behind the §15 gates.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import signal
import sys

from arb import config as config_mod
from arb.engine.cross import CrossScanner
from arb.engine.fees import FeeBook
from arb.engine.thresholds import RollingVol, is_above_threshold, vol_term_pct
from arb.engine.triangular import TriangleScanner
from arb.feeds import stream
from arb.feeds.books import BookStore
from arb.feeds.health import FeedHealth
from arb.models import Book, Opportunity
from arb.store import db, repo
from arb.util import log

STATUS_EVERY_S = 60


class Bot:
    def __init__(self, cfg: config_mod.AppConfig):
        self.cfg = cfg
        s = cfg.settings
        self.books = BookStore(absurd_spread_pct=s.feeds.absurd_spread_pct)
        self.health = FeedHealth(list(v for v, c in cfg.venues.items() if c.enabled))
        self.fees = FeeBook(cfg.venues)
        self.vol: dict[tuple[str, str], RollingVol] = {}
        self.scanners: list = []
        self.writer: repo.OpportunityWriter | None = None
        self.log = log.get("main")

    def build_scanners(self, markets_by_venue: dict[str, set[str]]) -> dict[str, set[str]]:
        """Construct scanners against real market lists; return subscriptions."""
        s = self.cfg.settings
        subs: dict[str, set[str]] = {}
        tri_venue = next(v for v, c in self.cfg.venues.items() if c.role == "primary")
        if s.markets.triangles:
            tri = TriangleScanner(
                venue=tri_venue,
                triangles=s.markets.triangles,
                markets=markets_by_venue[tri_venue],
                books=self.books,
                fees=self.fees,
                scan_notional_usd=s.thresholds.scan_notional_usd,
                staleness_ms=s.feeds.staleness_ms,
            )
            self.scanners.append(tri)
            subs.setdefault(tri_venue, set()).update(tri.symbols)
        for cp in s.markets.cross_pairs:
            for v in cp.venues:
                if cp.symbol not in markets_by_venue[v]:
                    raise ValueError(f"{cp.symbol} not listed on {v}")
                subs.setdefault(v, set()).add(cp.symbol)
            self.scanners.append(
                CrossScanner(
                    symbol=cp.symbol,
                    venues=(cp.venues[0], cp.venues[1]),
                    books=self.books,
                    fees=self.fees,
                    scan_notional_usd=s.thresholds.scan_notional_usd,
                    staleness_ms=s.feeds.staleness_ms,
                )
            )
        return subs

    async def on_book(self, book: Book) -> None:
        """The event-driven hot path (§12.1): observe vol, rescan, enqueue."""
        vol = self.vol.setdefault((book.venue, book.symbol), RollingVol())
        vol.observe(book.local_ts_ms, book.mid)
        for scanner in self.scanners:
            for opp in scanner.scan(book.symbol):
                self.writer.offer(self._decide(opp))

    def _decide(self, opp: Opportunity) -> Opportunity:
        """Attach the live vol×latency term and the threshold verdict (§13.4)."""
        worst = max(
            (self.vol[k].per_sqrt_sec() or 0.0 for k in self._involved(opp) if k in self.vol),
            default=None,
        )
        vol_pct = vol_term_pct(worst, self.cfg.settings.feeds.assumed_order_latency_ms)
        above = is_above_threshold(opp.net_edge_pct, self.cfg.settings.thresholds.min_net_edge_pct, vol_pct)
        return dataclasses.replace(
            opp, above_threshold=above, detail={**opp.detail, "vol_term_pct": str(vol_pct)}
        )

    def _involved(self, opp: Opportunity) -> list[tuple[str, str]]:
        if opp.strategy == "cross":
            return [(opp.venue, opp.path), (opp.venue_sell, opp.path)]
        return [(opp.venue, leg["symbol"]) for leg in opp.detail.get("legs", [])]

    async def status_loop(self, pool) -> None:
        while True:
            await asyncio.sleep(STATUS_EVERY_S)
            snap = self.health.snapshot()
            self.log.info(
                "status", feeds=snap, written=self.writer.written, dropped=self.writer.dropped
            )
            await repo.insert_event(pool, "info", "status", "periodic status", detail=log.to_json(snap))


async def run(cfg: config_mod.AppConfig) -> None:
    logger = log.get("main")
    bot = Bot(cfg)
    pool = await db.connect(cfg.env.database_url)
    bot.writer = repo.OpportunityWriter(
        pool, cfg.settings.logging.edge_band_pct, cfg.settings.logging.heartbeat_sec
    )
    exchanges = {
        v: stream.make_exchange(v, c) for v, c in cfg.venues.items() if c.enabled
    }
    try:
        markets = await stream.load_markets(exchanges)
        subs = bot.build_scanners(markets)
        logger.info(
            "starting",
            mode=cfg.settings.strategy.execute,
            execution_wired=False,  # Phase 2: structurally shadow
            subscriptions={v: sorted(s) for v, s in subs.items()},
        )
        await repo.insert_event(pool, "info", "startup", f"shadow bot up, executing={cfg.settings.strategy.execute}")
        await asyncio.gather(
            stream.run_streams(
                exchanges, subs, cfg.settings.feeds.book_depth_levels, bot.books, bot.health, bot.on_book
            ),
            bot.writer.run(),
            bot.status_loop(pool),
        )
    finally:
        for ex in exchanges.values():
            await ex.close()
        await repo.insert_event(pool, "info", "shutdown", "bot stopping")
        await pool.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="arb")
    parser.add_argument("--config-dir", default="config")
    parser.add_argument("--i-mean-it", action="store_true", help="required (and still insufficient) for ARB_ENV=live")
    args = parser.parse_args()

    log.setup()
    cfg = config_mod.load(args.config_dir)

    if cfg.env.arb_env == "live":
        if not args.i_mean_it:
            print("ARB_ENV=live requires --i-mean-it. Refusing.", file=sys.stderr)
            sys.exit(2)
        # Structural guard, not a mode flag: Phase 2 has no execution layer at all.
        print("ARB_ENV=live acknowledged — but execution is not built (Phase 4). Running shadow.", file=sys.stderr)

    loop = asyncio.new_event_loop()
    main_task = loop.create_task(run(cfg))
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, main_task.cancel)
    try:
        loop.run_until_complete(main_task)
    except asyncio.CancelledError:
        pass
    finally:
        loop.close()


if __name__ == "__main__":
    main()
