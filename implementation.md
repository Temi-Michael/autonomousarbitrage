# Arbitrage Bot — Implementation Engine (v2)

> **Working agreement:** We design together. Nothing gets built that isn't understood
> by both of us and recorded here. This file is the source of truth for planning
> AND validation; its companions: [structure.md](structure.md) for the repository
> layout (WHERE), [operations.md](operations.md) for day-to-day running —
> launchd, log reading, stop/start (HOW). Dated whole-project snapshot:
> [HANDOFF.md](HANDOFF.md). Rules for AI tools: [CLAUDE.md](CLAUDE.md). All decisions D1–D5 resolved 2026-07-02 (§17);
> understanding checkpoint on both strategies passed. Phase 1 starts on user go-ahead.

---

## 0. Changelog — Corrections from v1

| # | v1 Error | v2 Correction |
|---|----------|---------------|
| 1 | FTX listed as candidate exchange | Removed — FTX collapsed Nov 2022 (bankruptcy) |
| 2 | "Coinbase Pro" | Retired product → **Coinbase Advanced Trade** |
| 3 | Triangular arb = "same asset across 3 exchanges" | Wrong. Triangular = **3 pairs on ONE exchange** (see §2.1) |
| 4 | Cost model included per-trade network transfer fees | Real bots **pre-fund both exchanges**; transfers only for periodic rebalancing (see §2.2) |
| 5 | Compared BTC/USDT (Binance) vs BTC/USD (Kraken) as same asset | **USDT ≠ USD.** Quote currencies must match, or the live USDT/USD rate must be part of the spread math (see §13) |
| 6 | Daily ROI tables of 0.5–3%/day | Fantasy (3,600%+ annualized). Replaced with honest expectations (see §7.4) |
| 7 | "Limited withdrawal permissions (optional)" on API keys | **Withdrawal permission always OFF** on trading keys, no exceptions (see §5) |

---

## 1. Core Concept & Honest Realism

**Arbitrage:** buy an asset where it's cheap, sell it where it's expensive, simultaneously, capturing the spread minus all costs.

```
Net Profit = Spread − (buy fee + sell fee + slippage both legs + quote-currency risk)
```

### 1.1 The honest realism section (read this first)

- Cross-exchange arbitrage on **major pairs (BTC, ETH) at top exchanges is dominated
  by professional HFT firms** with colocated servers. A retail bot on a home
  connection will almost never win those races.
- Where retail bots *can* find real opportunities:
  1. **Long-tail / altcoin pairs** — wider spreads, but thin liquidity (small position sizes)
  2. **Volatility events** — spreads blow out during news/crashes when pro systems de-risk
  3. **Regional premiums** — exchanges serving specific countries often trade at persistent premiums/discounts to global price (decided: Nigeria — see §4.4; NGN-related premiums are a future research item once the core bot works)
  4. **Funding-rate arbitrage (cash-and-carry)** — slower, more predictable, less latency-sensitive (see §2.3)
  5. **Triangular arbitrage** during volatile sessions — single-exchange, no transfer risk
- **The single most important early milestone is NOT trading. It is measurement**
  (see §2.4, Shadow Mode). Most arbitrage bots fail because the opportunity never
  existed after fees — and their builders only found out with real money.

---

## 2. Strategy Selection (drives the entire architecture)

This is the biggest decision in the project. Each strategy implies a different
system design. **Decided 2026-07-02 (§17 D3):** shadow mode first; **triangular is
the priority build** (fits our capital and single-venue setup); cross-exchange is
designed alongside it — the detection engine (§13) serves both, so shadow mode
measures both opportunity types from day one.

### 2.1 Triangular Arbitrage (single exchange) — CORRECTED DEFINITION

Cycle three pairs on ONE exchange and end with more than you started:

```
Start: 1,000 USDT
Leg 1: USDT → BTC   (buy BTC/USDT)
Leg 2: BTC  → ETH   (buy ETH/BTC)
Leg 3: ETH  → USDT  (sell ETH/USDT)
Profitable when: (1/P_btcusdt) × (1/P_ethbtc) × P_ethusdt > 1 + total fees
```

| Aspect | Assessment |
|--------|------------|
| Transfers needed | **None** — everything on one exchange |
| Funding needed | One exchange account only |
| Latency sensitivity | High (3 legs must fill fast) |
| Typical net margin | 0.05–0.3% per cycle, rare |
| Best for | Learning; lowest operational complexity |
| Killer edge case | Leg 2 or 3 fails after leg 1 filled → stuck holding an asset you didn't want |

**Fee reality check (recorded 2026-07-02, correcting a shared assumption):**
triangular is **not** cheaper in fees — it pays **three** taker fees per cycle
(≈0.3% at Binance base tier) versus cross-exchange's **two** (≈0.2%). What
triangular actually saves is *operational* cost: no transfers ever, no capital
split across venues, one account, one API, one latency profile. That is why it
fits small capital — not lower fees. Consequence: a triangular cycle needs a
**larger** raw price discrepancy than a cross-exchange trade to clear its fee
hurdle. The shadow-mode threshold math must use 3× fee for triangles.

### 2.2 Cross-Exchange Arbitrage (pre-funded model) — CORRECTED MODEL

**Wrong (v1) model:** buy on A → withdraw → deposit on B → sell. Transfers take
minutes (fast chains) to an hour+ (BTC congestion). The spread is gone. Never per-trade.

**Correct model:**
```
Setup:   Hold USDT AND BTC on BOTH exchanges (e.g., 50/50 split)
Trigger: BTC cheap on A, expensive on B
Action:  SIMULTANEOUSLY  buy BTC on A (spend USDT)  +  sell BTC on B (receive USDT)
Result:  Net BTC position unchanged. USDT increased. Inventory shifted between venues.
Rebalance: Only when inventory drifts past a threshold — often spreads mean-revert
           and the opposite trade rebalances you for free.
```

| Aspect | Assessment |
|--------|------------|
| Transfers needed | Rare (rebalancing only) — network fees amortized across many trades |
| Funding needed | **Both** exchanges, in both base and quote asset |
| Latency sensitivity | High, but only 2 legs |
| Typical net margin | 0.1–0.5% per trade on majors (rare); wider on alts |
| Best for | Main strategy once capital ≥ mid four figures |
| Killer edge case | One leg fills, other rejects → naked directional exposure |

### 2.3 Funding-Rate Arbitrage / Cash-and-Carry (added in v2)

Buy spot BTC, short the same size in BTC perpetual futures, collect the funding
payments (paid every 8h on most venues when funding is positive).

| Aspect | Assessment |
|--------|------------|
| Latency sensitivity | **Low** — this is not a race |
| Typical return | Roughly 5–20% annualized in normal markets; spikes in bull manias |
| Risk | Delta-neutral, but liquidation risk on the short leg if margin is thin |
| Best for | Smaller capital, less stress, predictable income while other strategies mature |

### 2.4 Shadow Mode — the strategy-agnostic first phase (added in v2, strongly recommended)

Before ANY execution code exists:
1. Build the **detection engine only** (price feeds → spread calc → fee-adjusted opportunity log).
2. Run it 24/7 for **2–4 weeks** logging every opportunity: pair, venues, spread,
   depth-adjusted fill estimate, fees, would-have-been net P&L, how long it lasted.
3. The data answers the questions no forum post can: *Do profitable opportunities
   exist for OUR pairs, OUR venues, OUR latency? How often? How big?*
4. Only then choose a strategy and write execution code.

Cost of shadow mode: server time only. It risks $0 and is the single highest-value
step toward "profitable" in this whole document.

**Shadow vs testnet (clarified 2026-07-02 — they answer different questions):**

