"""Tests for the paper trader engine — integration tests against a real database."""

import pytest
from datetime import datetime

from PolyAnalysis.config import Config
from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.paper_trader.engine import PaperTraderEngine
from PolyAnalysis.paper_trader.decision_pipeline import PipelineOutput
from PolyAnalysis.paper_trader.models import (
    DecisionRecord, FinalAction, VetoReason,
)


# ── Fixtures ────────────────────────────────────────────────────────


@pytest.fixture
async def engine(tmp_path):
    config = Config()
    eng = PaperTraderEngine(config)
    await eng.initialize(tmp_path / "test.db")
    yield eng
    await eng.shutdown()


def _make_state_with_snapshot() -> DashboardState:
    """Create a DashboardState with a single valid snapshot."""
    state = DashboardState()
    state.current_market_id = "test_market_123"
    state.snapshots = [{
        "market_id": "test_market_123",
        "condition_id": "cond_123",
        "event_start_ts": int(datetime.utcnow().timestamp()),
        "strike_price": 100000,
        "btc_price": 100100,
        "yes_price": 0.55,
        "no_price": 0.45,
        "spread": 0.02,
        "volume": 1000,
        "liquidity": 5000,
        "timestamp": datetime.utcnow().isoformat(),
    }]
    return state


# ── Enable / disable tests ──────────────────────────────────────────


class TestEnableDisable:
    async def test_is_enabled_defaults_to_false(self, engine):
        assert engine.is_enabled is False

    async def test_enable_disable_toggle(self, engine):
        engine.enable()
        assert engine.is_enabled is True
        engine.disable()
        assert engine.is_enabled is False


# ── process_tick guard-clause tests ─────────────────────────────────


class TestProcessTickGuards:
    async def test_returns_none_when_disabled(self, engine):
        state = _make_state_with_snapshot()
        result = await engine.process_tick(state)
        assert result is None

    async def test_returns_none_when_no_snapshots(self, engine):
        engine.enable()
        state = DashboardState()
        state.current_market_id = "mkt_001"
        state.snapshots = []

        result = await engine.process_tick(state)
        assert result is None

    async def test_returns_none_when_no_current_market_id(self, engine):
        engine.enable()
        state = DashboardState()
        state.current_market_id = None
        state.snapshots = [{
            "market_id": "test_market_123",
            "condition_id": "cond_123",
            "event_start_ts": int(datetime.utcnow().timestamp()),
            "strike_price": 100000,
            "btc_price": 100100,
            "yes_price": 0.55,
            "no_price": 0.45,
            "spread": 0.02,
            "volume": 1000,
            "liquidity": 5000,
            "timestamp": datetime.utcnow().isoformat(),
        }]

        result = await engine.process_tick(state)
        assert result is None


# ── Account summary tests ──────────────────────────────────────────


class TestAccountSummary:
    async def test_get_account_summary_structure(self, engine):
        summary = engine.get_account_summary()
        expected_keys = {
            "balance",
            "starting_balance",
            "total_pnl",
            "total_pnl_pct",
            "total_trades",
            "win_rate",
            "max_drawdown",
            "open_positions",
            "execution_costs",  # v2: spread cost tracking
            "total_taker_fees",  # v3: Polymarket taker fee tracking
        }
        assert set(summary.keys()) == expected_keys

    async def test_get_account_summary_default_values(self, engine):
        summary = engine.get_account_summary()
        assert summary["balance"] == pytest.approx(1000.0)
        assert summary["starting_balance"] == pytest.approx(1000.0)
        assert summary["total_pnl"] == pytest.approx(0.0)
        assert summary["total_pnl_pct"] == pytest.approx(0.0)
        assert summary["total_trades"] == 0
        assert summary["win_rate"] == pytest.approx(0.0)
        assert summary["max_drawdown"] == pytest.approx(0.0)
        assert summary["open_positions"] == 0


