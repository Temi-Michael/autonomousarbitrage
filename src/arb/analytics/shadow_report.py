"""Shadow report — the Phase 3 GO/NO-GO analysis (implementation.md §13.5).

    python -m arb.analytics.shadow_report [--days N] [--grid ...] [--out FILE] [--store]

Reads the opportunities table (read-only) and answers, from recorded data only:
  1. Coverage    — how much data, how continuous (gaps = bot downtime)
  2. Edges       — per-path distribution of net edge; how close to profitable
  3. Sessions    — best edge by hour of day (UTC)
  4. Replay      — the referendum: for each candidate min-edge threshold, how
                   many trades would have fired and what they would have netted

Honesty constraints (§13.5) baked into the replay:
  - A "trade" is an opportunity EPISODE (consecutive rows above the bar), not a
    row — one detection that persists for minutes must not count 100 times.
  - An episode only counts if it OUTLIVED our assumed order latency; edges that
    vanish faster than we can fire are not ours to take.
  - The bar includes each row's recorded vol×latency term (§13.4), so violent
    moments demand more edge in the replay exactly as they would live.
  - P&L uses the episode's ENTRY row (edge and size at the moment we would have
    fired), and net_edge_pct is already fee- and depth-adjusted at scan size.

Never runs in the trading loop; a slow query here can never delay a scan.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import asyncpg

from arb import config as config_mod

DEFAULT_GRID = [Decimal(x) / 100 for x in range(5, 55, 5)]  # 0.05% .. 0.50%
# Heartbeat writes one row/sec per path while an edge holds (§11.3); a hole
# larger than two heartbeats means the edge fell below — the episode ended.
EPISODE_GAP_MS = 2500

PathKey = tuple[str, str, str, str]  # strategy, path, venue, venue_sell


@dataclass(frozen=True)
class Row:
    ts_ms: int
    net_edge_pct: Decimal
    size_usd: Decimal
    vol_term_pct: Decimal


@dataclass
class ReplayResult:
    threshold: Decimal
    trades: int = 0
    pnl_usd: Decimal = Decimal("0")
    episodes_too_short: int = 0  # existed, but died faster than our latency
    _edge_sum: Decimal = Decimal("0")

    @property
    def avg_edge_pct(self) -> Decimal | None:
        return self._edge_sum / self.trades if self.trades else None


def replay(
    rows_by_path: dict[PathKey, list[Row]],
    threshold: Decimal,
    latency_ms: int,
    gap_ms: int = EPISODE_GAP_MS,
) -> ReplayResult:
    """One threshold, whole dataset: group qualifying rows into episodes,
    keep those that outlived latency, book entry-row P&L. Pure — unit-tested."""
    res = ReplayResult(threshold=threshold)
    for rows in rows_by_path.values():
        entry: Row | None = None
        last_ts = 0
        for row in rows:  # rows arrive sorted by ts per path
            qualifies = row.net_edge_pct >= threshold + row.vol_term_pct
            if qualifies and entry is None:
                entry, last_ts = row, row.ts_ms
            elif qualifies and row.ts_ms - last_ts <= gap_ms:
                last_ts = row.ts_ms
            elif entry is not None:  # episode ended (gap or disqualified row)
                _book(res, entry, last_ts, latency_ms)
                entry, last_ts = (row, row.ts_ms) if qualifies else (None, 0)
        if entry is not None:
            _book(res, entry, last_ts, latency_ms)
    return res


def _book(res: ReplayResult, entry: Row, last_ts: int, latency_ms: int) -> None:
    if last_ts - entry.ts_ms < latency_ms:
        res.episodes_too_short += 1
        return
    res.trades += 1
    res.pnl_usd += entry.net_edge_pct / 100 * entry.size_usd
    res._edge_sum += entry.net_edge_pct


# ── data pulls (aggregates in SQL, replay rows only above the lowest bar) ──

COVERAGE_SQL = """
SELECT min(ts) AS first, max(ts) AS last, count(*) AS rows,
       count(DISTINCT date_trunc('minute', ts)) AS minutes_with_data
FROM opportunities WHERE ts >= $1
"""

GAPS_SQL = """
WITH m AS (SELECT DISTINCT date_trunc('minute', ts) AS minute
           FROM opportunities WHERE ts >= $1)
