"""Main paper trading engine — orchestrates all components.

v2: Liquidity checking, pending exits, spread-aware execution.
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
import logging

from PolyAnalysis.config import Config
from PolyAnalysis.dashboard.panels._indicator_extract import extract_indicators
from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.storage.database import Database

from .decision_pipeline import DecisionPipeline, PipelineOutput
from .liquidity_checker import (
    ClobLiquidityChecker,
    FallbackLiquidityChecker,
    LiquidityStatus,
    MockLiquidityChecker,
)
from .market_resolver import MarketResolver
from .models import DecisionRecord, FinalAction, PaperPosition, VetoReason
from .position_manager import PositionManager, PositionSizing
from .storage import PaperTraderStorage

logger = logging.getLogger(__name__)


class PaperTraderEngine:
    """Main paper trading engine.

    Integrates:
    - Decision pipeline (5-stage logic)
    - Liquidity checker (CLOB API + mock fallback)
    - Position manager (open/close with spread + min hold)
    - Market resolver (detect outcomes)
    - Storage (persist everything)
    """

    # Supported market durations
    DURATIONS = (900, 300)

    def __init__(self, config: Config):
        self.config = config

        # One pipeline per active market (keyed by market_id)
        self._pipelines: dict[str, DecisionPipeline] = {}

        # Per-duration position managers
        self._position_managers: dict[int, PositionManager] = {}
        for dur in self.DURATIONS:
            self._position_managers[dur] = PositionManager(
                starting_balance=getattr(config, "paper_trader_starting_balance", 1000.0),
                sizing=PositionSizing(
                    full_size=getattr(config, "paper_trader_full_position_size", 50.0),
                    small_size=getattr(config, "paper_trader_small_position_size", 25.0),
                ),
                max_positions_per_market=getattr(config, "paper_trader_max_positions_per_market", 1),
                max_concurrent_positions=getattr(config, "paper_trader_max_concurrent_positions", 5),
                min_hold_seconds=getattr(config, "min_hold_seconds", 60.0),
                model_spread=getattr(config, "model_spread", True),
                market_duration=dur,
            )

        # Liquidity checker: real CLOB API with mock fallback
        real_checker = ClobLiquidityChecker(
            clob_api_url=getattr(config, "clob_api_base_url", "https://clob.polymarket.com"),
            min_liquidity_usdc=getattr(config, "liquidity_min_usdc", 100.0),
            max_slippage_pct=getattr(config, "liquidity_max_slippage_pct", 3.0),
            max_spread_pct=getattr(config, "liquidity_max_spread_pct", 5.0),
        )
        mock_checker = MockLiquidityChecker()

        if getattr(config, "liquidity_use_mock_fallback", True):
            self.liquidity_checker = FallbackLiquidityChecker(real_checker, mock_checker)
        else:
            self.liquidity_checker = real_checker

        self._db: Optional[Database] = None
        self.resolver: Optional[MarketResolver] = None
        self.storage: Optional[PaperTraderStorage] = None

        self._enabled: bool = getattr(config, "paper_trader_enabled_on_start", False)
        self._last_decision: dict[int, Optional[DecisionRecord]] = {900: None, 300: None}
        self._market_entry_counts: dict[str, int] = {}
        self._max_total_entries: int = getattr(config, "paper_trader_max_total_entries_per_market", 2)

        # Health tracking
        self._last_tick_time: Optional[datetime] = None
        self._consecutive_errors: int = 0
        self._last_error: Optional[str] = None
        self._recent_errors: list[dict] = []

    def _get_pipeline(self, market_id: str, market_duration: int = 900) -> DecisionPipeline:
        """Get or create a DecisionPipeline for a specific market."""
        if market_id not in self._pipelines:
            duration_config = self.config.get_duration_config(market_duration)
            self._pipelines[market_id] = DecisionPipeline(
                self.config, duration_config=duration_config,
            )
        return self._pipelines[market_id]

    @property
    def position_manager(self) -> PositionManager:
        """Backward-compatible access to the 900s (15m) position manager."""
        return self._position_managers[900]

    def get_position_manager(self, market_duration: int = 900) -> PositionManager:
        """Get the PositionManager for a specific duration."""
        return self._position_managers.get(market_duration, self._position_managers[900])

    @property
    def is_enabled(self) -> bool:
        return self._enabled

    @property
    def last_decision(self) -> Optional[DecisionRecord]:
        """Backward-compatible: returns 900s (15m) last decision."""
        return self._last_decision.get(900)

    def get_last_decision(self, market_duration: int = 900) -> Optional[DecisionRecord]:
        """Get the last decision for a specific duration."""
        return self._last_decision.get(market_duration)

    def enable(self) -> None:
        self._enabled = True
        logger.info("Paper trader enabled")

    def disable(self) -> None:
        self._enabled = False
        logger.info("Paper trader disabled")

    @property
    def engine_health(self) -> str:
        """Returns 'healthy', 'stale', 'error', or 'stopped'."""
        if self._last_tick_time is None:
            return "stopped"
        age = (datetime.now(timezone.utc) - self._last_tick_time).total_seconds()
        if self._consecutive_errors >= 3:
            return "error"
        if age > 30:
            return "stale"
        return "healthy"

    def record_error(self, error: str) -> None:
        """Record a tick error for health tracking."""
        self._consecutive_errors += 1
        self._last_error = error
        self._recent_errors.append({
            "error": error,
            "timestamp": datetime.now(timezone.utc),
        })
        if len(self._recent_errors) > 20:
            self._recent_errors = self._recent_errors[-20:]

    async def initialize(self, db_path: str | Path) -> None:
        """Open DB connection, load account and open positions."""
        self._db = Database(db_path)
        await self._db.__aenter__()

        self.resolver = MarketResolver(
            self._db,
            grace_seconds=getattr(self.config, "resolution_grace_seconds", 60.0),
            retry_interval=getattr(self.config, "resolution_retry_interval", 30.0),
            max_retries=getattr(self.config, "resolution_max_retries", 20),
        )
        # Wire CLOB collector for ground truth resolution
        from PolyAnalysis.collectors.polymarket import PolymarketCollector
        self._clob_collector = PolymarketCollector(self.config)
        self.resolver.set_clob_collector(self._clob_collector)

        self.storage = PaperTraderStorage(self._db)

        # Restore per-duration account state, positions, and closed trades
        total_open = 0
        total_closed = 0
        for dur, pm in self._position_managers.items():
            account = await self.storage.load_account(
                market_duration=dur,
                starting_balance=pm.account.starting_balance,
            )
            pm.account = account

            open_positions = await self.storage.get_open_positions(market_duration=dur)
            for pos in open_positions:
                pm.restore_position(pos)
            total_open += len(open_positions)

            closed_positions = await self.storage.get_closed_positions(
                market_duration=dur, limit=50,
            )
            pm.restore_closed_positions(list(reversed(closed_positions)))
            total_closed += len(closed_positions)

            # Restore entry counts per market
            for pos in list(open_positions) + list(closed_positions):
                mid = pos.market_id
                self._market_entry_counts[mid] = self._market_entry_counts.get(mid, 0) + 1

        logger.info(
            f"Paper trader initialized: "
            + ", ".join(
                f"{dur}s=${pm.account.current_balance:.2f}"
                for dur, pm in self._position_managers.items()
            )
            + f", {total_open} open positions, "
            f"{total_closed} recent trades restored"
        )

    async def shutdown(self) -> None:
        """Save all account states and close DB."""
        if self.storage:
            for pm in self._position_managers.values():
                await self.storage.save_account(pm.account)
        if self._db:
            await self._db.__aexit__(None, None, None)
            self._db = None
        await self.liquidity_checker.close()
        logger.info("Paper trader shut down")

    async def process_tick(
        self,
        state: DashboardState,
        skip_resolution_check: bool = False,
    ) -> Optional[DecisionRecord]:
        """Process a single tick of market data.

        Called every second from the dashboard poll loop.
        Returns the decision record, even if no trade executed.

        Args:
            state: Dashboard state with snapshots for one duration.
            skip_resolution_check: If True, skip resolution check (already
                done by another call this tick). Default False.
        """

        # Always check resolutions, even when trading is disabled —
        # open positions need to resolve regardless of trader state.
        if not skip_resolution_check:
            await self._check_resolutions(state)

        if not self._enabled:
            return None

        if not state.snapshots:
            return None

        # Record successful tick for health tracking
        self._last_tick_time = datetime.now(timezone.utc)
        self._consecutive_errors = 0

        snapshot = extract_indicators(state)
        if snapshot is None:
            return None

        market_id = state.current_market_id
        if not market_id:
            return None

        # Get market metadata from latest snapshot
        latest = state.snapshots[-1]
        condition_id = latest.get("condition_id", "")
        event_start_ts = latest.get("event_start_ts", 0)
        market_duration = latest.get("market_duration", 900)
        event_end_ts = event_start_ts + market_duration if event_start_ts else 0
        strike_price = latest.get("strike_price", 0)

        # Process any pending exits (min hold time may now be met)
        yes_price = snapshot.yes_price or 0.5
        no_price = snapshot.no_price or 0.5
        spread_pct = snapshot.spread or 0.0
        current_prices = {
            market_id: (yes_price, spread_pct),
        }
        pm = self.get_position_manager(market_duration)
        pending_closed = pm.process_pending_exits(current_prices)
        for closed_pos in pending_closed:
            if self.storage:
                await self.storage.update_position(closed_pos)
                await self.storage.save_account(pm.account)

        # Get current position for this market
        current_position = pm.get_position_for_market(market_id)

        # Compute is_first_entry: entry_count==1 + position open = first position held
        entry_count = self._market_entry_counts.get(market_id, 0)
        is_first_entry = entry_count <= 1 and current_position is not None

        # Run decision pipeline (stages 1-4)
        pipeline = self._get_pipeline(market_id, market_duration)
        output = pipeline.process(
            snapshot=snapshot,
            market_id=market_id,
            condition_id=condition_id,
            is_first_entry=is_first_entry,
            has_position=current_position is not None,
        )

        # ═══════════════════════════════════════════════════════════
        # STAGE 5a: Kelly Sizing (optional dynamic position sizing)
        # ═══════════════════════════════════════════════════════════
        if (self.config.kelly_sizing_enabled
                and output.final_action in (FinalAction.ENTER_YES, FinalAction.ENTER_NO)):
            kelly_frac = output.confidence
            capped_frac = min(kelly_frac, self.config.kelly_max_bet_fraction)
            bet_amount = pm.account.current_balance * capped_frac
            if bet_amount < self.config.kelly_min_bet_usd:
                # Dust trade — veto
                output.decision_record.kelly_bet_amount = 0.0
                output = PipelineOutput(
                    final_action=FinalAction.NONE,
                    final_size=None,
                    direction=None,
                    confidence=output.confidence,
                    vetoed_by=VetoReason.KELLY_DUST,
                    decision_record=output.decision_record,
                )
            else:
                output.kelly_bet_amount = round(bet_amount, 2)
                output.decision_record.kelly_bet_amount = output.kelly_bet_amount

        # ═══════════════════════════════════════════════════════════
        # STAGE 5b: Liquidity Check (for ENTER/ENTER_NO actions only)
        # ═══════════════════════════════════════════════════════════
        if output.final_action in (FinalAction.ENTER_YES, FinalAction.ENTER_NO):
            direction = "YES" if output.final_action == FinalAction.ENTER_YES else "NO"
            token_id = latest.get("yes_token_id", "") if direction == "YES" else latest.get("no_token_id", "")
            if output.kelly_bet_amount is not None and output.kelly_bet_amount > 0:
                amount = output.kelly_bet_amount
            else:
                amount = (
                    pm.sizing.full_size
                    if output.final_size == "FULL"
                    else pm.sizing.small_size
                )

            if token_id:
                liq_result = await self.liquidity_checker.check_liquidity(
                    token_id=token_id,
                    direction="BUY",
                    size_usdc=amount,
                )
                output.decision_record.liquidity_status = liq_result.status.value
                output.decision_record.estimated_slippage = liq_result.estimated_slippage_pct

                if liq_result.status == LiquidityStatus.INSUFFICIENT:
                    # Veto the trade
                    output = PipelineOutput(
                        final_action=FinalAction.NONE,
                        final_size=None,
                        direction=None,
                        confidence=0.0,
                        vetoed_by=VetoReason.LIQUIDITY,
                        decision_record=output.decision_record,
                    )
                    output.decision_record.vetoed_by = VetoReason.LIQUIDITY
                    output.decision_record.final_action = FinalAction.NONE
                elif liq_result.status == LiquidityStatus.MARGINAL:
                    logger.warning(f"Marginal liquidity: {liq_result.warning}")

        # Tag decision record with market duration
        output.decision_record.market_duration = market_duration

        # Execute the decision
        position = await self._execute_decision(
            output=output,
            market_id=market_id,
            condition_id=condition_id,
            current_position=current_position,
            yes_price=yes_price,
            no_price=no_price,
            spread_pct=spread_pct,
            market_duration=market_duration,
        )

        # Link position to decision record
        if position:
            output.decision_record.position_id = position.position_id

        # Persist decision record
        if self.storage:
            await self.storage.insert_decision(output.decision_record)

            # Track first decision + trade in market_outcomes
            action = output.decision_record.final_action
            if action in (FinalAction.ENTER_YES, FinalAction.ENTER_NO) and self._db:
                action_str = "BUY YES" if action == FinalAction.ENTER_YES else "BUY NO"
                edge = max(
                    output.decision_record.edge_yes or 0,
                    output.decision_record.edge_no or 0,
                )
                p_blended = output.decision_record.p_blended
                await self._db.update_market_outcome_decision(
                    market_id=market_id,
                    first_decision_action=action_str,
                    first_decision_edge=edge,
                    first_decision_p_blended=p_blended or 0.0,
                )

            # Record skips in market_outcomes (counterfactual tracking)
            if output.vetoed_by in (VetoReason.SKIP_NO, VetoReason.SKIP_PRICE_GATE) and self._db:
                action_str = output.vetoed_by.value.upper()
                edge = max(
                    output.decision_record.edge_yes or 0,
                    output.decision_record.edge_no or 0,
                )
                p_blended = output.decision_record.p_blended
                await self._db.update_market_outcome_decision(
                    market_id=market_id,
                    first_decision_action=action_str,
                    first_decision_edge=edge,
                    first_decision_p_blended=p_blended or 0.0,
                )

            # Mark market as traded if position was opened
            if position and self._db:
                await self._db.update_market_outcome_traded(market_id=market_id)

        self._last_decision[market_duration] = output.decision_record
        return output.decision_record

    async def _execute_decision(
        self,
        output: PipelineOutput,
        market_id: str,
        condition_id: str,
        current_position: Optional[PaperPosition],
        yes_price: float,
        no_price: float,
        spread_pct: float = 0.0,
        market_duration: int = 900,
    ) -> Optional[PaperPosition]:
        """Execute the trading decision with spread-aware pricing."""

        pm = self.get_position_manager(market_duration)
        action = output.final_action

        if action == FinalAction.NONE:
            return None

        if action == FinalAction.HOLD:
            return current_position

        if action == FinalAction.EXIT:
            if current_position:
                exit_price = yes_price if current_position.entry_direction == "YES" else no_price
                closed = pm.close_position(
                    position_id=current_position.position_id,
                    exit_price=exit_price,
                    exit_reason="SIGNAL_EXIT",
                    spread_pct=spread_pct,
                )
                if closed and self.storage:
                    await self.storage.update_position(closed)
                    await self.storage.save_account(pm.account)
            return None

        if action in (FinalAction.ENTER_YES, FinalAction.ENTER_NO):
            # Check total entry limit for this market
            entry_count = self._market_entry_counts.get(market_id, 0)
            if entry_count >= self._max_total_entries:
                logger.info(
                    f"Max total entries ({self._max_total_entries}) reached for "
                    f"{market_id} — blocking entry"
                )
                return None

            # Close existing position if flipping
            if current_position:
                exit_price = yes_price if current_position.entry_direction == "YES" else no_price
                closed = pm.close_position(
                    position_id=current_position.position_id,
                    exit_price=exit_price,
                    exit_reason="SIGNAL_FLIP",
                    spread_pct=spread_pct,
                    force=True,  # Flips bypass min hold
                )
                if closed and self.storage:
                    await self.storage.update_position(closed)
                    await self.storage.save_account(pm.account)

            # Open new position with spread
            direction = "YES" if action == FinalAction.ENTER_YES else "NO"
            price = yes_price if direction == "YES" else no_price

            position = pm.open_position(
                market_id=market_id,
                condition_id=condition_id,
                direction=direction,
                price=price,
                size=output.final_size or "SMALL",
                spread_pct=spread_pct,
                market_duration=market_duration,
                amount_override=output.kelly_bet_amount,
            )

            if position:
                self._market_entry_counts[market_id] = self._market_entry_counts.get(market_id, 0) + 1
                if self.storage:
                    await self.storage.insert_position(position)
                    await self.storage.save_account(pm.account)

            return position

        return None

    async def _check_resolutions(self, state: DashboardState) -> None:
        """Check all unresolved markets for resolution.

        Queries market_outcomes for ALL unresolved markets (not just open
        positions), resolving via CLOB ground truth with Chainlink fallback.
        """
        if not self.resolver or not self.storage or not self._db:
            return

        unresolved = await self._db.get_unresolved_markets(
            grace_seconds=getattr(self.config, "resolution_grace_seconds", 60.0),
        )

        for market in unresolved:
            market_id = market["market_id"]
            condition_id = market["condition_id"]
            event_end_ts = market["event_end_ts"]
            strike_price = market.get("strike_price")

            is_resolved, outcome, source = await self.resolver.check_resolution(
                market_id=market_id,
                condition_id=condition_id,
                event_end_ts=event_end_ts,
                strike_price=strike_price,
            )

            if not is_resolved or not outcome:
                continue

            # Get Chainlink comparison for mismatch tracking
            cl_price, cl_would = None, None
            if strike_price:
                cl_price, cl_would = await self.resolver.get_chainlink_resolution(
                    market_id=market_id,
                    event_end_ts=event_end_ts,
                    strike_price=strike_price,
                )

            # Compute resolution delay
            from datetime import timezone
            now = datetime.now(timezone.utc).timestamp()
            delay = now - event_end_ts

            # Update market_outcomes
            await self._db.update_market_outcome_resolution(
                market_id=market_id,
                resolved_to=outcome,
                resolution_source=source,
                resolution_delay_seconds=delay,
                chainlink_final_price=cl_price,
                chainlink_would_resolve=cl_would,
            )

            # Resolve open positions across ALL duration managers
            for pm in self._position_managers.values():
                closed_positions = pm.resolve_market(
                    market_id=market_id,
                    resolved_to=outcome,
                )
                for pos in closed_positions:
                    await self.storage.update_position(pos)
                if closed_positions:
                    await self.storage.save_account(pm.account)

            # Backfill counterfactuals
            await self.storage.update_counterfactuals(
                market_id=market_id,
                resolved_to=outcome,
            )

    def get_account_summary(self, market_duration: int = 900) -> dict:
        """Get current account state for dashboard display."""
        from PolyAnalysis.indicators.ev_kelly import taker_fee_per_share

        pm = self.get_position_manager(market_duration)
        acc = pm.account

        # Compute total taker fees from closed positions
        closed = pm.get_closed_positions(limit=9999)
        total_taker_fees = 0.0
        for p in closed:
            total_taker_fees += taker_fee_per_share(p.entry_price) * p.shares_held
            if p.exit_reason != "RESOLUTION" and p.exit_price:
                total_taker_fees += taker_fee_per_share(p.exit_price) * p.shares_held

        return {
            "balance": acc.current_balance,
            "starting_balance": acc.starting_balance,
            "total_pnl": acc.total_pnl,
            "total_pnl_pct": (acc.total_pnl / acc.starting_balance) * 100 if acc.starting_balance else 0,
            "total_trades": acc.total_trades,
            "win_rate": acc.win_rate * 100,
            "max_drawdown": acc.max_drawdown * 100,
            "open_positions": len(pm.get_open_positions()),
            "execution_costs": acc.total_execution_costs,
            "total_taker_fees": total_taker_fees,
        }
