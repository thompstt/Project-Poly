"""Paper trader dashboard panel."""

from datetime import timezone
from typing import Callable
from nicegui import ui

from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.indicators.ev_kelly import taker_fee_per_share
from PolyAnalysis.paper_trader.engine import PaperTraderEngine


def render_panel(
    state: DashboardState,
    engine: PaperTraderEngine,
    market_duration: int | None = None,
    show_toggle: bool = True,
) -> Callable[[], None]:
    """Render the paper trader dashboard panel.

    Args:
        state: Dashboard state.
        engine: Paper trader engine.
        market_duration: Fixed duration (300/900). If None, follows _get_duration().
        show_toggle: Whether to show the enable/disable toggle.

    Returns an update() closure called every 1s by ui.timer.
    """

    def _get_duration() -> int:
        if market_duration is not None:
            return market_duration
        return getattr(state, "selected_duration", 900)

    _last_version = [-1]
    _last_duration = [market_duration]  # track duration switches on detail tab

    # Container references
    balance_label = None
    pnl_label = None
    fees_label = None
    win_rate_label = None
    drawdown_label = None
    positions_container = None
    decision_container = None
    trades_table = None
    _positions_sig = [None]
    _decision_sig = [None]
    _trades_sig = [None]

    def _dur_label(dur: int) -> str:
        return "5M" if dur == 300 else "15M" if dur == 900 else ""

    with ui.card().classes("w-full"):
        # Header with toggle
        with ui.row().classes("w-full justify-between items-center"):
            title_label = ui.label(f"PAPER TRADER {_dur_label(_get_duration())}".strip()).classes("text-lg font-bold")
            if show_toggle:
                toggle = ui.switch(
                    "Enabled",
                    value=engine.is_enabled,
                    on_change=lambda e: engine.enable() if e.value else engine.disable(),
                )

        ui.separator()

        # Account summary row
        with ui.row().classes("w-full justify-between"):
            with ui.column().classes("items-center"):
                ui.label("Balance").classes("text-xs text-gray-500")
                balance_label = ui.label("$1,000.00").classes("text-xl font-bold")

            with ui.column().classes("items-center"):
                ui.label("P&L").classes("text-xs text-gray-500")
                pnl_label = ui.label("$0.00").classes("text-xl font-bold")

            with ui.column().classes("items-center"):
                ui.label("Fees").classes("text-xs text-gray-500")
                fees_label = ui.label("$0.00").classes("text-xl font-bold text-yellow-400")

            with ui.column().classes("items-center"):
                ui.label("Win Rate").classes("text-xs text-gray-500")
                win_rate_label = ui.label("--").classes("text-xl font-bold")

            with ui.column().classes("items-center"):
                ui.label("Drawdown").classes("text-xs text-gray-500")
                drawdown_label = ui.label("0.0%").classes("text-xl font-bold")

        ui.separator()

        # Open positions
        ui.label("OPEN POSITIONS").classes("text-sm font-semibold")
        positions_container = ui.column().classes("w-full")

        ui.separator()

        # Last decision
        ui.label("LAST DECISION").classes("text-sm font-semibold")
        decision_container = ui.row().classes("w-full gap-4")

        ui.separator()

        # Recent trades
        ui.label("RECENT TRADES").classes("text-sm font-semibold")
        trades_table = ui.column().classes("w-full")

    def update():
        cur_dur = _get_duration()
        duration_changed = cur_dur != _last_duration[0]
        if state.data_version == _last_version[0] and not duration_changed:
            return
        _last_version[0] = state.data_version
        if duration_changed:
            _last_duration[0] = cur_dur
            title_label.text = f"PAPER TRADER {_dur_label(cur_dur)}".strip()
            # Force position/trade re-render on duration switch
            _positions_sig[0] = None
            _trades_sig[0] = None
            _decision_sig[0] = None

        summary = engine.get_account_summary(market_duration=_get_duration())

        # Account summary
        balance_label.text = f"${summary['balance']:,.2f}"

        pnl = summary["total_pnl"]
        pnl_pct = summary["total_pnl_pct"]
        pnl_color = "text-green-400" if pnl >= 0 else "text-red-400"
        pnl_label.text = f"${pnl:+,.2f} ({pnl_pct:+.1f}%)"
        pnl_label.classes(replace=f"text-xl font-bold {pnl_color}")

        if summary["total_trades"] > 0:
            win_rate_label.text = f"{summary['win_rate']:.1f}%"
        else:
            win_rate_label.text = "--"

        drawdown_label.text = f"-{summary['max_drawdown']:.1f}%"

        fees_label.text = f"-${summary.get('total_taker_fees', 0):,.2f}"

        open_positions = engine.get_position_manager(_get_duration()).get_open_positions()
        pos_sig = tuple(
            (
                pos.market_id,
                pos.entry_direction,
                round(pos.entry_price, 6),
                round(pos.entry_amount, 2),
                pos.entry_timestamp,
            )
            for pos in open_positions
        )
        if pos_sig != _positions_sig[0]:
            _positions_sig[0] = pos_sig
            positions_container.clear()
            if not open_positions:
                with positions_container:
                    ui.label("No open positions").classes("text-gray-500 italic")
            else:
                for pos in open_positions:
                    with positions_container:
                        dir_color = "text-green-400" if pos.entry_direction == "YES" else "text-red-400"
                        est_payout = pos.shares_held * 1.0  # $1 per share if wins
                        est_pnl = est_payout - pos.entry_amount
                        payout_color = "text-green-400" if est_pnl >= 0 else "text-red-400"
                        ts_local = pos.entry_timestamp.replace(tzinfo=timezone.utc).astimezone() if pos.entry_timestamp else None
                        ts_str = ts_local.strftime("%H:%M:%S") if ts_local else "--"
                        with ui.row().classes("w-full justify-between items-center bg-gray-800 rounded p-2"):
                            ui.label(ts_str).classes("text-xs text-gray-400 w-16")
                            ui.label(f"{pos.entry_direction} @ {pos.entry_price:.4f}").classes(f"font-mono {dir_color}")
                            ui.label(f"${pos.entry_amount:.2f}").classes("text-sm")
                            ui.label(f"→ ${est_payout:.2f} ({est_pnl:+.2f})").classes(f"text-sm {payout_color}")

        # Last decision
        last_dec = engine.get_last_decision(market_duration=_get_duration())
        dec_sig = (
            (
                last_dec.final_action.value,
                last_dec.vetoed_by.value if last_dec.vetoed_by else None,
                round(last_dec.kelly_yes, 6),
                round(last_dec.kelly_no, 6),
                round(last_dec.edge_yes, 6),
                round(last_dec.edge_no, 6),
                last_dec.size_tier,
            )
            if last_dec
            else None
        )
        if dec_sig != _decision_sig[0]:
            _decision_sig[0] = dec_sig
            decision_container.clear()
            if last_dec:
                with decision_container:
                    action_text = last_dec.final_action.value
                    if last_dec.vetoed_by:
                        action_text = f"VETOED ({last_dec.vetoed_by.value})"
                    ui.label(f"Action: {action_text}").classes("text-xs")
                    best_kelly = max(last_dec.kelly_yes, last_dec.kelly_no)
                    best_edge = max(last_dec.edge_yes, last_dec.edge_no)
                    ui.label(f"Edge: {best_edge:.4f}").classes("text-xs")
                    ui.label(f"Kelly: {best_kelly:.4f}").classes("text-xs")
                    ui.label(f"Tier: {last_dec.size_tier}").classes("text-xs")
            else:
                with decision_container:
                    ui.label("Waiting for data...").classes("text-gray-500 italic text-xs")

        # Recent trades
        closed = engine.get_position_manager(_get_duration()).get_closed_positions(limit=5)
        trades_sig = tuple(
            (
                pos.market_id,
                pos.entry_timestamp,
                pos.entry_direction,
                pos.entry_size,
                pos.outcome.value if pos.outcome else None,
                round(pos.pnl, 2) if pos.pnl is not None else None,
            )
            for pos in closed
        )
        if trades_sig != _trades_sig[0]:
            _trades_sig[0] = trades_sig
            trades_table.clear()
            if not closed:
                with trades_table:
                    ui.label("No trades yet").classes("text-gray-500 italic")
            else:
                for pos in reversed(closed):
                    outcome_icon = "+" if pos.outcome.value == "WIN" else "-"
                    outcome_color = "text-green-400" if pos.outcome.value == "WIN" else "text-red-400"

                    # Compute taker fee for this trade
                    trade_fee = taker_fee_per_share(pos.entry_price) * pos.shares_held
                    if pos.exit_reason != "RESOLUTION" and pos.exit_price:
                        trade_fee += taker_fee_per_share(pos.exit_price) * pos.shares_held

                    with trades_table:
                        with ui.row().classes("w-full justify-between items-center"):
                            ts_local = pos.entry_timestamp.replace(tzinfo=timezone.utc).astimezone() if pos.entry_timestamp else None
                            ts_str = ts_local.strftime("%H:%M") if ts_local else "--"
                            ui.label(ts_str).classes("text-xs w-16")
                            ui.label(pos.market_id[-6:] if pos.market_id else "?").classes("text-xs text-gray-500 w-16 font-mono")
                            ui.label(pos.entry_direction).classes("text-sm w-12")
                            ui.label(pos.entry_size).classes("text-xs w-12")
                            pnl_text = f"${pos.pnl:+.2f}" if pos.pnl is not None else "--"
                            ui.label(pnl_text).classes(f"text-sm w-16 {outcome_color}")
                            ui.label(f"-${trade_fee:.2f}").classes("text-xs w-14 text-yellow-400")
                            ui.label(f"{outcome_icon} {pos.outcome.value}").classes(f"text-sm {outcome_color}")

    return update
