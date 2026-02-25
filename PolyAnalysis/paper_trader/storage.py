"""Database operations for paper trader tables."""

from datetime import datetime, timezone
from typing import List, Optional, Union

from PolyAnalysis.storage.database import Database

from .models import (
    DecisionRecord,
    FinalAction,
    HysteresisTransition,
    PaperAccount,
    PaperPosition,
    PositionStatus,
    TradeOutcome,
    VetoReason,
)


class PaperTraderStorage:
    """CRUD operations for paper_positions, paper_decisions, paper_account."""

    def __init__(self, db: Database):
        self._db = db

    # ── Positions ────────────────────────────────────────────────────

    async def insert_position(self, pos: PaperPosition) -> None:
        await self._db.db.execute(
            """INSERT INTO paper_positions (
                position_id, market_id, condition_id, market_duration,
                entry_timestamp, entry_direction, entry_price,
                entry_size, entry_amount, shares_held,
                entry_spread, execution_cost,
                pending_exit, pending_exit_reason,
                status, outcome
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                pos.position_id, pos.market_id, pos.condition_id,
                pos.market_duration,
                pos.entry_timestamp, pos.entry_direction, pos.entry_price,
                pos.entry_size, pos.entry_amount, pos.shares_held,
                pos.entry_spread, pos.execution_cost,
                pos.pending_exit, pos.pending_exit_reason,
                pos.status.value, pos.outcome.value,
            ),
        )
        await self._db.db.commit()

    async def update_position(self, pos: PaperPosition) -> None:
        await self._db.db.execute(
            """UPDATE paper_positions SET
                exit_timestamp = ?, exit_price = ?, exit_reason = ?,
                market_resolved_to = ?, pnl = ?, pnl_percent = ?,
                outcome = ?, status = ?,
                execution_cost = ?,
                pending_exit = ?, pending_exit_reason = ?
            WHERE position_id = ?""",
            (
                pos.exit_timestamp, pos.exit_price, pos.exit_reason,
                pos.market_resolved_to, pos.pnl, pos.pnl_percent,
                pos.outcome.value, pos.status.value,
                pos.execution_cost,
                pos.pending_exit, pos.pending_exit_reason,
                pos.position_id,
            ),
        )
        await self._db.db.commit()

    async def get_open_positions(
        self, market_duration: Optional[int] = None,
    ) -> List[PaperPosition]:
        if market_duration is not None:
            cursor = await self._db.db.execute(
                "SELECT * FROM paper_positions WHERE status = 'OPEN' AND market_duration = ? ORDER BY entry_timestamp",
                (market_duration,),
            )
        else:
            cursor = await self._db.db.execute(
                "SELECT * FROM paper_positions WHERE status = 'OPEN' ORDER BY entry_timestamp"
            )
        rows = await cursor.fetchall()
        cols = [d[0] for d in cursor.description]
        return [self._row_to_position(dict(zip(cols, row))) for row in rows]

    async def get_closed_positions(
        self, market_duration: Optional[int] = None, limit: int = 100,
    ) -> List[PaperPosition]:
        if market_duration is not None:
            cursor = await self._db.db.execute(
                "SELECT * FROM paper_positions WHERE status = 'CLOSED' AND market_duration = ? ORDER BY exit_timestamp DESC LIMIT ?",
                (market_duration, limit),
            )
        else:
            cursor = await self._db.db.execute(
                "SELECT * FROM paper_positions WHERE status = 'CLOSED' ORDER BY exit_timestamp DESC LIMIT ?",
                (limit,),
            )
        rows = await cursor.fetchall()
        cols = [d[0] for d in cursor.description]
        return [self._row_to_position(dict(zip(cols, row))) for row in rows]

    @staticmethod
    def _parse_ts(val: Union[str, datetime, None]) -> Optional[datetime]:
        """Parse a timestamp from SQLite (may be str or datetime)."""
        if val is None or isinstance(val, datetime):
            return val
        if isinstance(val, str):
            return datetime.fromisoformat(val.replace("Z", "+00:00"))
        return val

    @classmethod
    def _row_to_position(cls, row: dict) -> PaperPosition:
        return PaperPosition(
            position_id=row["position_id"],
            market_id=row["market_id"],
            condition_id=row["condition_id"],
            market_duration=row.get("market_duration", 900),
            entry_timestamp=cls._parse_ts(row["entry_timestamp"]),
            entry_direction=row["entry_direction"],
            entry_price=row["entry_price"],
            entry_size=row["entry_size"],
            entry_amount=row["entry_amount"],
            shares_held=row["shares_held"],
            entry_spread=row.get("entry_spread", 0.0),
            exit_timestamp=cls._parse_ts(row.get("exit_timestamp")),
            exit_price=row.get("exit_price"),
            exit_reason=row.get("exit_reason"),
            market_resolved_to=row.get("market_resolved_to"),
            pnl=row.get("pnl"),
            pnl_percent=row.get("pnl_percent"),
            outcome=TradeOutcome(row["outcome"]) if row.get("outcome") else TradeOutcome.PENDING,
            execution_cost=row.get("execution_cost", 0.0),
            status=PositionStatus(row["status"]) if row.get("status") else PositionStatus.OPEN,
            pending_exit=bool(row.get("pending_exit", False)),
            pending_exit_reason=row.get("pending_exit_reason"),
        )

    # ── Decisions ────────────────────────────────────────────────────

    async def insert_decision(self, rec: DecisionRecord) -> None:
        await self._db.db.execute(
            """INSERT INTO paper_decisions (
                timestamp, market_id, market_duration, time_remaining_pct,
                btc_price, strike_price, yes_price, no_price, spread,
                p_model, p_adjusted, p_blended, p_blended_raw, blend_alpha,
                momentum_logit, t_eff_seconds, vol_raw, vol_scaled, raw_action,
                edge_yes, edge_no, kelly_yes, kelly_no, size_tier,
                hypothetical_action, hypothetical_tier,
                hysteresis_prior_state, hysteresis_new_state,
                hysteresis_transition, hysteresis_in_hold,
                hold_override_active, hold_override_suppressed_action,
                entry_fee_estimate, exit_fee_estimate,
                edge_yes_net, edge_no_net, fee_pct_of_edge,
                btc_momentum, ema_trend, volume_ratio, vol_adjusted_distance,
                liquidity_status, estimated_slippage, execution_cost,
                final_action, final_size, vetoed_by, position_id,
                confirmation_status, kelly_bet_amount
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                rec.timestamp, rec.market_id, rec.market_duration, rec.time_remaining_pct,
                rec.btc_price, rec.strike_price, rec.yes_price, rec.no_price, rec.spread,
                rec.p_model, rec.p_adjusted, rec.p_blended, rec.p_blended_raw, rec.blend_alpha,
                rec.momentum_logit, rec.t_eff_seconds, rec.vol_raw, rec.vol_scaled, rec.raw_action,
                rec.edge_yes, rec.edge_no, rec.kelly_yes, rec.kelly_no, rec.size_tier,
                rec.hypothetical_action, rec.hypothetical_tier,
                rec.hysteresis_prior_state, rec.hysteresis_new_state,
                rec.hysteresis_transition.value, rec.hysteresis_in_hold,
                rec.hold_override_active, rec.hold_override_suppressed_action,
                rec.entry_fee_estimate, rec.exit_fee_estimate,
                rec.edge_yes_net, rec.edge_no_net, rec.fee_pct_of_edge,
                rec.btc_momentum, rec.ema_trend, rec.volume_ratio, rec.vol_adjusted_distance,
                rec.liquidity_status, rec.estimated_slippage, rec.execution_cost,
                rec.final_action.value, rec.final_size,
                rec.vetoed_by.value if rec.vetoed_by else None,
                rec.position_id,
                rec.confirmation_status,
                rec.kelly_bet_amount,
            ),
        )
        await self._db.db.commit()

    async def get_recent_decisions(self, limit: int = 50) -> List[DecisionRecord]:
        cursor = await self._db.db.execute(
            "SELECT * FROM paper_decisions ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        )
        rows = await cursor.fetchall()
        cols = [d[0] for d in cursor.description]
        return [self._row_to_decision(dict(zip(cols, row))) for row in rows]

    @staticmethod
    def _row_to_decision(row: dict) -> DecisionRecord:
        vetoed = row.get("vetoed_by")
        return DecisionRecord(
            timestamp=row["timestamp"],
            market_id=row["market_id"],
            market_duration=row.get("market_duration", 900),
            time_remaining_pct=row.get("time_remaining_pct", 0.0),
            btc_price=row.get("btc_price", 0.0),
            strike_price=row.get("strike_price", 0.0),
            yes_price=row.get("yes_price", 0.0),
            no_price=row.get("no_price", 0.0),
            spread=row.get("spread", 0.0),
            p_model=row.get("p_model", 0.0),
            p_adjusted=row.get("p_adjusted", 0.0),
            p_blended=row.get("p_blended", 0.0),
            p_blended_raw=row.get("p_blended_raw", 0.0),
            blend_alpha=row.get("blend_alpha", 0.0),
            momentum_logit=row.get("momentum_logit", 0.0),
            t_eff_seconds=row.get("t_eff_seconds", 0.0),
            vol_raw=row.get("vol_raw", 0.0),
            vol_scaled=row.get("vol_scaled", 0.0),
            raw_action=row["raw_action"],
            edge_yes=row.get("edge_yes", 0.0),
            edge_no=row.get("edge_no", 0.0),
            kelly_yes=row.get("kelly_yes", 0.0),
            kelly_no=row.get("kelly_no", 0.0),
            size_tier=row.get("size_tier", ""),
            hypothetical_action=row.get("hypothetical_action", ""),
            hypothetical_tier=row.get("hypothetical_tier", ""),
            hysteresis_prior_state=row["hysteresis_prior_state"],
            hysteresis_new_state=row["hysteresis_new_state"],
            hysteresis_transition=HysteresisTransition(row["hysteresis_transition"]),
            hysteresis_in_hold=bool(row["hysteresis_in_hold"]),
            hold_override_active=bool(row.get("hold_override_active", False)),
            hold_override_suppressed_action=row.get("hold_override_suppressed_action"),
            entry_fee_estimate=row.get("entry_fee_estimate", 0.0),
            exit_fee_estimate=row.get("exit_fee_estimate", 0.0),
            edge_yes_net=row.get("edge_yes_net", 0.0),
            edge_no_net=row.get("edge_no_net", 0.0),
            fee_pct_of_edge=row.get("fee_pct_of_edge", 0.0),
            btc_momentum=row.get("btc_momentum", 0.0),
            ema_trend=row.get("ema_trend", "Flat"),
            volume_ratio=row.get("volume_ratio", 1.0),
            vol_adjusted_distance=row.get("vol_adjusted_distance", 0.0),
            liquidity_status=row.get("liquidity_status"),
            estimated_slippage=row.get("estimated_slippage"),
            execution_cost=row.get("execution_cost", 0.0),
            final_action=FinalAction(row["final_action"]),
            final_size=row.get("final_size"),
            vetoed_by=VetoReason(vetoed) if vetoed else None,
            position_id=row.get("position_id"),
            market_resolved_to=row.get("market_resolved_to"),
            confirmation_status=row.get("confirmation_status"),
            kelly_bet_amount=row.get("kelly_bet_amount"),
            hypothetical_yes_pnl=row.get("hypothetical_yes_pnl"),
            hypothetical_no_pnl=row.get("hypothetical_no_pnl"),
            veto_was_correct=row.get("veto_was_correct"),
        )

    # ── Counterfactuals ──────────────────────────────────────────────

    async def update_counterfactuals(
        self,
        market_id: str,
        resolved_to: str,
    ) -> None:
        """Backfill hypothetical P&L and veto correctness after market resolution."""
        cursor = await self._db.db.execute(
            """SELECT id, yes_price, no_price, raw_action, vetoed_by, final_action
               FROM paper_decisions WHERE market_id = ? AND market_resolved_to IS NULL""",
            (market_id,),
        )
        rows = await cursor.fetchall()

        for row in rows:
            row_id, yes_price, no_price, raw_action, vetoed_by, final_action = row
            yes_price = yes_price or 0.5
            no_price = no_price or 0.5

            # Hypothetical P&L if we had bought YES or NO at those prices
            hyp_yes = (1.0 - yes_price) if resolved_to == "YES" else (0.0 - yes_price)
            hyp_no = (1.0 - no_price) if resolved_to == "NO" else (0.0 - no_price)

            # Was the veto correct? A veto saved money if the hypothetical
            # trade in the raw_action direction would have lost.
            veto_correct = None
            if vetoed_by is not None:
                if raw_action == "BUY YES":
                    veto_correct = hyp_yes < 0
                elif raw_action == "BUY NO":
                    veto_correct = hyp_no < 0

            await self._db.db.execute(
                """UPDATE paper_decisions SET
                    market_resolved_to = ?,
                    hypothetical_yes_pnl = ?,
                    hypothetical_no_pnl = ?,
                    veto_was_correct = ?
                WHERE id = ?""",
                (resolved_to, hyp_yes, hyp_no, veto_correct, row_id),
            )

        await self._db.db.commit()

    # ── Account ──────────────────────────────────────────────────────

    async def load_account(
        self, market_duration: int = 900, starting_balance: float = 1000.0,
    ) -> PaperAccount:
        """Load account from DB, creating default if missing."""
        cursor = await self._db.db.execute(
            "SELECT * FROM paper_account WHERE market_duration = ?",
            (market_duration,),
        )
        row = await cursor.fetchone()
        if row is None:
            account = PaperAccount(
                market_duration=market_duration,
                starting_balance=starting_balance,
                current_balance=starting_balance,
                peak_balance=starting_balance,
            )
            await self.save_account(account)
            return account

        cols = [d[0] for d in cursor.description]
        d = dict(zip(cols, row))
        return self._row_to_account(d)

    @staticmethod
    def _row_to_account(d: dict) -> PaperAccount:
        return PaperAccount(
            market_duration=d.get("market_duration", 900),
            starting_balance=d["starting_balance"],
            current_balance=d["current_balance"],
            total_trades=d["total_trades"],
            winning_trades=d["winning_trades"],
            losing_trades=d["losing_trades"],
            total_pnl=d["total_pnl"],
            total_execution_costs=d.get("total_execution_costs", 0.0),
            max_drawdown=d["max_drawdown"],
            peak_balance=d["peak_balance"],
            last_updated=d.get("last_updated"),
        )

    async def save_account(self, account: PaperAccount) -> None:
        await self._db.db.execute(
            """INSERT INTO paper_account (
                market_duration, starting_balance, current_balance,
                total_trades, winning_trades, losing_trades,
                total_pnl, total_execution_costs,
                max_drawdown, peak_balance, last_updated
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(market_duration) DO UPDATE SET
                starting_balance = excluded.starting_balance,
                current_balance = excluded.current_balance,
                total_trades = excluded.total_trades,
                winning_trades = excluded.winning_trades,
                losing_trades = excluded.losing_trades,
                total_pnl = excluded.total_pnl,
                total_execution_costs = excluded.total_execution_costs,
                max_drawdown = excluded.max_drawdown,
                peak_balance = excluded.peak_balance,
                last_updated = excluded.last_updated""",
            (
                account.market_duration,
                account.starting_balance, account.current_balance,
                account.total_trades, account.winning_trades, account.losing_trades,
                account.total_pnl, account.total_execution_costs,
                account.max_drawdown, account.peak_balance,
                account.last_updated,
            ),
        )
        await self._db.db.commit()

    # ── Parameters ───────────────────────────────────────────────────

    async def insert_parameters(self, params: dict) -> int:
        """Snapshot current config parameters. Returns row ID."""
        cursor = await self._db.db.execute(
            """INSERT INTO paper_parameters (
                effective_from,
                kelly_fraction, min_edge,
                kelly_full_threshold, kelly_small_threshold,
                momentum_scale, momentum_max_logit,
                vol_scaling_factor,
                t_floor_seconds, blend_start_seconds, blend_end_seconds,
                hysteresis_entry_threshold, hysteresis_exit_threshold,
                hysteresis_flip_premium,
                full_position_size, small_position_size, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                datetime.utcnow(),
                params.get("kelly_fraction", 0.25),
                params.get("min_edge", 0.03),
                params.get("kelly_full_threshold", 0.04),
                params.get("kelly_small_threshold", 0.01),
                params.get("momentum_scale", 0.10),
                params.get("momentum_max_logit", 0.15),
                params.get("vol_scaling_factor", 1.8),
                params.get("t_floor_seconds", 30.0),
                params.get("blend_start_seconds", 180.0),
                params.get("blend_end_seconds", 60.0),
                params.get("hysteresis_entry_threshold", 0.04),
                params.get("hysteresis_exit_threshold", 0.005),
                params.get("hysteresis_flip_premium", 0.03),
                params.get("full_position_size", 50.0),
                params.get("small_position_size", 25.0),
                params.get("notes"),
            ),
        )
        await self._db.db.commit()
        return cursor.lastrowid
