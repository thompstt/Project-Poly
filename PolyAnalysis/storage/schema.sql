-- Database schema for PolyAnalysis
-- Stores market snapshots, market metadata, and collection run information

-- Market metadata table
CREATE TABLE IF NOT EXISTS markets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    market_id TEXT NOT NULL UNIQUE,
    condition_id TEXT NOT NULL,
    title TEXT NOT NULL,
    market_duration INTEGER NOT NULL DEFAULT 900,  -- 300 (5m) or 900 (15m)
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Collection run tracking
CREATE TABLE IF NOT EXISTS collection_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TIMESTAMP NOT NULL,
    completed_at TIMESTAMP,
    markets_collected INTEGER DEFAULT 0,
    errors TEXT
);

-- Market snapshots table (main data storage)
CREATE TABLE IF NOT EXISTS market_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TIMESTAMP NOT NULL,
    market_id TEXT NOT NULL,
    condition_id TEXT NOT NULL,

    -- Price data
    yes_price REAL,
    no_price REAL,
    bid_price REAL,
    ask_price REAL,
    spread REAL,

    -- Volume and liquidity
    volume REAL,
    liquidity REAL,

    -- Strike price (for binary options)
    strike_price REAL,

    -- BTC reference data
    btc_price REAL,
    btc_price_source TEXT,
    btc_report_ts INTEGER,

    -- Event timing
    event_start_ts INTEGER,
    end_time TEXT,
    market_duration INTEGER DEFAULT 900,  -- 300 (5m) or 900 (15m)

    -- CLOB token identifiers (for historical queries)
    yes_token_id TEXT,
    no_token_id TEXT,

    -- Price source attribution
    price_source TEXT,          -- 'clob' or 'gamma'

    -- Latency measurement (Phase 2)
    chainlink_received_at REAL,
    clob_response_at REAL,
    collection_loop_start REAL,
    collection_duration_ms REAL,

    -- Foreign key
    collection_run_id INTEGER,

    FOREIGN KEY (collection_run_id) REFERENCES collection_runs(id),
    FOREIGN KEY (market_id) REFERENCES markets(market_id)
);

-- Indexes for efficient querying

-- Index for querying by market and time
CREATE INDEX IF NOT EXISTS idx_snapshots_market_time
ON market_snapshots(market_id, timestamp);

-- Index for querying by condition and time
CREATE INDEX IF NOT EXISTS idx_snapshots_condition_time
ON market_snapshots(condition_id, timestamp);

-- Index for querying by timestamp only
CREATE INDEX IF NOT EXISTS idx_snapshots_timestamp
ON market_snapshots(timestamp);

-- Index for collection run queries
CREATE INDEX IF NOT EXISTS idx_snapshots_collection_run
ON market_snapshots(collection_run_id);

-- Index for market lookup
CREATE INDEX IF NOT EXISTS idx_markets_market_id
ON markets(market_id);

-- Order book depth snapshots
CREATE TABLE IF NOT EXISTS order_book_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id INTEGER NOT NULL,
    token_id TEXT NOT NULL,             -- which token's book (YES or NO)
    side TEXT NOT NULL,                  -- 'bid' or 'ask'
    level INTEGER NOT NULL,             -- 0 = best, 1 = second best, etc.
    price REAL NOT NULL,
    size REAL NOT NULL,
    book_hash TEXT,                      -- /book response hash, for dedup
    book_timestamp INTEGER,             -- exchange timestamp from /book (ms)
    FOREIGN KEY (snapshot_id) REFERENCES market_snapshots(id)
);

CREATE INDEX IF NOT EXISTS idx_book_snapshot_id
ON order_book_snapshots(snapshot_id);

-- Optimizes top-of-book queries in dashboard poller:
-- WHERE snapshot_id=? AND token_id=? AND side=? ORDER BY price ... LIMIT 5
CREATE INDEX IF NOT EXISTS idx_book_snapshot_token_side_price
ON order_book_snapshots(snapshot_id, token_id, side, price);

-- Index for collection runs time-range queries
CREATE INDEX IF NOT EXISTS idx_collection_runs_started_at
ON collection_runs(started_at);
