-- Schema — all tables, single source in structure.md "Database tables".
-- All money/quantity columns are NUMERIC: Decimal end-to-end, floats never
-- touch money (implementation.md §16, structure.md rule 4).
-- Single writer: only the bot process writes trading tables; the dashboard's
-- sole write is INSERT into commands (structure.md rule 2).

-- Every detection, above AND below threshold — the shadow-mode dataset (§13.5).
CREATE TABLE IF NOT EXISTS opportunities (
    id              BIGSERIAL PRIMARY KEY,
    ts              TIMESTAMPTZ NOT NULL DEFAULT now(),
    strategy        TEXT        NOT NULL CHECK (strategy IN ('triangular', 'cross')),
    venue           TEXT        NOT NULL,        -- triangular: the one venue; cross: buy venue
    venue_sell      TEXT,                        -- cross only: sell venue
    path            TEXT        NOT NULL,        -- 'USDT>BTC>ETH>USDT' or 'BTC/USDT'
    gross_edge_pct  NUMERIC     NOT NULL,
    fees_pct        NUMERIC     NOT NULL,        -- 3-leg or 2-leg total (§7)
    est_slippage_pct NUMERIC    NOT NULL,        -- from VWAP depth walk (§13.2)
    net_edge_pct    NUMERIC     NOT NULL,
    size_usd        NUMERIC     NOT NULL,        -- executable size at this edge
    above_threshold BOOLEAN     NOT NULL,
    book_age_ms     INTEGER,
    detail          JSONB       NOT NULL DEFAULT '{}'::jsonb  -- per-leg prices/depth snapshot
);
CREATE INDEX IF NOT EXISTS opportunities_ts_idx ON opportunities (ts);
CREATE INDEX IF NOT EXISTS opportunities_strategy_ts_idx ON opportunities (strategy, ts);

-- Write-ahead intent journal: committed BEFORE any order is sent (§14.1).
-- Crash recovery reads non-terminal intents and resolves them against the
-- exchange by clientOrderId.
CREATE TABLE IF NOT EXISTS intents (
    id              BIGSERIAL PRIMARY KEY,
    created         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated         TIMESTAMPTZ NOT NULL DEFAULT now(),
    opportunity_id  BIGINT REFERENCES opportunities (id),
    strategy        TEXT        NOT NULL CHECK (strategy IN ('triangular', 'cross')),
    plan            JSONB       NOT NULL,        -- legs, sizes, planned prices (§12.3 CyclePlan)
    status          TEXT        NOT NULL DEFAULT 'planned'
                    CHECK (status IN ('planned', 'executing', 'done', 'failed', 'unwinding', 'unwound'))
);
CREATE INDEX IF NOT EXISTS intents_status_idx ON intents (status) WHERE status NOT IN ('done', 'failed', 'unwound');

-- Per-leg exchange orders.
CREATE TABLE IF NOT EXISTS orders (
    id                BIGSERIAL PRIMARY KEY,
    created           TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated           TIMESTAMPTZ NOT NULL DEFAULT now(),
    intent_id         BIGINT      NOT NULL REFERENCES intents (id),
    leg               SMALLINT    NOT NULL,      -- 1..3
    client_order_id   TEXT        NOT NULL UNIQUE,  -- idempotency key (§6.3)
    exchange_order_id TEXT,
    venue             TEXT        NOT NULL,
    symbol            TEXT        NOT NULL,
    side              TEXT        NOT NULL CHECK (side IN ('buy', 'sell')),
    type              TEXT        NOT NULL,      -- e.g. 'limit_ioc'
    price             NUMERIC,
    amount            NUMERIC     NOT NULL,
    status            TEXT        NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending', 'sent', 'open', 'filled', 'partial', 'canceled', 'rejected', 'unknown'))
);
CREATE INDEX IF NOT EXISTS orders_intent_idx ON orders (intent_id);

-- Executions. fee_currency matters: fees taken in-kind shrink the asset the
-- next leg spends (§12.3 edge-case table).
CREATE TABLE IF NOT EXISTS fills (
    id           BIGSERIAL PRIMARY KEY,
    ts           TIMESTAMPTZ NOT NULL DEFAULT now(),
    order_id     BIGINT      NOT NULL REFERENCES orders (id),
    price        NUMERIC     NOT NULL,
    amount       NUMERIC     NOT NULL,
    fee          NUMERIC     NOT NULL,
    fee_currency TEXT        NOT NULL
);
CREATE INDEX IF NOT EXISTS fills_order_idx ON fills (order_id);

-- Periodic per-venue per-asset snapshots; feeds reconciliation + drift tracking.
CREATE TABLE IF NOT EXISTS balances (
    id     BIGSERIAL PRIMARY KEY,
    ts     TIMESTAMPTZ NOT NULL DEFAULT now(),
    venue  TEXT        NOT NULL,
    asset  TEXT        NOT NULL,
    free   NUMERIC     NOT NULL,
    locked NUMERIC     NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS balances_venue_asset_ts_idx ON balances (venue, asset, ts);

-- Ops audit trail: reconnects, gaps, breaker trips, halts, errors (§14).
CREATE TABLE IF NOT EXISTS events (
    id      BIGSERIAL PRIMARY KEY,
    ts      TIMESTAMPTZ NOT NULL DEFAULT now(),
    level   TEXT        NOT NULL CHECK (level IN ('info', 'warning', 'error', 'critical')),
    kind    TEXT        NOT NULL,               -- 'ws_reconnect', 'seq_gap', 'breaker_trip', ...
    venue   TEXT,
    message TEXT        NOT NULL,
    detail  JSONB       NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS events_ts_idx ON events (ts);

-- Guarded control channel (§9.3): dashboard INSERTs, bot applies and marks done.
CREATE TABLE IF NOT EXISTS commands (
    id         BIGSERIAL PRIMARY KEY,
    created    TIMESTAMPTZ NOT NULL DEFAULT now(),
    command    TEXT        NOT NULL CHECK (command IN ('pause', 'resume', 'kill', 'set_strategy')),
    arg        TEXT,                            -- set_strategy: triangular|cross|both|shadow-only
    issued_by  TEXT        NOT NULL DEFAULT 'dashboard',
    applied_at TIMESTAMPTZ                      -- NULL = pending
);
CREATE INDEX IF NOT EXISTS commands_pending_idx ON commands (created) WHERE applied_at IS NULL;

-- Rendered daily/weekly/shadow reports — immutable, tax-grade record (§10).
CREATE TABLE IF NOT EXISTS reports (
    id           BIGSERIAL PRIMARY KEY,
    created      TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind         TEXT        NOT NULL CHECK (kind IN ('daily', 'weekly', 'shadow')),
    period_start TIMESTAMPTZ NOT NULL,
    period_end   TIMESTAMPTZ NOT NULL,
    markdown     TEXT        NOT NULL,
    metrics      JSONB       NOT NULL DEFAULT '{}'::jsonb
);
