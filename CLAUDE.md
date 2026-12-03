# CLAUDE.md — rules for AI tools working in this repo

Autonomous crypto arbitrage bot (triangular + cross-exchange), **shadow-first**:
it measures opportunities on real market data and places **no orders** until
the Phase 3 GO gate passes. Owner hosts it on their own Mac at `~/arb`.

**Read first, in order:** [HANDOFF.md](HANDOFF.md) §1 (current state) →
[implementation.md](implementation.md) (WHY) → [structure.md](structure.md)
(WHERE) → [operations.md](operations.md) (HOW). These are the sources of
truth; if a rule here seems to conflict with them, stop and ask the owner.

---

## 1. Working agreement (process)

- **Design together; no code until there is mutual understanding.** For
  anything beyond a trivial fix, explain the plan in plain language (tables,
  analogies, real numbers) and get the owner's go-ahead first.
- The owner is **learning as the project grows**. Explain *why*, not just
  *what*. Answer their questions fully before moving on.
- **Ask before structural changes** to their environment or project: moving
  the repo, changing markets/pairs (decision D6 is parked by the owner),
  touching Docker data, changing thresholds or strategy.
- When the owner says "don't start yet" or "let me understand", **do not
  write code**. Explain only.
- Give **step-by-step procedures that work from any state** (what to run
  first, which environment, how to confirm). The owner often runs things
  manually.

## 2. Documentation rules

- Every decision and every hard-won lesson goes into the repo docs **in the
  same commit** as the change:
  - rationale/decisions/edge cases → `implementation.md`
  - files and folders → `structure.md`
  - running/stopping/recovering/debugging lessons → `operations.md`
  - current-state snapshot → `HANDOFF.md` (update §1 when state changes)
  - new AI-facing rules → this file
- **structure.md growth protocol:** a file must be listed in structure.md
  **before** it is created. Every add/move/remove gets a **dated changelog
  entry**. If a file isn't in structure.md, it doesn't exist.
- **New edge case order:** implementation.md §14 first → a chaos test in
  `tests/chaos/` → then the handling code. In that order.
- Phase checkboxes in implementation.md §15 are ticked **only with a date**
  and evidence.

## 3. Phase gates and scope

- **Never write anything in `src/arb/execution/` or `src/arb/risk/`, and
  never wire an executor into `main.py`, until the Phase 3 GO/NO-GO gate is
  recorded as passed** in implementation.md §15. Phase 4 builds against
  **testnet only**.
- No skipping phases. No "we'll fix it live".
- **Never lower thresholds, loosen guards, or add leverage to manufacture
  trades or returns.** A negative shadow verdict is a valid, valuable result.
  Report it honestly. Judge results by **percentage**, never dollars.
- Detection always watches both strategies. `strategy.execute` only governs
  what a future executor may act on.

## 4. Code rules

- **Decimal for all money math. No floats.** Floats are converted at the
  WebSocket boundary (`Book.from_ccxt` uses `Decimal(str(x))`).
  `tests/unit/test_money_discipline.py` AST-bans float literals and `float()`
  in `engine/depth.py`, `fees.py`, `triangular.py`, `cross.py`. Any new
  money-path file must be added to that list.
  (`engine/thresholds.py` uses float statistics by design and converts to
  Decimal at its boundary. Keep it that way.)
- **Layering is one-directional:** `feeds → engine → execution`. Feeds never
  import engine; engine never imports execution. Scanners emit `Opportunity`
  objects only.
- **Shadow mode is structural:** it is the *absence* of an execution wire in
  `main.py`, not a flag. Don't add mode flags that could be "left on".
- **Single writer:** only the bot writes trading tables. The dashboard and
  analytics are read-only. The dashboard pool is opened with
  `default_transaction_read_only=on` and must stay that way. The dashboard's
  only permitted write (Phase 4+) is INSERT into `commands`.
- **The bot is never interactive.** No prompts or `input()` in any bot code
  path. launchd restarts it unattended. Interactivity belongs in the setup
  wizard or dashboard.
- **DB writes must never block the feed loop.** Keep writes queue-decoupled
  (`OpportunityWriter`).
- **Honest UI:** no dashboard buttons or controls that don't actually work
  yet (e.g. no Control tab until the bot polls `commands`).