| | Testnet | Shadow mode |
|--|---------|-------------|
| Market data | **Fake** — thin, stale books moved by test bots, full of phantom "arbitrage" because no real money enforces correct prices | **Real** — live public feeds from the actual exchanges |
| Orders | Really placed (against the fake market) | Never placed — execution simulated and logged |
| Question it answers | "Does our **code** work?" — connections, order handling, rejections, crash recovery | "Does the **opportunity** exist?" — real spreads, at our latency, after fees |
| What it can NOT do | Measure profitability — testnet prices are meaningless | Exercise the order-placement code paths |

Neither substitutes for the other: Phase 3 (shadow) proves the *strategy* against
reality; Phase 4 (testnet) proves the *execution code* at zero risk. Skipping
shadow means discovering an unprofitable strategy with real money; skipping
testnet means debugging order-handling bugs with real money.

---

## 3. Programming Language

**Decision: Python 3.11+** (unchanged from v1, reasoning strengthened)

| Concern | Answer |
|---------|--------|
| Is Python fast enough? | Yes for our tier. Our latency floor is network round-trip to exchanges (30–300ms). Python overhead (~1–5ms) is noise against that. Sub-millisecond languages (Rust/C++) only matter with colocation, which we don't have. |
| Concurrency | `asyncio` — one event loop, WebSocket streams from all venues concurrently |
| Killer library | **CCXT** — one unified API for 100+ exchanges; `ccxt.pro` namespace (now bundled in ccxt) adds WebSocket `watch_order_book` / `watch_ticker` |
| Precision (critical) | **Use `Decimal`, never `float`, for all money math.** Float rounding errors cause order rejections (precision filters) and P&L drift |

**The latency budget in numbers (added v2.4.2 — why C/C++/Go's speed advantage doesn't transfer to our tier):**

| Stage of one trade decision | Typical cost | Language-dependent? |
|-----------------------------|--------------|---------------------|
| Network round trip, VPS → exchange (same region, not colocated) | 10–100 ms | No |
| Exchange gateway + matching engine processing | 1–10 ms | No |
| Our compute: book update + triangle/spread check + sizing | ~0.1–2 ms in Python | **Yes** |

C++ would cut our slice from ~1–2 ms to ~0.05 ms — saving ~2% of a budget whose
other ~98% is network and exchange time we cannot touch. The reason HFT firms
genuinely need C++/FPGA is **colocation**: their servers sit in the exchange's
own data center, shrinking the network stage to microseconds — at which point
language becomes the next bottleneck. Colocation isn't available at our tier, so
the bottleneck ordering is inverted. Races decided by 0.01 ms are unwinnable for
us *in any language*; shadow data will show us which opportunities live long
enough (hundreds of ms+) to be ours. Meanwhile Python buys the thing that IS our
edge at this stage: iteration speed. If profiling ever shows compute exceeding
~10% of the budget, targeted hot-path optimization is in the backlog (§18).

**Edge cases to design for:**
- GIL doesn't matter for I/O-bound work, but keep CPU-heavy analytics OFF the trading event loop (separate process)
- `asyncio` task exceptions can vanish silently — every task needs an exception handler that alerts

**Docs:**
- CCXT manual: https://docs.ccxt.com
- CCXT repo/examples: https://github.com/ccxt/ccxt
- asyncio: https://docs.python.org/3/library/asyncio.html

*(All URLs in this document: verify on first use — sourced from knowledge with a cutoff; exchanges move docs around.)*

---

## 4. Exchanges (corrected roster)

### 4.1 Candidate table (v2 — FTX removed, Coinbase corrected)

| Exchange | Liquidity | API Quality | Spot Testnet? | US-available? | Notes |
|----------|-----------|-------------|---------------|---------------|-------|
| Binance (global) | #1 | Excellent | **Yes** — testnet.binance.vision | **No** (Binance.US is separate, thin liquidity) | Best WebSocket API; strict rate limits (418/429 IP bans) |
| Kraken | High | Good | **No spot testnet** (futures demo only) | Yes | Conservative, reliable; tiered API call counter |
| Coinbase Advanced Trade | High | Good | Sandbox (limited) | Yes | Replaced Coinbase Pro; higher fees at low volume |
| OKX | Very High | Excellent | **Yes** — demo-trading mode | No | Clean v5 API, good docs |
| Bybit | Very High | Excellent | **Yes** — testnet.bybit.com | No | Strong for the funding-rate strategy (perps) |
| KuCoin | Medium | OK | Sandbox (historically unreliable) | No (officially) | Widest altcoin list — long-tail opportunities |
| Bitget | High | Good | Demo mode — verify | No | **KYC ✓** (2026-07-02); derivatives-strong, decent spot |
| Gate.io | Medium (majors) | OK | Testnet — verify | No | **KYC ✓** (2026-07-02); huge long-tail altcoin catalog |

**Accounts ready (KYC completed 2026-07-02):** Binance, Bybit, OKX, Bitget, Gate.io.

### 4.2 Selection criteria (in priority order)

1. **Jurisdiction** — can we legally open, KYC, deposit, and withdraw? *(open decision §17)*
2. **Testnet availability** — we will not touch mainnet until testnet-validated
3. **WebSocket order-book streams** — REST polling is too slow and burns rate limits
4. **Fee tier at our volume** — taker fees of 0.1% vs 0.4% is the difference between a strategy existing or not
5. **Withdrawal reliability** — read recent user reports; an exchange that freezes withdrawals traps our rebalancing capital

### 4.3 Counterparty risk (added in v2 — FTX is the lesson)

Funds on an exchange are an unsecured loan to that exchange. Rules:
- Never hold more on any single exchange than we can afford to lose entirely
- Prefer venues with proof-of-reserves publications
- Sweep profits out on a schedule (manually, to self-custody)
- Diversify: 2 venues minimum for cross-exchange anyway; never 100% on one

### 4.4 Nigeria venue reality (researched 2026-07-02 — decision D1)

- **Crypto is legal in Nigeria**; the SEC licenses local exchanges. The compliant
  NGN on/off-ramp is a licensed local platform (e.g., Quidax, Busha) for
  NGN ↔ USDT, then move USDT to the trading venue.
- **Binance:** no Nigerian license; naira services suspended (NGN pairs removed
  2024); **crypto-to-crypto trading still works** and its liquidity + spot testnet
  remain best-in-class. But the regulatory dispute is ongoing (CBN "hidden
  operations" testimony concluded June 2026, trial continuing; FIRS tax case in
  settlement). Usable as a trading venue, but treat regulatory/counterparty risk
  as elevated: minimum working balance only, sweep profits out regularly.
- **Bybit / OKX / KuCoin:** generally accessible from Nigeria; **verify KYC
  acceptance at signup time** — statuses shift and this was not fully verifiable
  in this session.
- **REJECTED approach (recorded so we never re-litigate it): using a friend's
  US-verified account.** It violates every exchange's ToS (account sharing) →
  freeze/seizure risk on OUR funds at exactly the wrong moment; it creates tax and
  legal exposure for the friend on OUR trades; and it's unnecessary — the
  Nigeria-accessible venue list (Binance global, Bybit, OKX, KuCoin) is *stronger*
  for arbitrage than the US list (Kraken, Coinbase). A bot whose capital can be
  frozen for a ToS violation is not a profitable bot.

**Docs:**
- Binance Spot API: https://developers.binance.com/docs/binance-spot-api-docs
- Binance spot testnet: https://testnet.binance.vision
- Kraken REST/WS: https://docs.kraken.com
- Coinbase Advanced Trade: https://docs.cdp.coinbase.com
- OKX v5: https://www.okx.com/docs-v5/en
- Bybit v5: https://bybit-exchange.github.io/docs

---

## 5. Credentials & Security (tightened from v1)

### 5.1 Per-exchange credential inventory

