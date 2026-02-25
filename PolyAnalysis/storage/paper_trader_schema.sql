-- Paper trading schema (additive — safe to run on existing databases)

CREATE TABLE IF NOT EXISTS paper_positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- Position identity
    position_id TEXT NOT NULL UNIQUE,
    market_id TEXT NOT NULL,
    condition_id TEXT NOT NULL,
    market_duration INTEGER DEFAULT 900,  -- 300 (5m) or 900 (15m)

    -- Entry details
    entry_timestamp TIMESTAMP NOT NULL,
    entry_direction TEXT NOT NULL,           -- 'YES' or 'NO'
    entry_price REAL NOT NULL,
    entry_size TEXT NOT NULL,                -- 'FULL' or 'SMALL'
    entry_amount REAL NOT NULL,
    shares_held REAL NOT NULL,

    -- Exit details (NULL while open)
    exit_timestamp TIMESTAMP,
    exit_price REAL,
    exit_reason TEXT,                        -- 'RESOLUTION', 'SIGNAL_EXIT', 'SIGNAL_FLIP', 'MARKET_CLOSE'

    -- Outcome
    market_resolved_to TEXT,                 -- 'YES' or 'NO' (NULL until resolved)
    pnl REAL,
    pnl_percent REAL,
    outcome TEXT,                            -- 'WIN', 'LOSS', 'PENDING'

    -- v2: Execution tracking
    entry_spread REAL DEFAULT 0.0,
    execution_cost REAL DEFAULT 0.0,
    pending_exit BOOLEAN DEFAULT 0,
    pending_exit_reason TEXT,

    -- State
    status TEXT NOT NULL DEFAULT 'OPEN',     -- 'OPEN', 'CLOSED'

    FOREIGN KEY (market_id) REFERENCES markets(market_id)
);

CREATE INDEX IF NOT EXISTS idx_paper_positions_market ON paper_positions(market_id);
CREATE INDEX IF NOT EXISTS idx_paper_positions_status ON paper_positions(status);
CREATE INDEX IF NOT EXISTS idx_paper_positions_outcome ON paper_positions(outcome);

CREATE TABLE IF NOT EXISTS paper_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- Timing
    timestamp TIMESTAMP NOT NULL,
    market_id TEXT NOT NULL,
    market_duration INTEGER DEFAULT 900,  -- 300 (5m) or 900 (15m)
    time_remaining_pct REAL,

    -- Market state at decision
    btc_price REAL,
    strike_price REAL,
    yes_price REAL,
    no_price REAL,
    spread REAL,

    -- Stage 1: Probability estimation (EV-Kelly)
    p_model REAL,
    p_adjusted REAL,
    p_blended REAL,
    p_blended_raw REAL,
    blend_alpha REAL,
    momentum_logit REAL,
    t_eff_seconds REAL,
    vol_raw REAL,
    vol_scaled REAL,
    raw_action TEXT NOT NULL,

    -- Stage 2: Edge + Kelly
    edge_yes REAL,
    edge_no REAL,
    kelly_yes REAL,
    kelly_no REAL,
    size_tier TEXT,

    -- Pre-hysteresis (offline calibration)
    hypothetical_action TEXT,
    hypothetical_tier TEXT,

    -- Stage 3: Hysteresis
    hysteresis_prior_state TEXT NOT NULL,
    hysteresis_new_state TEXT NOT NULL,
    hysteresis_transition TEXT NOT NULL,
    hysteresis_in_hold BOOLEAN NOT NULL,
    hold_override_active BOOLEAN DEFAULT 0,
    hold_override_suppressed_action TEXT,

    -- Fee estimates (log-only, Phase 2)
    entry_fee_estimate REAL DEFAULT 0.0,
    exit_fee_estimate REAL DEFAULT 0.0,
    edge_yes_net REAL DEFAULT 0.0,
    edge_no_net REAL DEFAULT 0.0,
    fee_pct_of_edge REAL DEFAULT 0.0,  -- ratio, not percent (0.17 = 17%)

    -- Context
    btc_momentum REAL,
    ema_trend TEXT,
    volume_ratio REAL,
    vol_adjusted_distance REAL,

    -- Liquidity check
    liquidity_status TEXT,
    estimated_slippage REAL,
    execution_cost REAL DEFAULT 0.0,

    -- Final decision
    final_action TEXT NOT NULL,
    final_size TEXT,
    vetoed_by TEXT,

    -- Link to position (if trade executed)
    position_id TEXT,

    -- v3: Gap confirmation window
    confirmation_status TEXT,             -- "STARTED", "PENDING", "CONFIRMED", "CANCELLED", "FAILED", "FAILED_EDGE"

    -- v4: Kelly sizing + p_blended calibration
    kelly_bet_amount REAL,               -- dynamic bet amount when kelly_sizing_enabled

    -- Counterfactual (filled after market resolves)
    market_resolved_to TEXT,
    hypothetical_yes_pnl REAL,
    hypothetical_no_pnl REAL,
    veto_was_correct BOOLEAN,

    FOREIGN KEY (market_id) REFERENCES markets(market_id),
    FOREIGN KEY (position_id) REFERENCES paper_positions(position_id)
);

