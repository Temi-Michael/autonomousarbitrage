# Operations Runbook — running, watching, stopping the bot

> Third source-of-truth document. [implementation.md](implementation.md) is the
> WHY, [structure.md](structure.md) is the WHERE — **this file is the HOW to
> operate.** It captures the operational knowledge that took real discussion to
> learn (launchd model, log vocabulary, throttle rules) so it never has to be
> relearned. If day-to-day running ever surprises us, the lesson goes here.

---

## 1. The three processes (and why they never touch)

| Process | Command | Runs when | Talks to |
|---------|---------|-----------|----------|
| **Bot** | managed by launchd (see §2) | 24/7, background, **no terminal** | exchanges + Postgres (only writer) |
| **Dashboard** | `python -m arb.dashboard` | only while you're looking; `q` quits | Postgres read-only (+ `commands` inserts) |
| **Analytics** | `python -m arb.analytics.shadow_report` | on demand / daily | Postgres read-only |

They meet **only at the database** — never directly:

- The bot is deliberately **deaf**: zero interactive input, ever. A process that
  waits for a keypress can't be auto-restarted safely (it would hang at a prompt
  after a 3 a.m. crash). All human control goes around it, not into it.
- If the bot crashes and restarts while the dashboard is open, the dashboard
  doesn't flinch — it keeps reading the DB and simply shows a few seconds of no
  new rows. The reverse too: a dead dashboard is invisible to the bot. The thing
  that *watches* the money must never be able to take down the thing that
  *handles* the money.
- Control (Phase 4+) works by indirection: dashboard inserts a row into the
  `commands` table → bot polls it every few seconds → executes → marks it done.

## 2. Unattended running (launchd)

launchd is macOS's built-in service manager (the Mac equivalent of systemd).
Registering the bot with it buys three guarantees: **start at login, restart
within seconds of a crash, and no terminal needed.** Everything the bot would
have printed goes to `logs/bot.log` instead.

All management goes through one script:

```
scripts/launchd.sh install     # one-time: start bot now + at every login
scripts/launchd.sh status      # running? pid? last exit code? + last log lines
scripts/launchd.sh logs        # watch the log live (Ctrl-C stops watching, not the bot)
scripts/launchd.sh stop        # clean stop — STAYS stopped until start/next login
scripts/launchd.sh restart     # stop + start: how you apply settings.yaml edits
scripts/launchd.sh uninstall   # fully off, auto-start disabled, Mac may sleep again
```

**Restart semantics — the part worth memorizing:**

- **Crash (exit ≠ 0)** → launchd relaunches within ~10 s. Automatic, no human.
- **`stop` (clean exit 0)** → stays stopped. launchd only revives *failures*,
  so a deliberate stop is respected.
- **Reboot / login** → starts automatically.
- **Config**: every start reads `config/settings.yaml` + `.env` fresh from disk
  — a restart always comes back with exactly what's in the files. There is no
  in-memory-only configuration to lose.
- **Cost of any restart**: the few seconds of market data while it was down.
  Everything else already lives in Postgres.

**Boot-order details (already handled, recorded so nobody re-debugs them):**

- At login the bot can start before Docker has Postgres up. `store/db.py`
  retries the connection for ~60 s, then exits non-zero so launchd retries.
- `docker-compose.yml` has `restart: unless-stopped` — the Postgres container
  returns whenever Docker does. **Docker Desktop itself must be set to “Start
  at login”** (Docker Desktop → Settings → General).
- A second launchd job, `com.arb.caffeinate`, keeps the Mac awake while
  installed (D7 requires the machine not to sleep mid-study). Caveat: closing a
  laptop lid still sleeps the machine — leave the lid open, on power.
