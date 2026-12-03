# Project Structure — Source of Truth

> Companion to [implementation.md](implementation.md) (WHAT/WHY) and
> [operations.md](operations.md) (HOW to run/watch/stop). This file says WHERE
> everything lives and WHAT EACH PIECE DOES.
> **Rule: if a file or folder is not in this document, it does not exist.** Every
> commit that adds/moves/removes a file updates this document in the same commit.

## Growth protocol (how this file evolves)

1. Before creating any new file/folder, its entry is added here first — name,
   responsibility, phase, and which implementation.md section it implements.
2. When a file's responsibility changes, its entry changes.
3. Structural decisions (new package, split, merge) get a dated line in the
   Changelog at the bottom, so we can trace why the shape is what it is.
4. Nothing in `execution/` gets written until the Phase 3 GO gate in
   implementation.md §15 is recorded as passed.

---

## Repository layout

```
autonomousArbitrage/
├── implementation.md        # planning + validation source of truth (the WHY)
├── structure.md             # this file — repository map (the WHERE)
├── operations.md            # runbook: launchd, log/status vocabulary, stop matrix (the HOW)
├── HANDOFF.md               # dated full-project snapshot for anyone picking it up cold (no sensitive info)
├── CLAUDE.md                # rules every AI tool must follow here (auto-loaded by Claude Code)
├── README.md                # quick start + document index
├── .gitignore               # .env, __pycache__/, logs/, *.local.*  — from commit #1
├── .env.example             # template of every env var we need — NEVER real values
├── pyproject.toml           # package metadata, dependencies, entrypoints
├── docker-compose.yml       # local PostgreSQL for development
│
├── config/
│   ├── settings.yaml        # tunables: pairs, thresholds, limits (no secrets, ever)
│   └── venues.yaml          # per-venue: testnet flags, rate budgets, fallback fees
│
├── src/arb/                 # the single Python package; three run modes (see Process model)
│   ├── main.py              # bot entrypoint: wire config → feeds → engine → (later) execution
│   ├── config.py            # Pydantic loader: .env (secrets) + yaml (tunables), validated at boot
│   ├── setup.py             # first-run interactive wizard: strategy/venues/pairs → writes config (§9.3)
│   ├── models.py            # domain types: OrderBook, Opportunity, CyclePlan, Intent, Fill
│   │
│   ├── feeds/               # LAYER 1 — market data in
│   │   ├── stream.py        # ccxt.pro WebSocket book/trade streams, reconnect w/ backoff
│   │   ├── books.py         # in-memory book store + guards: staleness, seq-gap, crossed-book
│   │   └── health.py        # per-venue latency percentiles, gap counts, feed state
│   │
│   ├── engine/              # LAYER 2 — detection (the price difference engine)
│   │   ├── triangular.py    # triangle scanner: loop product on executable ask/bid (§2.1, §12.3)
│   │   ├── cross.py         # cross-exchange spread scanner, same-quote rule (§2.2, §13.1)
│   │   ├── depth.py         # VWAP walker: executable price for size S, optimal sizing (§13.2)
│   │   ├── fees.py          # live fee fetch + cache; 3-leg vs 2-leg fee math (§7)
│   │   └── thresholds.py    # edge > fees + slippage + latency·vol + buffer (§13.4)
│   │
│   ├── execution/           # LAYER 3 — orders out.  ⛔ EMPTY until Phase 3 GO (§15)
│   │   ├── orders.py        # place/query/cancel; clientOrderId idempotency; timeout recovery (§6.3)
│   │   ├── legs.py          # cycle runners: sequential 3-leg (triangular), parallel 2-leg (cross)
│   │   ├── unwind.py        # stranded-asset close-out paths — every §12.2/§12.3 failure branch
│   │   └── inventory.py     # balance reservations (no two cycles race one balance), drift tracking
│   │
│   ├── risk/                # wraps Layer 3; can veto or halt everything
│   │   ├── breakers.py      # circuit breakers: daily loss, failure streak, error rate (§15 P4)
│   │   ├── kill.py          # kill switch: cancel all open orders, halt, alert
│   │   └── reconcile.py     # startup + periodic: DB state vs exchange reality; mismatch → no trading
│   │
│   ├── store/               # persistence — the only way state leaves the process
│   │   ├── db.py            # async Postgres pool, migrations runner
│   │   ├── schema.sql       # all tables (see Database section below)
│   │   └── repo.py          # typed write/read functions; bot is the only writer to trading tables
│   │
│   ├── alerts/
│   │   └── telegram.py      # real-time alerts + daily report push; queues locally if Telegram down
│   │
│   ├── dashboard/           # run mode 2 — Textual CLI, READ-ONLY over Postgres (§9)
│   │   ├── app.py           # the app: Live / Opportunities / Health tabs, per-tab refresh cadence
│   │   ├── queries.py       # all dashboard SQL; pool is server-enforced read-only
│   │   ├── fmt.py           # pure formatting helpers (unit-tested)
│   │   └── screens/         # Phase 4+: control.py + inventory/pnl — tabs graduate to screens then
│   │
│   ├── analytics/           # run mode 3 — offline analysis, never in the trading loop (§11.2)
│   │   ├── shadow_report.py # Phase 3 GO/NO-GO: opportunity frequency/size/duration, threshold replay (§13.5), session patterns
│   │   ├── daily.py         # daily report: markdown render + slippage audit + skip reasons (§10)
│   │   └── metrics.py       # capture rate, one-leg failure rate, realized-vs-estimated slippage
│   │
│   └── util/
│       ├── clock.py         # NTP drift monitor — alerts before signatures start failing (§5)
│       └── log.py           # structlog JSON setup, shared by all three run modes
│
├── tests/
│   ├── unit/                # pure functions: fee math, loop product, VWAP walker, precision rounding
│   ├── replay/              # recorded real WebSocket data replayed against feeds/ guards
│   └── chaos/               # injected timeouts/gaps/rejections — every §12.2 + §12.3 branch
│
├── scripts/
│   ├── verify_venues.py     # one-shot: connectivity, fees, market filters per venue (Phase 1 check)
│   ├── record_fixture.py    # capture live WS streams into tests/replay fixtures
│   ├── launchd.sh           # install/stop/start/restart/status/logs/uninstall the bot as a macOS service (operations.md §2)
│   └── run_bot.sh           # launchd→bash→exec-python launcher; sturdier than exec'ing the venv symlink (operations.md §2)
│
└── logs/                    # runtime only, gitignored — launchd redirects bot output to logs/bot.log
```

