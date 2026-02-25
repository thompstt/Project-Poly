"""Tests for paper trader storage — CRUD operations against a real SQLite database."""

import pytest
from datetime import datetime

from PolyAnalysis.paper_trader.models import (
    DecisionRecord,
    FinalAction,
    HysteresisTransition,
    PaperAccount,
    PaperPosition,
    PositionStatus,
    TradeOutcome,
    VetoReason,
)
from PolyAnalysis.paper_trader.storage import PaperTraderStorage
from PolyAnalysis.storage.database import Database


# ── Fixtures ────────────────────────────────────────────────────────


@pytest.fixture
async def db(tmp_path):
    async with Database(tmp_path / "test.db") as db:
        # Insert a market row so foreign key constraints are satisfied
        await db.db.execute(
            "INSERT INTO markets (market_id, condition_id, title) VALUES (?, ?, ?)",
            ("mkt_001", "cond_001", "Test Market"),
        )
        await db.db.commit()
        yield db


def _make_position(**overrides) -> PaperPosition:
    defaults = dict(
        position_id="pos_0001",
        market_id="mkt_001",
        condition_id="cond_001",
        entry_timestamp=datetime(2026, 2, 1, 12, 0, 0),
        entry_direction="YES",
        entry_price=0.60,
        entry_size="FULL",
        entry_amount=50.0,
        shares_held=83.333,
        status=PositionStatus.OPEN,
        outcome=TradeOutcome.PENDING,
    )
    defaults.update(overrides)
    return PaperPosition(**defaults)


def _make_decision(**overrides) -> DecisionRecord:
    defaults = dict(
        timestamp=datetime(2026, 2, 1, 12, 0, 0),
        market_id="mkt_001",
        time_remaining_pct=0.75,
        btc_price=100100.0,
        strike_price=100000.0,
        yes_price=0.55,
        no_price=0.45,
        spread=0.02,
        p_model=0.62,
        p_adjusted=0.63,
        p_blended=0.63,
        blend_alpha=1.0,
        momentum_logit=0.02,
        t_eff_seconds=450.0,
        raw_action="BUY YES",
        edge_yes=0.08,
        edge_no=0.0,
        kelly_yes=0.044,
        kelly_no=0.0,
        size_tier="FULL",
        hypothetical_action="BUY YES",
        hypothetical_tier="FULL",
        hysteresis_prior_state="WAIT",
        hysteresis_new_state="YES",
        hysteresis_transition=HysteresisTransition.ENTER,
        hysteresis_in_hold=False,
        final_action=FinalAction.ENTER_YES,
    )
    defaults.update(overrides)
    return DecisionRecord(**defaults)


# ── Position tests ──────────────────────────────────────────────────


class TestInsertAndGetPositions:
    async def test_insert_position_and_get_open(self, db):
        store = PaperTraderStorage(db)
        pos = _make_position()
        await store.insert_position(pos)

        open_positions = await store.get_open_positions()
        assert len(open_positions) == 1
        assert open_positions[0].position_id == "pos_0001"
        assert open_positions[0].market_id == "mkt_001"
        assert open_positions[0].entry_direction == "YES"
        assert open_positions[0].entry_price == pytest.approx(0.60)
        assert open_positions[0].status is PositionStatus.OPEN

    async def test_update_position_and_get_closed(self, db):
        store = PaperTraderStorage(db)
        pos = _make_position()
        await store.insert_position(pos)

        # Close the position
        pos.exit_timestamp = datetime(2026, 2, 1, 12, 10, 0)
        pos.exit_price = 0.80
        pos.exit_reason = "SIGNAL_EXIT"
        pos.pnl = 16.67
        pos.pnl_percent = 33.33
        pos.outcome = TradeOutcome.WIN
        pos.status = PositionStatus.CLOSED
        await store.update_position(pos)

        closed = await store.get_closed_positions()
        assert len(closed) == 1
        assert closed[0].position_id == "pos_0001"
        assert closed[0].exit_price == pytest.approx(0.80)
        assert closed[0].pnl == pytest.approx(16.67)
        assert closed[0].status is PositionStatus.CLOSED
        assert closed[0].outcome is TradeOutcome.WIN

        # Open list should now be empty
        open_positions = await store.get_open_positions()
        assert len(open_positions) == 0

    async def test_get_open_positions_empty(self, db):
        store = PaperTraderStorage(db)
        open_positions = await store.get_open_positions()
        assert open_positions == []

    async def test_get_closed_positions_respects_limit(self, db):
        store = PaperTraderStorage(db)

        # Insert and close 3 positions
        for i in range(3):
            pos = _make_position(position_id=f"pos_{i:04d}")
            await store.insert_position(pos)
            pos.exit_timestamp = datetime(2026, 2, 1, 12, i + 1, 0)
            pos.exit_price = 0.70
            pos.exit_reason = "SIGNAL_EXIT"
            pos.pnl = 8.33
            pos.pnl_percent = 16.67
            pos.outcome = TradeOutcome.WIN
            pos.status = PositionStatus.CLOSED
            await store.update_position(pos)

        closed = await store.get_closed_positions(limit=2)
        assert len(closed) == 2


# ── Decision tests ──────────────────────────────────────────────────