- **The repo must NOT live under `~/Desktop`, `~/Documents`, or `~/Downloads`**
  (learned the hard way 2026-07-06, cost a debugging session): macOS TCC privacy
  protection silently denies launchd agents access to those folders. Symptom:
  `last exit code = 78: EX_CONFIG`, "spawn scheduled" forever, and a log that
  never updates — while the exact same command works by hand in a terminal
  (Terminal.app has its own TCC grant; background agents don't). It can even
  work at first and break after a reboot re-arms enforcement. That's why the
  repo lives at `~/arb` (home root — unprotected). If it ever moves again:
  stay out of TCC-protected folders, rebuild `.venv` at the new path (venvs
  bake in absolute paths), and `scripts/launchd.sh install` regenerates the
  plists with the new location.
- **Two more move lessons (2026-07-06, found the hard way):** (a) the old
  Postgres *container* dies permanently after a repo move — it has the old
  schema.sql path baked in. Harmless: `docker rm arb-postgres` then
  `docker compose up -d`; data lives in the volume, not the container. (b)
  Docker names volumes after the project FOLDER, so compose from a new folder
  silently creates a fresh EMPTY volume and the data seems gone. That's why
  docker-compose.yml pins `name: autonomousarbitrage_pgdata` — never remove
  that pin without migrating the data first.
- If `docker ps` returns `500 Internal Server Error`, Docker Desktop's engine
  is wedged (usually from being quit mid-startup): fully quit Docker Desktop,
  wait ~10 s, `open -a Docker`, wait for the engine, retry.
- **The data volume itself can vanish (found 2026-12-03):** sometime after
  2026-07-08 the `autonomousarbitrage_pgdata` volume and the container were
  deleted outside the repo, and the whole shadow dataset went with them. Docker
  Desktop's *Troubleshoot → Reset / Clean up data* and `docker volume prune`
  (which removes volumes of *stopped* containers) both do exactly this. **Before
  any Docker reset, cleanup, or prune, back up first** (Postgres must be running):
  `docker exec arb-postgres pg_dump -U arb arb > ~/arb-backup-$(date +%F).sql`
  (written outside the repo, never committed). Restore into a fresh container
  with `docker exec -i arb-postgres psql -U arb -d arb < ~/arb-backup-DATE.sql`.
  If the volume is already gone, `docker compose up -d` simply creates a new
  empty one with the pinned name and the schema auto-applies. Only the data is
  lost, never the code.
- The bot is launched via `scripts/run_bot.sh` (a `/bin/bash` wrapper that
  `exec`s the venv Python) rather than pointing launchd at the interpreter
  symlink directly — sturdier across reboots, and it timestamps every
  (re)start in the log.

**Emergency fallback that always works:** `kill <pid>` (pid from `status`).
`main.py` handles the signal cleanly (closes exchanges, flushes the writer);
in shadow mode a hard kill risks nothing anyway. launchd then restarts it.

## 3. Step-by-step: getting it running, from ANY state

The whole system is two moving parts, in dependency order:

```
1. Docker Desktop  →  Postgres container   (the memory)
2. launchd         →  the bot              (the worker)
```

The bot **heals itself whenever the database returns** — while Postgres is
gone it crash-loops harmlessly (each attempt retries the DB for ~60 s, exits,
launchd relaunches it ~10 s later), and the first attempt after Postgres is
back connects and resumes. You never restart the bot because of a database
problem; you only ever have to bring Docker back.

**Not sure what state anything is in? Run the universal sequence — every step
is a harmless no-op if that part is already running:**

```bash
open -a Docker                 # 1. start Docker Desktop (does nothing if running)
docker compose up -d           # 2. start Postgres (does nothing if up)
scripts/launchd.sh status      # 3. is the bot alive?
```

Then read step 3's output:

| Status says | Meaning | Do |
|-------------|---------|----|
| `state = running` + a recent `"status"` log line | healthy | nothing |
| `state = running`, `last exit code = 1` | it crashed while DB was away and launchd revived it — by design | nothing |
| installed but not running | you ran `stop` earlier | `scripts/launchd.sh start` |
| `not installed` | never installed / uninstalled | `scripts/launchd.sh install` |

**Or look up exactly what you did:**

| You did / your state | What to type |
|----------------------|--------------|
| Rebooted or logged in | Nothing — everything auto-starts (requires Docker Desktop → Settings → General → *Start when you sign in*) |
| Quit Docker Desktop and/or stopped the container | `open -a Docker` then `docker compose up -d` — the bot fixes itself within ~a minute |
| Ran `scripts/launchd.sh stop` | `scripts/launchd.sh start` |
| Ran `scripts/launchd.sh uninstall` | `scripts/launchd.sh install` |
| Edited `config/settings.yaml` or `.env` | `scripts/launchd.sh restart` |
| Fresh machine / fresh `git clone` | README quick start (venv, `pip install`, `cp .env.example .env`) → `docker compose up -d` → `scripts/launchd.sh install` |

After any of these, `scripts/launchd.sh status` is the confirmation; a fresh
`"starting"` line followed a minute later by a `"status"` line means all is well.

## 4. Watching it: the log

```
tail -f logs/bot.log        # or: scripts/launchd.sh logs
```

The terminal/log **never shows opportunities** — those go straight to Postgres
(see §6). The log carries only rare events (startup, reconnects, errors) plus
**one status line per 60 seconds**. Annotated real example:

```json
{"event": "status",
 "feeds": {
   "binance": {"updates": 3612,            ← book updates received (lifetime)
               "reconnects": 0,            ← WebSocket re-establishments
               "guard_rejects": {},        ← broken books thrown away, by reason
               "silent_for_ms": 42,        ← time since last update from this venue
               "lag_ms": {"p50": 6, "p95": 14, "p99": 19}},   ← see §5
   "bybit":   {...}},
 "written": 646,                           ← opportunity rows inserted to DB
 "dropped": 0}                             ← rows lost (queue overflow / DB down)
```

Its job: answer *"alive? data clean? anything degrading?"* in one glance.
Growth is a few MB/day — truncate `logs/bot.log` whenever you like; the bot
reopens nothing (launchd holds the file) so do it between restarts, or just
let it grow for the study and delete after.

## 5. Vocabulary — what the numbers mean

**Latency / lag** — time between the exchange stamping a book update and our
code receiving it. You are always looking slightly into the past; the question
is how far.

**Percentiles (p50 / p95 / p99)** — sort the recent lag samples:

- **p50 (median)**: half were faster. Your *typical* experience. Measured: 6 ms.
- **p95**: only the worst 1-in-20 exceed this. Measured: 14 ms.
- **p99**: the worst 1-in-100. Measured: 19 ms.

Why not an average? Averages hide disasters: a feed that's 5 ms usually but
freezes 3 s once a minute *averages* fine — p99 would scream 3000 ms. In
trading, the rare bad moments are what kill you (an order fired on frozen
prices), so we watch the tail. Reading rule: **p50 = normal speed, p99 = how
bad the bad moments get, the gap between them = consistency.** 6→19 ms is
tight and healthy.

**Negative lag** (Bybit shows ~-34 ms) — the venue's server clock is slightly
ahead of ours. Benign; it offsets all its percentiles equally and doesn't
affect trading logic.

**Staleness vs lag** — lag is measured at *arrival*; staleness is the book's
age when the *scanner* wants to use it. Books older than `staleness_ms`
(1500 ms) are refused at read time — an opportunity is never computed on old
prices.

**Reconnect** — the WebSocket dropped and was re-established. A few per day is
normal internet weather; a burst means the exchange or your connection is
having problems. While down, that venue's books go stale and are automatically
excluded from scanning — no bad data enters, only coverage pauses.

**Backoff** — after a failed reconnect, wait longer before each retry
(1 s, 2 s, 4 s…) instead of hammering the exchange, which can get you
rate-banned.

**Guard reject** — a book update discarded as nonsense: `crossed_book`
(bid > ask, impossible), `absurd_spread` (> 5 %, broken data), `empty_side`.
Counts data *quality*, where lag counts data *speed*. The previous good book
survives a reject.

**written / dropped** — DB writer counters. `dropped > 0` means rows arrived
faster than Postgres could take them (queue overflow) or the DB was down.
Losing shadow samples beats stalling the feed loop — but investigate.

### Normal vs. worrying, at a glance

| Field | Normal | Investigate |
|-------|--------|-------------|
| `reconnects` | a few per day | climbing every status line |
| `guard_rejects` | occasional | steadily growing on one venue |
| `silent_for_ms` | < a few thousand | tens of seconds while "running" |
| `lag_ms.p99` | tens of ms | hundreds of ms sustained |
| `dropped` | 0 | anything persistent > 0 |

## 6. How opportunity logging actually works (it is NOT "every 60 s")

Two different clocks, easily confused:

- The **60-second line** (§4) is a *status summary*. It contains no opportunities.
- **Opportunity logging is continuous and event-driven.** Every book update
  (up to ~70/s measured) triggers a rescan; every result passes through the
  throttle in `store/repo.OpportunityWriter`, which decides write-or-skip:

1. **Above threshold?** → always write. A real opportunity is never lost.
2. **Edge moved ≥ 0.02 % (a band) since this path's last written row?** → write.
   Captures the shape of movement.
3. **Neither, but ≥ 1 s since this path's last row?** → write one heartbeat row,
   so charts have no gaps.
4. **Otherwise** → skip; the market didn't meaningfully move.

Measured effect: ~6,000 scans in 90 s became ~1,277 rows — unlimited detection,
throttled recording, ~820 K rows/day ≈ 10–12 GB per 4-week study (fine locally;
`logging.heartbeat_sec` is the lever if disk matters — implementation.md §11.3).

## 7. Which stop do I want? (decision table)

| Situation | Do this |
|-----------|---------|
| Changed `settings.yaml` / `.env` | `scripts/launchd.sh restart` |
| Pause briefly (maintenance, curiosity) | `stop`, later `start` |
| Turn it off properly | `uninstall` |
| Frozen / acting strange | `kill <pid>` — clean handler, launchd revives it |
| Postgres down | nothing — bot logs `dropped`, reconnects when DB returns; restart it if you want a clean slate |

## 8. The shadow report — running the analysis yourself

The report answers, from recorded data only: *"would this have made money, and
at which minimum-edge setting?"* It is pure arithmetic over the `opportunities`
table — it places no orders, touches no keys, and can't disturb the bot (§11.2).

### From any state, step by step

The report needs exactly one thing running: **Postgres**. The bot itself is
irrelevant (running, stopped, crashed — the report only reads what's already
recorded).

```bash
cd ~/arb   # 1. be in the repo
open -a Docker                               # 2. no-op if already running
docker compose up -d                         # 3. no-op if already up
source .venv/bin/activate                    # 4. or use .venv/bin/python directly
python -m arb.analytics.shadow_report        # 5. prints the report
```

If step 5 prints "No opportunity rows in the selected period" the database is
empty for that window — the bot hasn't been collecting; see §3 to start it.

### Useful variants

```bash
python -m arb.analytics.shadow_report --days 7            # last week only
python -m arb.analytics.shadow_report --out report.md     # also save to a file
python -m arb.analytics.shadow_report --store             # also archive into the reports table
python -m arb.analytics.shadow_report --grid 0.10,0.15,0.20   # custom threshold sweep
python -m arb.analytics.shadow_report --latency-ms 500    # what-if: faster order latency
```

### How to read each section

1. **Period / uptime / gaps** — trust check before anything else. Low uptime or
   big gaps mean the conclusions rest on thin data; §3 explains recovering the
   collector. Gaps cost data, never money (shadow mode holds no positions).
2. **Edge distribution per path** — how close each path gets to profitable.
   `best` creeping toward 0 = the interesting column. `rows>0` counts moments
   that were gross-profitable before the threshold logic.
3. **Best edge by hour (UTC)** — session patterns (§11.1); tells us *when*
   opportunities appear. Nigeria is UTC+1.
4. **Threshold replay** — the referendum table (§13.5). Each line: "had
   `min_net_edge_pct` been X, we'd have taken N trades netting $Y." Rules that
   keep it honest: one trade per *episode* (a persisting edge never counts
   twice), episodes that died faster than our order latency don't count
   (`died too fast` column), the bar rises with each row's recorded
   volatility term, and P&L uses the entry moment's edge and depth-adjusted size.
5. **Verdict** — recommends the profit-maximizing threshold, or says plainly
   that no setting would have been profitable. The Phase 3 GO/NO-GO gate (§15)
   is decided by this line after 2–4 weeks — never on hope.

Cadence during the study: glance weekly; decide at the end. Day-to-day negative
verdicts are expected — calm markets rarely out-price 0.2–0.3% of fees.

## 9. The dashboard — watching live

A full-screen terminal app (like `htop`): tables that update in place,
keyboard-driven, opened only when *you* want to look. Closing it (or it
crashing) cannot affect the bot — its database connection is **server-enforced
read-only** (Postgres itself refuses any write it could ever attempt), and it
never holds exchange credentials.

### From any state, step by step

Needs Postgres up. The bot is optional — with the bot down you'll see the
Health tab say BOT SILENT and Live say "no rows", which is itself useful.

```bash
cd ~/arb    # 1. be in the repo
open -a Docker && docker compose up -d        # 2. both no-ops if already running
.venv/bin/python -m arb.dashboard             # 3. takes over the terminal
```

**Keys:** `1` / `2` / `3` switch tabs · `r` refresh now · `q` quit.
Quitting only closes your window — the bot doesn't notice.

### The three tabs

1. **Live edges** (refreshes every 2 s) — freshest scan per path. Columns to
   care about: **net edge** (colour: red = far, yellow = within 0.05% of
   break-even, green = profitable), **bar** (the §13.4 firing line: configured
   min edge + the live volatility term), **distance** (net edge − bar; the
   number that must reach zero for a trade to fire). `age` should sit at 0–2 s
   — anything old means stale feeds.
2. **Opportunities (24 h)** (every 30 s) — per-path shape of the last day
   (best/worst/row counts) plus the latest 20 above-threshold moments. That
   list is complete, never sampled — above-bar rows are always written (§11.3).
3. **Health** (every 5 s) — the §4 status-line numbers as a table: BOT
   ALIVE/SILENT (heartbeat age; silent > 90 s = bot down), per-venue updates /
   reconnects / guard rejects / lag percentiles, DB write rate, and a tail of
   warning/error events.

If any tab shows "DB unreachable — retrying", Postgres is down (§3); the
dashboard keeps retrying by itself and recovers when the database returns.

## 10. Full stop and full restart (everything off, then everything on)

Four layers stack in dependency order. **Docker Desktop → Postgres → bot →
dashboard.** Each layer needs the one below it, so the rule is simple:

- **To STOP everything:** go top-down (dashboard first, Docker last) — never
  yank the database out from under something still reading it.
- **To START everything:** go bottom-up (Docker first, dashboard last) — each
  layer waits for its foundation.

Nothing here can lose data: the recorded opportunities live in the `pgdata`
Docker volume on disk, which survives stopping the container, quitting Docker,
and rebooting. The only thing a full stop costs is the market data during the
minutes you're off — shadow mode holds no positions (§14.1).

### Stop everything (top-down)

```bash
cd ~/arb

# 1. Dashboard — just press q in its window, or if it's elsewhere:
pkill -f arb.dashboard

# 2. Bot — 'uninstall' is the true off switch: stops the bot AND the caffeinate
#    sleep-guard AND disables auto-start-at-login. (Use 'stop' instead only if
#    you want it to auto-return at next login — see §7.)
scripts/launchd.sh uninstall

# 3. Postgres container (data volume is preserved)
docker compose stop

# 4. Docker Desktop app itself
osascript -e 'quit app "Docker"'
```

`uninstall` (not `stop`) is the honest "everything off": it also stops
`caffeinate`, so the Mac can sleep again and stops draining battery — the right
choice when you're deliberately shutting down (recall the CPU/battery cost is
live-only; off means zero cost). Trade-off: restart is `install`, not `start`.