# ── Initialization tests ───────────────────────────────────────────


class TestInitialization:
    async def test_initialize_loads_account_from_db(self, tmp_path):
        """First init creates default account; second init reloads it."""
        config = Config()

        # First engine: modify balance, then shut down to persist
        eng1 = PaperTraderEngine(config)
        await eng1.initialize(tmp_path / "test.db")
        eng1.position_manager.account.current_balance = 850.0
        eng1.position_manager.account.total_pnl = -150.0
        eng1.position_manager.account.total_trades = 3
        await eng1.shutdown()

        # Second engine: should reload persisted state
        eng2 = PaperTraderEngine(config)
        await eng2.initialize(tmp_path / "test.db")
        summary = eng2.get_account_summary()
        assert summary["balance"] == pytest.approx(850.0)
        assert summary["total_pnl"] == pytest.approx(-150.0)
        assert summary["total_trades"] == 3
        await eng2.shutdown()


# ── Max total entries per market ──────────────────────────────────


class TestMaxTotalEntriesPerMarket:
    """Prevent repeated entries into the same market after exit.

    Bug: paper_trader_max_positions_per_market=1 limits CONCURRENT positions,
    not total entries. After closing position 1, the engine re-enters at
    extreme prices (e.g. 0.989) for guaranteed losses.

    Fix: Track total entries per market and cap at max_total_entries (default 2,
    allows one genuine flip but prevents churning).
    """

    async def test_max_total_entries_blocks_third_entry(self, engine):
        """After 2 entries in a market, a 3rd should be blocked."""
        market_id = "test_mkt_overtrade"

        # Simulate 2 prior entries
        engine._market_entry_counts[market_id] = 2

        output = PipelineOutput(
            final_action=FinalAction.ENTER_YES,
            final_size="SMALL",
            direction="YES",
            confidence=0.1,
            vetoed_by=None,
            decision_record=DecisionRecord(market_id=market_id),
        )

        result = await engine._execute_decision(
            output=output,
            market_id=market_id,
            condition_id="cond_test",
            current_position=None,
            yes_price=0.50,
            no_price=0.50,
        )

        # Should return None — entry blocked by total entry limit
        assert result is None, (
            f"3rd entry allowed despite max_total_entries=2. "
            f"entry_counts={engine._market_entry_counts}"
        )

    async def test_first_two_entries_allowed(self, engine):
        """First 2 entries should proceed normally."""
        market_id = "test_mkt_allowed"

        # Skip storage to avoid FK constraints in test DB
        engine.storage = None

        # No prior entries — first entry
        output = PipelineOutput(
            final_action=FinalAction.ENTER_YES,
            final_size="SMALL",
            direction="YES",
            confidence=0.1,
            vetoed_by=None,
            decision_record=DecisionRecord(market_id=market_id),
        )

        result = await engine._execute_decision(
            output=output,
            market_id=market_id,
            condition_id="cond_test",
            current_position=None,
            yes_price=0.50,
            no_price=0.50,
        )

        # First entry should succeed and increment counter
        assert result is not None, "First entry was blocked"
        assert engine._market_entry_counts[market_id] == 1

    async def test_second_entry_allowed_after_first_closes(self, engine):
        """Second entry (e.g. after a flip) should be allowed."""
        market_id = "test_mkt_flip"
        engine.storage = None

        # Record one prior entry
        engine._market_entry_counts[market_id] = 1

        output = PipelineOutput(
            final_action=FinalAction.ENTER_NO,
            final_size="SMALL",
            direction="NO",
            confidence=0.1,
            vetoed_by=None,
            decision_record=DecisionRecord(market_id=market_id),
        )

        result = await engine._execute_decision(
            output=output,
            market_id=market_id,
            condition_id="cond_test",
            current_position=None,
            yes_price=0.50,
            no_price=0.50,
        )

        # Second entry should succeed
        assert result is not None, "Second entry was blocked — should allow one flip"
        assert engine._market_entry_counts[market_id] == 2


