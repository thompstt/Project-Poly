"""Paper trader data models — enums and dataclasses."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional
import uuid


class PositionStatus(Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class TradeOutcome(Enum):
    WIN = "WIN"
    LOSS = "LOSS"
    PENDING = "PENDING"


class FinalAction(Enum):
    ENTER_YES = "ENTER_YES"
    ENTER_NO = "ENTER_NO"
    EXIT = "EXIT"
    HOLD = "HOLD"
    NONE = "NONE"


class HysteresisTransition(Enum):
    NONE = "NONE"       # Signal not strong enough to change
    ENTER = "ENTER"     # WAIT → YES/NO
    EXIT = "EXIT"       # YES/NO → WAIT
    HOLD = "HOLD"       # Stay in current position (in hold zone)
    FLIP = "FLIP"       # YES → NO or NO → YES


class VetoReason(Enum):
    ENTROPY = "entropy"
    HYSTERESIS = "hysteresis"
    READINESS = "readiness"
    LIQUIDITY = "liquidity"
    SKIP_NO = "skip_no"                 # YES-only mode: NO entry skipped
    SKIP_PRICE_GATE = "skip_price_gate" # Entry price above max_entry_price
    SKIP_MIN_GAP = "skip_min_gap"       # BTC-strike gap below min_btc_gap_usd
    KELLY_DUST = "kelly_dust"           # Kelly bet below min_bet_usd
    GAP_CONFIRMATION = "gap_confirmation"  # Entry delayed/rejected by confirmation window


@dataclass
class PaperPosition:
    """An open or closed paper trading position."""

    position_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    market_id: str = ""
    condition_id: str = ""
    market_duration: int = 900  # 300 (5m) or 900 (15m)

    # Entry
    entry_timestamp: Optional[datetime] = None
    entry_direction: str = ""              # "YES" or "NO"
    entry_price: float = 0.0
    entry_size: str = ""                   # "FULL" or "SMALL"
    entry_amount: float = 0.0              # USDC committed
    shares_held: float = 0.0
    entry_spread: float = 0.0             # Spread at entry (%)

    # Exit
    exit_timestamp: Optional[datetime] = None
    exit_price: Optional[float] = None
    exit_reason: Optional[str] = None

    # Outcome
    market_resolved_to: Optional[str] = None
    pnl: Optional[float] = None
    pnl_percent: Optional[float] = None
    outcome: TradeOutcome = TradeOutcome.PENDING
    execution_cost: float = 0.0           # Total spread cost (entry + exit)

    status: PositionStatus = PositionStatus.OPEN

    # Pending exit (when min hold time not met)
    pending_exit: bool = False
    pending_exit_reason: Optional[str] = None

    @property
    def hold_duration_seconds(self) -> Optional[float]:
        """Seconds since entry (or until exit if closed)."""
        if self.entry_timestamp is None:
            return None
        end = self.exit_timestamp or datetime.utcnow()
        return (end - self.entry_timestamp).total_seconds()


@dataclass
class DecisionRecord:
    """Complete record of a single decision cycle."""

    timestamp: datetime = field(default_factory=datetime.utcnow)
    market_id: str = ""
    market_duration: int = 900  # 300 (5m) or 900 (15m)
    time_remaining_pct: float = 0.0

    # Market state
    btc_price: float = 0.0
    strike_price: float = 0.0
    yes_price: float = 0.0
    no_price: float = 0.0
    spread: float = 0.0

    # Stage 1: Probability estimation (EV-Kelly)
    p_model: float = 0.0         # raw BS probability
    p_adjusted: float = 0.0      # after momentum log-odds adjustment
    p_blended: float = 0.0       # after market blend (possibly capped)
    p_blended_raw: float = 0.0   # uncapped p_blended for analysis
    blend_alpha: float = 0.0     # model weight (1.0 = full model)
    momentum_logit: float = 0.0  # log-odds adjustment applied
    t_eff_seconds: float = 0.0   # effective time after floor
    vol_raw: float = 0.0            # unscaled historical vol
    vol_scaled: float = 0.0         # scaled vol used by BS model
    raw_action: str = ""         # "BUY YES", "BUY NO", "WAIT"

    # Stage 2: Edge + Kelly
    edge_yes: float = 0.0
    edge_no: float = 0.0
    kelly_yes: float = 0.0
    kelly_no: float = 0.0
    size_tier: str = ""          # "FULL", "SMALL", "NONE"

    # Pre-hysteresis (offline calibration)
    hypothetical_action: str = ""
    hypothetical_tier: str = ""

    # Stage 2: Hysteresis
    hysteresis_prior_state: str = "WAIT"
    hysteresis_new_state: str = "WAIT"
    hysteresis_transition: HysteresisTransition = HysteresisTransition.NONE
    hysteresis_in_hold: bool = False
    hold_override_active: bool = False   # True when hold-to-resolution suppressed an exit
    hold_override_suppressed_action: Optional[str] = None  # action that hold override prevented (e.g. "EXIT", "ENTER_NO")

    # Stage 3: Gap confirmation window
    confirmation_status: Optional[str] = None  # "STARTED", "PENDING", "CONFIRMED", "CANCELLED", "FAILED", "FAILED_EDGE"

    # Fee estimates (log-only)
    entry_fee_estimate: float = 0.0
    exit_fee_estimate: float = 0.0
    edge_yes_net: float = 0.0
    edge_no_net: float = 0.0
    fee_pct_of_edge: float = 0.0  # ratio, not percent (0.17 = 17%)

    # Context
    btc_momentum: float = 0.0
    ema_trend: str = "Flat"
    volume_ratio: float = 1.0
    vol_adjusted_distance: float = 0.0

    # Kelly sizing
    kelly_bet_amount: Optional[float] = None  # dynamic bet amount when kelly_sizing_enabled

    # Final output
    final_action: FinalAction = FinalAction.NONE
    final_size: Optional[str] = None
    vetoed_by: Optional[VetoReason] = None
    position_id: Optional[str] = None

    # Stage 5: Liquidity
    liquidity_status: Optional[str] = None
    estimated_slippage: Optional[float] = None
    execution_cost: float = 0.0

    # Counterfactual (filled after market resolves)
    market_resolved_to: Optional[str] = None
    hypothetical_yes_pnl: Optional[float] = None
    hypothetical_no_pnl: Optional[float] = None
    veto_was_correct: Optional[bool] = None


@dataclass
class PaperAccount:
    """Account state for paper trading."""

    market_duration: int = 900  # 300 (5m) or 900 (15m)
    starting_balance: float = 1000.0
    current_balance: float = 1000.0
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    total_pnl: float = 0.0
    total_execution_costs: float = 0.0
    max_drawdown: float = 0.0
    peak_balance: float = 1000.0
    last_updated: Optional[datetime] = None

    @property
    def win_rate(self) -> float:
        if self.total_trades == 0:
            return 0.0
        return self.winning_trades / self.total_trades

    @property
    def current_drawdown(self) -> float:
        if self.peak_balance == 0:
            return 0.0
        return (self.peak_balance - self.current_balance) / self.peak_balance