---

## Architecture rules the layout enforces

1. **Layering is one-directional:** `feeds → engine → execution`, with `risk`
   wrapping execution. Feeds never import engine; engine never imports execution
   directly — it emits `Opportunity` objects, and the executor (if enabled)
   consumes them. In shadow mode the executor simply isn't wired in, and
   opportunities flow only to the database. Shadow mode is therefore not a "mode
   flag" scattered through the code — it is the absence of one wiring line in
   `main.py`. Nothing to accidentally leave on.
2. **Single writer:** only the bot process writes trading tables. Dashboard and
   analytics are read-only consumers and never hold exchange credentials
   (implementation.md §9.1 design principle). Sole exception: the dashboard may
   INSERT into the `commands` table — the guarded control channel for
   pause/resume/kill/strategy-toggle (§9.3). It still never touches trading
   tables or exchange keys.
3. **Write-ahead intent journal:** before any order is sent, an `intents` row is
   committed. Crash recovery reads non-terminal intents and resolves them against
   the exchange by clientOrderId (implementation.md §14.1).
4. **Money math is `Decimal` everywhere** — enforced by convention and a unit test
   that greps for float literals in engine/execution code.

## Process model (three run modes, one package)

| Process | Command | Role | DB access |
|---------|---------|------|-----------|
| Bot | `python -m arb.main` | feeds + engine (+ execution after GO); applies `commands` | read/write |
| Dashboard | `python -m arb.dashboard` | Textual CLI over SSH | read-only + `commands` inserts |
| Analytics | `python -m arb.analytics.daily` (systemd timer) | reports, shadow analysis | read-only + report tables |
| Setup wizard | `python -m arb.setup` | one-shot interactive config: strategy, venues, pairs (§9.3) | none — writes config files only |

All three run on the VPS under systemd; bot restarts automatically and must pass
`risk/reconcile.py` before resuming any trading.

## Database tables (defined in `src/arb/store/schema.sql`)

