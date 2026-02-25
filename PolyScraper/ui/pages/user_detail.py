"""User detail page for PolyScraper."""

import logging
from typing import Any, List, Optional, Union

from nicegui import ui, run

from api.models import ClosedPosition, Position
from api.polymarket import PolymarketAPI
from ui.theme import (
    OPEN_POSITIONS_COLUMNS,
    CLOSED_POSITIONS_COLUMNS,
    format_currency,
    format_percentage,
    pnl_color,
)

logger = logging.getLogger(__name__)


class UserDetailState:
    """State management for user detail page."""

    def __init__(self):
        self.open_positions: List[Position] = []
        self.closed_positions: List[ClosedPosition] = []
        self.filtered_open: List[Position] = []
        self.filtered_closed: List[ClosedPosition] = []
        self.is_loading = False
        self.current_tab = "open"  # "open" or "closed"
        self.filter_value = "All"
        self.sort_by = "cash_pnl"
        self.sort_desc = True
        # Statistics
        self.open_stats = {"winning": 0, "losing": 0, "cash_pnl": 0.0, "pct_pnl": 0.0}
        self.closed_stats = {"winning": 0, "losing": 0, "cash_pnl": 0.0, "pct_pnl": 0.0}


async def user_detail_page(wallet: str, username: str, is_verified: bool, status_label, progress_bar):
    """Render the user detail page."""
    state = UserDetailState()

    # PNL color CSS now handled globally via CUSTOM_CSS in theme.py

    with ui.column().classes("w-full px-4 gap-4"):
        # Back button
        ui.button(
            "Back to Leaderboard",
            icon="arrow_back",
            on_click=lambda: ui.navigate.to("/")
        ).props("flat")

        # User Summary Card
        with ui.card().classes("w-full"):
            ui.label("User Summary").classes("text-sm text-gray-400 uppercase tracking-wide mb-2")

            with ui.row().classes("w-full items-center gap-4 mb-2"):
                # Display username if available, otherwise show truncated wallet
                display_name = username if username else f"{wallet[:10]}..."
                username_label = ui.label(display_name).classes("text-xl font-bold text-gray-200")
                verified_badge = ui.badge("Verified").props("color=positive")
                verified_badge.visible = is_verified

            with ui.row().classes("w-full gap-4 items-center"):
                ui.label("Wallet:").classes("text-xs text-gray-500")
                wallet_short = f"{wallet[:6]}...{wallet[-4:]}"
                wallet_btn = ui.button(
                    wallet_short,
                    icon="content_copy",
                    on_click=lambda: copy_to_clipboard(wallet)
                ).props("flat dense")

                ui.label("Positions:").classes("text-xs text-gray-500 ml-4")
                positions_count_label = ui.label("—")

            # Statistics Cards
            with ui.row().classes("w-full gap-4 mt-4"):
                # Open Positions Stats Card
                with ui.element("div").classes("flex-1").style(
                    "background-color: #252525; border: 1px solid #333; border-radius: 8px; padding: 12px;"
                ):
                    ui.label("Open Positions").classes("text-xs text-gray-500 mb-2")
                    with ui.row().classes("gap-4 mb-1"):
                        open_winning_label = ui.label("Winning: —").classes("text-green-400")
                        open_losing_label = ui.label("Losing: —").classes("text-red-400")
                    open_cash_pnl_label = ui.label("Cash PNL: —").classes("text-xl font-bold")
                    open_pct_pnl_label = ui.label("% PNL: —").classes("text-xl font-bold")

                # Closed Positions Stats Card
                with ui.element("div").classes("flex-1").style(
                    "background-color: #252525; border: 1px solid #333; border-radius: 8px; padding: 12px;"
                ):
                    ui.label("Closed Positions").classes("text-xs text-gray-500 mb-2")
                    with ui.row().classes("gap-4 mb-1"):
                        closed_winning_label = ui.label("Winning: —").classes("text-green-400")
                        closed_losing_label = ui.label("Losing: —").classes("text-red-400")
                    closed_cash_pnl_label = ui.label("Cash PNL: —").classes("text-xl font-bold")
                    closed_pct_pnl_label = ui.label("% PNL: —").classes("text-xl font-bold")

        # Positions Card
        with ui.card().classes("w-full"):
            with ui.row().classes("w-full justify-between items-center mb-4"):
                # Tabs
                with ui.row().classes("gap-2"):
                    open_tab_btn = ui.button(
                        "Open Positions",
                        on_click=lambda: switch_tab("open")
                    ).props("flat unelevated").classes("bg-blue-900 text-blue-300 rounded px-3 py-1")
                    closed_tab_btn = ui.button(
                        "Closed Positions",
                        on_click=lambda: switch_tab("closed")
                    ).props("flat unelevated").classes("bg-gray-800 text-gray-500 rounded px-3 py-1")

                # Action buttons
                with ui.row().classes("gap-2"):
                    fetch_all_btn = ui.button("Fetch All", icon="sync").props("flat")
                    export_btn = ui.button("Export CSV", icon="download").props("flat")
                    export_btn.disable()

            # Filters row
            with ui.row().classes("w-full items-end gap-4 mb-4"):
                # Filter dropdown
                filter_select = ui.select(
                    label="Filter",
                    options=["All", "Profitable", "Losing"],
                    value="All",
                    on_change=lambda e: apply_filter(e.value),
                ).classes("w-32")

                # Sort dropdown
                sort_select = ui.select(
                    label="Sort by",
                    options=["Cash PNL", "% PNL", "Size"],
                    value="Cash PNL",
                    on_change=lambda e: apply_sort(e.value),
                ).classes("w-28")

                # Sort direction toggle
                sort_dir_btn = ui.button(
                    icon="arrow_downward",
                    on_click=lambda: toggle_sort_direction()
                ).props("flat round")

            # Positions table
            grid = ui.aggrid({
                "columnDefs": OPEN_POSITIONS_COLUMNS,
                "rowData": [],
                "defaultColDef": {
                    "resizable": True,
                    "sortable": True,
                },
            }).classes("w-full ag-theme-balham-dark").style("height: 600px;")

            # Position count
            count_label = ui.label("").classes("text-sm text-gray-400 text-center mt-2")

    # Helper functions
    def copy_to_clipboard(text: str):
        ui.run_javascript(f'navigator.clipboard.writeText("{text}")')
        ui.notify("Copied to clipboard", type="positive")

    def calculate_stats(positions, is_closed=False):
        """Calculate statistics for a list of positions."""
        if not positions:
            return {"winning": 0, "losing": 0, "cash_pnl": 0.0, "pct_pnl": 0.0}

        winning = 0
        losing = 0
        total_cash_pnl = 0.0
        total_initial_value = 0.0

        for pos in positions:
            if is_closed:
                pnl = pos.realized_pnl
                initial = pos.total_bought * pos.avg_price
            else:
                pnl = pos.cash_pnl
                initial = pos.initial_value

            if pnl > 0:
                winning += 1
            elif pnl < 0:
                losing += 1

            total_cash_pnl += pnl
            total_initial_value += initial

        # Weighted average % PNL
        pct_pnl = (total_cash_pnl / total_initial_value * 100) if total_initial_value > 0 else 0.0

        return {
            "winning": winning,
            "losing": losing,
            "cash_pnl": total_cash_pnl,
            "pct_pnl": pct_pnl
        }

    def update_stats_display():
        """Update the statistics labels with current data."""
        # Calculate and display open stats
        open_stats = calculate_stats(state.open_positions, is_closed=False)
        state.open_stats = open_stats

        open_winning_label.set_text(f"Winning: {open_stats['winning']}")
        open_losing_label.set_text(f"Losing: {open_stats['losing']}")

        open_cash_text = format_currency(open_stats['cash_pnl'], include_sign=True)
        open_cash_pnl_label.set_text(f"Cash PNL: {open_cash_text}")
        open_cash_pnl_label.classes(remove="text-green-400 text-red-400 text-gray-400")
        open_cash_pnl_label.classes(add=pnl_color(open_stats['cash_pnl']))

        open_pct_text = format_percentage(open_stats['pct_pnl'], include_sign=True)
        open_pct_pnl_label.set_text(f"% PNL: {open_pct_text}")
        open_pct_pnl_label.classes(remove="text-green-400 text-red-400 text-gray-400")
        open_pct_pnl_label.classes(add=pnl_color(open_stats['pct_pnl']))

        # Calculate and display closed stats
        closed_stats = calculate_stats(state.closed_positions, is_closed=True)
        state.closed_stats = closed_stats

        closed_winning_label.set_text(f"Winning: {closed_stats['winning']}")
        closed_losing_label.set_text(f"Losing: {closed_stats['losing']}")

        closed_cash_text = format_currency(closed_stats['cash_pnl'], include_sign=True)
        closed_cash_pnl_label.set_text(f"Cash PNL: {closed_cash_text}")
        closed_cash_pnl_label.classes(remove="text-green-400 text-red-400 text-gray-400")
        closed_cash_pnl_label.classes(add=pnl_color(closed_stats['cash_pnl']))

        closed_pct_text = format_percentage(closed_stats['pct_pnl'], include_sign=True)
        closed_pct_pnl_label.set_text(f"% PNL: {closed_pct_text}")
        closed_pct_pnl_label.classes(remove="text-green-400 text-red-400 text-gray-400")
        closed_pct_pnl_label.classes(add=pnl_color(closed_stats['pct_pnl']))

    def switch_tab(tab: str):
        state.current_tab = tab
        if tab == "open":
            open_tab_btn.classes(replace="bg-blue-900 text-blue-300 rounded px-3 py-1")
            closed_tab_btn.classes(replace="bg-gray-800 text-gray-500 rounded px-3 py-1")
            grid.options["columnDefs"] = OPEN_POSITIONS_COLUMNS
            sort_select.options = ["Cash PNL", "% PNL", "Size"]
        else:
            open_tab_btn.classes(replace="bg-gray-800 text-gray-500 rounded px-3 py-1")
            closed_tab_btn.classes(replace="bg-blue-900 text-blue-300 rounded px-3 py-1")
            grid.options["columnDefs"] = CLOSED_POSITIONS_COLUMNS
            sort_select.options = ["Cash PNL", "% PNL", "Size", "Date"]

        sort_select.value = "Cash PNL"
        sort_select.update()
        apply_filter(state.filter_value)

    def apply_filter(filter_value: str):
        state.filter_value = filter_value

        if state.current_tab == "open":
            base_positions = state.open_positions.copy()
            if filter_value == "Profitable":
                state.filtered_open = [p for p in base_positions if p.cash_pnl > 0]
            elif filter_value == "Losing":
                state.filtered_open = [p for p in base_positions if p.cash_pnl < 0]
            else:
                state.filtered_open = base_positions
        else:
            base_positions = state.closed_positions.copy()
            if filter_value == "Profitable":
                state.filtered_closed = [p for p in base_positions if p.realized_pnl > 0]
            elif filter_value == "Losing":
                state.filtered_closed = [p for p in base_positions if p.realized_pnl < 0]
            else:
                state.filtered_closed = base_positions

        apply_sort(sort_select.value)

    def apply_sort(sort_value: str):
        if state.current_tab == "open":
            sort_map = {
                "Cash PNL": "cash_pnl",
                "% PNL": "percent_pnl",
                "Size": "size",
            }
            state.sort_by = sort_map.get(sort_value, "cash_pnl")
            state.filtered_open.sort(
                key=lambda p: getattr(p, state.sort_by, 0),
                reverse=state.sort_desc
            )
            update_open_grid(grid, state.filtered_open)
            showing = len(state.filtered_open)
        else:
            sort_map = {
                "Cash PNL": "realized_pnl",
                "% PNL": "percent_pnl",
                "Size": "total_bought",
                "Date": "timestamp",
            }
            state.sort_by = sort_map.get(sort_value, "realized_pnl")
            state.filtered_closed.sort(
                key=lambda p: getattr(p, state.sort_by, 0) or 0,
                reverse=state.sort_desc
            )
            update_closed_grid(grid, state.filtered_closed)
            showing = len(state.filtered_closed)

        total = len(state.open_positions) + len(state.closed_positions)
        count_label.set_text(f"Showing {showing} of {total} positions")

    def toggle_sort_direction():
        state.sort_desc = not state.sort_desc
        if state.sort_desc:
            sort_dir_btn.props(remove="icon=arrow_upward")
            sort_dir_btn.props(add="icon=arrow_downward")
        else:
            sort_dir_btn.props(remove="icon=arrow_downward")
            sort_dir_btn.props(add="icon=arrow_upward")
        apply_sort(sort_select.value)

    async def load_positions():
        """Load user positions (both open and closed)."""
        state.is_loading = True
        progress_bar.visible = True
        status_label.set_text(f"Loading positions for {wallet[:10]}...")

        try:
            # Fetch open positions
            status_label.set_text("Fetching open positions...")
            open_positions = await run.io_bound(fetch_open_positions, wallet, 500)
            state.open_positions = open_positions
            state.filtered_open = open_positions.copy()

            # Fetch closed positions
            status_label.set_text("Fetching closed positions...")
            closed_positions = await run.io_bound(fetch_closed_positions, wallet, 50)
            state.closed_positions = closed_positions
            state.filtered_closed = closed_positions.copy()

            total = len(open_positions) + len(closed_positions)

            # Update UI
            positions_count_label.set_text(str(total))

            switch_tab("open")
            update_stats_display()
            export_btn.enable()

            status_label.set_text(f"Loaded {len(open_positions)} open, {len(closed_positions)} closed positions")

        except Exception as e:
            logger.error(f"Error loading positions: {e}")
            status_label.set_text(f"Error: {e}")
            ui.notify(f"Error: {e}", type="negative")
        finally:
            state.is_loading = False
            progress_bar.visible = False

    async def fetch_all_positions():
        """Fetch ALL positions with pagination, showing real-time progress."""
        if state.is_loading:
            return

        state.is_loading = True
        fetch_all_btn.disable()
        export_btn.disable()
        progress_bar.visible = True
        progress_bar.set_value(0)

        try:
            # Fetch all open positions in batches
            all_open: List[Position] = []
            offset = 0
            while True:
                status_label.set_text(f"Fetching open positions... {len(all_open)} fetched")
                batch = await run.io_bound(fetch_open_positions_batch, wallet, offset)
                if not batch:
                    break
                all_open.extend(batch)
                offset += len(batch)
                # If we got fewer than the batch size, we're done
                if len(batch) < 500:
                    break

            state.open_positions = all_open
            state.filtered_open = all_open.copy()
            progress_bar.set_value(0.5)

            # Fetch all closed positions in batches
            all_closed: List[ClosedPosition] = []
            offset = 0
            while True:
                status_label.set_text(f"Fetching closed positions... {len(all_closed)} fetched")
                batch = await run.io_bound(fetch_closed_positions_batch, wallet, offset)
                if not batch:
                    break
                all_closed.extend(batch)
                offset += len(batch)
                # If we got fewer than the batch size, we're done
                if len(batch) < 50:
                    break

            state.closed_positions = all_closed
            state.filtered_closed = all_closed.copy()
            progress_bar.set_value(1.0)

            total = len(all_open) + len(all_closed)
            positions_count_label.set_text(str(total))

            # Refresh current tab
            apply_filter(state.filter_value)
            update_stats_display()
            export_btn.enable()

            status_label.set_text(f"Loaded all positions: {len(all_open)} open, {len(all_closed)} closed")
            ui.notify(f"Fetched {total} total positions", type="positive")

        except Exception as e:
            logger.error(f"Error fetching all positions: {e}")
            status_label.set_text(f"Error: {e}")
            ui.notify(f"Error: {e}", type="negative")
        finally:
            state.is_loading = False
            fetch_all_btn.enable()
            progress_bar.visible = False

    async def on_export():
        # Get current filtered positions based on tab
        if state.current_tab == "open":
            positions_to_export = state.filtered_open
        else:
            positions_to_export = state.filtered_closed

        if not positions_to_export:
            ui.notify("No data to export", type="warning")
            return

        from utils.export import export_positions_csv, export_closed_positions_csv
        from pathlib import Path
        import tempfile

        try:
            temp_dir = Path(tempfile.gettempdir())
            safe_wallet = wallet[:10]

            if state.current_tab == "open":
                filepath = await run.io_bound(
                    export_positions_csv,
                    positions_to_export,
                    safe_wallet,
                    temp_dir,
                )
            else:
                filepath = await run.io_bound(
                    export_closed_positions_csv,
                    positions_to_export,
                    safe_wallet,
                    temp_dir,
                )

            ui.download(str(filepath))
            ui.notify(f"Exported {len(positions_to_export)} positions", type="positive")
        except Exception as e:
            logger.error(f"Export error: {e}")
            ui.notify(f"Export error: {e}", type="negative")

    # Bind button events
    fetch_all_btn.on_click(fetch_all_positions)
    export_btn.on_click(on_export)

    # Initial load
    await load_positions()


