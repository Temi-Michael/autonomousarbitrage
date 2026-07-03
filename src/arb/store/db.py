"""Async Postgres pool + schema bootstrap (structure.md store/db.py).

schema.sql is idempotent (IF NOT EXISTS throughout), so "migration" at this
stage is simply executing it at startup. Real ALTER-style migrations arrive
when the schema first has to change under data — not before.
"""

from __future__ import annotations

from pathlib import Path

import asyncpg

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


async def connect(database_url: str) -> asyncpg.Pool:
    pool = await asyncpg.create_pool(database_url, min_size=1, max_size=4)
    async with pool.acquire() as conn:
        await conn.execute(SCHEMA_PATH.read_text())
    return pool
