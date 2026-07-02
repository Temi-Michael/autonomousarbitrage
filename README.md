# Autonomous Arbitrage Bot

Shadow-first crypto arbitrage: triangular (Binance) + cross-exchange
(Binance↔Bybit). Nothing trades until shadow data proves the edge exists —
see the validation gates in [implementation.md](implementation.md) §15.

- **[implementation.md](implementation.md)** — planning + validation source of truth (the WHY)
- **[structure.md](structure.md)** — repository map (the WHERE); if a file isn't in it, it doesn't exist

## Quick start (Phase 1)

```bash
# 1. Verify venue connectivity — public endpoints, no keys, nothing at risk
python3 scripts/verify_venues.py

# 2. Python environment
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dashboard,dev]"

# 3. Local PostgreSQL (schema auto-applies on first start)
docker compose up -d

# 4. Secrets template — fill BY HAND, never share keys anywhere
cp .env.example .env
```

## Run modes (from Phase 2 onward)

| Command | Role |
|---------|------|
| `python -m arb.setup` | one-shot setup wizard: strategy, venues, thresholds |
| `python -m arb.main` | the bot: feeds → detection → (after Phase 4 GO) execution |
| `python -m arb.dashboard` | Textual CLI dashboard, read-only over Postgres |

Testnet is the default. `ARB_ENV=live` additionally requires an explicit
confirmation flag — accidental live trading is structurally hard.

## Safety rules (non-negotiable)

- API keys: **read + trade scopes only, withdrawal NEVER** (implementation.md §5)
- `.env` is gitignored from commit #1; real keys are typed in by hand, never pasted into chats
- All money math is `Decimal` — floats never touch money
- `src/arb/execution/` stays empty until the Phase 3 shadow-mode GO gate passes
