"""Tests for PositionManager — position tracking, P&L, and account management."""

import pytest

from PolyAnalysis.paper_trader.models import (
    PaperPosition,
    PositionStatus,
    TradeOutcome,
)
from PolyAnalysis.paper_trader.position_manager import PositionManager, PositionSizing


# ── Helpers ───────────────────────────────────────────────────────────

def _make_manager(**kwargs) -> PositionManager:
    """Create a PositionManager with sensible test defaults.

    v2 features (min_hold, spread modeling) are disabled by default
    to preserve existing test behavior.
    """
    defaults = dict(
        starting_balance=1000.0,
        max_concurrent_positions=5,
        max_positions_per_market=1,
        min_hold_seconds=0.0,  # Disable min hold for existing tests
        model_spread=False,    # Disable spread modeling for existing tests
    )
    defaults.update(kwargs)
    return PositionManager(**defaults)


def _open_one(
    mgr: PositionManager,
    market_id: str = "mkt-1",
    condition_id: str = "cond-1",
    direction: str = "YES",
    price: float = 0.50,
    size: str = "FULL",
) -> PaperPosition:
    """Open a single position, asserting success."""
    pos = mgr.open_position(market_id, condition_id, direction, price, size)
    assert pos is not None
    return pos


# ── open_position ─────────────────────────────────────────────────────

class TestOpenPosition:
    def test_creates_position_with_correct_fields(self):
        mgr = _make_manager()
        pos = _open_one(mgr, market_id="mkt-A", condition_id="cond-A", direction="NO", price=0.40, size="SMALL")

        assert pos.market_id == "mkt-A"
        assert pos.condition_id == "cond-A"
        assert pos.entry_direction == "NO"
        assert pos.entry_price == pytest.approx(0.40)
        assert pos.entry_size == "SMALL"
        assert pos.status is PositionStatus.OPEN
        assert pos.outcome is TradeOutcome.PENDING
        assert pos.entry_timestamp is not None

    def test_decreases_balance(self):
        mgr = _make_manager(starting_balance=500.0)
        _open_one(mgr, size="FULL")
        # FULL = $50
        assert mgr.account.current_balance == pytest.approx(450.0)

    def test_small_size_decreases_balance(self):
        mgr = _make_manager(starting_balance=500.0)
        _open_one(mgr, size="SMALL")
        # SMALL = $25
        assert mgr.account.current_balance == pytest.approx(475.0)

    def test_calculates_shares_held(self):
        mgr = _make_manager()
        pos = _open_one(mgr, price=0.25, size="FULL")
        # $50 / 0.25 = 200 shares
        assert pos.shares_held == pytest.approx(200.0)
        assert pos.entry_amount == pytest.approx(50.0)


# ── close_position ────────────────────────────────────────────────────

class TestClosePosition:
    def test_market_resolution_win(self):
        mgr = _make_manager()
        pos = _open_one(mgr, direction="YES", price=0.60, size="FULL")

        closed = mgr.close_position(pos.position_id, exit_price=1.0, exit_reason="RESOLUTION", market_resolved_to="YES")
        assert closed is not None
        assert closed.outcome is TradeOutcome.WIN
        assert closed.status is PositionStatus.CLOSED
        # Bought $50 / 0.60 = 83.333 shares; payout = 83.333 * $1 = $83.333
        assert closed.pnl == pytest.approx(83.333 - 50.0, abs=0.01)
        assert closed.pnl_percent == pytest.approx((33.333 / 50.0) * 100, abs=0.1)

    def test_market_resolution_loss(self):
        mgr = _make_manager()
        pos = _open_one(mgr, direction="YES", price=0.60, size="FULL")

        closed = mgr.close_position(pos.position_id, exit_price=0.0, exit_reason="RESOLUTION", market_resolved_to="NO")
        assert closed is not None
        assert closed.outcome is TradeOutcome.LOSS
        # Direction YES != resolved NO => payout = 0
        assert closed.pnl == pytest.approx(-50.0)
        assert closed.pnl_percent == pytest.approx(-100.0)

    def test_early_exit_no_resolution(self):
        mgr = _make_manager()
        pos = _open_one(mgr, direction="YES", price=0.50, size="FULL")

        closed = mgr.close_position(pos.position_id, exit_price=0.70, exit_reason="SIGNAL_EXIT")
        assert closed is not None
        assert closed.market_resolved_to is None
        # shares = 50 / 0.50 = 100; payout = 100 * 0.70 = 70; pnl = 70 - 50 = 20
        assert closed.pnl == pytest.approx(20.0)
        assert closed.pnl_percent == pytest.approx(40.0)
        assert closed.outcome is TradeOutcome.WIN

    def test_close_nonexistent_returns_none(self):
        mgr = _make_manager()
        result = mgr.close_position("no-such-id", exit_price=0.5, exit_reason="TEST")
        assert result is None


# ── can_open_position ─────────────────────────────────────────────────

