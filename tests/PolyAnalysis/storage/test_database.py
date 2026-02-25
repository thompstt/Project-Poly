"""Tests for Database connection layer."""

import pytest
import tempfile
from pathlib import Path
from datetime import datetime

from PolyAnalysis.storage.database import Database


@pytest.mark.asyncio
async def test_database_context_manager():
    """Test Database can be used as async context manager."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"

        async with Database(db_path) as db:
            assert db is not None
            assert db.db is not None


@pytest.mark.asyncio
async def test_database_initializes_schema():
    """Test Database auto-initializes schema on first connection."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"

        async with Database(db_path) as db:
            # Check that tables were created
            async with db.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ) as cursor:
                tables = {row[0] for row in await cursor.fetchall()}

            assert "market_snapshots" in tables
            assert "markets" in tables
            assert "collection_runs" in tables


@pytest.mark.asyncio
async def test_database_connection_cleanup():
    """Test Database properly closes connection on exit."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"

        db = Database(db_path)
        async with db:
            conn = db.db
            assert conn is not None

        # After exiting context, connection should be closed
        # Attempting to use it should raise an error
        with pytest.raises(Exception):
            await conn.execute("SELECT 1")


@pytest.mark.asyncio
async def test_database_multiple_connections():
    """Test multiple Database instances can connect to same file."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"

        # First connection creates schema
        async with Database(db_path) as db1:
            await db1.db.execute(
                "INSERT INTO markets (market_id, condition_id, title) VALUES (?, ?, ?)",
                ("test_market", "test_condition", "Test Market")
            )
            await db1.db.commit()

        # Second connection can read the data
        async with Database(db_path) as db2:
            async with db2.db.execute(
                "SELECT market_id FROM markets WHERE market_id = ?",
                ("test_market",)
            ) as cursor:
                row = await cursor.fetchone()
                assert row is not None
                assert row[0] == "test_market"


@pytest.mark.asyncio
async def test_database_path_is_pathlib():
    """Test Database accepts pathlib.Path objects."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"

        async with Database(db_path) as db:
            assert db.path == db_path


@pytest.mark.asyncio
async def test_database_path_is_string():
    """Test Database accepts string paths."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "test.db")

        async with Database(db_path) as db:
            assert db.path == Path(db_path)


@pytest.mark.asyncio
async def test_start_collection_run():
    """Test starting a collection run."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"

        async with Database(db_path) as db:
            run_id = await db.start_collection_run()

            assert isinstance(run_id, int)
            assert run_id > 0

            # Verify row exists
            cursor = await db.db.execute(
                "SELECT started_at, completed_at FROM collection_runs WHERE id = ?",
                (run_id,)
            )
            row = await cursor.fetchone()

            assert row is not None
            assert row[0] is not None  # started_at
            assert row[1] is None      # completed_at


@pytest.mark.asyncio
async def test_complete_collection_run():
    """Test completing a collection run."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"

        async with Database(db_path) as db:
            run_id = await db.start_collection_run()
            await db.complete_collection_run(run_id, markets_collected=5)

            cursor = await db.db.execute(
                "SELECT completed_at, markets_collected FROM collection_runs WHERE id = ?",
                (run_id,)
            )
            row = await cursor.fetchone()

            assert row[0] is not None  # completed_at
            assert row[1] == 5         # markets_collected


