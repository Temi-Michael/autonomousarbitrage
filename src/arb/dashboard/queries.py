"""All dashboard SQL in one place — every query read-only and index-friendly.

Safety by construction, not convention: the pool sets
default_transaction_read_only=on at the server level, so this process is
INCAPABLE of writing — any future bug that tries gets a Postgres error, not a
corrupted trading table (§9.1 design principle, enforced below the code).

Efficiency notes per query are inline; the opportunities table is large
(~800K rows/day), so everything either rides the ts index or aggregates a
bounded window.
"""

from __future__ import annotations

import json

import asyncpg


async def readonly_pool(database_url: str) -> asyncpg.Pool:
    return await asyncpg.create_pool(
        database_url,
        min_size=1,
        max_size=2,  # a viewer needs almost nothing; never compete with the bot
        server_settings={"default_transaction_read_only": "on"},
    )


# Freshest row per path-direction. Bounded to 5 minutes so DISTINCT ON sorts
# a few thousand rows via the ts index, not the whole table. The 1 s heartbeat
# (§11.3) guarantees fresh rows exist whenever the bot is alive.
LIVE_SQL = """
SELECT DISTINCT ON (strategy, path, venue, coalesce(venue_sell, ''))
       strategy, path, venue, venue_sell, ts,
       net_edge_pct, gross_edge_pct, fees_pct, est_slippage_pct, size_usd,
       above_threshold,
       coalesce((detail ->> 'vol_term_pct')::numeric, 0) AS vol_term_pct
FROM opportunities
WHERE ts > now() - interval '5 minutes'
ORDER BY strategy, path, venue, coalesce(venue_sell, ''), ts DESC
"""

# 24 h shape per path: how close did each get, how often above the bar.
# Heaviest query here — that's why its tab refreshes on the slow timer.
SUMMARY_24H_SQL = """
SELECT strategy, path, venue, coalesce(venue_sell, '') AS venue_sell,
       count(*) AS rows,
       max(net_edge_pct) AS best,
       min(net_edge_pct) AS worst,
       count(*) FILTER (WHERE above_threshold) AS above_rows
FROM opportunities
WHERE ts > now() - interval '24 hours'
GROUP BY 1, 2, 3, 4
ORDER BY best DESC
"""

# The moments that would have traded — always written unthrottled (§11.3),
# so this list is complete, not sampled.
ABOVE_SQL = """
SELECT ts, strategy, path, venue, venue_sell, net_edge_pct, size_usd
FROM opportunities
WHERE above_threshold
ORDER BY ts DESC
LIMIT 20
"""

# The bot's own 60 s heartbeat (main.status_loop). Its age is the liveness
# signal: > ~90 s means the bot is down or wedged.
STATUS_EVENT_SQL = """
SELECT ts, detail
FROM events
WHERE kind = 'status'
ORDER BY ts DESC
LIMIT 1
"""

PROBLEM_EVENTS_SQL = """
SELECT ts, level, kind, venue, message
FROM events
WHERE level IN ('warning', 'error', 'critical')
ORDER BY ts DESC
LIMIT 10
"""

# max(ts) resolves via a backward index scan (instant); the count scans only
# the last 60 s of the index. Write rate measured at the DB is truth — it
# includes everything the throttle and queue actually let through.
FRESHNESS_SQL = """
SELECT (SELECT max(ts) FROM opportunities) AS last_row,
       (SELECT count(*) FROM opportunities WHERE ts > now() - interval '60 seconds') AS rows_last_min
"""


async def fetch_status_event(conn) -> tuple | None:
    """(ts, feeds_snapshot_dict) of the latest bot heartbeat, or None."""
    row = await conn.fetchrow(STATUS_EVENT_SQL)
    if row is None:
        return None
    return row["ts"], json.loads(row["detail"])