| Exchange | Credentials | Signing quirk to handle |
|----------|-------------|-------------------------|
| Binance | API Key + Secret | HMAC-SHA256; `recvWindow` + server-time sync required |
| Kraken | API Key + Private Key | Nonce must be strictly increasing (breaks on multi-process) |
| Coinbase Adv. | API Key + Secret (cloud API keys: EC key) | Newer keys use JWT/EC signing, not HMAC |
| OKX | API Key + Secret + **Passphrase** | Third credential — don't forget it |
| Bybit | API Key + Secret | Timestamp window enforcement |

CCXT abstracts all signing — but the *failure modes* (clock drift → signature
errors, Kraken nonce collisions) are still ours to handle.

### 5.2 Non-negotiable security rules (v1's "optional withdrawal permission" is revoked)

```
☑ API keys: READ + TRADE scopes ONLY. Withdrawal permission: NEVER. No exceptions.
   (Rebalancing withdrawals are done MANUALLY with hardware 2FA, not by the bot.)
☑ IP whitelisting on every key, locked to the bot server's static IP
   (D7 caveat: home connections usually have DYNAMIC IPs — whitelisting then
   requires updating the key's IP list when it changes, or omitting the
   whitelist and compensating with trade-only scopes + strong 2FA. Decide per
   key at Phase 4; restore strict whitelisting if/when a VPS with static IP arrives)
☑ Secrets in environment variables locally; secrets manager in production
☑ Separate keys per environment (dev / shadow / live) — revoke dev keys before go-live
☑ 2FA (authenticator app or hardware, never SMS) on all exchange accounts
☑ Key rotation calendar (quarterly minimum, immediately on any suspicion)
☑ Server: SSH keys only, no password auth; fail2ban; minimal open ports
☑ .env in .gitignore from the very first commit
☑ Real API keys are NEVER pasted into any chat, AI session, or ticket — they go
   directly into .env by the user's own hands. The assistant writes code that
   *reads* keys from the environment; it never needs to see one.
```

**Edge cases:**
- Key silently revoked/expired by exchange → bot must detect auth failures and halt + alert, not retry forever
- Clock drift > recvWindow → all signed requests fail at once → run NTP sync (chrony), monitor drift
- Kraken nonce: single writer process per key, persist last nonce across restarts

---

## 6. APIs — What We Consume and How

### 6.1 Market data (the input side)

| Channel | Use | Why |
|---------|-----|-----|
| WebSocket order book (`watch_order_book`) | **Primary** price source | Push-based, ~ms updates, doesn't burn rate limits |
| WebSocket trades stream | Volatility estimation, activity detection | Real fill prices beat quotes for slippage models |
| REST `fetch_order_book` | Fallback + WebSocket integrity checks | Detect stale/desynced streams |
| REST `fetch_ticker` | NEVER for trading decisions | Often cached/delayed — display only |

### 6.2 Trading & account (the output side)

- `create_order` with **`clientOrderId` we generate** → idempotency (see edge case below)
- `fetch_order` / order-update WebSocket stream → fill tracking
- `fetch_balance` → reconciliation (see §15)
- `fetch_trading_fees` → live fee rates (never hardcode; tiers change)

### 6.3 Critical API edge cases

1. **The order timeout ambiguity (most dangerous bug in trading bots):** we send
   an order, the request times out. Did it execute? Unknown. Naive retry →
   **double position**. Solution: generate our own `clientOrderId`, on timeout
   query by that ID before any retry.
2. **WebSocket sequence gaps:** books are delta streams; a missed message = a
   silently wrong book. Must validate sequence numbers and resnapshot on gaps.
3. **Rate-limit bans:** Binance 429 → back off; ignoring it → 418 → IP ban (worst
   possible timing: mid-position). Respect CCXT's `enableRateLimit` + our own budget tracker.
4. **Exchange maintenance windows:** scheduled downtime announced via status pages;
   bot should flatten or pause ahead of them.

### 6.4 API cost & rate-limit reality (added v2.3 — answers "free APIs with unlimited calls?")

- **Cost: $0.** Every venue we chose provides its full API free — public market
  data needs no keys at all, and trading endpoints cost nothing beyond trading
  fees. No paid data vendors (CoinAPI, Polygon, etc.) are needed for anything in
  this plan.
- **"Unlimited" does not exist anywhere.** Every exchange enforces rate limits:
  Binance ≈ 6,000 request-weight/min per IP on REST (plus separate order-rate
  limits); Bybit has comparable per-endpoint limits. Exceeding them → HTTP 429,
  and on Binance persisting → 418 IP ban (§6.3).
- **Why this doesn't constrain us: WebSocket-first design (§6.1, §12.1).** A
  WebSocket subscription is one request; after that the exchange *pushes* every
  order-book change to us continuously at no per-message cost. For market data —
  99% of our traffic — this is effectively unlimited in the only sense that
  matters. REST is reserved for the low-volume actions (placing orders, balance
  checks, fallback snapshots), which fit comfortably inside every limit.
- Verified live 2026-07-02: pulled real-time BTC/USDT tickers from both Binance
  and Bybit public REST endpoints, no keys, no cost (see §17 D5 note).

---

## 7. Profit Margin — Corrected Cost Model

### 7.1 Cost model for pre-funded cross-exchange (per trade — no transfer fees!)

```
Gross spread captured:              +0.40%   (example)
Taker fee, buy leg:                 −0.10%
Taker fee, sell leg:                −0.10%
Slippage, both legs (depth-aware):  −0.05% to −0.15%
Quote-currency risk buffer:         −0.02%   (if USDT involved, see §13)
─────────────────────────────────────────────
Net:                                +0.03% to +0.13%
Amortized rebalancing cost:         small, spread across hundreds of trades
```

**Consequence:** with 0.1% taker fees each side, any spread below ~0.30% is noise.
Our detection engine's minimum threshold: **spread > fees + measured slippage + 0.1% buffer.**

### 7.2 Maker vs taker (added in v2 — a real strategic fork)

- **Taker both legs:** guaranteed immediate fill, pay higher fee. The standard arb model.
- **Maker one leg:** halves fees, but adds *fill risk* — the passive order may never
  fill while the other leg is already executed → naked exposure. Only after we have
  execution-quality data from live trading.

### 7.3 Fee reduction levers

- Exchange native token discounts (e.g., paying fees in BNB on Binance ≈ 25% off) — but this adds inventory in a volatile asset; model it explicitly
- Volume tiers — track proximity to the next tier
- **Fetch fees from the API at startup and daily** — never hardcode

### 7.4 Honest expectations (replaces v1's fantasy table)

| Outcome | Assessment |
|---------|------------|
| Losing money slowly (fees + occasional one-leg failures) | The most common outcome for arb bots. Shadow mode exists to prevent this. |
| ~0% (breakeven after infrastructure costs) | Common; still a valuable education |
| 1–5% **monthly** on deployed capital | A genuinely good result for a retail arb operation |
| >10% monthly sustained | Almost certainly a measurement error, hidden risk, or unsustainable window |

Anything projecting fixed daily returns is a red flag — including v1 of this document.

---

## 8. Net Capital

### 8.1 Revised tiers (honest version)

| Tier | Capital | What it's actually for |
|------|---------|------------------------|
| $0 | Testnet + shadow mode | Full system validation. **Everyone starts here regardless of wealth.** |
| $500 – $2K | Live pilot | Prove execution matches shadow predictions. Expect fees to eat most gains at this size. Tuition, not income. |
| $5K – $25K | First real tier | Fee tiers improve; position sizes clear minimum notionals across pairs |
| $50K+ | Serious operation | Multi-pair, multi-venue; infrastructure cost (<$100/mo server) becomes negligible |

### 8.2 Allocation model (pre-funded cross-exchange, example at $10K)

```
$10,000 total
├─ Exchange A: $4,500   → $2,250 USDT + $2,250 BTC-equivalent
├─ Exchange B: $4,500   → $2,250 USDT + $2,250 BTC-equivalent
└─ Off-exchange reserve: $1,000 (self-custody; emergency rebalance / opportunity)
```