class TestCanOpenPosition:
    def test_max_concurrent_reached(self):
        mgr = _make_manager(max_concurrent_positions=2, max_positions_per_market=1)
        _open_one(mgr, market_id="mkt-1")
        _open_one(mgr, market_id="mkt-2")

        can, reason = mgr.can_open_position("mkt-3", "FULL")
        assert can is False
        assert "concurrent" in reason.lower()

    def test_max_per_market_reached(self):
        mgr = _make_manager(max_positions_per_market=1)
        _open_one(mgr, market_id="mkt-1")

        can, reason = mgr.can_open_position("mkt-1", "FULL")
        assert can is False
        assert "per market" in reason.lower()

    def test_insufficient_balance(self):
        mgr = _make_manager(starting_balance=30.0)
        # FULL requires $50, but only $30 available
        can, reason = mgr.can_open_position("mkt-1", "FULL")
        assert can is False
        assert "insufficient" in reason.lower()

    def test_allows_when_limits_ok(self):
        mgr = _make_manager()
        can, reason = mgr.can_open_position("mkt-1", "FULL")
        assert can is True
        assert reason == "OK"


# ── resolve_market ────────────────────────────────────────────────────

class TestResolveMarket:
    def test_closes_all_open_for_market(self):
        mgr = _make_manager(max_positions_per_market=3, max_concurrent_positions=5)
        _open_one(mgr, market_id="mkt-1", direction="YES", price=0.60, size="FULL")
        # Allow a second position via a separate market first, then override per-market
        _open_one(mgr, market_id="mkt-2", direction="NO", price=0.40, size="SMALL")

        closed = mgr.resolve_market("mkt-1", resolved_to="YES")
        assert len(closed) == 1
        assert closed[0].outcome is TradeOutcome.WIN
        assert closed[0].market_resolved_to == "YES"

    def test_returns_correct_pnl(self):
        mgr = _make_manager()
        pos = _open_one(mgr, market_id="mkt-1", direction="NO", price=0.30, size="FULL")

        closed = mgr.resolve_market("mkt-1", resolved_to="NO")
        assert len(closed) == 1
        # shares = 50 / 0.30 ~= 166.667; payout = 166.667 * 1.0; pnl = 166.667 - 50
        assert closed[0].pnl == pytest.approx(116.667, abs=0.01)

    def test_no_positions_for_market(self):
        mgr = _make_manager()
        closed = mgr.resolve_market("nonexistent-market", resolved_to="YES")
        assert closed == []


# ── Drawdown tracking ─────────────────────────────────────────────────

class TestDrawdownTracking:
    def test_drawdown_updates_on_loss(self):
        mgr = _make_manager(starting_balance=1000.0)
        pos = _open_one(mgr, direction="YES", price=0.50, size="FULL")
        mgr.close_position(pos.position_id, exit_price=0.0, exit_reason="RESOLUTION", market_resolved_to="NO")

        # Lost $50: balance is 950, peak stays 1000, drawdown = 50/1000 = 0.05
        assert mgr.account.current_balance == pytest.approx(950.0)
        assert mgr.account.peak_balance == pytest.approx(1000.0)
        assert mgr.account.max_drawdown == pytest.approx(0.05)

    def test_peak_updates_on_win(self):
        mgr = _make_manager(starting_balance=1000.0)
        pos = _open_one(mgr, direction="YES", price=0.50, size="FULL")
        mgr.close_position(pos.position_id, exit_price=1.0, exit_reason="RESOLUTION", market_resolved_to="YES")

        # Gained $50: balance = 1050, peak = 1050
        assert mgr.account.current_balance == pytest.approx(1050.0)
        assert mgr.account.peak_balance == pytest.approx(1050.0)


# ── get_position_for_market ───────────────────────────────────────────

class TestGetPositionForMarket:
    def test_returns_open_position(self):
        mgr = _make_manager()
        pos = _open_one(mgr, market_id="mkt-1")

        found = mgr.get_position_for_market("mkt-1")
        assert found is not None
        assert found.position_id == pos.position_id

    def test_returns_none_when_no_positions(self):
        mgr = _make_manager()
        assert mgr.get_position_for_market("mkt-1") is None

    def test_returns_none_after_close(self):
        mgr = _make_manager()
        pos = _open_one(mgr, market_id="mkt-1")
        mgr.close_position(pos.position_id, exit_price=0.50, exit_reason="TEST")

        assert mgr.get_position_for_market("mkt-1") is None


# ── get_closed_positions ──────────────────────────────────────────────

class TestGetClosedPositions:
    def test_returns_most_recent(self):
        mgr = _make_manager(max_positions_per_market=1, max_concurrent_positions=10)
        for i in range(5):
            pos = _open_one(mgr, market_id=f"mkt-{i}", direction="YES", price=0.50)
            mgr.close_position(pos.position_id, exit_price=0.60, exit_reason="TEST")

        closed = mgr.get_closed_positions(limit=3)
        assert len(closed) == 3
        # Last 3 of 5 closed positions
        assert closed[0].market_id == "mkt-2"
        assert closed[2].market_id == "mkt-4"