CREATE INDEX IF NOT EXISTS idx_paper_decisions_market ON paper_decisions(market_id);
CREATE INDEX IF NOT EXISTS idx_paper_decisions_timestamp ON paper_decisions(timestamp);
CREATE INDEX IF NOT EXISTS idx_paper_decisions_final_action ON paper_decisions(final_action);
CREATE INDEX IF NOT EXISTS idx_paper_decisions_vetoed_by ON paper_decisions(vetoed_by);

CREATE TABLE IF NOT EXISTS paper_parameters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    effective_from TIMESTAMP NOT NULL,
    effective_to TIMESTAMP,

    -- EV-Kelly engine
    kelly_fraction REAL NOT NULL,
    min_edge REAL NOT NULL,
    kelly_full_threshold REAL NOT NULL,
    kelly_small_threshold REAL NOT NULL,
    momentum_scale REAL NOT NULL,
    momentum_max_logit REAL NOT NULL,
    vol_scaling_factor REAL NOT NULL,
    t_floor_seconds REAL NOT NULL,
    blend_start_seconds REAL NOT NULL,
    blend_end_seconds REAL NOT NULL,

    -- Hysteresis
    hysteresis_entry_threshold REAL NOT NULL,
    hysteresis_exit_threshold REAL NOT NULL,
    hysteresis_flip_premium REAL NOT NULL,

    -- Position sizing
    full_position_size REAL NOT NULL,
    small_position_size REAL NOT NULL,

    -- Notes
    notes TEXT
);

CREATE TABLE IF NOT EXISTS paper_account (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    market_duration INTEGER NOT NULL DEFAULT 900,
    starting_balance REAL NOT NULL,
    current_balance REAL NOT NULL,
    total_trades INTEGER NOT NULL DEFAULT 0,
    winning_trades INTEGER NOT NULL DEFAULT 0,
    losing_trades INTEGER NOT NULL DEFAULT 0,
    total_pnl REAL NOT NULL DEFAULT 0.0,
    total_execution_costs REAL NOT NULL DEFAULT 0.0,
    max_drawdown REAL NOT NULL DEFAULT 0.0,
    peak_balance REAL NOT NULL,
    last_updated TIMESTAMP,
    UNIQUE(market_duration)
);

CREATE TABLE IF NOT EXISTS market_outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    market_id TEXT NOT NULL UNIQUE,
    condition_id TEXT NOT NULL,
    event_start_ts INTEGER NOT NULL,
    event_end_ts INTEGER NOT NULL,
    strike_price REAL,

    -- Resolution
    resolved_at TIMESTAMP,
    resolved_to TEXT,
    resolution_source TEXT,

    -- Chainlink comparison (mismatch tracking)
    chainlink_final_price REAL,
    chainlink_would_resolve TEXT,

    -- Resolution timing
    resolution_delay_seconds REAL,

    -- Trading relationship
    was_traded BOOLEAN NOT NULL DEFAULT 0,
    first_decision_action TEXT,
    first_decision_edge REAL,
    first_decision_p_blended REAL,

    -- Timestamps
    first_seen_at TIMESTAMP NOT NULL,
    last_seen_at TIMESTAMP,

    FOREIGN KEY (market_id) REFERENCES markets(market_id)
);

CREATE INDEX IF NOT EXISTS idx_market_outcomes_resolved
ON market_outcomes(resolved_to);

CREATE INDEX IF NOT EXISTS idx_market_outcomes_event_start
ON market_outcomes(event_start_ts DESC);