**Sizing rules:**
- Max single-trade size: bounded by *order book depth at acceptable slippage*, not by capital — often the binding constraint on alt pairs
- Inventory drift limit: when one venue holds >70% of an asset, rebalance or pause that direction
- Hard daily loss limit: −2% of capital → automatic halt (circuit breaker, §15)

### 8.3 Minimum notional edge case (added in v2)

Every exchange enforces minimum order sizes (e.g., ~$5–10 equivalent on Binance)
AND lot-size/precision steps. Small capital + rounding to valid step sizes can turn
a marginal opportunity unprofitable, or reject one leg entirely. The engine must
round to exchange filters (`amount_to_precision` in CCXT) *before* profitability
evaluation, not after.

### 8.4 Our starting point (decided 2026-07-02 — decision D2): $100 live, testnet for everything else

- **Yes — all testing before the live pilot uses demo/testnet funds and shadow
  mode, at $0 risk.** That was the right instinct; Phases 1–4 cost nothing but
  server time.
- **$100 rules out live cross-exchange:** splitting it across two venues × two
  assets leaves ~$25 slots — barely above minimum notionals ($5–10), with no room
  for slippage or drift. Cross-exchange goes live only when capital grows
  (≥ ~$1–2K).
- **$100 fits triangular on ONE venue:** no split, the full amount cycles per
  opportunity, minimum notionals clear with headroom. This is why D3 prioritizes
  triangular.
- **Expectation setting:** at $100, per-cycle profit is measured in cents. A good
  outcome for the pilot is *the system provably working* — fills matching
  predictions, no unhandled edge cases — at roughly breakeven. This tier buys
  validation, not income. Growth path: prove correctness → add capital stepwise
  (§15 Phase 6).
- **Dollars vs percentages (recorded 2026-07-02):** small absolute earnings at
  pilot scale are not a verdict on the bot — they are arithmetic. The same
  machine earning +4.9%/month yields $4.90 on $100 and $490 on $10,000 without
  changing a line of code. The pilot's success metric is therefore the monthly
  *percentage* and execution correctness — never the dollar amount. **Warning
  recorded:** the instinct to "fix" small dollar returns by taking bigger risks
  (leverage, looser thresholds, unvetted strategies) is how small accounts die;
  the only legitimate lever on dollars is capital, added stepwise after the
  percentage is proven. — CLI vs GUI

### 8.5 Deployable-capital buffer (recorded 2026-07-02, user Q)

The bot never plans a cycle against 100% of the wallet balance. **Deployable
capital = balance × (1 − buffer), buffer default 10%** (`capital_buffer_pct` in
settings.yaml). Mechanical reasons, not caution theater:

1. **In-kind fees** (§12.3): leg 1's fee is taken in the asset bought, so leg 2
   has less to spend than the pre-fee plan assumed.
2. **Precision rounding**: step-size rounding is always *down*; a plan built on
   the full balance can exceed it by dust after rounding elsewhere — and
   exchanges reject orders over balance by even 0.000001.
3. **Unwind fuel**: if a middle leg fails, closing the stranded asset costs one
   more fee, which must be payable without touching the failed plan's math.

At $100 → ~$90 deployable, still far above the ~$5–6 min notionals verified in
Phase 1.

### 9.1 Decision (2026-07-02 — D4): CLI first, GUI deferred to Phase 7

| | CLI (Rich/Textual live terminal) | Web GUI (FastAPI + React) |
|--|--|--|
| Build time | Days | Weeks |
| Where it runs | SSH into the server — perfect for a headless bot | Any browser, phone-friendly |
| Risk | None | An exposed web port on a machine holding trading keys = attack surface (needs auth, TLS, hardening) |
| Verdict | **Phase 1–6** | Phase 7+, only if we still want it |

**Design principle (added in v2):** the dashboard must be a **pure read-only view
over the database**. The bot writes state to Postgres; any number of dashboards
read from it. No dashboard ever holds exchange credentials or sends commands
directly to exchanges. Control actions (pause/resume/kill) go through a single
guarded command channel.

### 9.2 CLI screens (unchanged scope from v1)

1. **Live view** — per-venue prices, current spreads vs threshold, bot state (SCANNING / EXECUTING / PAUSED / HALTED)
2. **Opportunities** — detected vs executed vs skipped (with skip reasons — this is gold for tuning)
3. **Positions & inventory** — balances per venue per asset, drift vs targets
4. **P&L** — realized today/week/all-time; fees paid; slippage vs estimate
5. **Health** — WebSocket connection states, API latency percentiles, rate-limit budget, last reconciliation result, error log tail
6. **Control** — strategy selector (triangular / cross-exchange / both / shadow-only), pause/resume, kill-switch trigger — all via the guarded command channel (§9.3)

### 9.3 Strategy selection UX (added v2.4 — user proposal, adopted with one refinement)

**User proposal (2026-07-02):** when starting the CLI, interactively choose
Triangular or Cross-exchange; mirror the same selector in the GUI later.

**Adopted — with the interactivity moved to the right two places:**

1. **First-run setup wizard** (`python -m arb.setup`): interactive walkthrough —
   strategy, venues, pairs, thresholds — that *writes* `config/settings.yaml`.
   Run at onboarding or any time we want to reconfigure by hand.
2. **Runtime strategy toggle** in the dashboard's Control screen: switch strategy
   live, no restart, persisted so the choice survives restarts.

**Why not a prompt at bot startup itself:** the bot is an unattended daemon.
Under the failover model (§14.1), systemd restarts it automatically after a crash
or VPS reboot — possibly at 3 a.m. with nobody watching. A blocking "choose your
strategy" prompt would leave the restarted bot frozen, waiting for a human: silent
downtime disguised as a feature. So the daemon always starts non-interactively
from config, and humans get their interactivity in the wizard and the dashboard.

**Two notes that make this cheap:**
- Detection for BOTH strategies runs continuously regardless (they share the same
  feeds); the selector only governs which opportunities the *executor* may act on.
  Switching strategy never loses shadow data.
- The future web GUI drives the exact same config + command channel, so this
  feature transfers to the GUI automatically — nothing to rebuild.

**What the wizard actually asks (example session, added v2.4.1 for clarity —
one real question + three housekeeping questions, all with defaults):**

```
$ python -m arb.setup

Arbitrage Bot — Setup

1) Strategy to EXECUTE (detection always watches both):
   [1] Triangular          [2] Cross-exchange
   [3] Both                [4] Shadow-only — watch and log, never trade
   choice [4]:

2) Venues to connect:
   Binance? [Y/n]:            testnet or live? [testnet]:
   Bybit?   [Y/n]:            testnet or live? [testnet]:

3) Markets to watch — use recommended defaults? [Y/n]:
   (triangles USDT-BTC-ETH, USDT-BTC-SOL, USDT-ETH-SOL on Binance;
    cross pair BTC/USDT on Binance vs Bybit)

4) Thresholds (Enter accepts the default):
   Minimum net edge to act on   [0.15%]:
   Maximum size per trade       [$100]:
   Daily loss limit → halt      [2%]:

Saved to config/settings.yaml.  Start the bot:  python -m arb.main
```

Pressing Enter five times accepts every default — the whole run takes under a
minute. Defaults come from this document: threshold rule §7.1, loss limit §8.2,
starting universe §17 D6. Re-run the wizard any time; the Control screen (§9.2)
changes only question 1 live, while the bot runs.

---

## 10. Report Model

### 10.1 Daily report (v1 structure kept, two additions)

Everything from v1 (summary, financial, performance, timing, opportunities, risks) plus:

- **Slippage audit:** estimated slippage at decision time vs realized slippage at
  fill, per trade. If realized consistently exceeds estimated, our model lies and
  every profitability calculation is wrong. This single metric validates the whole engine.