def fetch_open_positions(wallet: str, limit: int) -> List[Position]:
    """Fetch open positions (blocking, runs in thread pool)."""
    api = PolymarketAPI()
    try:
        return api.get_user_positions(user_address=wallet, limit=limit)
    finally:
        api.close()


def fetch_closed_positions(wallet: str, limit: int) -> List[ClosedPosition]:
    """Fetch closed positions (blocking, runs in thread pool)."""
    api = PolymarketAPI()
    try:
        return api.get_closed_positions(user_address=wallet, limit=limit)
    finally:
        api.close()


def fetch_open_positions_batch(wallet: str, offset: int = 0) -> List[Position]:
    """Fetch a single batch of open positions (blocking)."""
    api = PolymarketAPI()
    try:
        return api.get_user_positions(user_address=wallet, limit=500, offset=offset)
    finally:
        api.close()


def fetch_closed_positions_batch(wallet: str, offset: int = 0) -> List[ClosedPosition]:
    """Fetch a single batch of closed positions (blocking)."""
    api = PolymarketAPI()
    try:
        return api.get_closed_positions(user_address=wallet, limit=50, offset=offset)
    finally:
        api.close()


def update_open_grid(grid, positions: List[Position]):
    """Update AG Grid with open position data."""
    row_data = []

    for pos in positions:
        initial_value = pos.avg_price * pos.size
        row_data.append({
            "market": pos.title or pos.condition_id[:20],
            "outcome": pos.outcome or f"#{pos.outcome_index}",
            "size": f"{pos.size:,.0f}",
            "avg_price": f"${pos.avg_price:.3f}",
            "cur_price": f"${pos.cur_price:.3f}",
            "initial_value": format_currency(initial_value),
            "value": format_currency(pos.current_value),
            "cash_pnl": format_currency(pos.cash_pnl, include_sign=True),
            "pct_pnl": format_percentage(pos.percent_pnl * 100, include_sign=True),
        })

    grid.options["rowData"] = row_data
    grid.update()


def format_end_date(end_date: Optional[str]) -> str:
    """Format end date string for display."""
    if not end_date:
        return "—"
    try:
        # Try to parse and format the date
        from datetime import datetime
        dt = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
        return dt.strftime("%b %d, %Y")
    except (ValueError, AttributeError):
        return end_date[:10] if end_date else "—"


def update_closed_grid(grid, positions: List[ClosedPosition]):
    """Update AG Grid with closed position data."""
    row_data = []

    for pos in positions:
        total_bet = pos.total_bought * pos.avg_price
        row_data.append({
            "end_date": format_end_date(pos.end_date),
            "market": pos.title or pos.condition_id[:20],
            "outcome": pos.outcome or f"#{pos.outcome_index}",
            "size": f"{pos.total_bought:,.0f}",
            "avg_price": f"${pos.avg_price:.3f}",
            "total_bet": format_currency(total_bet),
            "payout": format_currency(pos.realized_pnl + total_bet),
            "cash_pnl": format_currency(pos.realized_pnl, include_sign=True),
            "pct_pnl": format_percentage(pos.percent_pnl * 100, include_sign=True),
        })

    grid.options["rowData"] = row_data
    grid.update()
