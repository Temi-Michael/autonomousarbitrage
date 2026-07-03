"""The dashboard app: three tabs over Postgres, nothing else.

    python -m arb.dashboard [--config-dir config]

Keys: 1/2/3 switch tabs · r refresh now · q quit.

Design rules this file enforces (§9, structure.md rule 2):
- READ-ONLY: the pool physically cannot write (queries.readonly_pool).
- Independent: crashes here never touch the bot; a bot restart shows up as a
  brief data-age blip here, nothing more. They meet only at the database.
- Honest: no Control tab until the bot actually polls the commands table
  (Phase 4) — a pause button that does nothing would be worse than none.
- Cheap: per-tab refresh cadence matches query cost — live 2 s (tiny indexed
  window), health 5 s (trivial), 24 h aggregate 30 s (the one heavy scan).
- Resilient: every refresh catches DB errors and shows them in the status
  line, then keeps retrying — Postgres restarting must not kill the viewer.
"""

from __future__ import annotations

import argparse
import datetime as dt

from rich.text import Text
from textual.app import App, ComposeResult
from textual.widgets import DataTable, Footer, Header, Static, TabbedContent, TabPane

from arb import config as config_mod
from arb.dashboard import fmt, queries

UTC = dt.timezone.utc
BOT_SILENT_AFTER_S = 90  # heartbeat is 60 s; older than this = bot presumed down


def age_s(ts: dt.datetime | None) -> float | None:
    return None if ts is None else (dt.datetime.now(UTC) - ts).total_seconds()