- **Skip-reason breakdown:** counts per reason (spread too thin / depth insufficient /
  rate-limit budget / latency too high / inventory drift). Tells us which constraint
  to fix next.

### 10.2 Delivery

- Written to DB + rendered to markdown file daily (keeps working when everything else is on fire)
- Pushed via Telegram bot or email (Telegram recommended: free, instant, works on the phone, also carries real-time alerts)
- Weekly rollup adds: consistency score, per-pair and per-venue-pair attribution, fee-tier progress

### 10.3 Record-keeping for taxes (added in v2)

Every fill stored immutably: timestamp, venue, pair, side, amount, price, fee, fee
currency. High-frequency crypto trading is a tax-reporting nightmare in most
jurisdictions — the export must exist from day one, not reconstructed later.

---

## 11. Analytics

### 11.1 Metrics (v1 list kept, with corrections)

- Profitability: total P&L, ROI on deployed capital, win rate, profit factor
- Risk: max drawdown, Sharpe (annualized from daily returns — beware: arb return
  distributions are non-normal, Sharpe flatters them; report Sortino alongside)
- Execution (the ones that actually matter for arb):
  - **Detection-to-fill latency** distribution (p50/p95/p99)
  - **Realized vs estimated slippage** (see §10.1)
  - **One-leg failure rate** — the arb-specific risk metric; each failure = unhedged exposure
  - Opportunity capture rate (executed / detected-above-threshold)
- Session analysis (from the always-on shadow log): opportunity frequency and
  size by hour-of-day / day-of-week, per pair, per venue — trade-timing and
  pair-selection decisions grounded in measured patterns, not intuition (§13.5)

### 11.2 Analytics architecture rule

Analytics runs as a **separate process reading the database** — never inside the
trading loop. A slow pandas computation must never delay an order.

### 11.3 Opportunity-log volume & retention (recorded 2026-07-02, user Q)

Raw scan output would be absurd (~10 book updates/sec × 4 paths ≈ 3.5M rows/day),
so **logging is throttled at the source**, not cleaned up afterwards:

- Write an `opportunities` row only when (a) net edge moves across a 0.02% band,
  (b) a 1-second-per-path heartbeat fires, or (c) the opportunity is above
  threshold (always logged, never throttled).
- Expected volume: ~300–400K rows/day ≈ 150–200 MB/day → a 4-week shadow run
  totals ~5–8 GB. Fine on local disk.
- **Measured 2026-07-03 (Phase 2 smoke run):** ~9.5 rows/sec across 8
  path-directions ≈ 820K rows/day ≈ 350–400 MB/day → 4-week shadow ≈ 10–12 GB.
  Roughly 2× the estimate (heartbeat dominates in calm markets: 8 keys × 1/sec).
  Still fine locally; `logging.heartbeat_sec` is the lever if disk ever matters.

**Retention rules:**
1. **Never prune during or before analyzing a shadow run** — below-threshold rows
   are the threshold-replay dataset (§13.5); deleting them destroys the study.
2. After analysis: raw `opportunities` rows older than 90 days are rolled up into
   daily per-path aggregates, then pruned (config: `retention.opportunities_days`).
3. `fills`, `orders`, `intents`, `reports` are **never pruned** — tax-grade
   records (§10.3).

---

## 12. Price Decision Engine

### 12.1 Corrected flow (event-driven, not polling)

v1 showed a `while True: fetch → sleep(0.1)` polling loop. Wrong model — REST
polling is slow and rate-limit-expensive. v2:

```
WebSocket book update arrives (any venue)
  → update in-memory book for that venue
  → recompute spreads involving that venue          (microseconds, in-memory)
  → IF fee+slippage-adjusted net edge > threshold:
      → validate: book fresh? (age < 500ms both venues)
      → validate: depth supports size at estimated slippage?
      → validate: inventory available on both venues?
      → validate: rate-limit budget OK? circuit breaker clear?
      → size the trade (depth-bounded, precision-rounded — §8.3)
      → re-check edge with final rounded size
      → fire both legs CONCURRENTLY (asyncio.gather), each with clientOrderId
  → ELSE log opportunity-below-threshold (shadow data, always)
```

### 12.2 Execution-failure decision table (added in v2 — the part v1 completely lacked)

| Scenario | Response |
|----------|----------|
| Both legs fill | Log, update inventory, done |
| Both legs partially fill (similar %) | Acceptable — smaller profit, log fill ratio |
| Leg A fills, leg B rejects/fails | **We are naked long/short.** Immediately market-close the exposure on the venue that works. Accept the small loss. Never "wait for the price to come back." |
| Leg A fills, leg B times out (unknown state) | Query by clientOrderId. Found → track it. Not found → resubmit once. Still unknown → close exposure + HALT + alert |
| Both legs fail | No position. Log why, check if venue is degrading |
| Repeated one-leg failures (>N in M minutes) | Circuit breaker: pause pair or venue, alert |

**Design rule:** unhedged exposure is measured in **milliseconds tolerated, not
percent hoped for**. The bot is an arbitrageur, never a directional trader — not
even for 30 seconds, not even when "it will obviously bounce back."

### 12.3 Triangular execution flow (added v2.2 — the priority build, D3/D5 confirmed)

Triangular legs are **sequential** — leg 2 spends what leg 1 just bought — so the
failure model is "stranded in the middle asset," not "one leg naked." Flow:

```
Opportunity (engine): loop product > 1 + 3 fees + buffer, on executable ask/bid at our size
  → pre-check ALL THREE legs' filters (min notional, step size) before anything fires
  → journal intent to DB, reserve the cycle amount
  → Leg 1: IOC limit buy BTC/USDT at planned price
      no fill → abort cleanly, nothing lost
      partial  → recompute legs 2–3 for the ACTUAL filled amount; below min notional → unwind
  → Leg 2: IOC limit buy ETH/BTC using ACTUAL BTC received (after in-kind fee!)
      fails → UNWIND: sell the BTC straight back to USDT, log the small loss
  → Leg 3: IOC limit sell ETH/USDT using actual ETH received
      fails → retry once as market order; still fails → HALT + alert
  → log cycle: predicted vs realized profit, per-leg slippage, dust created
```

IOC (immediate-or-cancel) limit orders at planned prices are the safety mechanism:
if the book moved mid-cycle, the order fails cleanly instead of filling at a bad
price — we prefer a clean abort/unwind over a bad fill.

**Triangular-specific edge cases (each maps to a chaos test before go-live):**

| Edge case | Handling |
|-----------|----------|
| **In-kind fees** — buy BTC and the fee is deducted FROM the BTC received | Legs 2–3 must size from *actual fill reports*, never from planned amounts. Planned 0.00100 BTC is really 0.00099 spendable |
| **Precision cascade** — each leg rounds down to that pair's step size, three times | Round all three legs at plan time; re-verify profitability after rounding; track the dust created per cycle against a dust budget |
| **Middle-leg min notional** — our BTC may be under ETH/BTC's minimum even when leg 1 was valid | Pre-check all three legs' filters before leg 1 fires — never discover this stranded |
| **Price moves between legs** | IOC limit at planned price → clean failure → unwind path, never a chase |
| **Partial fill on leg 1** | Recompute the remaining legs for actual size; if now under minimums, unwind leg 1 immediately |
| **Unwind itself fails** (venue error mid-incident) | HALT + alert. The stranded position is plain spot (no leverage) — safe to hold minutes while a human decides. Never auto-retry in a loop against a failing venue |

**The stranded-asset ledger:** every unwind logs its realized loss to its own
category. If unwind losses exceed X% of gross profit over a rolling window, the
circuit breaker pauses triangular trading — the venue is telling us our latency
isn't competitive right now.

---

## 13. Price Difference Engine

### 13.1 Comparability rule (fixes v1 error #5)

Two prices are only comparable if base AND quote match.

