"""Tests for fee impact analysis."""

import pytest
from PolyAnalysis.indicators.ev_kelly import taker_fee_per_share
from PolyAnalysis.storage.database import Database


@pytest.fixture
async def db(tmp_path):
    async with Database(tmp_path / "test.db") as db:
        yield db


class TestFeeImpactCalc:
    """Tests for retroactive fee calculation logic."""

    def test_resolution_exit_has_no_exit_fee(self):
        """Positions held to resolution pay entry fee only."""
        entry_price = 0.50
        shares = 100.0
        entry_fee = taker_fee_per_share(entry_price) * shares
        exit_fee = 0.0  # resolution
        assert entry_fee == pytest.approx(1.5625)
        assert exit_fee == 0.0

    def test_round_trip_taker_fee(self):
        """Round-trip fee = entry_fee + exit_fee."""
        entry_price = 0.50
        exit_price = 0.70
        shares = 100.0
        entry_fee = taker_fee_per_share(entry_price) * shares
        exit_fee = taker_fee_per_share(exit_price) * shares
        total = entry_fee + exit_fee
        assert entry_fee == pytest.approx(1.5625)
        assert exit_fee == pytest.approx(0.25 * (0.7 * 0.3) ** 2 * 100)
        assert total > entry_fee

    def test_net_pnl_calculation(self):
        """Net PnL = gross PnL - total fees."""
        gross_pnl = 35.0
        total_fees = 2.35
        net_pnl = gross_pnl - total_fees
        assert net_pnl == pytest.approx(32.65)


class TestBaseRateComparison:
    async def test_base_rate_with_resolved_markets(self, db):
        """Compute YES/NO base rate from market_outcomes."""
        # Insert 3 resolved markets: 2 YES, 1 NO
        for i, outcome in enumerate(["YES", "YES", "NO"]):
            await db.db.execute(
                "INSERT INTO markets (market_id, condition_id, title) VALUES (?, ?, ?)",
                (f"mkt_{i}", f"cond_{i}", f"Test Market {i}"),
            )
            await db.insert_market_outcome(
                market_id=f"mkt_{i}", condition_id=f"cond_{i}",
                event_start_ts=1000000 + i * 900, event_end_ts=1000900 + i * 900,
                strike_price=100000.0,
            )
            await db.update_market_outcome_resolution(
                market_id=f"mkt_{i}", resolved_to=outcome,
                resolution_source="clob_ground_truth",
                resolution_delay_seconds=65.0,
            )
        # Mark mkt_0 and mkt_2 as traded
        await db.update_market_outcome_traded("mkt_0")
        await db.update_market_outcome_traded("mkt_2")
        await db.db.commit()

        from PolyAnalysis.paper_trader.analytics import compute_base_rate_comparison
        result = await compute_base_rate_comparison(db)

        assert result["total_markets"] == 3
        assert result["yes_count"] == 2
        assert result["no_count"] == 1
        assert result["yes_base_rate"] == pytest.approx(2 / 3)
        assert result["traded_count"] == 2
        assert result["untouched_count"] == 1