SELECT minute AS gap_start, next_minute - minute AS gap
FROM (SELECT minute, lead(minute) OVER (ORDER BY minute) AS next_minute FROM m) x
WHERE next_minute - minute > interval '5 minutes'
ORDER BY gap DESC LIMIT 10
"""

PATHS_SQL = """
SELECT strategy, path, venue, coalesce(venue_sell, '') AS venue_sell,
       count(*) AS rows,
       min(net_edge_pct) AS worst, max(net_edge_pct) AS best,
       count(*) FILTER (WHERE net_edge_pct > 0) AS positive_rows
FROM opportunities WHERE ts >= $1
GROUP BY 1, 2, 3, 4 ORDER BY best DESC
"""

HOURLY_SQL = """
SELECT extract(hour FROM ts)::int AS hour_utc,
       max(net_edge_pct) AS best,
       count(*) FILTER (WHERE net_edge_pct > 0) AS positive_rows
FROM opportunities WHERE ts >= $1
GROUP BY 1 ORDER BY 1
"""

REPLAY_ROWS_SQL = """
SELECT strategy, path, venue, coalesce(venue_sell, '') AS venue_sell,
       (extract(epoch FROM ts) * 1000)::bigint AS ts_ms,
       net_edge_pct, size_usd,
       coalesce((detail ->> 'vol_term_pct')::numeric, 0) AS vol_term_pct
