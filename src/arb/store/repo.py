"""Typed DB writes (structure.md store/repo.py). The bot is the only writer.

OpportunityWriter implements the §11.3 throttle AND decouples the feed loop
from the database: scanners drop rows into an in-memory queue and go straight
back to the market; a single writer task drains the queue. A slow INSERT can
delay other INSERTs — never a scan. If the queue overflows (DB down), rows
are dropped and counted: in shadow mode losing samples beats stalling feeds,
and the drop counter makes the gap visible in the data (§14.1 halts trading
on DB failure only once execution exists).
"""

from __future__ import annotations

import asyncio

import asyncpg

from arb.models import Opportunity, now_ms
from arb.util import log

INSERT_OPPORTUNITY = """
INSERT INTO opportunities
  (strategy, venue, venue_sell, path, gross_edge_pct, fees_pct,
   est_slippage_pct, net_edge_pct, size_usd, above_threshold, book_age_ms, detail)
VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12::jsonb)
"""

INSERT_EVENT = """
INSERT INTO events (level, kind, venue, message, detail)
VALUES ($1,$2,$3,$4,$5::jsonb)
"""


async def insert_event(
    pool: asyncpg.Pool, level: str, kind: str, message: str, venue: str | None = None, detail: str = "{}"
) -> None:
    await pool.execute(INSERT_EVENT, level, kind, venue, message, detail)


class OpportunityWriter:
    def __init__(self, pool: asyncpg.Pool, edge_band_pct, heartbeat_sec: int, queue_max: int = 10_000):
        self._pool = pool
        self._band = edge_band_pct
        self._heartbeat_ms = heartbeat_sec * 1000
        self._queue: asyncio.Queue[Opportunity] = asyncio.Queue(maxsize=queue_max)
        # per (path, venue-direction) throttle state: (last band index, last write ms)
        self._state: dict[tuple, tuple[int, int]] = {}
        self.written = 0
        self.dropped = 0
        self._log = log.get("store.repo")

    def offer(self, opp: Opportunity) -> None:
        """Called from the feed loop — must never block."""
        if not self._should_write(opp):
            return
        try:
            self._queue.put_nowait(opp)
        except asyncio.QueueFull:
            self.dropped += 1

    def _should_write(self, opp: Opportunity) -> bool:
        if opp.above_threshold:
            return True  # §11.3: above-threshold rows are never throttled
        key = (opp.strategy, opp.path, opp.venue, opp.venue_sell)
        band = int(opp.net_edge_pct / self._band)
        now = now_ms()
        last = self._state.get(key)
        if last is not None and band == last[0] and now - last[1] < self._heartbeat_ms:
            return False
        self._state[key] = (band, now)
        return True

    async def run(self) -> None:
        """The single writer task; batches whatever has accumulated."""
        while True:
            opp = await self._queue.get()
            batch = [opp]
            while not self._queue.empty() and len(batch) < 200:
                batch.append(self._queue.get_nowait())
            try:
                async with self._pool.acquire() as conn:
                    await conn.executemany(INSERT_OPPORTUNITY, [self._row(o) for o in batch])
                self.written += len(batch)
            except Exception as e:
                self.dropped += len(batch)
                self._log.error("opportunity_write_failed", error=str(e), lost=len(batch))
                await asyncio.sleep(1)  # DB hiccup: don't spin

    @staticmethod
    def _row(o: Opportunity) -> tuple:
        return (
            o.strategy, o.venue, o.venue_sell, o.path,
            o.gross_edge_pct, o.fees_pct, o.est_slippage_pct, o.net_edge_pct,
            o.size_usd, o.above_threshold, o.book_age_ms, o.detail_json(),
        )
