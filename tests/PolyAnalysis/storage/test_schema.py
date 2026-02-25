"""Tests for database schema."""

import sqlite3
import tempfile
from pathlib import Path


# Resolve schema path relative to this test file
SCHEMA_PATH = Path(__file__).parent.parent.parent.parent / "PolyAnalysis" / "storage" / "schema.sql"


def test_schema_creates_tables():
    """Test that schema SQL creates all required tables."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        conn = sqlite3.connect(db_path)

        with open(SCHEMA_PATH) as f:
            conn.executescript(f.read())

        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {row[0] for row in cursor.fetchall()}

        assert "market_snapshots" in tables
        assert "markets" in tables
        assert "collection_runs" in tables

        conn.close()


def test_market_snapshots_columns():
    """Test that market_snapshots has correct columns."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        conn = sqlite3.connect(db_path)

        with open(SCHEMA_PATH) as f:
            conn.executescript(f.read())

        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(market_snapshots)")
        columns = {row[1] for row in cursor.fetchall()}

        required = {
            "id", "timestamp", "market_id", "condition_id",
            "yes_price", "no_price", "bid_price", "ask_price",
            "spread", "volume", "liquidity", "strike_price",
            "btc_price", "btc_price_source", "btc_report_ts"
        }

        assert required.issubset(columns)
        conn.close()


def test_column_types():
    """Test that columns have correct data types."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        conn = sqlite3.connect(db_path)

        with open(SCHEMA_PATH) as f:
            conn.executescript(f.read())

        cursor = conn.cursor()

        # Test market_snapshots column types
        cursor.execute("PRAGMA table_info(market_snapshots)")
        columns = {row[1]: row[2] for row in cursor.fetchall()}  # name: type

        # INTEGER types
        assert columns["id"] == "INTEGER"
        assert columns["collection_run_id"] == "INTEGER"

        # TEXT types
        assert columns["market_id"] == "TEXT"
        assert columns["condition_id"] == "TEXT"

        # REAL types
        assert columns["yes_price"] == "REAL"
        assert columns["no_price"] == "REAL"
        assert columns["volume"] == "REAL"
        assert columns["liquidity"] == "REAL"
        assert columns["btc_price"] == "REAL"

        # TIMESTAMP type
        assert columns["timestamp"] == "TIMESTAMP"

        # Test markets column types
        cursor.execute("PRAGMA table_info(markets)")
        market_columns = {row[1]: row[2] for row in cursor.fetchall()}

        assert market_columns["id"] == "INTEGER"
        assert market_columns["market_id"] == "TEXT"
        assert market_columns["condition_id"] == "TEXT"
        assert market_columns["title"] == "TEXT"
        assert market_columns["created_at"] == "TIMESTAMP"

        # Test collection_runs column types
        cursor.execute("PRAGMA table_info(collection_runs)")
        run_columns = {row[1]: row[2] for row in cursor.fetchall()}

        assert run_columns["id"] == "INTEGER"
        assert run_columns["started_at"] == "TIMESTAMP"
        assert run_columns["completed_at"] == "TIMESTAMP"
        assert run_columns["markets_collected"] == "INTEGER"
        assert run_columns["errors"] == "TEXT"

        conn.close()


def test_not_null_constraints():
    """Test that NOT NULL constraints are enforced."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        conn = sqlite3.connect(db_path)

        with open(SCHEMA_PATH) as f:
            conn.executescript(f.read())

        cursor = conn.cursor()

        # Test market_snapshots NOT NULL constraints
        cursor.execute("PRAGMA table_info(market_snapshots)")
        columns = {row[1]: row[3] for row in cursor.fetchall()}  # name: notnull

        assert columns["timestamp"] == 1  # NOT NULL
        assert columns["market_id"] == 1  # NOT NULL
        assert columns["condition_id"] == 1  # NOT NULL

        # Test markets NOT NULL constraints
        cursor.execute("PRAGMA table_info(markets)")
        market_columns = {row[1]: row[3] for row in cursor.fetchall()}

        assert market_columns["market_id"] == 1  # NOT NULL
        assert market_columns["condition_id"] == 1  # NOT NULL
        assert market_columns["title"] == 1  # NOT NULL

        # Test collection_runs NOT NULL constraints
        cursor.execute("PRAGMA table_info(collection_runs)")
        run_columns = {row[1]: row[3] for row in cursor.fetchall()}

        assert run_columns["started_at"] == 1  # NOT NULL

        conn.close()


def test_foreign_key_relationships():
    """Test that foreign key relationships are defined correctly."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        conn = sqlite3.connect(db_path)

        with open(SCHEMA_PATH) as f:
            conn.executescript(f.read())

        cursor = conn.cursor()

        # Get foreign keys for market_snapshots
        cursor.execute("PRAGMA foreign_key_list(market_snapshots)")
        foreign_keys = cursor.fetchall()

        # Should have 2 foreign keys
        assert len(foreign_keys) == 2

        # Foreign key structure: (id, seq, table, from, to, on_update, on_delete, match)
        fk_info = {(row[2], row[3], row[4]) for row in foreign_keys}  # (table, from, to)

        # Check collection_run_id -> collection_runs(id)
        assert ("collection_runs", "collection_run_id", "id") in fk_info

        # Check market_id -> markets(market_id)
        assert ("markets", "market_id", "market_id") in fk_info

        conn.close()
