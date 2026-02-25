"""Database connection layer for PolyAnalysis.

Provides async connection management and automatic schema initialization.
"""

import aiosqlite
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


class Database:
    """Async database connection manager with automatic schema initialization.

    Usage:
        async with Database("data.db") as db:
            await db.db.execute("INSERT INTO markets ...")
            await db.db.commit()
    """

    def __init__(self, path: str | Path):
        """Initialize Database connection manager.

        Args:
            path: Path to SQLite database file (created if doesn't exist)
        """
        self.path = Path(path) if isinstance(path, str) else path
        self.db: Optional[aiosqlite.Connection] = None
        self._last_book_hashes: dict = {}  # token_id -> last book hash

    async def __aenter__(self) -> "Database":
        """Open database connection and initialize schema.

        Returns:
            Self for use in async with statement
        """
        self.db = await aiosqlite.connect(self.path)

        # WAL mode allows concurrent readers + writer without blocking
        await self.db.execute("PRAGMA journal_mode = WAL")
        await self.db.execute("PRAGMA busy_timeout = 5000")
        # Enable foreign key constraints
        await self.db.execute("PRAGMA foreign_keys = ON")

        # Initialize schema if database is new
        await self._initialize_schema()

        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """Close database connection on context exit.

        Args:
            exc_type: Exception type if error occurred
            exc_val: Exception value if error occurred
            exc_tb: Exception traceback if error occurred
        """
        if self.db:
            await self.db.close()

    async def _initialize_schema(self) -> None:
        """Initialize database schema from schema.sql file.

        Reads schema.sql from the storage directory and executes it.
        Uses IF NOT EXISTS clauses, so safe to run on existing databases.
        """
        storage_dir = Path(__file__).parent

        schema_path = storage_dir / "schema.sql"
        with open(schema_path, "r") as f:
            schema_sql = f.read()
        await self.db.executescript(schema_sql)
        await self.db.commit()

        # Paper trader schema (additive, IF NOT EXISTS)
        paper_schema_path = storage_dir / "paper_trader_schema.sql"
        if paper_schema_path.exists():
            with open(paper_schema_path, "r") as f:
                paper_sql = f.read()
            await self.db.executescript(paper_sql)
            await self.db.commit()

        # Migration: add time columns if missing
        try:
            await self.db.execute("ALTER TABLE market_snapshots ADD COLUMN event_start_ts INTEGER")
        except Exception:
            pass  # Column already exists
        try:
            await self.db.execute("ALTER TABLE market_snapshots ADD COLUMN end_time TEXT")
        except Exception:
            pass  # Column already exists

        # Migration: add btc_report_ts if missing
        try:
            await self.db.execute("ALTER TABLE market_snapshots ADD COLUMN btc_report_ts INTEGER")
        except Exception:
            pass  # Column already exists

        # Migration: add backtesting columns if missing
        for col in ["yes_token_id TEXT", "no_token_id TEXT", "price_source TEXT"]:
            try:
                await self.db.execute(
                    f"ALTER TABLE market_snapshots ADD COLUMN {col}"
                )
            except Exception:
                pass  # Column already exists

        # Paper trader v2 migrations: add new columns to existing tables
        await self._migrate_paper_trader_v2()

        # Paper trader v4 migrations: p_blended_raw, kelly_bet_amount
        await self._migrate_paper_trader_v4()

    async def _migrate_paper_trader_v2(self) -> None:
        """Add v2 columns to paper trader tables (idempotent)."""
        # paper_positions: execution tracking
        v2_position_columns = [
            ("entry_spread", "REAL DEFAULT 0.0"),
            ("execution_cost", "REAL DEFAULT 0.0"),
            ("pending_exit", "BOOLEAN DEFAULT 0"),
            ("pending_exit_reason", "TEXT"),
        ]
        for col_name, col_def in v2_position_columns:
            try:
                await self.db.execute(f"ALTER TABLE paper_positions ADD COLUMN {col_name} {col_def}")
            except Exception:
                pass  # Column already exists

        # paper_account: execution cost tracking
        try:
            await self.db.execute("ALTER TABLE paper_account ADD COLUMN total_execution_costs REAL NOT NULL DEFAULT 0.0")
        except Exception:
            pass  # Column already exists

        # paper_decisions: vol scaling + hold-to-resolution columns
        v2_decision_columns = [
            ("vol_raw", "REAL DEFAULT 0.0"),
            ("vol_scaled", "REAL DEFAULT 0.0"),
            ("hold_override_active", "BOOLEAN DEFAULT 0"),
            ("hold_override_suppressed_action", "TEXT"),
        ]
        for col_name, col_def in v2_decision_columns:
            try:
                await self.db.execute(f"ALTER TABLE paper_decisions ADD COLUMN {col_name} {col_def}")
            except Exception:
                pass  # Column already exists

        # paper_decisions: fee estimate columns (Phase 2 measurement)
        fee_columns = [
            ("entry_fee_estimate", "REAL DEFAULT 0.0"),
            ("exit_fee_estimate", "REAL DEFAULT 0.0"),
            ("edge_yes_net", "REAL DEFAULT 0.0"),
            ("edge_no_net", "REAL DEFAULT 0.0"),
            ("fee_pct_of_edge", "REAL DEFAULT 0.0"),
        ]
        for col_name, col_def in fee_columns:
            try:
                await self.db.execute(f"ALTER TABLE paper_decisions ADD COLUMN {col_name} {col_def}")
            except Exception:
                pass  # Column already exists

        # paper_parameters: vol scaling factor
        try:
            await self.db.execute("ALTER TABLE paper_parameters ADD COLUMN vol_scaling_factor REAL NOT NULL DEFAULT 1.8")
        except Exception:
            pass  # Column already exists

        # market_snapshots: latency measurement columns (Phase 2)
        latency_columns = [
            ("chainlink_received_at", "REAL"),
            ("clob_response_at", "REAL"),
            ("collection_loop_start", "REAL"),
            ("collection_duration_ms", "REAL"),
        ]
        for col_name, col_def in latency_columns:
            try:
                await self.db.execute(f"ALTER TABLE market_snapshots ADD COLUMN {col_name} {col_def}")
            except Exception:
                pass  # Column already exists

        # Migration: market_duration column (5m/15m support)
        duration_migrations = [
            ("markets", "market_duration INTEGER NOT NULL DEFAULT 900"),
            ("market_snapshots", "market_duration INTEGER DEFAULT 900"),
            ("paper_positions", "market_duration INTEGER DEFAULT 900"),
            ("paper_decisions", "market_duration INTEGER DEFAULT 900"),
        ]
        for table, col_def in duration_migrations:
            try:
                await self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col_def}")
            except Exception:
                pass  # Column already exists

        # Migration: paper_account singleton → per-duration accounts
        await self._migrate_paper_account_per_duration()

        await self.db.commit()

    async def _migrate_paper_account_per_duration(self) -> None:
        """Migrate paper_account from singleton (CHECK id=1) to per-duration (UNIQUE market_duration).

        Idempotent — skips if market_duration column already exists.
        """
        cursor = await self.db.execute("PRAGMA table_info(paper_account)")
        columns = {row[1] for row in await cursor.fetchall()}
        if "market_duration" in columns:
            return  # Already migrated

        # Read existing singleton row (if any)
        cursor = await self.db.execute("SELECT * FROM paper_account WHERE id = 1")
        old_row = await cursor.fetchone()
        old_data = None
        if old_row:
            cols = [d[0] for d in cursor.description]
            old_data = dict(zip(cols, old_row))

        # Drop old table and recreate with new schema
        await self.db.execute("DROP TABLE IF EXISTS paper_account")
        await self.db.execute("""
            CREATE TABLE paper_account (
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
            )
        """)

        # Re-insert old data as the 900s (15m) account
        if old_data:
            await self.db.execute(
                """INSERT INTO paper_account (
                    market_duration, starting_balance, current_balance,
                    total_trades, winning_trades, losing_trades,
                    total_pnl, total_execution_costs,
                    max_drawdown, peak_balance, last_updated
                ) VALUES (900, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    old_data["starting_balance"],
                    old_data["current_balance"],
                    old_data["total_trades"],
                    old_data["winning_trades"],
                    old_data["losing_trades"],
                    old_data["total_pnl"],
                    old_data.get("total_execution_costs", 0.0),
                    old_data["max_drawdown"],
                    old_data["peak_balance"],
                    old_data.get("last_updated"),
                ),
            )

    async def _migrate_paper_trader_v4(self) -> None:
        """Add v4 columns: p_blended_raw, kelly_bet_amount (idempotent)."""
        v4_columns = [
            ("p_blended_raw", "REAL DEFAULT 0.0"),
            ("kelly_bet_amount", "REAL"),
        ]
        for col_name, col_def in v4_columns:
            try:
                await self.db.execute(
                    f"ALTER TABLE paper_decisions ADD COLUMN {col_name} {col_def}"
                )
            except Exception:
                pass  # Column already exists
        await self.db.commit()

    async def start_collection_run(self) -> int:
        """Start a new collection run.

        Returns:
            ID of the new collection run
        """
        cursor = await self.db.execute(
            "INSERT INTO collection_runs (started_at) VALUES (?)",
            (datetime.utcnow(),)
        )
        await self.db.commit()
        return cursor.lastrowid

    async def complete_collection_run(
        self,
        run_id: int,
        markets_collected: int,
        errors: Optional[str] = None
    ):
        """Mark a collection run as complete.

        Args:
            run_id: Collection run ID
            markets_collected: Number of markets collected
            errors: Optional JSON string of errors
        """
        await self.db.execute(
            """UPDATE collection_runs
               SET completed_at = ?, markets_collected = ?, errors = ?
               WHERE id = ?""",
            (datetime.utcnow(), markets_collected, errors, run_id)
        )
        await self.db.commit()

    async def ensure_market_exists(
        self,
        market_id: str,
        condition_id: str,
        title: str,
        market_duration: int = 900,
    ):
        """Ensure a market exists in the markets table.

        Args:
            market_id: Market ID
            condition_id: Condition ID
            title: Market title/question
            market_duration: Duration in seconds (300 or 900)
        """
        await self.db.execute(
            """INSERT OR IGNORE INTO markets (market_id, condition_id, title, market_duration)
               VALUES (?, ?, ?, ?)""",
            (market_id, condition_id, title, market_duration)
        )
        await self.db.commit()

    async def insert_snapshot(self, snapshot: dict, run_id: int) -> int:
        """Insert a market snapshot.

        Args:
            snapshot: Snapshot data dict
            run_id: Collection run ID

        Returns:
            Row ID of the inserted snapshot
        """
        cursor = await self.db.execute(
            """INSERT INTO market_snapshots (
                timestamp, collection_run_id, market_id, condition_id,
                yes_price, no_price, bid_price, ask_price, spread,
                volume, liquidity, strike_price,
                btc_price, btc_price_source, btc_report_ts,
                event_start_ts, end_time, market_duration,
                yes_token_id, no_token_id, price_source,
                chainlink_received_at, clob_response_at,
                collection_loop_start, collection_duration_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                snapshot.get("timestamp"),
                run_id,
                snapshot.get("market_id"),
                snapshot.get("condition_id"),
                snapshot.get("yes_price"),
                snapshot.get("no_price"),
                snapshot.get("bid_price"),
                snapshot.get("ask_price"),
                snapshot.get("spread"),
                snapshot.get("volume"),
                snapshot.get("liquidity"),
                snapshot.get("strike_price"),
                snapshot.get("btc_price"),
                snapshot.get("btc_price_source"),
                snapshot.get("btc_report_ts"),
                snapshot.get("event_start_ts"),
                snapshot.get("end_time"),
                snapshot.get("market_duration", 900),
                snapshot.get("yes_token_id"),
                snapshot.get("no_token_id"),
                snapshot.get("price_source"),
                snapshot.get("chainlink_received_at"),
                snapshot.get("clob_response_at"),
                snapshot.get("collection_loop_start"),
                snapshot.get("collection_duration_ms"),
            )
        )
        await self.db.commit()

        # Insert order book rows (with hash-based dedup)
        snapshot_id = cursor.lastrowid
        for book in snapshot.get("order_books", []):
            book_hash = book.get("hash")
            token_id = book.get("token_id", "")
            # Skip if book unchanged since last snapshot
            if book_hash and book_hash == self._last_book_hashes.get(token_id):
                continue
            for level_row in book.get("levels", []):
                await self.db.execute(
                    """INSERT INTO order_book_snapshots (
                        snapshot_id, token_id, side, level, price, size,
                        book_hash, book_timestamp
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        snapshot_id,
                        token_id,
                        level_row["side"],
                        level_row["level"],
                        level_row["price"],
                        level_row["size"],
                        book_hash,
                        book.get("timestamp"),
                    )
                )
            if book_hash:
                self._last_book_hashes[token_id] = book_hash
        await self.db.commit()
        return snapshot_id

    async def get_btc_price_at(self, timestamp: datetime) -> Optional[float]:
        """Get closest BTC price at or before the given timestamp."""
        cursor = await self.db.execute(
            """SELECT btc_price FROM market_snapshots
               WHERE timestamp <= ? AND btc_price IS NOT NULL
               ORDER BY timestamp DESC LIMIT 1""",
            (timestamp,)
        )
        row = await cursor.fetchone()
        return row[0] if row else None

    async def get_strike_for_market(self, market_id: str) -> Optional[float]:
        """Get previously recorded strike price for a market.

        Returns the first non-null strike price recorded for this market,
        so the strike is locked once set.
        """
        cursor = await self.db.execute(
            """SELECT strike_price FROM market_snapshots
               WHERE market_id = ? AND strike_price IS NOT NULL
               ORDER BY timestamp ASC LIMIT 1""",
            (market_id,)
        )
        row = await cursor.fetchone()
        return row[0] if row else None

    # -- Market Outcomes -------------------------------------------------------

    async def insert_market_outcome(
        self,
        market_id: str,
        condition_id: str,
        event_start_ts: int,
        event_end_ts: int,
        strike_price: float = None,
    ) -> None:
        """Insert a market outcome row on first observation. Idempotent."""
        await self.db.execute(
            """INSERT OR IGNORE INTO market_outcomes
               (market_id, condition_id, event_start_ts, event_end_ts,
                strike_price, first_seen_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (market_id, condition_id, event_start_ts, event_end_ts,
             strike_price, datetime.utcnow()),
        )
        await self.db.commit()

    async def update_market_outcome_strike(self, market_id: str, strike_price: float) -> None:
        """Set strike price on market_outcomes (once locked)."""
        await self.db.execute(
            "UPDATE market_outcomes SET strike_price = ? WHERE market_id = ? AND strike_price IS NULL",
            (strike_price, market_id),
        )
        await self.db.commit()

    async def update_market_outcome_decision(
        self,
        market_id: str,
        first_decision_action: str,
        first_decision_edge: float,
        first_decision_p_blended: float,
    ) -> None:
        """Record the engine's first non-WAIT decision for a market."""
        await self.db.execute(
            """UPDATE market_outcomes
               SET first_decision_action = ?,
                   first_decision_edge = ?,
                   first_decision_p_blended = ?
               WHERE market_id = ? AND first_decision_action IS NULL""",
            (first_decision_action, first_decision_edge,
             first_decision_p_blended, market_id),
        )
        await self.db.commit()

    async def update_market_outcome_traded(self, market_id: str) -> None:
        """Mark a market as traded (position was opened)."""
        await self.db.execute(
            "UPDATE market_outcomes SET was_traded = 1 WHERE market_id = ?",
            (market_id,),
        )
        await self.db.commit()

    async def update_market_outcome_resolution(
        self,
        market_id: str,
        resolved_to: str,
        resolution_source: str,
        resolution_delay_seconds: float,
        chainlink_final_price: float = None,
        chainlink_would_resolve: str = None,
    ) -> None:
        """Record resolution outcome for a market."""
        await self.db.execute(
            """UPDATE market_outcomes
               SET resolved_to = ?,
                   resolved_at = ?,
                   resolution_source = ?,
                   resolution_delay_seconds = ?,
                   chainlink_final_price = ?,
                   chainlink_would_resolve = ?
               WHERE market_id = ?""",
            (resolved_to, datetime.utcnow(), resolution_source,
             resolution_delay_seconds, chainlink_final_price,
             chainlink_would_resolve, market_id),
        )
        await self.db.commit()

    async def get_unresolved_markets(
        self,
        grace_seconds: float = 60.0,
    ) -> list:
        """Get all markets past grace period that haven't been resolved yet."""
        now_ts = datetime.now(timezone.utc).timestamp()
        cursor = await self.db.execute(
            """SELECT market_id, condition_id, event_start_ts, event_end_ts, strike_price
               FROM market_outcomes
               WHERE resolved_to IS NULL
                 AND event_end_ts + ? < ?""",
            (grace_seconds, now_ts),
        )
        rows = await cursor.fetchall()
        cols = [d[0] for d in cursor.description]
        return [dict(zip(cols, row)) for row in rows]
