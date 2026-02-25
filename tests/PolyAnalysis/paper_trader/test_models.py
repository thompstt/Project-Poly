"""Tests for paper trader data models — enums, dataclasses, and properties."""

import pytest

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


# ── Enum value tests ─────────────────────────────────────────────────

class TestPositionStatus:
    def test_values(self):
        assert PositionStatus.OPEN.value == "OPEN"
        assert PositionStatus.CLOSED.value == "CLOSED"
        assert len(PositionStatus) == 2


class TestTradeOutcome:
    def test_values(self):
        assert TradeOutcome.WIN.value == "WIN"
        assert TradeOutcome.LOSS.value == "LOSS"
        assert TradeOutcome.PENDING.value == "PENDING"
        assert len(TradeOutcome) == 3


class TestFinalAction:
    def test_values(self):
        assert FinalAction.ENTER_YES.value == "ENTER_YES"
        assert FinalAction.ENTER_NO.value == "ENTER_NO"
        assert FinalAction.EXIT.value == "EXIT"
        assert FinalAction.HOLD.value == "HOLD"
        assert FinalAction.NONE.value == "NONE"
        assert len(FinalAction) == 5


class TestHysteresisTransition:
    def test_values(self):
        assert HysteresisTransition.NONE.value == "NONE"
        assert HysteresisTransition.ENTER.value == "ENTER"
        assert HysteresisTransition.EXIT.value == "EXIT"
        assert HysteresisTransition.HOLD.value == "HOLD"
        assert HysteresisTransition.FLIP.value == "FLIP"
        assert len(HysteresisTransition) == 5


class TestVetoReason:
    def test_values(self):
        assert VetoReason.ENTROPY.value == "entropy"
        assert VetoReason.HYSTERESIS.value == "hysteresis"
        assert VetoReason.READINESS.value == "readiness"
        assert VetoReason.LIQUIDITY.value == "liquidity"
        assert VetoReason.SKIP_NO.value == "skip_no"
        assert VetoReason.SKIP_PRICE_GATE.value == "skip_price_gate"
        assert VetoReason.SKIP_MIN_GAP.value == "skip_min_gap"
        assert VetoReason.KELLY_DUST.value == "kelly_dust"
        assert VetoReason.GAP_CONFIRMATION.value == "gap_confirmation"
        assert len(VetoReason) == 9


# ── PaperPosition tests ──────────────────────────────────────────────

class TestPaperPosition:
    def test_defaults(self):
        pos = PaperPosition()
        # position_id is auto-generated 8-char UUID prefix
        assert isinstance(pos.position_id, str)
        assert len(pos.position_id) == 8
        assert pos.status is PositionStatus.OPEN
        assert pos.outcome is TradeOutcome.PENDING
        assert pos.market_id == ""
        assert pos.condition_id == ""
        assert pos.entry_price == 0.0
        assert pos.entry_amount == 0.0
        assert pos.shares_held == 0.0
        assert pos.exit_timestamp is None
        assert pos.exit_price is None
        assert pos.pnl is None

    def test_unique_position_ids(self):
        """Each default PaperPosition gets a distinct id."""
        ids = {PaperPosition().position_id for _ in range(20)}
        assert len(ids) == 20

    def test_custom_values(self):
        pos = PaperPosition(
            position_id="custom01",
            market_id="mkt-123",
            condition_id="cond-456",
            entry_direction="YES",
            entry_price=0.65,
            entry_size="FULL",
            entry_amount=50.0,
            shares_held=76.923,
            status=PositionStatus.CLOSED,
            outcome=TradeOutcome.WIN,
            pnl=26.92,
            pnl_percent=53.84,
        )
        assert pos.position_id == "custom01"
        assert pos.market_id == "mkt-123"
        assert pos.condition_id == "cond-456"
        assert pos.entry_direction == "YES"
        assert pos.entry_price == pytest.approx(0.65)
        assert pos.entry_size == "FULL"
        assert pos.entry_amount == pytest.approx(50.0)
        assert pos.shares_held == pytest.approx(76.923)
        assert pos.status is PositionStatus.CLOSED
        assert pos.outcome is TradeOutcome.WIN
        assert pos.pnl == pytest.approx(26.92)
        assert pos.pnl_percent == pytest.approx(53.84)


# ── DecisionRecord tests ─────────────────────────────────────────────

class TestDecisionRecord:
    def test_defaults(self):
        rec = DecisionRecord()
        assert rec.market_id == ""
        assert rec.time_remaining_pct == 0.0
        assert rec.btc_price == 0.0
        assert rec.yes_price == 0.0
        assert rec.no_price == 0.0
        assert rec.p_model == 0.0
        assert rec.p_adjusted == 0.0
        assert rec.p_blended == 0.0
        assert rec.blend_alpha == 0.0
        assert rec.momentum_logit == 0.0
        assert rec.t_eff_seconds == 0.0
        assert rec.raw_action == ""
        assert rec.edge_yes == 0.0
        assert rec.edge_no == 0.0
        assert rec.kelly_yes == 0.0
        assert rec.kelly_no == 0.0
        assert rec.size_tier == ""
        assert rec.hypothetical_action == ""
        assert rec.hypothetical_tier == ""
        assert rec.hysteresis_transition is HysteresisTransition.NONE
        assert rec.final_action is FinalAction.NONE
        assert rec.final_size is None
        assert rec.vetoed_by is None
        assert rec.timestamp is not None


# ── PaperAccount tests ───────────────────────────────────────────────

class TestPaperAccount:
    def test_defaults(self):
        acct = PaperAccount()
        assert acct.market_duration == 900
        assert acct.starting_balance == pytest.approx(1000.0)
        assert acct.current_balance == pytest.approx(1000.0)
        assert acct.total_trades == 0
        assert acct.winning_trades == 0
        assert acct.losing_trades == 0
        assert acct.total_pnl == pytest.approx(0.0)
        assert acct.max_drawdown == pytest.approx(0.0)
        assert acct.peak_balance == pytest.approx(1000.0)
        assert acct.last_updated is None

    def test_market_duration_300(self):
        acct = PaperAccount(market_duration=300)
        assert acct.market_duration == 300
        assert acct.starting_balance == pytest.approx(1000.0)

    def test_win_rate_zero_trades(self):
        acct = PaperAccount()
        assert acct.win_rate == pytest.approx(0.0)

    def test_win_rate_with_trades(self):
        acct = PaperAccount(total_trades=5, winning_trades=3)
        assert acct.win_rate == pytest.approx(0.6)

    def test_current_drawdown_no_drawdown(self):
        acct = PaperAccount(peak_balance=1000.0, current_balance=1000.0)
        assert acct.current_drawdown == pytest.approx(0.0)

    def test_current_drawdown_with_drawdown(self):
        acct = PaperAccount(peak_balance=1000.0, current_balance=900.0)
        assert acct.current_drawdown == pytest.approx(0.1)

    def test_current_drawdown_peak_zero(self):
        acct = PaperAccount(peak_balance=0.0, current_balance=0.0)
        assert acct.current_drawdown == pytest.approx(0.0)