class Dashboard(App):
    TITLE = "arb — shadow dashboard (read-only)"
    BINDINGS = [
        ("1", "tab('live')", "Live"),
        ("2", "tab('opps')", "Opportunities"),
        ("3", "tab('health')", "Health"),
        ("r", "refresh_all", "Refresh"),
        ("q", "quit", "Quit"),
    ]
    CSS = """
    Static.statusline { padding: 0 1; color: $text-muted; }
    Static.subhead    { padding: 1 1 0 1; text-style: bold; }
    DataTable         { height: auto; max-height: 100%; }
    """

    def __init__(self, cfg: config_mod.AppConfig):
        super().__init__()
        self.cfg = cfg
        self.pool = None  # created lazily so a down DB shows a message, not a crash

    # ── layout ──────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with TabbedContent(initial="live"):
            with TabPane("Live edges", id="live"):
                yield Static(id="live_status", classes="statusline")
                yield DataTable(id="live_table", cursor_type="row")
            with TabPane("Opportunities (24h)", id="opps"):
                yield Static(id="opps_status", classes="statusline")
                yield DataTable(id="summary_table", cursor_type="row")
                yield Static("Above-threshold moments (latest 20)", classes="subhead")
                yield DataTable(id="above_table", cursor_type="row")
            with TabPane("Health", id="health"):
                yield Static(id="health_status", classes="statusline")
                yield DataTable(id="venue_table", cursor_type="row")
                yield Static("Recent warnings / errors", classes="subhead")
                yield DataTable(id="events_table", cursor_type="row")
        yield Footer()

    async def on_mount(self) -> None:
        t = self.query_one("#live_table", DataTable)
        t.add_columns("strategy", "path", "route", "net edge", "bar", "distance",
                      "gross", "fees", "slip", "size", "age")
        t = self.query_one("#summary_table", DataTable)
        t.add_columns("strategy", "path", "route", "rows", "best", "worst", "above-bar rows")
        t = self.query_one("#above_table", DataTable)
        t.add_columns("when (UTC)", "strategy", "path", "route", "net edge", "size")
        t = self.query_one("#venue_table", DataTable)
        t.add_columns("venue", "updates", "reconnects", "guard rejects",
                      "silent for", "lag p50 / p95 / p99")
        t = self.query_one("#events_table", DataTable)
        t.add_columns("when (UTC)", "level", "kind", "venue", "message")

        # Independent cadences (see module docstring); each fires once at start.
        self.set_interval(2, self.refresh_live)
        self.set_interval(5, self.refresh_health)
        self.set_interval(30, self.refresh_opps)
        await self.action_refresh_all()

    # ── actions ─────────────────────────────────────────────────────────

    def action_tab(self, tab: str) -> None:
        self.query_one(TabbedContent).active = tab

    async def action_refresh_all(self) -> None:
        await self.refresh_live()
        await self.refresh_health()
        await self.refresh_opps()

    async def action_quit(self) -> None:
        if self.pool is not None:
            await self.pool.close()
        self.exit()

    # ── data → widgets (each guarded: DB trouble is displayed, never fatal) ──

    async def _db(self):
        if self.pool is None:
            self.pool = await queries.readonly_pool(self.cfg.env.database_url)
        return self.pool

    def _show_error(self, status_id: str, e: Exception) -> None:
        self.query_one(status_id, Static).update(
            Text(f"DB unreachable — retrying ({type(e).__name__}: {e})", style="bold red")
        )

    async def refresh_live(self) -> None:
        try:
            pool = await self._db()
            rows = await pool.fetch(queries.LIVE_SQL)
        except Exception as e:
            self._show_error("#live_status", e)
            return
        min_edge = self.cfg.settings.thresholds.min_net_edge_pct
        table = self.query_one("#live_table", DataTable)
        table.clear()
        for r in rows:
            bar = min_edge + r["vol_term_pct"]  # §13.4: configured floor + live vol term
            route = f"{r['venue']}→{r['venue_sell']}" if r["venue_sell"] else r["venue"]
            table.add_row(
                r["strategy"], r["path"], route,
                fmt.fmt_pct(r["net_edge_pct"]),
                Text(f"{bar:.4f}%", style="dim"),
                fmt.fmt_pct(r["net_edge_pct"] - bar),
                fmt.fmt_pct(r["gross_edge_pct"], colored=False),
                Text(f"{r['fees_pct']:.4f}%"),
                Text(f"{r['est_slippage_pct']:.4f}%"),
                fmt.fmt_usd(r["size_usd"]),
                fmt.fmt_age(age_s(r["ts"])),
            )
        msg = (f"bar = min edge {min_edge}% + live vol term (§13.4) · "
               f"distance = how far net edge is from firing · freshest row per path, 5-min window")
        if not rows:
            msg = "no rows in the last 5 minutes — bot down or feeds dark (operations.md §3)"
        self.query_one("#live_status", Static).update(msg)

    async def refresh_opps(self) -> None:
        try:
            pool = await self._db()
            summary = await pool.fetch(queries.SUMMARY_24H_SQL)
            above = await pool.fetch(queries.ABOVE_SQL)
        except Exception as e:
            self._show_error("#opps_status", e)
            return
        table = self.query_one("#summary_table", DataTable)
        table.clear()
        for r in summary:
            route = f"{r['venue']}→{r['venue_sell']}" if r["venue_sell"] else r["venue"]
            table.add_row(
                r["strategy"], r["path"], route, f"{r['rows']:,}",
                fmt.fmt_pct(r["best"]), fmt.fmt_pct(r["worst"]), str(r["above_rows"]),
            )
        table = self.query_one("#above_table", DataTable)
        table.clear()
        for r in above:
            route = f"{r['venue']}→{r['venue_sell']}" if r["venue_sell"] else r["venue"]
            table.add_row(
                f"{r['ts']:%m-%d %H:%M:%S}", r["strategy"], r["path"], route,
                fmt.fmt_pct(r["net_edge_pct"]), fmt.fmt_usd(r["size_usd"]),
            )
        note = "" if above else " · none yet — normal in calm markets (§7.4)"
        self.query_one("#opps_status", Static).update(
            f"per-path shape over the last 24 h · refreshes every 30 s{note}"
        )

    async def refresh_health(self) -> None:
        try:
            pool = await self._db()
            async with pool.acquire() as conn:
                status = await queries.fetch_status_event(conn)
                problems = await conn.fetch(queries.PROBLEM_EVENTS_SQL)
                fresh = await conn.fetchrow(queries.FRESHNESS_SQL)
        except Exception as e:
            self._show_error("#health_status", e)
            return
        table = self.query_one("#venue_table", DataTable)
        table.clear()
        line = Text()
        if status is None:
            line.append("no bot heartbeat found — has it ever run? (operations.md §3)", style="bold red")
        else:
            ts, feeds = status
            beat_age = age_s(ts)
            alive = beat_age is not None and beat_age < BOT_SILENT_AFTER_S
            line.append("BOT ALIVE", style="bold green") if alive else line.append(
                "BOT SILENT", style="bold red")
            line.append(f" · heartbeat {fmt.fmt_age(beat_age)} ago", style="dim")
            for venue, h in feeds.items():
                table.add_row(
                    venue, f"{h['updates']:,}", str(h["reconnects"]),
                    fmt.fmt_rejects(h["guard_rejects"]),
                    fmt.fmt_age((h["silent_for_ms"] or 0) / 1000),
                    fmt.fmt_lag(h["lag_ms"]),
                )
        line.append(f" · last row {fmt.fmt_age(age_s(fresh['last_row']))} ago", style="dim")
        line.append(f" · {fresh['rows_last_min']} rows/min into DB", style="dim")
        self.query_one("#health_status", Static).update(line)

        table = self.query_one("#events_table", DataTable)
        table.clear()
        style = {"warning": "yellow", "error": "red", "critical": "bold red"}
        for r in problems:
            table.add_row(
                f"{r['ts']:%m-%d %H:%M:%S}",
                Text(r["level"], style=style.get(r["level"], "")),
                r["kind"], r["venue"] or "—", r["message"],
            )


def main() -> None:
    ap = argparse.ArgumentParser(prog="arb.dashboard", description=__doc__.splitlines()[0])
    ap.add_argument("--config-dir", default="config")
    args = ap.parse_args()
    Dashboard(config_mod.load(args.config_dir)).run()


if __name__ == "__main__":
    main()