# ── restore_position ─────────────────────────────────────────────────

class TestRestorePosition:
    def test_adds_to_open_positions(self):
        mgr = _make_manager()
        pos = PaperPosition(
            position_id="restored",
            market_id="mkt-R",
            condition_id="cond-R",
            entry_direction="YES",
            entry_price=0.55,
            entry_amount=50.0,
            shares_held=90.909,
            status=PositionStatus.OPEN,
        )
        mgr.restore_position(pos)

        found = mgr.get_position_for_market("mkt-R")
        assert found is not None
        assert found.position_id == "restored"
        assert found.entry_price == pytest.approx(0.55)

    def test_restored_counts_toward_limits(self):
        mgr = _make_manager(max_positions_per_market=1)
        pos = PaperPosition(position_id="r1", market_id="mkt-R", status=PositionStatus.OPEN)
        mgr.restore_position(pos)

        can, reason = mgr.can_open_position("mkt-R", "FULL")
        assert can is False
        assert "per market" in reason.lower()


# ── restore_closed_positions ────────────────────────────────────────

class TestRestoreClosedPositions:
    def test_restores_closed_positions(self):
        mgr = _make_manager()
        closed = [
            PaperPosition(
                position_id=f"closed-{i}",
                market_id=f"mkt-{i}",
                condition_id=f"cond-{i}",
                entry_direction="YES",
                entry_price=0.50,
                entry_amount=50.0,
                shares_held=100.0,
                status=PositionStatus.CLOSED,
                pnl=10.0,
            )
            for i in range(3)
        ]
        mgr.restore_closed_positions(closed)

        result = mgr.get_closed_positions(limit=5)
        assert len(result) == 3
        assert result[0].position_id == "closed-0"
        assert result[2].position_id == "closed-2"

    def test_new_closes_append_to_restored(self):
        mgr = _make_manager(max_positions_per_market=1, max_concurrent_positions=10)
        restored = [
            PaperPosition(
                position_id="old-1",
                market_id="mkt-old",
                status=PositionStatus.CLOSED,
                pnl=5.0,
            )
        ]
        mgr.restore_closed_positions(restored)

        pos = _open_one(mgr, market_id="mkt-new", direction="YES", price=0.50)
        mgr.close_position(pos.position_id, exit_price=0.60, exit_reason="TEST")

        result = mgr.get_closed_positions(limit=5)
        assert len(result) == 2
        assert result[0].position_id == "old-1"
        assert result[1].market_id == "mkt-new"


# ── Amount Override (Kelly Sizing) ───────────────────────────────────


class TestAmountOverride:
    """amount_override parameter for dynamic Kelly position sizing."""

    def test_amount_override_used(self):
        """override=$30 → entry_amount=$30 regardless of size tier."""
        mgr = _make_manager()
        pos = mgr.open_position(
            market_id="mkt-1", condition_id="cond-1",
            direction="YES", price=0.50, size="FULL",
            amount_override=30.0,
        )
        assert pos is not None
        assert pos.entry_amount == pytest.approx(30.0)
        # Shares = 30 / 0.50 = 60
        assert pos.shares_held == pytest.approx(60.0)
        # Balance deducted by override amount
        assert mgr.account.current_balance == pytest.approx(970.0)

    def test_none_override_uses_fixed(self):
        """override=None → falls back to fixed sizing ($50 for FULL)."""
        mgr = _make_manager()
        pos = mgr.open_position(
            market_id="mkt-1", condition_id="cond-1",
            direction="YES", price=0.50, size="FULL",
            amount_override=None,
        )
        assert pos is not None
        assert pos.entry_amount == pytest.approx(50.0)

    def test_zero_override_uses_fixed(self):
        """override=0 → falls back to fixed sizing."""
        mgr = _make_manager()
        pos = mgr.open_position(
            market_id="mkt-1", condition_id="cond-1",
            direction="YES", price=0.50, size="FULL",
            amount_override=0.0,
        )
        assert pos is not None
        assert pos.entry_amount == pytest.approx(50.0)

    def test_can_open_with_override_checks_balance(self):
        """can_open_position with amount_override uses override for balance check."""
        mgr = _make_manager(starting_balance=40.0)
        # FULL=$50 wouldn't fit, but override=$30 does
        can, reason = mgr.can_open_position("mkt-1", "FULL", amount_override=30.0)
        assert can is True

    def test_can_open_without_override_checks_fixed(self):
        """can_open_position without override uses fixed size for balance check."""
        mgr = _make_manager(starting_balance=40.0)
        can, reason = mgr.can_open_position("mkt-1", "FULL")
        assert can is False
        assert "insufficient" in reason.lower()