| Table | Purpose |
|-------|---------|
| `opportunities` | Every detection, above AND below threshold — the shadow-mode dataset |
| `intents` | Write-ahead journal: planned cycle/trade committed before any order is sent |
| `orders` | Per-leg exchange orders: clientOrderId, venue, status, timestamps |
| `fills` | Executions: amount, price, fee, **fee currency** (in-kind fees matter — §12.3) |
| `balances` | Periodic per-venue per-asset snapshots; feeds reconciliation and drift tracking |
| `events` | Reconnects, gaps, breaker trips, halts, errors — the ops audit trail |
| `commands` | Guarded control channel: pause/resume/kill/strategy toggle — inserted by dashboard, applied and marked done by bot |
| `reports` | Rendered daily/weekly reports + their metrics (immutable, tax-grade record) |

## Configuration split

| Where | What | Examples |
|-------|------|----------|
| `.env` (never committed) | Secrets only | `BINANCE_API_KEY`, `BINANCE_SECRET`, `BYBIT_API_KEY`, `BYBIT_SECRET`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `DATABASE_URL`, `ARB_ENV=testnet\|live` |
| `config/settings.yaml` | Tunables we iterate on | triangle list, min edge, max cycle size, drift limits, breaker thresholds |
| `config/venues.yaml` | Per-venue facts | testnet endpoints, rate budgets, fallback fee rates, enabled flags |

`ARB_ENV=live` requires the live API keys to be present AND a `--i-mean-it` style
confirmation flag in `main.py` — accidental live trading must be structurally hard.

## Where new things go (conventions)

- **New venue** → entry in `config/venues.yaml` + keys in `.env.example`; feeds and
  engine pick it up from config — no new code files unless the venue needs quirks
  (then `feeds/quirks_<venue>.py`).
- **New strategy** → `engine/<name>.py` emitting the same `Opportunity` type; its
  executor branch in `execution/legs.py`. (First planned: `funding.py`, backlog §18.)
- **New dashboard screen** → `dashboard/screens/<name>.py`.
- **New report/metric** → `analytics/metrics.py` or a new module beside it.
- **New edge case discovered** → implementation.md §14 first, then a chaos test in
  `tests/chaos/`, then the handling code. In that order.

## Phase mapping (matches implementation.md §15)

| Phase | What gets built here |
|-------|----------------------|
| 1 | Repo scaffold, `pyproject.toml`, `config/`, `store/schema.sql`, `util/`, `scripts/verify_venues.py` |
| 2 | `feeds/`, `engine/`, opportunity logging via `store/repo.py`, unit + replay tests |
| 3 | `dashboard/`, `analytics/shadow_report.py` — then the 2–4 week shadow run |
| 4 | `execution/`, `risk/`, `tests/chaos/` — testnet only |
| 5 | `ARB_ENV=live` pilot at $100 (implementation.md §8.4) |
| 6+ | Scaling, `engine/funding.py`, additional venues from reserve list |

---

## Changelog

- **2026-07-02** — Initial structure defined. Decisions D1–D5 resolved
  (implementation.md §17): Binance primary (triangular), Bybit second
  (cross-exchange shadow), Python/ccxt/Postgres/Textual stack, shadow-first build
  order. No code exists yet; Phase 1 pending user go-ahead.
- **2026-07-02** — Strategy-selection UX added per user proposal (implementation.md
  §9.3): `arb/setup.py` first-run wizard, `dashboard/screens/control.py`, and the
  `commands` table. Interactivity lives in the wizard and dashboard — never a
  blocking prompt at daemon startup, so unattended systemd restarts stay safe.