- BTC/USDT (Binance) vs BTC/USD (Kraken) → **NOT directly comparable.** USDT
  historically trades $0.999–1.001 in calm markets but has deviated far more in
  stress events. A "0.15% arb" might be 100% USDT-rate noise.
- Options, pick one:
  1. **Same-quote pairs only** (BTC/USDT vs BTC/USDT) — simplest, our starting rule
  2. Cross-quote with live USDT/USD rate folded into spread math + a depeg guard
     (if |USDT/USD − 1| > 0.3% → suspend cross-quote comparisons)

### 13.2 Compute the executable spread, not the headline spread

Top-of-book spread is bait. What we can *execute* is the depth-weighted price for
our size:

```
executable_buy  = volume-weighted avg price walking the ASK side for size S (venue A)
executable_sell = volume-weighted avg price walking the BID side for size S (venue B)
edge(S) = executable_sell × (1 − taker_B) − executable_buy × (1 + taker_A)
Optimal S = argmax over S of  edge(S) × S,  bounded by inventory and drift limits
```

v1's slippage-walking pseudocode was correct in spirit — v2 upgrades it from
"estimate slippage after deciding" to "the sizing decision itself."

### 13.3 Data-integrity guards (added in v2)

| Guard | Trigger | Action |
|-------|---------|--------|
| Staleness | Book snapshot older than ~500ms | Exclude venue from decisions until refreshed |
| Sequence gap | WebSocket update IDs skip | Drop book, REST resnapshot, resubscribe |
| Crossed book | bid ≥ ask within one venue | Corrupt data — resnapshot, never "arb" it |
| Absurd spread | Cross-venue spread > ~2% on a major | Almost certainly stale data or a halt on one venue — verify before believing |
| Ghost liquidity | Depth vanishes reproducibly pre-fill | Track fill-rate-vs-displayed-depth per venue; discount displayed depth by measured factor |

### 13.4 Latency compensation (v1 idea kept, formalized)

Measure per-venue round-trip latency continuously (order-place→ack timestamps).
Estimate short-horizon volatility from the trades stream. Require:

```
edge > fees + slippage + (volatility_per_second × total_expected_latency_seconds) + fixed_buffer
```

During volatility spikes this raises the bar automatically — exactly when naive
bots get run over.

### 13.5 Setting the minimum edge (added v2.4.1 — answers "how to pick the rate when the market is never static")

The threshold is never guessed. It has three layers:

1. **Structural floor (no data needed):** fees are known (≈0.30% triangular,
   ≈0.20% cross-exchange) and slippage is measurable — anything below
   `fees + slippage + buffer` is a guaranteed loss, whatever the market does.
   The configured number can only sit above this floor.
2. **Optimal level (measured, not derived):** shadow mode logs *every*
   opportunity, so analytics can **replay the whole dataset under many candidate
   thresholds**: "at 0.10% we'd have taken 500 trades netting $X; at 0.25%,
   80 trades netting $Y" — and pick the profit-maximizing value. The trade-off
   being optimized: lower threshold = more trades but thinner and noisier;
   higher = fewer, safer trades that may starve the bot. Only real opportunity
   data can locate the peak.

   **How the recommendation reaches the user (clarified 2026-07-02):** no trades
   are involved — not even "fast test trades." The replay is pure arithmetic over
   the recorded log. `shadow_report.py` sweeps a grid of candidate thresholds
   (0.05%, 0.10%, … 0.50%), computes would-have-been trade count and net profit
   at each, and prints the curve with a concrete recommendation, e.g.:
   *"Recommended min edge: 0.18% — replay: 214 trades, +$3.41 over 21 days;
   0.10% → 512 trades, +$1.90; 0.30% → 41 trades, +$2.05."* (Numbers invented to
   show the sweep's shape, not a forecast — but their magnitude is deliberately
   calibrated to §7.4's honest expectations at $100 capital: +$3.41/21 days ≈
   +4.9%/month, the *top* of the realistic range. See §8.4: at pilot scale the
   success metric is the percentage, never the dollars.) The human accepts it
   by updating the config (wizard or Control screen). Honesty constraints on the
   replay: count only opportunities that outlived our measured detection-to-order
   latency, and use depth-adjusted executable sizes — otherwise the replay
   flatters itself.
3. **Market adaptivity (already designed in):** the *effective* bar moves with
   the market automatically — §13.4 adds `volatility × latency` on top of the
   configured number, so in violent sessions the bot demands more edge with no
   config change. The configured base is then re-tuned periodically (weekly,
   from the rolling opportunity log). Fully self-adjusting thresholds are
   deliberately in the backlog (§18): before months of data exist, auto-tuning
   risks overfitting noise.

So the answer to "the market is never static": the floor is static because fees
are, the optimum is re-measured from data on a schedule, and the volatility term
breathes with the market in real time.

---

## 14. Edge-Case Master List (added in v2)

The consolidated register. Every item here maps to a validation test in §15 before go-live.

**Execution:** one-leg failure (§12.2) · partial fills · order-timeout ambiguity /
duplicate-order risk (clientOrderId idempotency) · min-notional & precision
rejections · insufficient balance from concurrent trades racing the same inventory
(needs an inventory reservation lock)

**Data:** WebSocket disconnect/sequence gap · stale books · crossed books ·
exchange sends cached tickers · clock drift breaking signatures

**Market:** stablecoin depeg (§13.1) · flash crash (absurd-spread guard) · trading
halt on one venue while the other moves · delisting announcements · ghost/spoofed
order-book depth

**Operational:** rate-limit ban mid-position · API key revoked · exchange
maintenance windows · withdrawal suspension trapping rebalance capital · server
crash mid-trade → startup must reconcile DB state vs exchange reality before
resuming (§15) · Kraken nonce collisions

**Financial:** fee tier changed under us (fetch daily) · inventory drift beyond
limits · dust accumulation · unhedged quote-currency exposure (USDT holdings are a
position too) · exchange insolvency (§4.3)

**Compliance:** jurisdiction/KYC restrictions · complete immutable trade log for taxes (§10.3)

**Triangular-specific (see §12.3 table):** in-kind fees shrinking the next leg ·
precision cascade dust · middle-leg min notional · stranded middle asset ·
failed unwind

### 14.1 Failover & recovery model (added v2.2)

What happens when each component dies — designed now, tested in Phase 4 chaos tests:

