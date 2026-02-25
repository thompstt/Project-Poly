"""Tests for market_outcomes database operations."""

import pytest
from datetime import datetime, timezone

from PolyAnalysis.storage.database import Database


@pytest.fixture
async def db(tmp_path):
    async with Database(tmp_path / "test.db") as db:
        await db.db.execute(
            "INSERT INTO markets (market_id, condition_id, title) VALUES (?, ?, ?)",
            ("mkt_1", "cond_1", "Test Market"),
        )
        await db.db.commit()
        yield db


class TestInsertMarketOutcome:
    async def test_insert_new_market(self, db):
        await db.insert_market_outcome(
            market_id="mkt_1",
            condition_id="cond_1",
            event_start_ts=1000000,
            event_end_ts=1000900,
            strike_price=100000.0,
        )
        cursor = await db.db.execute(
            "SELECT market_id, condition_id, event_start_ts, event_end_ts, strike_price "
            "FROM market_outcomes WHERE market_id = ?", ("mkt_1",)
        )
        row = await cursor.fetchone()
        assert row is not None
        assert row[0] == "mkt_1"
        assert row[1] == "cond_1"
        assert row[2] == 1000000
        assert row[3] == 1000900
        assert row[4] == pytest.approx(100000.0)

    async def test_insert_idempotent(self, db):
        """Second insert for same market_id is silently ignored."""
        await db.insert_market_outcome(
            market_id="mkt_1", condition_id="cond_1",
            event_start_ts=1000000, event_end_ts=1000900, strike_price=100000.0,
        )
        await db.insert_market_outcome(
            market_id="mkt_1", condition_id="cond_1",
            event_start_ts=9999999, event_end_ts=9999999, strike_price=50000.0,
        )
        cursor = await db.db.execute(
            "SELECT COUNT(*) FROM market_outcomes WHERE market_id = ?", ("mkt_1",)
        )
        row = await cursor.fetchone()
        assert row[0] == 1


class TestUpdateMarketOutcome:
    async def test_update_first_decision(self, db):
        await db.insert_market_outcome(
            market_id="mkt_1", condition_id="cond_1",
            event_start_ts=1000000, event_end_ts=1000900, strike_price=100000.0,
        )
        await db.update_market_outcome_decision(
            market_id="mkt_1",
            first_decision_action="BUY YES",
            first_decision_edge=0.08,
            first_decision_p_blended=0.62,
        )
        cursor = await db.db.execute(
            "SELECT first_decision_action, first_decision_edge, first_decision_p_blended "
            "FROM market_outcomes WHERE market_id = ?", ("mkt_1",)
        )
        row = await cursor.fetchone()
        assert row[0] == "BUY YES"
        assert row[1] == pytest.approx(0.08)
        assert row[2] == pytest.approx(0.62)

    async def test_update_was_traded(self, db):
        await db.insert_market_outcome(
            market_id="mkt_1", condition_id="cond_1",
            event_start_ts=1000000, event_end_ts=1000900, strike_price=100000.0,
        )
        await db.update_market_outcome_traded(market_id="mkt_1")
        cursor = await db.db.execute(
            "SELECT was_traded FROM market_outcomes WHERE market_id = ?", ("mkt_1",)
        )
        row = await cursor.fetchone()
        assert row[0] == 1

    async def test_update_resolution(self, db):
        await db.insert_market_outcome(
            market_id="mkt_1", condition_id="cond_1",
            event_start_ts=1000000, event_end_ts=1000900, strike_price=100000.0,
        )
        await db.update_market_outcome_resolution(
            market_id="mkt_1",
            resolved_to="YES",
            resolution_source="clob_ground_truth",
            resolution_delay_seconds=75.3,
            chainlink_final_price=100050.0,
            chainlink_would_resolve="YES",
        )
        cursor = await db.db.execute(
            "SELECT resolved_to, resolution_source, resolution_delay_seconds, "
            "chainlink_final_price, chainlink_would_resolve "
            "FROM market_outcomes WHERE market_id = ?", ("mkt_1",)
        )
        row = await cursor.fetchone()
        assert row[0] == "YES"
        assert row[1] == "clob_ground_truth"
        assert row[2] == pytest.approx(75.3)
        assert row[3] == pytest.approx(100050.0)
        assert row[4] == "YES"


class TestGetUnresolvedMarkets:
    async def test_returns_unresolved_past_grace(self, db):
        await db.insert_market_outcome(
            market_id="mkt_1", condition_id="cond_1",
            event_start_ts=1000000, event_end_ts=1000900, strike_price=100000.0,
        )
        rows = await db.get_unresolved_markets(grace_seconds=60)
        assert len(rows) == 1
        assert rows[0]["market_id"] == "mkt_1"

    async def test_excludes_already_resolved(self, db):
        await db.insert_market_outcome(
            market_id="mkt_1", condition_id="cond_1",
            event_start_ts=1000000, event_end_ts=1000900, strike_price=100000.0,
        )
        await db.update_market_outcome_resolution(
            market_id="mkt_1", resolved_to="YES",
            resolution_source="clob_ground_truth",
            resolution_delay_seconds=60.0,
        )
        rows = await db.get_unresolved_markets(grace_seconds=60)
        assert len(rows) == 0