class TestDecisions:
    async def test_insert_and_get_recent_decisions(self, db):
        store = PaperTraderStorage(db)
        rec = _make_decision()
        await store.insert_decision(rec)

        decisions = await store.get_recent_decisions(limit=10)
        assert len(decisions) == 1

        d = decisions[0]
        assert d.market_id == "mkt_001"
        assert d.p_model == pytest.approx(0.62)
        assert d.p_adjusted == pytest.approx(0.63)
        assert d.p_blended == pytest.approx(0.63)
        assert d.blend_alpha == pytest.approx(1.0)
        assert d.momentum_logit == pytest.approx(0.02)
        assert d.t_eff_seconds == pytest.approx(450.0)
        assert d.raw_action == "BUY YES"
        assert d.edge_yes == pytest.approx(0.08)
        assert d.kelly_yes == pytest.approx(0.044)
        assert d.size_tier == "FULL"
        assert d.hypothetical_action == "BUY YES"
        assert d.hypothetical_tier == "FULL"
        assert d.hysteresis_prior_state == "WAIT"
        assert d.hysteresis_new_state == "YES"
        assert d.hysteresis_transition is HysteresisTransition.ENTER
        assert d.hysteresis_in_hold is False
        assert d.final_action is FinalAction.ENTER_YES


# ── Counterfactual tests ────────────────────────────────────────────


class TestCounterfactuals:
    async def test_update_counterfactuals_backfills_resolved(self, db):
        """After resolution, hypothetical P&L and resolved_to are filled in."""
        store = PaperTraderStorage(db)
        rec = _make_decision(
            yes_price=0.55,
            no_price=0.45,
            raw_action="BUY YES",
            vetoed_by=None,
            final_action=FinalAction.ENTER_YES,
        )
        await store.insert_decision(rec)

        await store.update_counterfactuals(market_id="mkt_001", resolved_to="YES")

        decisions = await store.get_recent_decisions(limit=1)
        d = decisions[0]
        assert d.market_resolved_to == "YES"
        # Hypothetical YES PnL: 1.0 - 0.55 = 0.45
        assert d.hypothetical_yes_pnl == pytest.approx(0.45)
        # Hypothetical NO PnL: 0.0 - 0.45 = -0.45
        assert d.hypothetical_no_pnl == pytest.approx(-0.45)

    async def test_veto_was_correct_when_veto_saved_money(self, db):
        """Veto was correct if the vetoed direction would have lost."""
        store = PaperTraderStorage(db)
        rec = _make_decision(
            yes_price=0.55,
            no_price=0.45,
            raw_action="BUY YES",
            vetoed_by=VetoReason.ENTROPY,
            final_action=FinalAction.NONE,
        )
        await store.insert_decision(rec)

        # Market resolved to NO -> buying YES would have lost -> veto was correct
        await store.update_counterfactuals(market_id="mkt_001", resolved_to="NO")

        decisions = await store.get_recent_decisions(limit=1)
        d = decisions[0]
        # SQLite stores booleans as 0/1; use truthiness check
        assert d.veto_was_correct == True  # noqa: E712
        # Hypothetical YES PnL: 0.0 - 0.55 = -0.55 (loss, so veto correct)
        assert d.hypothetical_yes_pnl == pytest.approx(-0.55)

    async def test_veto_was_incorrect_when_veto_missed_profit(self, db):
        """Veto was incorrect if the vetoed direction would have won."""
        store = PaperTraderStorage(db)
        rec = _make_decision(
            yes_price=0.55,
            no_price=0.45,
            raw_action="BUY YES",
            vetoed_by=VetoReason.READINESS,
            final_action=FinalAction.NONE,
        )
        await store.insert_decision(rec)

        # Market resolved to YES -> buying YES would have profited -> veto was wrong
        await store.update_counterfactuals(market_id="mkt_001", resolved_to="YES")

        decisions = await store.get_recent_decisions(limit=1)
        d = decisions[0]
        # SQLite stores booleans as 0/1; use equality check
        assert d.veto_was_correct == False  # noqa: E712
        # Hypothetical YES PnL: 1.0 - 0.55 = 0.45 (profit, so veto incorrect)
        assert d.hypothetical_yes_pnl == pytest.approx(0.45)


# ── Account tests ───────────────────────────────────────────────────


class TestAccount:
    async def test_load_account_creates_default(self, db):
        store = PaperTraderStorage(db)
        account = await store.load_account()

        assert account.starting_balance == pytest.approx(1000.0)
        assert account.current_balance == pytest.approx(1000.0)
        assert account.total_trades == 0
        assert account.total_pnl == pytest.approx(0.0)

    async def test_save_and_load_account_round_trip(self, db):
        store = PaperTraderStorage(db)

        account = PaperAccount(
            starting_balance=500.0,
            current_balance=620.0,
            total_trades=10,
            winning_trades=7,
            losing_trades=3,
            total_pnl=120.0,
            total_execution_costs=5.50,  # v2: spread cost tracking
            max_drawdown=0.05,
            peak_balance=650.0,
            last_updated=datetime(2026, 2, 1, 15, 0, 0),
        )
        await store.save_account(account)

        loaded = await store.load_account()
        assert loaded.starting_balance == pytest.approx(500.0)
        assert loaded.current_balance == pytest.approx(620.0)
        assert loaded.total_trades == 10
        assert loaded.winning_trades == 7
        assert loaded.losing_trades == 3
        assert loaded.total_pnl == pytest.approx(120.0)
        assert loaded.total_execution_costs == pytest.approx(5.50)
        assert loaded.max_drawdown == pytest.approx(0.05)
        assert loaded.peak_balance == pytest.approx(650.0)


# ── Parameters tests ────────────────────────────────────────────────


class TestParameters:
    async def test_insert_parameters_returns_row_id(self, db):
        store = PaperTraderStorage(db)
        row_id = await store.insert_parameters({
            "kelly_fraction": 0.25,
            "min_edge": 0.03,
            "kelly_full_threshold": 0.04,
        })
        assert isinstance(row_id, int)
        assert row_id >= 1
