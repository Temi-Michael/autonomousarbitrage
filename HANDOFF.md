# HANDOFF — Autonomous Crypto Arbitrage Bot

> **Snapshot date: 2026-12-03.** Everything a new person (or AI assistant) needs
> to pick this project up cold. This is a **snapshot**. The living sources of
> truth are below; if they disagree with this file, **they win**:
>
> | Document | Answers | Lifetime |
> |----------|---------|----------|
> | [implementation.md](implementation.md) | **WHY** — strategy, every decision + rationale, edge cases, phase gates | living |
> | [structure.md](structure.md) | **WHERE** — every file's responsibility; dated changelog | living |
> | [operations.md](operations.md) | **HOW** — run, watch, stop, recover; vocabulary; incident lessons | living |
> | [CLAUDE.md](CLAUDE.md) | **RULES** — what any AI tool working here must and must not do | living |
> | **HANDOFF.md** (this file) | **EVERYTHING, ONCE** — the full story + current state | snapshot |
>
> **Sensitive information is deliberately excluded** (see §20): no personal
> identity details, no account identifiers, no remote URLs, no credentials.

---

## Table of contents

1. [Current state — read this first](#1-current-state--read-this-first)
2. [What the project is](#2-what-the-project-is)
3. [Context and constraints](#3-context-and-constraints)
4. [Decisions log (D1–D7)](#4-decisions-log-d1d7)
5. [Architecture](#5-architecture)
6. [Repository map](#6-repository-map)
7. [Tech stack and versions](#7-tech-stack-and-versions)
8. [Configuration reference](#8-configuration-reference)
9. [Database](#9-database)
10. [The detection engine — the math](#10-the-detection-engine--the-math)
11. [Opportunity logging (the throttle)](#11-opportunity-logging-the-throttle)
12. [Shadow report (GO/NO-GO analysis)](#12-shadow-report-gono-go-analysis)
13. [Dashboard](#13-dashboard)
14. [Operations — running it](#14-operations--running-it)
15. [Hard-won lessons (incident history)](#15-hard-won-lessons-incident-history)
16. [Measured data and results](#16-measured-data-and-results)
17. [Testing](#17-testing)
18. [Phase status and roadmap](#18-phase-status-and-roadmap)
19. [Open questions, recommendations, backlog](#19-open-questions-recommendations-backlog)
20. [Security and the sensitive-info policy](#20-security-and-the-sensitive-info-policy)
21. [Working with the owner](#21-working-with-the-owner)
22. [Glossary](#22-glossary)
23. [Commit history](#23-commit-history)

---

## 1. Current state — read this first

**As of 2026-12-03:**

| Component | State |
|-----------|-------|
| Code | Phases 1–3 builds complete. Git clean on `main`. **45/45 tests pass.** |
| Repo location | `~/arb` (moved off `~/Desktop` on 2026-07-06 — see §15.5) |
| Python env | `.venv` present: Python 3.14.3, ccxt 4.5.64, textual 8.2.8, asyncpg 0.31.0 |
| Bot (launchd) | **Not installed.** Last ran until **2026-07-08 00:45 UTC**, then uninstalled |
| Sleep guard (caffeinate) | Off (removed with the bot) |
| Docker Desktop | Running |
| Postgres container `arb-postgres` | **Does not exist** |
| Data volume `autonomousarbitrage_pgdata` | **Does not exist — the shadow dataset is gone** |
| Phase 3 shadow study | **Incomplete.** GO/NO-GO gate **not** passed |
| Execution code (`execution/`, `risk/`) | Not written — gated behind Phase 3 GO |

### ⚠️ The shadow dataset was lost

Between July and December the Postgres data volume was deleted. About 1.3M+
opportunity rows, collected 2026-07-03 → 07-08, are gone. The repository
never removes volumes. Likely causes are a Docker Desktop *reset / "Clean up
data" / "Troubleshoot → Reset"*, or a `docker volume prune` while the
container was stopped. **Nothing in code or config is damaged.** The
consequence is that **the 2–4 week shadow study restarts from zero.** The
results learned from that data are preserved in §16.

### To resume from this exact state

```bash
cd ~/arb
open -a Docker                 # or click Docker Desktop; wait for the engine
docker compose up -d           # creates a FRESH container + the pinned volume; schema auto-applies
scripts/launchd.sh install     # bot + caffeinate + start-at-login
scripts/launchd.sh status      # expect: state = running
```

Then confirm data is really flowing. Fresh rows are the only proof that
counts (§14.6):

```bash
docker exec arb-postgres psql -U arb -d arb -tc \
  "SELECT count(*), max(ts) FROM opportunities WHERE ts > now() - interval '30 seconds'"
```

Optional: `.venv/bin/python -m arb.dashboard` to watch.

---

## 2. What the project is

An **autonomous crypto arbitrage bot**, built **shadow-first**: it measures
whether profitable opportunities exist on real market data *before* any
code that can place orders is written.

### Two strategies

**Triangular arbitrage (priority build)** uses three pairs on **one**
exchange (Binance), cycled back to the starting asset:

```
USDT → BTC (buy BTC/USDT) → ETH (buy ETH/BTC) → USDT (sell ETH/USDT)
profitable iff the loop returns more USDT than it started with, after 3 taker fees
```

- No transfers and one account. Fits small capital.
- Pays **three** taker fees (~0.30%), so it is **not** cheaper than
  cross-exchange in fees. It saves *operational* cost.
- Legs run **sequentially** (leg 2 spends leg 1's output). The risk is
  getting stranded holding the middle asset.

**Cross-exchange arbitrage (designed alongside)** buys on venue A and sells on venue B
**simultaneously**, using the **pre-funded model**: both assets are held on
both venues, so there are **never per-trade on-chain transfers**.

- Pays **two** taker fees (~0.20%). Legs run **in parallel**.
- Risk: one leg fills and the other doesn't, leaving naked exposure.
- Needs capital split across venues, so it stays shadow-only until capital is
  ≥ ~$1–2K.

### Shadow mode vs testnet (different questions)

| | Testnet | Shadow mode |
|--|---------|-------------|
| Market data | Fake (thin, phantom spreads) | **Real** live public feeds |
| Orders | Really placed (fake market) | **Never placed** |
| Answers | "Does our **code** work?" | "Does the **opportunity** exist?" |

Shadow answers the money question at $0 cost. Testnet (Phase 4) proves the
order-handling code at $0 cost. Neither replaces the other.

### Honest realism (from implementation.md §1.1)

- Major-pair arbitrage at top exchanges is dominated by **colocated HFT
  firms**. A retail bot on a home connection rarely wins those races.
- Retail edges, if any, live in: **long-tail/altcoin pairs** (wider spreads),
  **volatility events** (spreads blow out), regional premiums, and
  funding-rate carry (latency-insensitive).
- Realistic good outcome: **1–5% per month** on deployed capital.
  Anything above 10%/month sustained is almost certainly a measurement error.
- **Profit is percentage-driven.** At $100, a good month is cents to a few
  dollars. That reflects capital size, not the bot's quality.

---

## 3. Context and constraints

- **Jurisdiction: Nigeria** (D1). Crypto-to-crypto trading on global venues
  works. NGN on/off-ramp is via licensed local platforms. Binance has an
  ongoing regulatory dispute in Nigeria, so it holds minimum balances only.
- **Capital: $100 live** (D2). All testing is on testnet + shadow mode at
  $0 risk. $100 fits triangular on one venue. Cross-exchange live is
  deferred.
- **Deployable = 90%** of balance (`capital_buffer_pct: 10`, §8.5). Reasons:
  in-kind fees shrink the next leg, step-size rounding is always down, and
  unwind fuel must stay available.
- **Hosting: the owner's own Mac** (D7), not a VPS. The machine is **not on
  24/7** and is powered off at night. Downtime costs *data*, never money,
  because shadow mode holds no positions.
- **Home latency** is measured at 750–1,500 ms REST round trip. It is treated
  as the conservative baseline; a VPS would only improve it.
- **Timezones:** reports and DB are UTC. The owner is UTC+1.
- **Accounts with KYC done:** Binance, Bybit (wired); OKX, Bitget, Gate.io
  (reserve, not wired).

---

## 4. Decisions log (D1–D7)

Full rationale is in implementation.md §17.

| # | Decision | Resolution |
|---|----------|------------|
| D1 | Jurisdiction | Nigeria. **Rejected:** using a friend's US account (ToS violation → freeze risk, friend's liability, and the Nigeria-accessible venue list is stronger anyway) |
| D2 | Capital | $100 live; everything else testnet/shadow |
| D3 | Strategy | Shadow first. Triangular = priority; cross-exchange designed alongside (one engine measures both) |
| D4 | Dashboard | CLI first (Textual, read-only over Postgres). Web GUI deferred to Phase 7 |
| D5 | Venues | Binance = primary (triangular home), Bybit = second (cross-exchange shadow feed) |
| D6 | Pairs universe | **STILL OPEN** — to be decided by shadow data (see §19) |
| D7 | Hosting | Owner's local machine, indefinitely. VPS designed-in but deferred to ≥ ~$1–2K capital |

**Smaller recorded decisions:**
- Postgres host port **5433** (5432 is taken by a separate local Postgres).
- `min_net_edge_pct: 0.15` starting threshold, to be re-tuned **only** from
  shadow replay data. Never lowered to "force trades".
- Detection always watches both strategies. The strategy selector governs
  only what the (future) executor may act on.
- No interactive prompt at bot startup, ever (restart-safety). Interactivity
  lives in the setup wizard (planned) and dashboard.
- Dashboard ships **without** a Control tab until the bot actually polls the
  `commands` table (Phase 4). No buttons that do nothing.
- Repo lives at `~/arb`, outside macOS TCC-protected folders.
- Bot launched by launchd via a bash wrapper (`scripts/run_bot.sh`).
- Docker volume name pinned to `autonomousarbitrage_pgdata`.

---

## 5. Architecture

### 5.1 Layers (one-directional)

```
feeds/  ──►  engine/  ──►  [execution/ — NOT BUILT, gated]
 market        detection        orders out
 data in       (scanners)            ▲
                  │              risk/ wraps it (veto/halt) — NOT BUILT
                  ▼
              store/ (Postgres)  ◄── dashboard/ (read-only)  ◄── analytics/ (read-only)
```

- **Feeds never import engine; engine never imports execution.** Scanners
  emit `Opportunity` objects. `main.py` decides where they flow.
- **Shadow mode is structural, not a flag.** `main.py` contains no
  execution wire at all, so there is nothing to accidentally leave on.

### 5.2 Process model (three run modes, one package)

| Process | Command | Role | DB access |
|---------|---------|------|-----------|
| Bot | launchd → `scripts/run_bot.sh` → `python -m arb.main` | feeds + engine (+ execution after GO) | **only writer** |
| Dashboard | `python -m arb.dashboard` | live view while you look | **read-only, server-enforced** |
| Analytics | `python -m arb.analytics.shadow_report` | GO/NO-GO analysis | read-only (+ optional `reports` insert) |
| Setup wizard | `python -m arb.setup` | interactive config | **planned, not built** |

The processes **meet only at the database**. If the dashboard crashes the bot
doesn't notice, and the reverse is also true. "The thing that watches the
money must never be able to take down the thing that handles the money."

### 5.3 Hot path (event-driven, no polling)

```
WebSocket book update (any venue/symbol)
  → BookStore.update(): guards at write time (crossed / absurd spread / empty side)
  → RollingVol.observe(mid)                     per (venue, symbol)
  → every scanner.scan(trigger_symbol)          re-evaluates affected paths
  → Bot._decide(): attach vol×latency term, set above_threshold
  → OpportunityWriter.offer(): throttle → in-memory queue (never blocks)
  → writer task drains queue in batches ≤ 200 → INSERT opportunities
```

### 5.4 Core invariants

1. **Decimal for all money math.** Floats are converted at the WebSocket
   boundary (`Book.from_ccxt` uses `Decimal(str(x))`). An AST test fails the
   build if a float literal or a `float()` call appears in money-path files.
2. **Single writer.** Only the bot writes trading tables.
3. **Write-ahead intent journal (Phase 4):** an `intents` row is committed
   before any order is sent. Crash recovery resolves non-terminal intents
   by `clientOrderId`.
4. **The bot is never interactive.** It starts from config files, so a
   3 a.m. auto-restart can't hang on a prompt.
5. **DB writes never block a scan.** The queue is decoupled. If the queue
   overflows, rows are *dropped and counted* (in shadow mode, losing samples
   beats stalling feeds).

---

## 6. Repository map

```
~/arb/
├── CLAUDE.md                # rules for AI tools (auto-loaded by Claude Code)
├── HANDOFF.md               # this file — full snapshot
├── implementation.md        # WHY: plan, decisions, edge cases, phase gates
├── structure.md             # WHERE: file map + dated changelog (files listed BEFORE created)
├── operations.md            # HOW: runbook, vocabulary, incident lessons
├── README.md                # quick start + document index
├── .gitignore               # .env, *.local.*, __pycache__, .venv, logs/, *.log, .DS_Store
├── .env.example             # template only (ARB_ENV, DATABASE_URL, key placeholders) — no real values
├── pyproject.toml           # package "arb"; deps; extras [dashboard], [dev]; pytest config
├── docker-compose.yml       # postgres:16, host port 5433, restart unless-stopped, PINNED volume name
├── config/
│   ├── settings.yaml        # tunables (strategy, markets, thresholds, feeds, logging, retention)
│   └── venues.yaml          # per-venue endpoints, testnet flags, rate budgets, fallback fees
├── scripts/
│   ├── verify_venues.py     # Phase 1 gate: STDLIB-ONLY public-endpoint checks (no keys, no DB)
│   ├── record_fixture.py    # capture live WS books → tests/replay/fixtures/books.jsonl
│   ├── launchd.sh           # install|start|stop|restart|status|logs|uninstall (bot + caffeinate)
│   └── run_bot.sh           # launchd's entry: bash wrapper that execs .venv python -m arb.main
├── src/arb/
│   ├── main.py              # bot entrypoint; Bot class; wiring; status_loop (60 s); --i-mean-it guard
│   ├── config.py            # Pydantic: settings.yaml + venues.yaml + .env → AppConfig
│   ├── models.py            # Book (from_ccxt boundary, best_bid/ask/mid, age_ms), Opportunity
│   ├── feeds/
│   │   ├── stream.py        # ccxt.pro watch_order_book per (venue,symbol); backoff 1→32 s; Bybit depth adapter
│   │   ├── books.py         # BookStore: write-time guards, read-time staleness
│   │   └── health.py        # per-venue updates/reconnects/rejects/silent_for/lag p50-95-99
│   ├── engine/
│   │   ├── depth.py         # VWAP walkers: walk_buy(asks, quote_amt), walk_sell(bids, base_amt)
│   │   ├── fees.py          # FeeBook: taker fee fractions, keep_after_fee = (1 − fee)
│   │   ├── thresholds.py    # RollingVol, vol_term_pct, is_above_threshold
│   │   ├── triangular.py    # resolve_legs + TriangleScanner (both rotations of each triangle)
│   │   └── cross.py         # CrossScanner (both directions)
│   ├── store/
│   │   ├── schema.sql       # 8 tables, idempotent (IF NOT EXISTS)
│   │   ├── db.py            # asyncpg pool; retries ~60 s at boot; applies schema
│   │   └── repo.py          # insert_event; OpportunityWriter (throttle + queue + batch writer)
│   ├── analytics/
│   │   └── shadow_report.py # coverage/gaps, per-path edges, hourly, threshold replay, verdict
│   ├── dashboard/
│   │   ├── app.py           # Textual app: Live / Opportunities (24h) / Health tabs
│   │   ├── queries.py       # all dashboard SQL; read-only pool (default_transaction_read_only=on)
│   │   ├── fmt.py           # pure formatting helpers (tested)
│   │   └── __main__.py      # `python -m arb.dashboard`
│   └── util/
│       ├── clock.py         # stdlib clock-drift probe; alert at ±500 ms
│       └── log.py           # structlog JSON setup; to_json for JSONB
├── tests/
│   ├── unit/                # conftest + 8 test files (see §17)
│   └── replay/              # test_replay.py + fixtures/books.jsonl (946 real updates, ~1 MB)
└── logs/                    # gitignored; launchd writes logs/bot.log
```

**Planned but NOT created** (per structure.md): `execution/` (orders, legs,
unwind, inventory), `risk/` (breakers, kill, reconcile), `alerts/telegram.py`,
`setup.py` wizard, `analytics/daily.py`, `analytics/metrics.py`,
`dashboard/screens/` (control, inventory, pnl), `tests/chaos/`,
`engine/funding.py`.

---

## 7. Tech stack and versions

| Concern | Choice | Notes |
|---------|--------|-------|
| Language | Python 3.11+ (venv runs **3.14.3**) | Python's ~1–2 ms compute is noise next to 10–1,500 ms network time. C++/Rust only pays off with colocation |
| Concurrency | asyncio | one event loop, all streams concurrent |
| Exchange API | **ccxt 4.5.64** (`ccxt.pro` WebSockets bundled) | unified API; public feeds need no keys |
| DB | PostgreSQL 16 in Docker; **asyncpg 0.31.0** | NUMERIC columns end-to-end |
| Config | Pydantic v2 + pydantic-settings + PyYAML | validated at boot; config errors kill startup |
| Logging | structlog (JSON lines) | |
| Dashboard | **Textual 8.2.8** + Rich | |
| Tests | pytest + pytest-asyncio (`asyncio_mode=auto`) | |
| Supervision | macOS launchd (LaunchAgent) | the Mac equivalent of systemd |
| Not used | Redis (removed from v1), paid data vendors, web GUI | |

Install from scratch: `python3 -m venv .venv && .venv/bin/pip install -e ".[dashboard,dev]"`.

---

## 8. Configuration reference

**Split rule:** secrets live **only** in `.env` (gitignored; **does not
currently exist**, and none are needed for shadow mode). Tunables live in YAML
(committed).

### `config/settings.yaml`

| Key | Value | Meaning |
|-----|-------|---------|
| `strategy.execute` | `shadow-only` | what the future executor may act on: triangular/cross/both/shadow-only |
| `markets.triangles` | `[USDT,BTC,ETH]`, `[USDT,BTC,SOL]`, `[USDT,ETH,SOL]` | each is evaluated in **both rotations**, giving 6 paths |
| `markets.cross_pairs` | `BTC/USDT` on `[binance, bybit]` | same-quote rule (USDT vs USDT only); both directions |
| `thresholds.min_net_edge_pct` | `0.15` | configured floor; effective bar = this + live vol term |
| `thresholds.max_trade_usd` | `100` | cycle size cap |
| `thresholds.daily_loss_halt_pct` | `2.0` | future circuit breaker |
| `thresholds.capital_buffer_pct` | `10` | so **scan notional = $90** (shadow measures at the live size) |
| `feeds.book_depth_levels` | `20` | levels kept locally |
| `feeds.staleness_ms` | `1500` | books older than this are never scanned |
| `feeds.absurd_spread_pct` | `5` | wider spread means broken data, rejected |
| `feeds.assumed_order_latency_ms` | `1000` | used in the vol term and in replay's "died too fast" filter |
| `logging.edge_band_pct` | `0.02` | throttle band |
| `logging.heartbeat_sec` | `1` | per-path heartbeat; the main lever on DB size |
| `retention.opportunities_days` | `90` | roll up then prune — **never during/before a study** |

### `config/venues.yaml`

Binance (`role: primary`) and Bybit (`role: second`), both `mode: testnet`.
Each has REST/WS + testnet endpoints, `rate_budget` (Binance 6,000
weight/min; Bybit 10 req/s conservative), and `fallback_fees` at
**0.10% maker / 0.10% taker** (used until authenticated live fee fetch
exists).

### Environment (`.env`, from `.env.example`)

`ARB_ENV` (`testnet` default | `live`), `DATABASE_URL` (default points at the
local Docker Postgres on port 5433), plus empty placeholders for exchange and
Telegram credentials. **`ARB_ENV=live` additionally requires the
`--i-mean-it` flag**, and even then Phase 2/3 code runs shadow only because
no execution layer exists.

---

## 9. Database

PostgreSQL 16 container `arb-postgres`, host port **5433** → container 5432.
Local development credentials are defined in `docker-compose.yml` (local-only).
Data lives in the **named volume `autonomousarbitrage_pgdata`** (name pinned
on purpose; see §15.6). `schema.sql` is applied twice for safety: by the
Postgres init mount on first creation, and idempotently by `store/db.py` at
every bot start.

| Table | Purpose | Written by |
|-------|---------|------------|
| `opportunities` | every detection, above **and** below threshold — the shadow dataset | bot |
| `intents` | write-ahead journal (Phase 4) | bot |
| `orders` | per-leg orders with unique `client_order_id` (Phase 4) | bot |
| `fills` | executions incl. **fee currency** (in-kind fees) (Phase 4) | bot |
| `balances` | per-venue per-asset snapshots (Phase 4) | bot |
| `events` | startup/shutdown/status (60 s heartbeat)/errors | bot |
| `commands` | pause/resume/kill/set_strategy channel (Phase 4) | dashboard inserts, bot applies |
| `reports` | immutable rendered reports (`daily`/`weekly`/`shadow`) | analytics |

All money/quantity columns are `NUMERIC`. `fills`, `orders`, `intents` and
`reports` are **never pruned** (tax-grade records).

Key `opportunities` columns: `ts, strategy, venue, venue_sell, path,
gross_edge_pct, fees_pct, est_slippage_pct, net_edge_pct, size_usd,
above_threshold, book_age_ms, detail (JSONB incl. vol_term_pct and legs)`.

---

## 10. The detection engine — the math

### 10.1 Three parallel walks per path (triangular)

Each path is evaluated three ways at once, starting from `$90`:

| Walk | Price used | Fees | Represents |
|------|-----------|------|------------|
| **top** | best bid/ask only | none | the "headline" fantasy |
| **vwap** | depth-walked (`depth.walk_buy/walk_sell`) | none | gross executable |
| **net** | depth-walked | × `(1 − taker)` **per leg, in-kind** | what a live cycle keeps |

```
gross_edge_pct   = (vwap_end / start − 1) × 100
net_edge_pct     = (net_end  / start − 1) × 100
fees_pct         = gross − net                    ← measured, not assumed
est_slippage_pct = top_edge − gross               ← measured, not assumed
```

Fees are applied in-kind because exchanges deduct the fee from the asset
received, so the next leg spends less.

### 10.2 Cross-exchange

Leg 1 buys base on the buy venue (walk asks, fee in-kind). Leg 2 sells that
base on the sell venue (walk bids, fee in-kind). Both directions are
evaluated every scan.

### 10.3 Depth walkers

`walk_buy(asks, quote_amount)` returns the base received, or **None** if the
book lacks depth. `walk_sell(bids, base_amount)` returns the quote received,
or None. A None means the path is skipped. A partial book never produces a
fake edge.

### 10.4 Volatility × latency term (§13.4)

- `RollingVol` per (venue, symbol): 60 s window. Samples are throttled to
  ≥ 250 ms apart. It needs ≥ 10 samples before reporting.
- `per_sqrt_sec` = stdev of log-returns ÷ √(mean sample spacing): volatility
  normalized to a 1-second horizon.
- `vol_term_pct = σ × √(latency_s) × 100`, the expected 1-sigma move while
  an order is in flight.
- Path decision uses the **worst** vol among the symbols involved.
- **Fire condition:** `net_edge_pct ≥ min_net_edge_pct + vol_term_pct`.
  The bar rises automatically in violent markets.
- `thresholds.py` uses float statistics internally and converts to Decimal
  at the boundary. It is a statistic, not money, so it is deliberately
  outside the float-ban file list.

### 10.5 Data-integrity guards

| Guard | Where | Action |
|-------|-------|--------|
| Crossed book (bid ≥ ask) | write time | reject; previous good book survives |
| Absurd spread (> 5%) | write time | reject |
| Empty side | write time | reject |
| Staleness (> 1500 ms) | read time | book ignored for scanning |
| Sequence gaps | ccxt.pro nonce-checked books | resnapshot |

### 10.6 Feeds

One asyncio task per (venue, symbol) using `watch_order_book`. On error it
counts a reconnect and backs off with doubling delays (1 s → 32 s cap).
**Bybit spot WS only accepts depth limits {1, 50, 200, 1000}**, so a
request-limit adapter asks for 50 and slices locally to 20.

---

## 11. Opportunity logging (the throttle)

Raw scan output would be millions of rows per day. `OpportunityWriter`
decides write-or-skip per (strategy, path, venue, venue_sell):

1. **Above threshold → always write** (never throttled; the list is complete).
2. **Net edge crossed into a new 0.02% band** since the last write → write.
3. **≥ 1 s since the last write for this path** (heartbeat) → write.
4. Otherwise skip.

Measured: ~6,000 scans/90 s became 1,277 rows. That works out to about
**820K rows/day ≈ 350–400 MB/day ≈ 10–12 GB per 4-week study**. The
writer batches up to 200 rows per INSERT. On a DB error it drops and counts
the batch, then sleeps 1 s.

**Two clocks, often confused:** the **60-second status line** is a health
summary containing **no** opportunities. Opportunity logging is continuous
and event-driven.

---

## 12. Shadow report (GO/NO-GO analysis)

`python -m arb.analytics.shadow_report [--days N] [--grid 0.05,0.10,...]
[--latency-ms N] [--out FILE] [--store]` — read-only. It needs only
Postgres; the bot's state is irrelevant.

**Sections:** coverage (period, rows, **collection uptime %**, largest gaps
> 5 min) → per-path edge distribution (worst/best/rows>0) → best edge by
hour (UTC) → **threshold replay** → verdict.

**Replay honesty rules (§13.5):**
- A trade is an **episode**: consecutive above-bar rows, ending at a gap
  > 2.5 s or a below-bar row. A persisting edge counts **once**.
- An episode must **outlive the assumed order latency** (1000 ms). Otherwise
  it counts as "died too fast" — never ours to take.
- The bar includes each row's recorded **vol term**.
- P&L is booked at the episode's **entry row** (fee- and depth-adjusted).
  Never use the peak.
- Default grid: 0.05% … 0.50% in 0.05 steps. It recommends the
  profit-maximizing threshold or plainly reports "NO edge demonstrated".

---

## 13. Dashboard

`.venv/bin/python -m arb.dashboard`. Keys: `1`/`2`/`3` switch tabs, `r`
refreshes, **`q` quits** (always quit with `q`; see §15.8).

| Tab | Refresh | Shows |
|-----|---------|-------|
| Live edges | 2 s | freshest row per path (5-min window): net edge (red far / yellow within 0.05% / green ≥ 0), **bar** (min edge + vol), **distance** (net − bar; 0 = would fire), gross, fees, slippage, size, age |
| Opportunities (24h) | 30 s | per-path rows/best/worst/above-bar count + latest 20 above-threshold moments |
| Health | 5 s | **BOT ALIVE / SILENT** (heartbeat > 90 s = silent), last-row age, rows/min, per-venue updates/reconnects/rejects/silent-for/lag, warning/error tail |

**Read-only is enforced by Postgres** (`default_transaction_read_only=on`).
This was verified live: a test INSERT was refused. DB errors show as
"DB unreachable — retrying" and the dashboard keeps retrying; it never
crashes.

---

## 14. Operations — running it

Full detail is in operations.md. Essentials:

### 14.1 The four-layer stack

```
Docker Desktop → Postgres container → bot (launchd) → dashboard (optional)
```

**Start bottom-up, stop top-down.**

### 14.2 Start everything

```bash
cd ~/arb
open -a Docker                 # or click the app; wait for the whale to settle
docker compose up -d           # usually unnecessary: the container auto-starts with Docker (restart: unless-stopped)
scripts/launchd.sh install     # bot + caffeinate + start-at-login
scripts/launchd.sh status
.venv/bin/python -m arb.dashboard   # optional
```

### 14.3 Stop everything

```bash
# dashboard: press q
scripts/launchd.sh uninstall   # true off: bot + caffeinate + no auto-start
docker compose stop            # data preserved in the volume
osascript -e 'quit app "Docker"'
```

### 14.4 `scripts/launchd.sh` verbs

| Verb | Effect |
|------|--------|
| `install` | write both plists, bootstrap, start now + at login |
| `start` / `stop` | kickstart / clean SIGTERM (a clean stop **stays** stopped) |
| `restart` | `kickstart -k`, which is how settings.yaml edits get applied |
| `status` | state, pid, last exit code + last 5 log lines |
| `logs` | `tail -f logs/bot.log` |
| `uninstall` | bootout both jobs, delete plists |

**Scope:** launchd.sh manages **only** `com.arb.bot` and
`com.arb.caffeinate`. It **never** touches Docker or Postgres.

Restart semantics: a crash (exit ≠ 0) is relaunched within ~10 s. A clean
stop stays stopped. Login and reboot trigger an auto-start. Every start reads
config fresh from disk.

### 14.5 Virtualenv rule

You need the venv **only when you type `python` yourself**. Use
`.venv/bin/python -m …` explicitly. Docker commands and `launchd.sh` never
need it. (`scripts/verify_venues.py` is stdlib-only, so it even runs on
system `python3`.)

### 14.6 How to confirm it's *really* working

Process status can lie (a crash loop still shows "running" between
restarts). **Fresh rows in the DB cannot.** Run the SQL count in §1, or check
that the dashboard's Live tab `age` reads 0–2 s and Health shows BOT ALIVE.

### 14.7 Normal vs worrying

| Field | Normal | Investigate |
|-------|--------|-------------|
| reconnects | a few/day (residential: up to ~9/h observed on Binance) | climbing every status line |
| guard_rejects | occasional | steadily growing on one venue |
| silent_for | < a few s | tens of seconds while "running" |
| lag p99 | tens–hundreds of ms | sustained > ~1,000 ms |
| dropped | 0 | persistently > 0 |

**Negative lag** means the Mac's clock is behind the exchanges. It is a clock
artifact, not network. It is harmless for shadow mode; sync with
`sudo sntp -sS time.apple.com` (optional).

### 14.8 Laptop realities

- The bot uses **~36% of one CPU core continuously** (it rescans on every
  book update), plus ~300 MB RAM total. There is no damage risk, but there is
  fan noise, warmth and battery drain while it runs. It belongs on mains
  power. A two-day run is harmless.
- Caffeinate prevents idle sleep but **not lid-close sleep**.
- Enable **Docker Desktop → Settings → General → Start when you sign in**
  for hands-free recovery after reboot.

---

## 15. Hard-won lessons (incident history)

Each one cost real debugging time. All are recorded in operations.md §2.

1. **Port 5432 conflict (2026-07-03).** The owner already runs a separate
   local Postgres on 5432, which produced "role 'arb' does not exist". The
   fix was moving the Docker Postgres to host port **5433** everywhere.
2. **Bybit WS depth limits (2026-07-03).** Bybit spot accepts only
   1/50/200/1000, so a reconnect loop happened on 20. The fix was the
   `request_limit()` adapter.
3. **Postgres boot race.** At login launchd can start the bot before Docker.
   The fix: `db.connect` retries ~60 s, then exits non-zero so launchd retries.
4. **Killing the dashboard leaves the terminal in mouse mode.** Garbage like
   `36;7M64;36;7M…` (raw mouse reports) appears. Quit with `q`. If it
   happens anyway, type `reset` or close the terminal.
   Closing a terminal does **not** necessarily kill a dashboard; it can
   survive as an orphan.
5. **macOS TCC blocks launchd under ~/Desktop (2026-07-06).** Symptoms:
   `last exit code = 78: EX_CONFIG`, "spawn scheduled" forever, a log that
   never updates. Meanwhile the identical command works by hand, because
   Terminal has a TCC grant and background agents don't. It worked on 07-03
   and broke after a power-off, because the reboot re-armed enforcement.
   **Fix: the repo moved to `~/arb`.** It must never live under Desktop,
   Documents or Downloads.
6. **Moving a repo breaks Docker in two ways (2026-07-06).**
   (a) The old container has the old bind-mount path baked in and can never
   start again. `docker rm arb-postgres` + `docker compose up -d` fixes it;
   data lives in the volume, not the container.
   (b) Compose names volumes after the **project folder**, so a new folder
   silently attaches a fresh **empty** volume. Fix: `docker-compose.yml`
   pins `name: autonomousarbitrage_pgdata`. **Never remove the pin** without
   migrating data.
7. **venvs bake in absolute paths.** After moving the repo, delete `.venv`
   and recreate it with `pip install -e ".[dashboard,dev]"`.
8. **`docker ps` → 500 Internal Server Error** means Docker Desktop's engine
   is wedged (usually after being quit mid-startup). Fully quit Docker
   Desktop, wait ~10 s, reopen, and wait for the engine.
9. **"0 CPUs available" in Docker Desktop** means the engine VM isn't up yet
   (still booting or in Resource Saver). It is not an error.
10. **launchd throttling.** After many rapid crashes, `kickstart` may not
    revive a job. `uninstall` + `install` clears it.
11. **Running `python -m arb.main` by hand while the service is installed
    creates two bots**, which doubles the rows and pollutes the study. Don't.
12. **Data volume lost between 2026-07 and 2026-12** (cause unknown; see §1).
    Lesson: **back up before any Docker Desktop reset/cleanup.** Run
    `docker exec arb-postgres pg_dump -U arb arb > ~/arb-backup.sql` (the
    file lands outside the repo).

---

## 16. Measured data and results

The underlying rows are lost (§1), but these findings were recorded at the
time.

**Phase 1 verification (2026-07-02):** all 6 triangle symbols trading on
Binance and BTC/USDT trading on Bybit. Min notionals were ~$5 USDT /
0.0001 BTC / 0.001 ETH, all clearable at $90. Clock drift was about −215 ms
(Binance) and −222 ms (Bybit). Home REST round trips were 750–1,500 ms.

**D5 live spot check:** the BTC/USDT Binance-vs-Bybit gap was +0.003% to
+0.014% over 42 s. That is 14–60× smaller than the 0.20% fee hurdle, so it
was noise.

**Phase 2 smoke run (2026-07-03, 90 s):** ~4,000 updates/min over 7 streams,
0 reconnects, 0 guard rejects, 1,277 rows. All net edges were −0.18% to
−0.38%. Binance lag was p50 6 / p95 14 / p99 19 ms.

**Resource cost:** bot ~36% of one core with ~29 MB RSS. Postgres ~78 MB.
Docker VM ~200 MB.

**Shadow report (2026-07-07 01:51 UTC) — the main result:**
- Span 3.9 days but only **19.8% collection uptime** (~18 h of real data;
  the rest was downtime during the TCC/move incident). 648,727 rows.
- Best net edge per path: **cross binance→bybit +0.0984%** (4 rows > 0, all
  at hour 15 UTC). Cross bybit→binance best was −0.0326%. Triangles' best
  ranged from −0.108% to −0.179%. Worst values were −0.36% to −0.55%.
- **Threshold replay: 0 trades at every threshold from 0.05% to 0.50%.**
  At 0.05%, 1 episode "died too fast" (the edge flickered for < 1 s; an HFT
  firm took it).
- **Verdict: NO edge demonstrated** on majors in a calm market, on a thin
  sample.

**Last run (to 2026-07-08 00:45 UTC):** Binance 5.18M updates / 159
reconnects / 1 absurd-spread reject. Bybit 4.02M updates / 34 reconnects.
1,339,439 rows written, 0 dropped. Lag p50 was negative (clock behind).
Binance p99 tail was ~0.5 s.

**Interpretation (recorded with the owner):** the result is the expected one
for the hardest case (three most liquid pairs, calm market, home latency).
It does **not** justify lowering thresholds. The replay proves that would
not have produced catchable trades anyway.

---

## 17. Testing

```bash
.venv/bin/python -m pytest -q      # 45 passed (2026-12-03)
```

| File | Covers |
|------|--------|
| `test_depth.py` | VWAP walkers: partial levels, insufficient depth, zero/negative |
| `test_triangular.py` | leg resolution, both rotations, exact top/vwap/net math, thin-book slippage, staleness |
| `test_cross.py` | both directions, a real negative gap, missing books |
| `test_guards.py` | crossed / absurd / empty rejects; staleness at read; good book survives |
| `test_money_discipline.py` | **AST float-ban** on depth/fees/triangular/cross |
| `test_thresholds.py` | vol in flat/moving markets, sample minimum, latency scaling, boundary |
| `test_shadow_report.py` | episodes ≠ rows, latency filter, gap split, vol raises bar, Decimal P&L, empty set |
| `test_dashboard_fmt.py` | colours, age/lag/rejects/usd formatting |
| `replay/test_replay.py` | full pipeline over 946 recorded real book updates; invariants: net = gross − fees, fees > 0, slippage ≥ 0 |

Refresh the replay fixture with `.venv/bin/python scripts/record_fixture.py`
(20 s live capture).

---

## 18. Phase status and roadmap

Gate rule: a phase completes only when every box is checked **and recorded
with a date** in implementation.md §15. No skipping phases, and no
"we'll fix it live".

| Phase | Content | Status |
|-------|---------|--------|
| 1 Foundations | scaffold, config, schema, venue verification | ✅ 2026-07-02 |
| 2 Detection | feeds, guards, scanners, throttled logging, tests | ✅ 2026-07-03 |
| 3 Shadow | unattended running ✅ built · shadow report ✅ built · dashboard ✅ built · **2–4 week study ❌ incomplete (data lost)** · **GO/NO-GO ❌ not decided** | **in progress** |
| 4 Execution (testnet only) | clientOrderId idempotency + timeout recovery; sequential 3-leg & parallel 2-leg runners; unwind paths; inventory reservation lock; circuit breakers; kill switch; startup reconciliation; chaos tests for every failure branch | **not started — blocked by Phase 3 GO** |
| 5 Live pilot | $100 on Binance, triangular, ≥ 2 weeks, slippage audit, fees observed = modeled | not started |
| 6 Evaluate & scale | pilot vs shadow prediction; capital ≤ 2× per step; add pairs one at a time with mini shadow runs | not started |
| 7 Optional | web GUI, funding-rate module, more venues | not started |

**Phase 4 design is already specified** (implementation.md §12.2, §12.3,
§14.1). It uses IOC limit orders at planned prices: a rejection is free, and
only a failed *middle* leg costs money (one fee plus movement). Legs 2–3 size
from **actual fills**, never planned amounts. A failed unwind means HALT +
alert, never a retry loop. Unhedged exposure is tolerated for
**milliseconds**, never "until it bounces back".

---

## 19. Open questions, recommendations, backlog

### Open: D6 — which pairs to watch

The current universe (BTC/ETH/SOL triangles + BTC/USDT cross) is the HFT
battleground. The one positive edge ever seen (+0.098%) vanished in < 1 s.
**Recommendation on record (2026-07-07):** keep the majors as a control and
**add long-tail/altcoin pairs** that clear min-notional at $90, since
implementation.md §1.1 identifies those as the retail niche. Temper
expectations: home latency also hurts on alts. The owner has **parked** this
decision. Don't change markets without their go-ahead.

### Immediate next steps (suggested)

1. Restart collection (§1). The study clock starts from zero.
2. Decide whether to back up the DB periodically (`pg_dump`) given the
   July loss.
3. Optionally enable Docker "start at login" and sync the clock.
4. During the study, build Phase 4 **on testnet only** per the calendar.
   The GO gate still governs whether it ever goes live.

### Backlog (each has an unblock condition, from implementation.md §18)

| Item | Unblocks when |
|------|---------------|
| Maker-leg fee optimization | live execution-quality data (Phase 5+) |
| Parallel triangular (pre-hold 3 assets) | capital ≥ ~$1K and sequential proven |
| Funding-rate (cash-and-carry) module | capital ≥ ~$1K; perps access verified |
| Gate.io long-tail triangles | core proven; mini shadow run |
| NGN regional premium research | ramp liquidity data + stable core |
| WebSocket user-data streams | Phase 4 nice-to-have |
| Auto-adaptive min edge | months of data; manual re-tune proven first |
| Compiled hot path (Rust/C++) | profiling shows compute > ~10% of latency budget |
| Web GUI | Phase 7 if still wanted |
| Scan coalescing (lower CPU) | if the laptop CPU cost becomes a problem |

---

## 20. Security and the sensitive-info policy

### Rules in force

- API keys: **read + trade scopes only; withdrawal permission NEVER.**
  Rebalancing withdrawals are manual with hardware 2FA.
- Real keys go into `.env` **by the owner's own hands**. They are never
  pasted into a chat, AI session, ticket, doc or commit.
- `.env` has been gitignored since commit #1. **It currently does not exist**
  because shadow mode needs no keys.
- 2FA via an authenticator app or hardware, never SMS. Quarterly key rotation
  is planned. IP whitelisting is complicated by the dynamic home IP; that
  decision is per key at Phase 4.
- Live trading is structurally hard: `ARB_ENV=live` + `--i-mean-it` + an
  execution layer that doesn't exist yet.
- Dashboard and analytics hold **no exchange credentials**.

### Deliberately excluded from this document

Personal identity details (names, emails, machine username/hostname), exchange
account identifiers, the git remote URL, and any credentials. Local Docker
dev credentials exist only in `docker-compose.yml` and are not repeated here.
Absolute paths are written as `~/arb`.

---

## 21. Working with the owner

- **Design together, build after mutual understanding.** Explain in plain
  language first, with tables, analogies and concrete numbers. The owner is
  learning as the project grows.
- **Record every decision and hard-won lesson in the repo docs in the same
  commit.** The owner said: "it is hard to remember what took you time to
  learn."
- Give **step-by-step procedures that work from any state**. The owner often
  runs things manually and wants to be able to do it alone.
- **Be honest about negative results.** Judge by percentage, not dollars.
  Never suggest loosening risk controls to manufacture returns.
- **Verify, don't assume.** Prove claims with live checks (DB rows, a kill -9
  test, a refused write) before stating them.
- Ask before structural changes to their environment (moving the repo,
  touching Docker data). The owner is happy to be shown screenshots and
  to ask "what does this mean?" questions.
- Established workflow: commit to `main` and push after each completed,
  tested chunk.

---

## 22. Glossary

| Term | Meaning |
|------|---------|
| Triangular arb | 3-pair loop on one exchange |
| Cross-exchange arb | buy venue A / sell venue B simultaneously, pre-funded |
| Shadow mode | real data, no orders; logs would-have-been trades |
| Testnet | fake market, real order API |
| Taker / maker | removes liquidity (instant, higher fee) / adds liquidity (resting, lower fee) |
| In-kind fee | fee deducted from the asset received |
| VWAP / depth walk | average price for a given size, walking book levels |
| Slippage | top-of-book price vs the price actually achievable at size |
| Net edge | profit % after fees and depth, at $90 |
| Bar | `min_net_edge_pct + vol_term_pct`; net edge must reach it |
| Distance | net edge − bar (0 = would fire) |
| Vol term | expected 1-σ price move during order latency |
| Episode | consecutive above-bar rows = one would-be trade |
| Died too fast | episode shorter than order latency, so not catchable |
| IOC | immediate-or-cancel limit order |
| clientOrderId | our idempotency key for safe retries after timeouts |
| p50/p95/p99 | median / 1-in-20 worst / 1-in-100 worst |
| Lag | exchange timestamp → our receipt time (negative = clock skew) |
| Staleness | book age when the scanner wants it |
| Guard reject | book update discarded as nonsense |
| TCC | macOS privacy protection (blocks background agents from Desktop etc.) |
| launchd / LaunchAgent | macOS service manager / per-user service |
| caffeinate | macOS tool that prevents idle sleep |
| GO/NO-GO | Phase 3 gate: is would-have-been P&L clearly positive? |

---

## 23. Commit history

| Commit | Summary |
|--------|---------|
| `8c96555` | Phase 1 — scaffold, config, schema, venue verification |
| `875964c` | §8.5 capital buffer + §11.3 log volume/retention decisions |
| `c598ba6` | Phase 2 — detection engine, feeds, scanners, throttled logging |
| `2774dcb` | Phase 3 (1/3) — launchd unattended running, operations.md |
| `216cc4d` | operations.md §3 any-state recovery |
| `e2fbac2` | Phase 3 (2/3) — shadow_report |
| `f6bdde9` | Phase 3 (3/3) — dashboard |
| `84672e9` | operations.md §10 full stop/restart |
| `4918c58` | TCC fix: repo → `~/arb`, `run_bot.sh` |
| `d64b968` | pinned pgdata volume + post-move Docker lessons |
| *(this commit)* | HANDOFF.md + CLAUDE.md |