### Start everything (bottom-up)

```bash
cd ~/arb   # always be in the repo first

open -a Docker                 # 1. Docker Desktop — wait until its whale icon settles
docker compose up -d           # 2. Postgres (recreates/starts the container)
scripts/launchd.sh install     # 3. bot — reinstalls the service, starts it + caffeinate + auto-start
scripts/launchd.sh status      # 4. confirm: 'state = running', then a "status" line within a minute
```

Then, **only if you want to watch** (optional — the bot runs without it):

```bash
.venv/bin/python -m arb.dashboard   # 5. the live view; q to quit, doesn't affect the bot
```

### Which environment for which step (the venv question)

| Step | Needs the venv? | Why |
|------|-----------------|-----|
| `open -a Docker`, `docker compose …`, `osascript` | **No** | not Python at all |
| `scripts/launchd.sh …`, `pkill` | **No** | the script points launchd straight at `.venv/bin/python` for you |
| `python -m arb.dashboard` / `arb.analytics.…` **run by hand** | **Yes** | either `source .venv/bin/activate` first, or spell it out as `.venv/bin/python -m …` |

Rule of thumb: **you only need the venv when *you* type `python`.** The service
and the Docker commands never need it. When in doubt, use the explicit
`.venv/bin/python` form and the question disappears.

### If you'd rather not fully uninstall

`uninstall`/`install` is the cleanest full off/on and lets the Mac sleep. If you
only want a pause and plan to be back soon on the same login session, `scripts/
launchd.sh stop` then later `start` is lighter (keeps the service registered) —
but it leaves the sleep-guard behavior and auto-start in place. Both are correct;
pick by whether you want the machine to truly rest (uninstall) or just idle the
bot briefly (stop). Full matrix in §7.

---

**Last updated:** 2026-07-03 (created at Phase 3 start; §3 any-state recovery,
§8 shadow report, §9 dashboard, §10 full stop/restart added the same day).