| Failure | Behavior |
|---------|----------|
| WebSocket feed drops | Auto-reconnect with backoff; venue excluded from decisions while its book is stale (§13.3); alert if down > 60s |
| Database unreachable | **Trading halts immediately** — we never trade without journaling. Feeds keep running; alert fires. Resume only after reconnect + reconciliation |
| Telegram down | Alerts queue locally to disk, error logged; never blocks or delays trading |
| Bot process crashes | systemd restarts it → startup reconciliation (§15 P4) resolves any in-flight intents via clientOrderId before ANY new trading |
| Exchange API down mid-cycle | Treated as a leg failure → §12.3 unwind path when it responds; HALT + alert if stranded with the venue dark |
| VPS itself dies | Positions are plain spot (no leverage) → safe while down. External heartbeat monitor (a dead-man's-switch ping) notifies us that the bot is silent |
| Exchange freezes withdrawals | Trading can continue (no transfers needed per-trade); rebalancing blocked → inventory drift limits will pause the affected direction naturally |

**The recovery invariant:** before any order goes out, an `intents` row is
committed to the database (write-ahead journal — see structure.md, store/ and
§12.3 flow). Recovery therefore never guesses: it reads every intent not in a
terminal state and resolves it against the exchange by clientOrderId. Unknown
in-flight state is impossible by construction, not by luck.

---

## 15. Validation Phases (rebuilt around shadow mode)

**Gate rule: a phase is complete only when every box is checked and recorded here
with a date. No skipping phases. No "we'll fix it live."**

**Realistic calendar (recorded 2026-07-02):** Phases 1–2 ≈ 1–2 weeks of build
sessions. Phase 3 = 2–4 weeks of *wall-clock waiting* while shadow data
accumulates — Phase 4 execution code gets built in parallel during that wait.
Phases 4–5 ≈ 2–3 further weeks. **First live trade ≈ 6–8 weeks from Phase 1
start.** Anyone promising a profitable bot in a weekend is selling something.

**Hosting plan (decided 2026-07-02 — D7, §17):** ALL phases run on the user's own
machine indefinitely; the VPS remains a designed-in capability but is deferred
until capital justifies it (revisit at roughly ≥$1–2K). Why this is safe with our
design: when the local machine sleeps, reboots, or loses power/internet, the bot
simply stops — positions are plain spot with no leverage, so downtime costs
*missed opportunities, never losses* (§14.1). Practical requirements for local
hosting: (a) machine set to never sleep while the bot runs, (b) a free external
heartbeat monitor (e.g., a ping service) to notify when the bot goes silent,
(c) the dynamic-IP caveat on API key whitelisting (§5.2). Shadow-mode results
measured on home latency are conservative — a future VPS only improves them.

### Phase 1 — Foundations ✅ COMPLETED 2026-07-02
- [x] Git repo initialized (commit #1)
- [x] Python 3.11+ venv (3.14.3), ccxt 4.5.63 installed, `.env.example` + `.gitignore` from commit #1
- [x] Public-endpoint connectivity to both chosen venues — `scripts/verify_venues.py` all green:
      all 6 triangle symbols TRADING on Binance (incl. SOL/ETH — D6 universe valid), BTC/USDT
      Trading on Bybit, min-notionals ($5 USDT-quote / 0.0001 BTC / 0.001 ETH) well under our
      $100 cycle size, clock drift ~-220 ms (inside ±500 ms alert band). Home-connection REST
      round-trips measured 750–1,500 ms — the conservative-latency point in the hosting plan
      above is now a measured number, not a guess.
- [x] PostgreSQL running (Docker); schema applied — all 8 tables from structure.md (opportunities,
      intents, orders, fills, balances, events, commands, reports)
- [x] Decisions in §17 resolved and recorded (D1–D5, D7; D6 stays open by design until shadow data)

### Phase 2 — Detection Engine (no trading code at all) ✅ COMPLETED 2026-07-03
- [x] WebSocket order-book streams from both venues, with resnapshot-on-gap logic
      (ccxt.pro nonce-checked books; reconnect with doubling backoff; learned live:
      Bybit spot WS only accepts depth limits 1/50/200/1000 — request-limit adapter added)
- [x] Staleness / crossed-book / absurd-spread guards (§13.3) implemented and unit-tested
      (write-time rejects + read-time staleness; rejected books never displace good ones)
- [x] Fee-adjusted, depth-aware executable-spread calculation (§13.2), `Decimal` throughout
      (three parallel walks per path: top-of-book / VWAP / fee-in-kind-net, so slippage and
      fees are measured, not assumed; float-ban on money-path files enforced by AST test)
- [x] Every opportunity (above and below threshold) logged to DB with full context
      (§11.3 throttle at the source; queue-decoupled writer so DB latency never delays a scan)
- Tests: 33 passing — 32 unit + full-pipeline replay over 946 recorded real book updates
  (fixture: 20 s live capture, both venues, committed to tests/replay/fixtures/).
- Port note: local Postgres container moved to host port 5433 — the machine's own
  Homebrew Postgres owns 5432 (found by the first smoke run, fixed same day).

### Phase 3 — Shadow Mode (the profitability referendum)

Operating manual for this phase: **[operations.md](operations.md)** — launchd
commands, how to read the log/status line, what's normal vs. worrying.

- [ ] Runs unattended 24/7 for 2–4 weeks (auto-restart, disconnect recovery proven)
      — *launchd service installed 2026-07-03 (`scripts/launchd.sh`): restart-on-crash,
      start-at-login, sleep guard, DB-boot-race retry; box closes when the study
      finishes with the uptime record to show for it*
- [x] CLI dashboard v1 reading from DB — *built + live-verified 2026-07-03:
      three tabs (Live edges with §13.4 bar/distance, Opportunities 24 h, Health);
      read-only enforced by Postgres itself (`default_transaction_read_only=on`,
      test write refused); Control tab deliberately absent until the bot polls
      `commands` (Phase 4). Runbook: operations.md §9*
- [ ] Analysis: opportunity frequency, size, duration, per-pair/per-venue distribution
      — *tool built 2026-07-03 (`analytics/shadow_report.py`, runbook operations.md §8):
      §13.5 replay verified on day-one data (verdict honestly negative, as expected);
      box closes when the full-study analysis is recorded at the GO/NO-GO gate*
- [ ] **GO/NO-GO:** would-have-been P&L clearly positive after realistic fees+slippage?
      If NO → change pairs/venues/strategy and re-run. **Do not proceed to Phase 4 on hope.**

**Interim result (2026-07-07):** ~18 h of real collection (19.8% uptime over
3.9 days, 648,727 rows). Every path stayed net-negative except one flicker:
cross binance→bybit reached +0.0984% (hour 15 UTC). It died in under 1 s,
faster than our latency could have acted. The replay found **0 trades at every
threshold from 0.05% to 0.50%**. That is the expected answer for majors in a
calm market on home latency, and not a reason to loosen thresholds. D6 (adding
long-tail pairs) was recommended and parked by the owner.

**Dataset lost (found 2026-12-03):** the bot was uninstalled after 2026-07-08,
and the Docker volume holding all opportunity rows no longer exists (cause
outside the repo, most likely a Docker Desktop reset/cleanup or volume prune).
**The 2–4 week study restarts from zero.** The findings above survive as
recorded text. Backup procedure added to operations.md §2.

### Phase 4 — Execution Engine (testnet)
- [ ] Order placement with clientOrderId idempotency; timeout-recovery path tested by simulating timeouts
- [ ] Concurrent two-leg execution; every §12.2 failure branch exercised deliberately
- [ ] Inventory reservation lock (no two opportunities racing the same balance)
- [ ] Circuit breakers: daily loss limit, one-leg failure streak, error-rate halt
- [ ] Kill switch: cancels all open orders, halts, alerts — tested repeatedly
- [ ] Startup reconciliation: DB state vs live exchange balances/orders; mismatch → refuse to trade + alert

### Phase 5 — Live Pilot (real money, minimum viable size)
- [ ] $100 (decided capital, §8.4) on ONE venue, triangular strategy; cycle sizes just above minimum notionals
- [ ] Every §12.2 scenario that occurs handled correctly in the wild
- [ ] Realized slippage vs estimate within tolerance (the §10.1 audit)
- [ ] Fees observed = fees modeled
- [ ] Two weeks minimum; human reachable for alerts throughout

### Phase 6 — Evaluate & Scale
- [ ] Pilot P&L vs shadow-mode prediction — explain any divergence before scaling
- [ ] Scale capital stepwise (≤2× per step), watching slippage: our own size becomes
      the enemy — depth that absorbed $500 won't absorb $10K at the same cost
- [ ] Add pairs/venues one at a time, each through its own mini shadow phase

### Phase 7 (optional) — Expansion
- [ ] Web GUI (if still wanted), funding-rate strategy module, additional venues

---

## 16. Tech Stack (v2 — right-sized)

```yaml
Core:
  - Python 3.11+, asyncio
  - ccxt (REST + ccxt.pro WebSockets)
  - Decimal for ALL money math
  - Pydantic (config/data validation)

Storage:
  - PostgreSQL (opportunities, orders, fills, balances, events)
  - Redis: NOT initially — in-process state suffices for one bot process (removed from v1 stack)

Interface & Alerts:
  - Rich/Textual CLI dashboard (read-only over DB)
  - Telegram bot for alerts + daily reports

Ops (right-sized from v1's enterprise list):
  - A $20–40/mo VPS, Ubuntu LTS — region matters twice: (a) low latency to Binance/Bybit
    matching engines (Tokyo or Singapore are the usual picks), (b) NOT in a
    jurisdiction either venue restricts (rules out US-region VPSes)
  - systemd for process supervision + restart
  - chrony (NTP) — signature-breaking clock drift is a real outage
  - structlog JSON logging → flat files (ELK/Grafana/PagerDuty deferred until scale justifies them)

Testing:
  - pytest + pytest-asyncio
  - Recorded-WebSocket-replay fixtures (test guards against captured real data)
  - Chaos tests: injected timeouts, gaps, rejections for every §12.2 branch
```

Repository layout implementing this stack: **[structure.md](structure.md)** —
three run modes (bot / dashboard / analytics) in one package, one-directional
layering (feeds → engine → execution), single-writer database rule.

---

## 17. Decisions Log

### Decided — 2026-07-02

| # | Decision | Resolution | Rationale / pointers |
|---|----------|------------|----------------------|
| D1 | Jurisdiction | **Nigeria** | Venue reality in §4.4. Friend's-US-account idea **rejected** (ToS violation → freeze risk; friend's liability; unnecessary — §4.4) |
| D2 | Capital | **$100 live; all testing on testnet/demo + shadow mode** | §8.4 — fits triangular on one venue; cross-exchange live deferred until ≥ ~$1–2K |
| D3 | Strategy | **Shadow mode first. Triangular = priority build; cross-exchange designed alongside** (shared detection engine measures both) | §2 intro + §2.1 fee reality: triangular wins on *operations* (no transfers, no split capital), NOT on fees — it pays 3 fee legs vs 2 |
| D4 | Dashboard | **CLI first** (Rich/Textual, read-only over Postgres) | §9.1; web GUI deferred to Phase 7 |
| D5 | Venues | **Binance = primary (triangular home) · Bybit = second venue (cross-exchange shadow feed).** KYC completed on Binance, Bybit, OKX, Bitget, Gate.io; the other three held in reserve | Binance: deepest books, most triangle paths, spot testnet. Bybit: solid testnet + liquidity for the second feed. Accepted 2026-07-02 (proposed, not objected — veto stays open until Phase 1 code starts) |
| D7 | Hosting | **User's local machine, all phases, indefinitely.** VPS stays designed-in (§16) but deferred | User decision 2026-07-02. Safe-by-design when down (spot only — §14.1, §15 hosting plan); dynamic-IP caveat noted (§5.2). Revisit when capital ≥ ~$1–2K |

**Understanding checkpoint (2026-07-02):** user confirmed full understanding of
triangular vs cross-exchange mechanics after the corrected walkthrough (worked
examples now embedded in §12.3 and §13). The working-agreement precondition for
building the engine is met.

**D5 live verification (2026-07-02):** user asked whether Binance trading
persistently higher than Bybit should flip the venue roles. Checked with live
data — three BTC/USDT samples over 42 seconds from both public APIs: Binance read
higher in all three, but by only **+0.003% to +0.014%**, oscillating ($4.60 →
$2.00 → $8.70), versus the 0.20% two-leg fee hurdle — 14–60× too small to trade,
i.e., normal inter-venue noise. Conclusions recorded: (a) price *level* between
venues is irrelevant to the **triangular** role — triangles compare Binance's own
three pairs against each other, never against Bybit; (b) **cross-exchange** is
direction-agnostic by design — pre-funded on both sides, it trades whichever way
the spread opens past fees, so no "cheaper venue" needs choosing; (c) venue roles
therefore stand on their real criteria: liquidity depth, triangle-path count,
testnet quality. Side-finding: both venues' APIs reachable from the user's own
machine (Binance API not network-blocked) — local development is unobstructed.

**Quantity-vs-percentage clarification (2026-07-02):** user reasoned that buying
on the cheaper venue yields more *quantity*, hence more profit. Corrected with
math: profit = capital × (sell price ÷ buy price − 1). Quantity = capital ÷ buy
price, and it cancels out of the profit equation — more units at a lower price
means each unit carries proportionally fewer dollars. A lower buy price only
helps insofar as it IS the spread against the sell price — which the edge%
already measures. Arbitrage profit is percentage-driven, never unit-driven; the
sizing engine (§13.2) is built on this.

### Still open

| # | Decision | What resolves it |
|---|----------|------------------|
| D6 | Triangle set / pairs universe | Shadow-mode data (Phase 3) — start with high-liquidity triangles (USDT/BTC/ETH, USDT/BTC/major-alts), let measured opportunity frequency choose |

---

## 18. Wins & Improvement Backlog (living section)

### Wins (validated, dated)

- **2026-07-02** — v1's five architecture-level errors caught and corrected in
  planning, not in production (FTX, triangular definition, transfer model,
  USDT≠USD, fantasy ROI). Each would have cost real money live.
- **2026-07-02** — KYC completed on five venues (Binance, Bybit, OKX, Bitget,
  Gate.io) — venue optionality secured before a single line of code.
- **2026-07-02** — Strategy understanding checkpoint passed; triangular fee
  misconception (3 legs ≠ cheaper) and cross-exchange transfer misconception
  corrected before they could shape the build.
- **2026-07-02** — First live market-data pull: both venue APIs confirmed
  reachable and free (no keys), and the Binance–Bybit spread measured at
  0.003–0.014% — real data validating both the venue-role logic (§17 D5 note) and
  the fee-hurdle math (§7.1) before any code exists.

### Improvement backlog (understood, deliberately not scheduled yet)

| Improvement | What it is | Unblocks when |
|-------------|------------|---------------|
| Maker-leg fee optimization | One passive leg halves that leg's fee, adds fill risk (§7.2) | Live execution-quality data exists (Phase 5+) |
| Parallel triangular | Pre-hold all 3 assets → legs fire concurrently, killing sequential-leg risk (§12.3). Costs: inventory in 3 volatile assets | Capital ≥ ~$1K and sequential version proven |
| Funding-rate module | Cash-and-carry income stream (§2.3), `engine/funding.py` per structure.md | Capital ≥ ~$1K; Bybit perps access verified |
| Gate.io long-tail triangles | Wider spreads on alt triangles, thin depth | Core proven on Binance majors; mini shadow run on Gate.io |
| NGN regional premium research | Local-currency premium arbitrage via licensed ramps (§1.1, §4.4) | Ramp liquidity data + core bot stable |
| WebSocket user-data streams | Push-based fill tracking instead of REST polling | Phase 4 (nice-to-have; REST polling is the correct v1) |
| Auto-adaptive min edge | Threshold self-tunes from rolling shadow data instead of weekly manual re-tune (§13.5) | Months of shadow + live data; manual re-tuning proven stable first |
| Hot-path rewrite (Rust/C++ extension) | Rewrite book-update + scan loop in a compiled language (§3 latency budget) | Profiling shows our compute > ~10% of total latency budget — realistically only at colocation-tier infrastructure |
| Web GUI | Phone-friendly dashboard (§9.1) | Phase 7, if still wanted |

Rule for this section: wins get added when a phase gate passes or a prediction is
validated by data. Improvements enter with their unblock condition — nothing gets
built "because it would be cool."

---

**Last Updated:** 2026-12-03 (HANDOFF.md + CLAUDE.md added; Phase 3 interim result and dataset loss recorded in §15)
**Status:** All Phase 3 builds complete (unattended running, shadow report, dashboard). The shadow study itself must restart from zero after the July dataset was lost. Bot currently uninstalled. D6 (pairs universe) resolves from shadow data at the GO/NO-GO gate. Current-state snapshot: [HANDOFF.md](HANDOFF.md) §1.
