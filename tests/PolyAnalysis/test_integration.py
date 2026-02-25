"""Integration tests for PolyAnalysis."""

import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from PolyAnalysis.config import Config
from PolyAnalysis.storage.database import Database
from PolyAnalysis.collectors.polymarket import PolymarketCollector
from PolyAnalysis.scheduler import DataCollector


@pytest.mark.asyncio
async def test_full_collection_pipeline():
    """Test complete data collection pipeline with Up/Down markets."""
    with tempfile.TemporaryDirectory() as tmpdir:
        config = Config(db_path=Path(tmpdir) / "test.db")

        async with Database(config.db_path) as db:
            poly_collector = PolymarketCollector(config)

            fake_market = {
                "id": "mkt-1",
                "conditionId": "0xabc",
                "question": "BTC 15 Minute Up or Down?",
                "active": True,
                "outcomes": '["Up", "Down"]',
                "outcomePrices": '[0.55, 0.45]',
                "volume": "10000",
                "liquidity": "5000",
                "endDate": "2026-01-28T12:15:00Z",
                "bestBid": 0.54,
                "bestAsk": 0.56,
                "slug": "btc-updown-15m-1738065600",
            }
            poly_collector.get_all_active_markets = AsyncMock(
                return_value=[fake_market]
            )

            price_collector = MagicMock()
            price_collector.get_btc_data = MagicMock(return_value={
                "btc_price": 67600.0,
                "btc_price_source": "chainlink_ds",
                "btc_report_ts": 1700000000.0,
            })
            price_collector.get_price_at = MagicMock(return_value=67600.0)

            collector = DataCollector(config, db, poly_collector, price_collector)
            count, _ = await collector.collect_snapshot()

            assert count == 1

            cursor = await db.db.execute(
                """SELECT market_id, yes_price, btc_price, btc_price_source
                   FROM market_snapshots"""
            )
            row = await cursor.fetchone()

            assert row[0] == "mkt-1"
            assert row[1] == 0.55
            assert row[2] == 67600.0
            assert row[3] == "chainlink_ds"


@pytest.mark.asyncio
async def test_pipeline_stores_token_ids_and_price_source():
    """Token IDs and price source are persisted to database."""
    with tempfile.TemporaryDirectory() as tmpdir:
        config = Config(db_path=Path(tmpdir) / "test.db")

        async with Database(config.db_path) as db:
            poly_collector = PolymarketCollector(config)

            fake_market = {
                "id": "mkt-1",
                "conditionId": "0xabc",
                "question": "BTC 15 Minute Up or Down?",
                "active": True,
                "outcomes": '["Up", "Down"]',
                "outcomePrices": '[0.55, 0.45]',
                "clobTokenIds": '["tok_yes_99", "tok_no_99"]',
                "volume": "10000",
                "liquidity": "5000",
                "endDate": "2026-01-28T12:15:00Z",
                "bestBid": 0.54,
                "bestAsk": 0.56,
                "slug": "btc-updown-15m-1738065600",
            }
            poly_collector.get_all_active_markets = AsyncMock(
                return_value=[fake_market]
            )

            price_collector = MagicMock()
            price_collector.get_btc_data = MagicMock(return_value={
                "btc_price": 67600.0,
                "btc_price_source": "chainlink_ds",
                "btc_report_ts": 1700000000.0,
            })
            price_collector.get_price_at = MagicMock(return_value=67600.0)

            collector = DataCollector(config, db, poly_collector, price_collector)
            await collector.collect_snapshot()

            cursor = await db.db.execute(
                "SELECT yes_token_id, no_token_id, price_source FROM market_snapshots"
            )
            row = await cursor.fetchone()
            assert row[0] == "tok_yes_99"
            assert row[1] == "tok_no_99"
            assert row[2] == "gamma"  # no CLOB mock, so falls back to gamma


