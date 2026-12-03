# Autonomous Arbitrage Bot

Shadow-first crypto arbitrage: triangular (Binance) + cross-exchange
(Binance↔Bybit). Nothing trades until shadow data proves the edge exists —
see the validation gates in [implementation.md](implementation.md) §15.

## Documents (start here)

| Document | Question it answers |
|----------|--------------------|
| **[implementation.md](implementation.md)** | **WHY** — strategy, every decision + rationale, edge cases, validation gates |
| **[structure.md](structure.md)** | **WHERE** — repository map; if a file isn't in it, it doesn't exist |
| **[operations.md](operations.md)** | **HOW** — run/watch/stop the bot; launchd, log & status-line vocabulary, logging throttle |
| **[HANDOFF.md](HANDOFF.md)** | **EVERYTHING, ONCE** — dated snapshot: current state, full story, results, lessons (start here if new) |
| **[CLAUDE.md](CLAUDE.md)** | **RULES** — what AI tools working in this repo must and must not do (auto-loaded by Claude Code) |

Rule of thumb: "should we build X?" → implementation.md · "where does X live?"
→ structure.md · "how do I run/read/stop X?" → operations.md · "I'm new, what's
going on?" → HANDOFF.md.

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
| `python -m arb.analytics.shadow_report` | GO/NO-GO analysis: threshold replay over recorded data (operations.md §8) |

## Unattended running (Phase 3 — the shadow study)

The bot runs 24/7 as a background service; full guide in
[operations.md](operations.md):

```bash
scripts/launchd.sh install    # start now + at every login, restart on crash
scripts/launchd.sh status     # alive? pid? last log lines
scripts/launchd.sh logs       # watch live (Ctrl-C stops watching, not the bot)
scripts/launchd.sh stop       # clean stop; 'start' or next login resumes
scripts/launchd.sh uninstall  # fully off
```

Confused about what state things are in? **[operations.md §3](operations.md)**
has the from-any-state recovery steps — the universal sequence is:
`open -a Docker` → `docker compose up -d` → `scripts/launchd.sh status`.

Want to stop or restart **everything** (Docker, Postgres, bot, dashboard) by
hand, in the right order? **[operations.md §10](operations.md)** — stop
top-down, start bottom-up, and which steps need the virtualenv.

Testnet is the default. `ARB_ENV=live` additionally requires an explicit
confirmation flag — accidental live trading is structurally hard.

## Safety rules (non-negotiable)

- API keys: **read + trade scopes only, withdrawal NEVER** (implementation.md §5)
- `.env` is gitignored from commit #1; real keys are typed in by hand, never pasted into chats
- All money math is `Decimal` — floats never touch money
- `src/arb/execution/` stays empty until the Phase 3 shadow-mode GO gate passes
