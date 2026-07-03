"""Async Postgres pool + schema bootstrap (structure.md store/db.py).

schema.sql is idempotent (IF NOT EXISTS throughout), so "migration" at this
stage is simply executing it at startup. Real ALTER-style migrations arrive
when the schema first has to change under data — not before.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import asyncpg

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


async def connect(database_url: str, attempts: int = 30, delay_s: int = 2) -> asyncpg.Pool:
    # At login, launchd starts the bot before Docker has Postgres accepting
    # connections — retry for ~a minute, then exit non-zero so launchd retries.
    last: Exception | None = None
    for _ in range(attempts):
        try:
            pool = await asyncpg.create_pool(database_url, min_size=1, max_size=4)
            break
        except (OSError, asyncpg.PostgresError) as e:
            last = e
            await asyncio.sleep(delay_s)
    else:
        raise ConnectionError(f"postgres unreachable after {attempts * delay_s}s: {last}") from last
    async with pool.acquire() as conn:
        await conn.execute(SCHEMA_PATH.read_text())
    return pool
