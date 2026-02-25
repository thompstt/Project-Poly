"""Position tracking, P&L calculation, and account management.

v2: Minimum hold time, spread-aware execution, pending exit queue.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional
import logging

from .models import (
    PaperAccount,
    PaperPosition,
    PositionStatus,
    TradeOutcome,
)

logger = logging.getLogger(__name__)


@dataclass
class PositionSizing:
    """Position sizing configuration."""
    full_size: float = 50.0      # $50 USDC for FULL
    small_size: float = 25.0     # $25 USDC for SMALL


def calculate_execution_price(
    mid_price: float,
    spread_pct: float,
    is_entry: bool,
    model_spread: bool = True,
) -> float:
    """Calculate realistic execution price accounting for spread.

    Entry: pay the ask (mid + half spread).
    Exit:  receive the bid (mid - half spread).
    """
    if not model_spread or spread_pct <= 0:
        return mid_price
    half_spread = max(spread_pct, 1.0) / 100 / 2
    if is_entry:
        return mid_price * (1.0 + half_spread)
    else:
        return mid_price * (1.0 - half_spread)


class PositionManager:
    """Manages paper trading positions and account state.

    v2 enhancements:
    - Minimum hold time before exit is allowed
    - Spread-aware execution pricing
    - Pending exit queue for exits blocked by min hold
    - Execution cost tracking
    """

    def __init__(
        self,
        starting_balance: float = 1000.0,
        sizing: Optional[PositionSizing] = None,
        max_positions_per_market: int = 1,
        max_concurrent_positions: int = 5,
        min_hold_seconds: float = 60.0,
        model_spread: bool = True,
        market_duration: int = 900,
    ):
        self.sizing = sizing or PositionSizing()
        self.max_positions_per_market = max_positions_per_market
        self.max_concurrent_positions = max_concurrent_positions
        self.min_hold_seconds = min_hold_seconds
        self.model_spread = model_spread
        self.market_duration = market_duration

        self.account = PaperAccount(
            market_duration=market_duration,
            starting_balance=starting_balance,
            current_balance=starting_balance,
            peak_balance=starting_balance,
        )

        self._open_positions: Dict[str, PaperPosition] = {}
        self._positions_by_market: Dict[str, List[str]] = {}
        self._closed_positions: List[PaperPosition] = []

    def can_open_position(
        self, market_id: str, size: str, amount_override: float = None,
    ) -> tuple[bool, str]:
        """Check if we can open a new position."""

        if len(self._open_positions) >= self.max_concurrent_positions:
            return False, f"Max concurrent positions ({self.max_concurrent_positions}) reached"

        market_positions = self._positions_by_market.get(market_id, [])
        open_in_market = sum(1 for pid in market_positions if pid in self._open_positions)
        if open_in_market >= self.max_positions_per_market:
            return False, f"Max positions per market ({self.max_positions_per_market}) reached"

        if amount_override is not None and amount_override > 0:
            amount = amount_override
        else:
            amount = self.sizing.full_size if size == "FULL" else self.sizing.small_size
        if self.account.current_balance < amount:
            return False, f"Insufficient balance: ${self.account.current_balance:.2f} < ${amount:.2f}"

        return True, "OK"

    def can_exit_position(self, position_id: str) -> tuple[bool, float]:
        """Check if min hold time is met. Returns (can_exit, seconds_remaining)."""
        position = self._open_positions.get(position_id)
        if not position:
            return False, 0.0
        held = position.hold_duration_seconds or 0.0
        if held >= self.min_hold_seconds:
            return True, 0.0
        return False, self.min_hold_seconds - held

    def open_position(
        self,
        market_id: str,
        condition_id: str,
        direction: str,
        price: float,
        size: str,
        spread_pct: float = 0.0,
        market_duration: int = 900,
        amount_override: float = None,
    ) -> Optional[PaperPosition]:
        """Open a new paper position with spread-aware pricing."""

        can_open, reason = self.can_open_position(market_id, size, amount_override=amount_override)
        if not can_open:
            logger.warning(f"Cannot open position: {reason}")
            return None

        if amount_override is not None and amount_override > 0:
            amount = amount_override
        else:
            amount = self.sizing.full_size if size == "FULL" else self.sizing.small_size

        # Spread-aware entry price
        exec_price = calculate_execution_price(
            price, spread_pct, is_entry=True, model_spread=self.model_spread,
        )
        shares = amount / exec_price

        position = PaperPosition(
            market_id=market_id,
            condition_id=condition_id,
            market_duration=market_duration,
            entry_timestamp=datetime.utcnow(),
            entry_direction=direction,
            entry_price=exec_price,
            entry_size=size,
            entry_amount=amount,
            shares_held=shares,
            entry_spread=spread_pct,
            status=PositionStatus.OPEN,
        )

        self.account.current_balance -= amount
        self.account.last_updated = datetime.utcnow()

        self._open_positions[position.position_id] = position
        if market_id not in self._positions_by_market:
            self._positions_by_market[market_id] = []
        self._positions_by_market[market_id].append(position.position_id)

        logger.info(
            f"Opened {size} {direction} position {position.position_id} "
            f"on {market_id} @ {exec_price:.4f} (mid={price:.4f}, "
            f"spread={spread_pct:.2f}%) for ${amount:.2f}"
        )

        return position

    def close_position(
        self,
        position_id: str,
        exit_price: float,
        exit_reason: str,
        market_resolved_to: Optional[str] = None,
        spread_pct: float = 0.0,
        force: bool = False,
    ) -> Optional[PaperPosition]:
        """Close an open position with spread-aware pricing.

        If min hold time is not met and force=False, the exit is queued
        as pending. Resolution exits always execute immediately.
        """
        position = self._open_positions.get(position_id)
        if not position:
            logger.warning(f"Position {position_id} not found or already closed")
            return None

        is_resolution = market_resolved_to is not None or exit_reason == "RESOLUTION"

        # Check min hold time (skip for resolution or forced exits)
        if not is_resolution and not force:
            can_exit, remaining = self.can_exit_position(position_id)
            if not can_exit:
                position.pending_exit = True
                position.pending_exit_reason = exit_reason
                logger.info(
                    f"Exit queued for {position_id}: "
                    f"{remaining:.0f}s until min hold met"
                )
                return None

        # Spread-aware exit price (no spread on resolution)
        if is_resolution:
            exec_price = exit_price
        else:
            exec_price = calculate_execution_price(
                exit_price, spread_pct, is_entry=False,
                model_spread=self.model_spread,
            )

        position.exit_timestamp = datetime.utcnow()
        position.exit_price = exec_price
        position.exit_reason = exit_reason
        position.market_resolved_to = market_resolved_to
        position.status = PositionStatus.CLOSED
        position.pending_exit = False
        position.pending_exit_reason = None

        # Calculate P&L
        if market_resolved_to:
            if position.entry_direction == market_resolved_to:
                payout = position.shares_held * 1.0
            else:
                payout = 0.0
        else:
            payout = position.shares_held * exec_price

        position.pnl = payout - position.entry_amount
        position.pnl_percent = (position.pnl / position.entry_amount) * 100 if position.entry_amount > 0 else 0.0

        # Execution cost = difference between mid and executed on both sides
        entry_cost = abs(position.entry_price - (position.entry_price / (1 + max(position.entry_spread, 1.0) / 200))) * position.shares_held if self.model_spread else 0.0
        exit_cost = abs(exit_price - exec_price) * position.shares_held if (self.model_spread and not is_resolution) else 0.0
        position.execution_cost = entry_cost + exit_cost

        if position.pnl > 0:
            position.outcome = TradeOutcome.WIN
            self.account.winning_trades += 1
        else:
            position.outcome = TradeOutcome.LOSS
            self.account.losing_trades += 1

        # Update account
        self.account.current_balance += payout
        self.account.total_trades += 1
        self.account.total_pnl += position.pnl
        self.account.total_execution_costs += position.execution_cost
        self.account.last_updated = datetime.utcnow()

        if self.account.current_balance > self.account.peak_balance:
            self.account.peak_balance = self.account.current_balance

        current_dd = self.account.current_drawdown
        if current_dd > self.account.max_drawdown:
            self.account.max_drawdown = current_dd

        del self._open_positions[position_id]
        self._closed_positions.append(position)

        logger.info(
            f"Closed position {position_id}: {position.outcome.value} "
            f"PnL=${position.pnl:.2f} ({position.pnl_percent:.1f}%) "
            f"exec_cost=${position.execution_cost:.2f}"
        )

        return position

    def process_pending_exits(
        self,
        current_prices: Dict[str, tuple],
    ) -> List[PaperPosition]:
        """Process exits queued due to min hold time.

        Args:
            current_prices: market_id -> (mid_price, spread_pct)

        Returns:
            List of positions closed this tick.
        """
        closed = []
        for position in list(self._open_positions.values()):
            if not position.pending_exit:
                continue
            can_exit, _ = self.can_exit_position(position.position_id)
            if not can_exit:
                continue

            price_info = current_prices.get(position.market_id)
            if price_info:
                mid_price, spread = price_info
            else:
                mid_price = position.entry_price
                spread = position.entry_spread

            result = self.close_position(
                position_id=position.position_id,
                exit_price=mid_price,
                exit_reason=position.pending_exit_reason or "MIN_HOLD_EXIT",
                spread_pct=spread,
                force=True,
            )
            if result:
                closed.append(result)
        return closed

    def resolve_market(
        self,
        market_id: str,
        resolved_to: str,
    ) -> List[PaperPosition]:
        """Resolve all open positions for a market."""

        position_ids = self._positions_by_market.get(market_id, [])
        closed = []

        for pid in list(position_ids):
            if pid in self._open_positions:
                pos = self._open_positions[pid]
                exit_price = 1.0 if pos.entry_direction == resolved_to else 0.0
                result = self.close_position(
                    position_id=pid,
                    exit_price=exit_price,
                    exit_reason="RESOLUTION",
                    market_resolved_to=resolved_to,
                    spread_pct=0.0,
                    force=True,
                )
                if result:
                    closed.append(result)

        return closed

    def get_open_positions(self) -> List[PaperPosition]:
        return list(self._open_positions.values())

    def get_position_for_market(self, market_id: str) -> Optional[PaperPosition]:
        position_ids = self._positions_by_market.get(market_id, [])
        for pid in position_ids:
            if pid in self._open_positions:
                return self._open_positions[pid]
        return None

    def get_closed_positions(self, limit: int = 100) -> List[PaperPosition]:
        return self._closed_positions[-limit:]

    def restore_position(self, position: PaperPosition) -> None:
        """Restore an open position from DB (for restart recovery)."""
        self._open_positions[position.position_id] = position
        mid = position.market_id
        if mid not in self._positions_by_market:
            self._positions_by_market[mid] = []
        self._positions_by_market[mid].append(position.position_id)

    def restore_closed_positions(self, positions: List[PaperPosition]) -> None:
        """Restore closed positions from DB (for restart recovery)."""
        self._closed_positions = positions