@pytest.mark.asyncio
async def test_insert_snapshot():
    """Test inserting a market snapshot."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"

        async with Database(db_path) as db:
            run_id = await db.start_collection_run()

            # Insert market first (required by foreign key)
            await db.db.execute(
                "INSERT INTO markets (market_id, condition_id, title) VALUES (?, ?, ?)",
                ("123", "0xabc", "Test Market")
            )
            await db.db.commit()

            snapshot = {
                "timestamp": datetime.utcnow(),
                "market_id": "123",
                "condition_id": "0xabc",
                "yes_price": 0.55,
                "no_price": 0.45,
                "btc_price": 67000.0,
                "strike_price": 67500.0,
                "distance_to_strike": -500.0,
                "distance_to_strike_pct": -0.74,
            }

            await db.insert_snapshot(snapshot, run_id)

            # Verify insertion
            cursor = await db.db.execute(
                "SELECT market_id, yes_price, btc_price FROM market_snapshots"
            )
            row = await cursor.fetchone()

            assert row[0] == "123"
            assert row[1] == 0.55
            assert row[2] == 67000.0


@pytest.mark.asyncio
async def test_insert_snapshot_with_price_source():
    """Test snapshot stores btc_price_source."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"

        async with Database(db_path) as db:
            run_id = await db.start_collection_run()

            await db.db.execute(
                "INSERT INTO markets (market_id, condition_id, title) VALUES (?, ?, ?)",
                ("123", "0xabc", "Test Market")
            )
            await db.db.commit()

            snapshot = {
                "timestamp": datetime.utcnow(),
                "market_id": "123",
                "condition_id": "0xabc",
                "yes_price": 0.55,
                "no_price": 0.45,
                "btc_price": 67000.0,
                "btc_price_source": "chainlink_ds",
                "btc_report_ts": 1700000000,
                "strike_price": 67500.0,
            }

            await db.insert_snapshot(snapshot, run_id)

            cursor = await db.db.execute(
                "SELECT btc_price_source FROM market_snapshots WHERE market_id = ?",
                ("123",)
            )
            row = await cursor.fetchone()
            assert row[0] == "chainlink_ds"


@pytest.mark.asyncio
async def test_get_btc_price_at(tmp_path):
    """Returns closest BTC price at or before given timestamp."""
    async with Database(tmp_path / "test.db") as db:
        run_id = await db.start_collection_run()
        await db.ensure_market_exists("m1", "c1", "Test")

        from datetime import datetime
        ts = datetime(2026, 1, 28, 12, 0, 0)
        snapshot = {
            "timestamp": ts,
            "market_id": "m1",
            "condition_id": "c1",
            "yes_price": 0.5,
            "no_price": 0.5,
            "bid_price": None,
            "ask_price": None,
            "spread": None,
            "volume": None,
            "liquidity": None,
            "strike_price": None,
            "btc_price": 67500.0,
            "btc_price_source": "chainlink_ds",
            "btc_report_ts": 1700000000,
        }
        await db.insert_snapshot(snapshot, run_id)

        price = await db.get_btc_price_at(ts)
        assert price == 67500.0

        early = datetime(2026, 1, 28, 11, 0, 0)
        price = await db.get_btc_price_at(early)
        assert price is None


@pytest.mark.asyncio
async def test_insert_snapshot_event_time_columns(tmp_path):
    """Test event_start_ts and end_time are stored and retrieved."""
    async with Database(tmp_path / "test.db") as db:
        run_id = await db.start_collection_run()
        await db.ensure_market_exists("m1", "c1", "Test")

        snapshot = {
            "timestamp": datetime(2026, 1, 30, 12, 0, 0),
            "market_id": "m1",
            "condition_id": "c1",
            "yes_price": 0.6,
            "no_price": 0.4,
            "event_start_ts": 1738200000,
            "end_time": "2026-02-28T00:00:00Z",
        }
        await db.insert_snapshot(snapshot, run_id)

        cursor = await db.db.execute(
            "SELECT event_start_ts, end_time FROM market_snapshots WHERE market_id = ?",
            ("m1",)
        )
        row = await cursor.fetchone()
        assert row[0] == 1738200000
        assert row[1] == "2026-02-28T00:00:00Z"


@pytest.mark.asyncio
async def test_event_time_columns_nullable(tmp_path):
    """Test event_start_ts and end_time default to NULL when absent."""
    async with Database(tmp_path / "test.db") as db:
        run_id = await db.start_collection_run()
        await db.ensure_market_exists("m1", "c1", "Test")

        snapshot = {
            "timestamp": datetime(2026, 1, 30, 12, 0, 0),
            "market_id": "m1",
            "condition_id": "c1",
            "yes_price": 0.5,
            "no_price": 0.5,
        }
        await db.insert_snapshot(snapshot, run_id)

        cursor = await db.db.execute(
            "SELECT event_start_ts, end_time FROM market_snapshots WHERE market_id = ?",
            ("m1",)
        )
        row = await cursor.fetchone()
        assert row[0] is None
        assert row[1] is None