@pytest.mark.asyncio
async def test_pipeline_stores_order_book():
    """Order book depth rows are stored with snapshot FK."""
    with tempfile.TemporaryDirectory() as tmpdir:
        config = Config(db_path=Path(tmpdir) / "test.db")

        async with Database(config.db_path) as db:
            poly_collector = PolymarketCollector(config)

            fake_market = {
                "id": "mkt-1",
                "conditionId": "0xabc",
                "question": "BTC 15 Minute Up or Down?",
                "active": True,
                "outcomes": '["Up", "Down"]',
                "outcomePrices": '[0.55, 0.45]',
                "clobTokenIds": '["tok_yes", "tok_no"]',
                "volume": "10000",
                "liquidity": "5000",
                "endDate": "2026-01-28T12:15:00Z",
                "bestBid": 0.54,
                "bestAsk": 0.56,
                "slug": "btc-updown-15m-1738065600",
            }
            poly_collector.get_all_active_markets = AsyncMock(
                return_value=[fake_market]
            )
            poly_collector.get_market_snapshot = AsyncMock(return_value={
                "market_id": "mkt-1",
                "condition_id": "0xabc",
                "yes_price": 0.55,
                "no_price": 0.45,
                "bid_price": 0.54,
                "ask_price": 0.56,
                "spread": 3.6,
                "volume": 10000.0,
                "liquidity": 5000.0,
                "end_time": "2026-01-28T12:15:00Z",
                "strike_price": None,
                "event_start_ts": 1738065600,
                "status": "active",
                "yes_token_id": "tok_yes",
                "no_token_id": "tok_no",
                "price_source": "gamma",
                "order_books": [
                    {
                        "hash": "book_hash_1",
                        "timestamp": 1770415214000,
                        "token_id": "tok_yes",
                        "levels": [
                            {"side": "bid", "level": 0, "price": 0.50, "size": 100.0},
                            {"side": "ask", "level": 0, "price": 0.51, "size": 120.0},
                        ],
                    },
                ],
            })

            price_collector = MagicMock()
            price_collector.get_btc_data = MagicMock(return_value={
                "btc_price": 67600.0,
                "btc_price_source": "chainlink_ds",
                "btc_report_ts": 1700000000.0,
            })
            price_collector.get_price_at = MagicMock(return_value=67600.0)

            collector = DataCollector(config, db, poly_collector, price_collector)
            await collector.collect_snapshot()

            # Verify order book rows
            cursor = await db.db.execute(
                "SELECT snapshot_id, token_id, side, level, price, size, book_hash "
                "FROM order_book_snapshots ORDER BY id"
            )
            rows = await cursor.fetchall()
            assert len(rows) == 2
            assert rows[0][1] == "tok_yes"   # token_id
            assert rows[0][2] == "bid"       # side
            assert rows[0][3] == 0           # level
            assert rows[0][4] == 0.50        # price
            assert rows[0][5] == 100.0       # size
            assert rows[0][6] == "book_hash_1"


@pytest.mark.asyncio
async def test_order_book_dedup_skips_unchanged():
    """Duplicate book hashes skip insertion."""
    with tempfile.TemporaryDirectory() as tmpdir:
        config = Config(db_path=Path(tmpdir) / "test.db")

        async with Database(config.db_path) as db:
            book_data = [
                {
                    "hash": "same_hash",
                    "timestamp": 1770415214000,
                    "token_id": "tok_yes",
                    "levels": [
                        {"side": "bid", "level": 0, "price": 0.50, "size": 100.0},
                    ],
                },
            ]

            snapshot_base = {
                "timestamp": "2026-02-06T22:00:00",
                "market_id": "mkt-1",
                "condition_id": "0xabc",
                "yes_price": 0.55, "no_price": 0.45,
                "bid_price": None, "ask_price": None, "spread": None,
                "volume": None, "liquidity": None, "strike_price": None,
                "btc_price": 97000.0, "btc_price_source": "chainlink_ds",
                "btc_report_ts": None, "event_start_ts": None, "end_time": None,
                "yes_token_id": "tok_yes", "no_token_id": "tok_no",
                "price_source": "clob",
                "order_books": book_data,
            }

            await db.ensure_market_exists("mkt-1", "0xabc", "Test Market")
            run_id = await db.start_collection_run()

            # Insert first snapshot — book should be written
            await db.insert_snapshot(snapshot_base, run_id)

            # Insert second snapshot — same hash, should be skipped
            await db.insert_snapshot(snapshot_base, run_id)

            # Insert third with different hash — should be written
            snapshot_new = dict(snapshot_base)
            snapshot_new["order_books"] = [
                {**book_data[0], "hash": "new_hash"},
            ]
            await db.insert_snapshot(snapshot_new, run_id)

            cursor = await db.db.execute(
                "SELECT COUNT(*) FROM order_book_snapshots"
            )
            count = (await cursor.fetchone())[0]
            assert count == 2  # first + third, second was deduped