- **2026-07-02** — **Phase 1 built** (commit #1): `.gitignore`, `.env.example`,
  `pyproject.toml`, `docker-compose.yml`, `config/settings.yaml` (wizard defaults),
  `config/venues.yaml`, `src/arb/{__init__.py, store/schema.sql, util/{clock.py,
  log.py}}`, `scripts/verify_venues.py`, `README.md`. Verified live: both venues
  reachable, all D6 pairs trading, schema's 8 tables created in local Postgres.
  Everything else in the layout above remains **planned, not yet created** —
  Phase 2 builds `feeds/` and `engine/` next.
- **2026-07-03** — **Phase 2 built**: `models.py`, `config.py`, `main.py`,
  `feeds/{stream,books,health}.py`, `engine/{triangular,cross,depth,fees,
  thresholds}.py`, `store/{db,repo}.py`, `scripts/record_fixture.py`,
  `tests/unit/` (6 files, incl. the float-ban AST test), `tests/replay/`
  (+ committed 20 s live fixture). Design notes: shadow mode is structural —
  `main.py` contains no execution wire at all; opportunity writes are
  queue-decoupled from the feed loop (§11.3 throttle in `repo.OpportunityWriter`);
  the §13.4 vol×latency term lives in `main.Bot._decide`, fed by per-symbol
  `RollingVol`. Postgres host port changed 5432→5433 (machine's own Homebrew
  Postgres owns 5432). Still not created: `execution/` (Phase 4 gate), `risk/`,
  `dashboard/`, `analytics/`, `alerts/`, `setup.py`, `models` execution types,
  `tests/chaos/`.
- **2026-07-03** — **Phase 3 started: unattended running + operations runbook.**
  Added `operations.md` (third source-of-truth doc: the HOW — launchd model,
  status-line/latency vocabulary, §11.3 throttle rules, stop decision table) and
  `scripts/launchd.sh` (two LaunchAgents: `com.arb.bot` with
  restart-on-crash/start-at-login, `com.arb.caffeinate` keeping the Mac awake
  per D7). Boot-order hardening: `store/db.py` retries Postgres for ~60 s at
  startup; `docker-compose.yml` gains `restart: unless-stopped`. README gained
  the three-document index. Still pending in Phase 3: `analytics/shadow_report.py`,
  `dashboard/`.
- **2026-07-03** — **`analytics/shadow_report.py` built** (+ `analytics/__init__.py`,
  `tests/unit/test_shadow_report.py`). §13.5 threshold replay: coverage/gap audit,
  per-path edge distribution, hour-of-day pattern, and the GO/NO-GO sweep —
  episode-based (a persisting edge is ONE trade), latency-filtered, vol-bar-adjusted,
  entry-row P&L. Read-only over Postgres; optional `--store` archives to the
  `reports` table (kind `shadow`). Runbook: operations.md §8. Still pending in
  Phase 3: `dashboard/`.
- **2026-07-03** — **`dashboard/` built — Phase 3 build complete.** `app.py`
  (Textual, three tabs: Live edges w/ §13.4 bar+distance, Opportunities 24 h,
  Health w/ BOT ALIVE/SILENT), `queries.py` (all SQL; pool opened with
  `default_transaction_read_only=on` — read-only enforced by Postgres, not by
  convention; verified live: test INSERT refused), `fmt.py` (+ unit tests, 45
  total green). Design deltas from the original sketch, recorded: tabs in one
  app instead of `screens/` modules (three read-only views don't justify the
  indirection; `screens/` arrives with Control in Phase 4), and NO Control tab
  yet — the bot doesn't poll `commands` until Phase 4, and a pause button that
  does nothing would be dishonest UI. Runbook: operations.md §9.
- **2026-07-06** — **Repo moved `~/Desktop/claudeBot/autonomousArbitrage` →
  `~/arb`; `scripts/run_bot.sh` added.** Root cause: macOS TCC privacy
  protection denies launchd agents all access under `~/Desktop` (exit 78
  EX_CONFIG, no output — full lesson in operations.md §2). Worked on 07-03,
  broke after the machine was powered off (reboot re-armed enforcement).
  Consequences: `.venv` rebuilt at the new path (venvs bake in absolute
  paths; 45 tests green after), launchd plists regenerated by `install`, and
  the bot is now launched through `run_bot.sh` (bash wrapper `exec`ing the
  venv Python) instead of exec'ing the interpreter symlink directly. Verified
  at the new location: rows flowing, `kill -9` recovery in ~10 s.
- **2026-12-03** — **`HANDOFF.md` + `CLAUDE.md` added.** HANDOFF.md is a dated
  snapshot of the whole project (state, architecture, math, results, lessons,
  roadmap), written to exclude sensitive info. CLAUDE.md collects every rule an
  AI tool must follow, consolidated from the working agreement and the three
  source-of-truth docs. State found while writing them: bot uninstalled since
  2026-07-08, and the `autonomousarbitrage_pgdata` volume + container no longer
  exist (cause unknown, outside the repo). The shadow dataset is lost and the
  study restarts from zero. Recorded in implementation.md §15 and operations.md §2.