- Above-threshold opportunities are **never throttled** in logging.
- Keep CPU-heavy analytics **out of the trading event loop** (separate
  process).
- Every asyncio task needs exception handling that logs or alerts. Silent
  task death is a bug.
- Bybit spot WS depth must be one of `{1, 50, 200, 1000}`. Use
  `feeds/stream.request_limit()`.

## 5. Secrets and sensitive information — absolute rules

- **Never ask for, accept, read aloud, log, or write real API keys or
  secrets.** The owner types them into `.env` by hand. Code only *reads*
  them from the environment.
- **Never commit `.env`** (or `*.local.*`). Never put secrets in docs, commit
  messages, logs, test fixtures, or chat output.
- Exchange API keys: **read + trade scopes only; withdrawal permission
  NEVER**, with no exceptions. The bot never withdraws funds.
- Keep personal details out of committed docs: no names, emails, machine
  username or hostname, account IDs, or remote URLs. Write paths as `~/arb`.
- **`ARB_ENV=live` must keep requiring `--i-mean-it`.** Never weaken that
  guard or any other safety check.
- AI tools must **never place real trades or move funds** on the owner's
  behalf, and must not give personalized investment advice.

## 6. Environment and operations rules

- **The repo must stay at `~/arb`.** Never move it under `~/Desktop`,
  `~/Documents`, or `~/Downloads`. macOS TCC blocks launchd agents there
  (symptom: exit 78 `EX_CONFIG`, empty log). If it ever moves, rebuild
  `.venv` and rerun `scripts/launchd.sh install`.
- **Always use `.venv/bin/python`** for Python commands. Never rely on system
  Python, except `scripts/verify_venues.py`, which is stdlib-only by design.
- **Postgres is on host port 5433** (5432 belongs to a separate local
  Postgres). Never "fix" this back to 5432.
- **Never remove the pinned volume name** (`autonomousarbitrage_pgdata`) in
  `docker-compose.yml`. **Never run `docker compose down -v`,
  `docker volume rm/prune`, or Docker Desktop reset/cleanup** without the
  owner's explicit approval **and** a `pg_dump` backup first. The shadow
  dataset was lost once already (2026-07 → 2026-12).
- **Never touch other projects' Docker containers or volumes** on this
  machine.
- **Never run `python -m arb.main` by hand while the launchd service is
  installed**: that creates two bots and pollutes the study.
- The bot is launched via `scripts/run_bot.sh` (bash → exec venv python), not
  by pointing launchd at the interpreter symlink.
- `scripts/launchd.sh` manages only the bot + caffeinate. Docker and Postgres
  are always separate steps. **Start bottom-up** (Docker → Postgres → bot →
  dashboard), **stop top-down**.
- Stop the dashboard with **`q`**, not `kill`. Killing it leaves the
  terminal in mouse-tracking mode.
- **Never prune `opportunities` during or before analyzing a shadow study.**
  Below-threshold rows are the replay dataset. `fills/orders/intents/reports`
  are never pruned.
- Don't add `sudo` steps or system-setting changes without explaining
  exactly what they do and getting the owner's OK.

## 7. Verification

- **Verify, don't assume.** Confirm the bot works by **fresh rows in the DB**
  (last 30 s), not by process status, which can show "running" during a
  crash loop.
- Before claiming a fix works, demonstrate it live (e.g. `kill -9` recovery,
  a refused read-only write, the actual query output).
- When something fails, read the real current log/state first. Check
  timestamps, since stale tracebacks mislead.

## 8. Tests and commits

- Run `.venv/bin/python -m pytest -q` before every commit. All tests must pass
  (45 as of 2026-12-03).
- New pure logic gets unit tests. Engine changes must keep the replay
  invariants (net = gross − fees, fees > 0, slippage ≥ 0).
- Established workflow: commit to `main` and push after each completed,
  tested chunk, with a descriptive message. Docs updates ride in the same
  commit as the change they describe.

## 9. Communicating results

- Be honest and plain, without hype. Say "no edge demonstrated" when that's
  the truth.
- Explain dashboard and log numbers in context (e.g. negative lag = clock
  skew, not network).
- Keep the owner's realistic expectations in view: 1–5%/month is a *good*
  outcome; at $100 the pilot buys validation, not income.