FROM opportunities WHERE ts >= $1 AND net_edge_pct >= $2
ORDER BY strategy, path, venue, venue_sell, ts
"""

STORE_SQL = """
INSERT INTO reports (kind, period_start, period_end, markdown, metrics)
VALUES ('shadow', $1, $2, $3, $4::jsonb)
"""


async def fetch_replay_rows(conn, since, min_threshold: Decimal) -> dict[PathKey, list[Row]]:
    out: dict[PathKey, list[Row]] = {}
    for r in await conn.fetch(REPLAY_ROWS_SQL, since, min_threshold):
        key = (r["strategy"], r["path"], r["venue"], r["venue_sell"])
        out.setdefault(key, []).append(
            Row(r["ts_ms"], r["net_edge_pct"], r["size_usd"], r["vol_term_pct"])
        )
    return out


# ── rendering ──────────────────────────────────────────────────────────────

def pct(x) -> str:
    return "—" if x is None else f"{Decimal(x):+.4f}%"


def render(coverage, gaps, paths, hourly, sweeps: list[ReplayResult], latency_ms: int) -> str:
    days = ((coverage["last"] - coverage["first"]).total_seconds() / 86400) if coverage["rows"] else 0
    span_minutes = max(days * 1440, 1)
    uptime = 100 * coverage["minutes_with_data"] / span_minutes
    L = [
        "# Shadow Report",
        "",
        f"Period: **{coverage['first']:%Y-%m-%d %H:%M} → {coverage['last']:%Y-%m-%d %H:%M} UTC**"
        f" ({days:.1f} days) · rows: **{coverage['rows']:,}** · collection uptime: **{uptime:.1f}%**",
        "",
    ]
    if gaps:
        L += ["Largest collection gaps (bot down / feeds dark — §14.1 says gaps cost data, never money):", ""]
        L += [f"- {g['gap_start']:%Y-%m-%d %H:%M} UTC — {g['gap']}" for g in gaps]
        L += [""]

    L += ["## Edge distribution per path", "",
          "| strategy | path | rows | worst | best | rows>0 |",
          "|---|---|---:|---:|---:|---:|"]
    for p in paths:
        vs = f" ({p['venue']}→{p['venue_sell']})" if p["venue_sell"] else ""
        L.append(f"| {p['strategy']} | {p['path']}{vs} | {p['rows']:,} "
                 f"| {pct(p['worst'])} | {pct(p['best'])} | {p['positive_rows']:,} |")

    L += ["", "## Best edge by hour of day (UTC)", "",
          "| hour | best net edge | rows>0 |", "|---:|---:|---:|"]
    L += [f"| {h['hour_utc']:02d} | {pct(h['best'])} | {h['positive_rows']:,} |" for h in hourly]

    L += ["", "## Threshold replay (the GO/NO-GO table)", "",
          f"A trade = an above-bar episode that outlived our {latency_ms} ms order latency; "
          "bar = threshold + that row's recorded vol×latency term; "
          "P&L booked at episode entry (fee- and depth-adjusted). Pure arithmetic — no orders involved.", "",
          "| min edge | trades | net P&L | avg edge/trade | died too fast |",
          "|---:|---:|---:|---:|---:|"]
    for s in sweeps:
        L.append(f"| {s.threshold:.2f}% | {s.trades} | ${s.pnl_usd:+.2f} "
                 f"| {pct(s.avg_edge_pct)} | {s.episodes_too_short} |")

    best = max(sweeps, key=lambda s: s.pnl_usd)
    L += [""]
    if best.trades == 0 or best.pnl_usd <= 0:
        L += ["**Verdict so far: NO edge demonstrated** — no threshold setting would have "
              "been profitable on this data. Expected early; the study needs weeks, not days. "
              "If it persists over the full run: change pairs/venues/strategy and re-run "
              "(§15 Phase 3 — do not proceed to Phase 4 on hope)."]
    else:
        per_month = best.pnl_usd * Decimal(30) / Decimal(str(max(days, 0.04)))
        L += [f"**Recommended min edge: {best.threshold:.2f}%** — replay: {best.trades} trades, "
              f"${best.pnl_usd:+.2f} over {days:.1f} days (≈ ${per_month:+.2f}/30d at scan size). "
              "Remember §7.4: judge the percentage, not the dollars."]
    L += ["", f"_Not a forecast. Replay of recorded data under stated assumptions "
          f"(latency {latency_ms} ms, episode gap {EPISODE_GAP_MS} ms)._", ""]
    return "\n".join(L)


async def run(cfg, days: float | None, grid: list[Decimal], latency_ms: int,
              out: str | None, store: bool) -> str:
    conn = await asyncpg.connect(cfg.env.database_url)
    try:
        # 1970 = whole dataset; retention (§11.3) bounds it in practice
        if days:
            since = (await conn.fetchval("SELECT now()")) - dt.timedelta(days=days)
        else:
            since = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
        coverage = await conn.fetchrow(COVERAGE_SQL, since)
        if not coverage["rows"]:
            return "No opportunity rows in the selected period — is the bot running? (operations.md §3)"
        gaps = await conn.fetch(GAPS_SQL, since)
        paths = await conn.fetch(PATHS_SQL, since)
        hourly = await conn.fetch(HOURLY_SQL, since)
        rows_by_path = await fetch_replay_rows(conn, since, min(grid))
        sweeps = [replay(rows_by_path, t, latency_ms) for t in sorted(grid)]
        md = render(coverage, gaps, paths, hourly, sweeps, latency_ms)
        if store:
            metrics = {f"{s.threshold}": {"trades": s.trades, "pnl_usd": str(s.pnl_usd)} for s in sweeps}
            await conn.execute(STORE_SQL, coverage["first"], coverage["last"], md,
                               json.dumps(metrics))
        if out:
            Path(out).write_text(md)
        return md
    finally:
        await conn.close()


def main() -> None:
    ap = argparse.ArgumentParser(prog="shadow_report", description=__doc__.splitlines()[0])
    ap.add_argument("--config-dir", default="config")
    ap.add_argument("--days", type=float, default=None, help="analyze last N days (default: everything)")
    ap.add_argument("--grid", default=None, help="comma-separated thresholds in %%, e.g. 0.05,0.10,0.20")
    ap.add_argument("--latency-ms", type=int, default=None, help="override assumed order latency")
    ap.add_argument("--out", default=None, help="also write the markdown to this file")
    ap.add_argument("--store", action="store_true", help="also store in the reports table (immutable record)")
    args = ap.parse_args()

    cfg = config_mod.load(args.config_dir)
    grid = [Decimal(x) for x in args.grid.split(",")] if args.grid else DEFAULT_GRID
    latency_ms = args.latency_ms or cfg.settings.feeds.assumed_order_latency_ms
    print(asyncio.run(run(cfg, args.days, grid, latency_ms, args.out, args.store)))


if __name__ == "__main__":
    main()