# ── Per-duration account tests ───────────────────────────────────


class TestPerDurationAccounts:
    """Verify separate balances and position managers per market duration."""

    async def test_separate_position_managers(self, engine):
        """Engine has distinct managers for 900 and 300."""
        pm_900 = engine.get_position_manager(900)
        pm_300 = engine.get_position_manager(300)
        assert pm_900 is not pm_300
        assert pm_900.market_duration == 900
        assert pm_300.market_duration == 300

    async def test_backward_compat_property(self, engine):
        """engine.position_manager returns the 900s manager."""
        assert engine.position_manager is engine.get_position_manager(900)

    async def test_separate_balances(self, engine):
        """Opening a 5m position doesn't affect 15m balance."""
        engine.storage = None  # Skip DB writes

        pm_300 = engine.get_position_manager(300)
        pm_900 = engine.get_position_manager(900)

        initial_900 = pm_900.account.current_balance
        initial_300 = pm_300.account.current_balance

        # Open a position in the 300s manager
        pm_300.open_position(
            market_id="mkt_5m",
            condition_id="cond_5m",
            direction="YES",
            price=0.50,
            size="SMALL",
            market_duration=300,
        )

        # 300s balance should decrease, 900s untouched
        assert pm_300.account.current_balance < initial_300
        assert pm_900.account.current_balance == pytest.approx(initial_900)

    async def test_get_account_summary_per_duration(self, engine):
        """get_account_summary returns duration-specific stats."""
        engine.storage = None

        pm_300 = engine.get_position_manager(300)
        pm_300.account.total_trades = 5
        pm_300.account.winning_trades = 3

        summary_300 = engine.get_account_summary(market_duration=300)
        summary_900 = engine.get_account_summary(market_duration=900)

        assert summary_300["total_trades"] == 5
        assert summary_300["win_rate"] == pytest.approx(60.0)
        assert summary_900["total_trades"] == 0

    async def test_persistence_round_trip(self, tmp_path):
        """Per-duration accounts survive shutdown + reinitialize."""
        config = Config()

        eng1 = PaperTraderEngine(config)
        await eng1.initialize(tmp_path / "test.db")

        # Modify both accounts
        eng1.get_position_manager(900).account.current_balance = 800.0
        eng1.get_position_manager(900).account.total_pnl = -200.0
        eng1.get_position_manager(300).account.current_balance = 950.0
        eng1.get_position_manager(300).account.total_pnl = -50.0
        await eng1.shutdown()

        # Reload
        eng2 = PaperTraderEngine(config)
        await eng2.initialize(tmp_path / "test.db")

        s900 = eng2.get_account_summary(market_duration=900)
        s300 = eng2.get_account_summary(market_duration=300)
        assert s900["balance"] == pytest.approx(800.0)
        assert s900["total_pnl"] == pytest.approx(-200.0)
        assert s300["balance"] == pytest.approx(950.0)
        assert s300["total_pnl"] == pytest.approx(-50.0)
        await eng2.shutdown()

    async def test_execute_routes_to_correct_manager(self, engine):
        """_execute_decision routes to the right PM based on market_duration."""
        engine.storage = None

        output = PipelineOutput(
            final_action=FinalAction.ENTER_YES,
            final_size="SMALL",
            direction="YES",
            confidence=0.1,
            vetoed_by=None,
            decision_record=DecisionRecord(market_id="mkt_5m"),
        )

        result = await engine._execute_decision(
            output=output,
            market_id="mkt_5m",
            condition_id="cond_5m",
            current_position=None,
            yes_price=0.50,
            no_price=0.50,
            market_duration=300,
        )

        assert result is not None
        # Position should be in 300s manager, not 900s
        assert engine.get_position_manager(300).get_position_for_market("mkt_5m") is not None
        assert engine.get_position_manager(900).get_position_for_market("mkt_5m") is None
