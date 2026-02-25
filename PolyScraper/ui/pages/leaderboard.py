"""Leaderboard page for PolyScraper."""

import logging
from typing import List

from nicegui import ui, run

from api.models import LeaderboardEntry
from api.polymarket import PolymarketAPI
from config import (
    Category,
    TimePeriod,
    OrderBy,
    DEFAULT_LEADERBOARD_LIMIT,
)
from ui.theme import (
    LEADERBOARD_COLUMNS,
    format_currency,
)

logger = logging.getLogger(__name__)


class LeaderboardState:
    """State management for leaderboard page."""

    def __init__(self):
        self.entries: List[LeaderboardEntry] = []
        self.is_loading = False


async def leaderboard_page(status_label, progress_bar):
    """Render the leaderboard page."""
    state = LeaderboardState()

    # Main content
    with ui.column().classes("w-full max-w-screen-2xl mx-auto p-4 gap-4"):
        # Configuration Card
        with ui.card().classes("w-full"):
            ui.label("Configuration").classes("text-sm text-gray-400 uppercase tracking-wide mb-2")

            with ui.row().classes("w-full items-end gap-4 flex-wrap"):
                # Top Users
                top_users_input = ui.number(
                    label="Top Users",
                    value=DEFAULT_LEADERBOARD_LIMIT,
                    min=1,
                    max=1000,
                ).classes("w-24")

                # Category
                category_select = ui.select(
                    label="Category",
                    options=[c.value for c in Category],
                    value=Category.OVERALL.value,
                ).classes("w-36")

                # Timeframe
                timeframe_select = ui.select(
                    label="Timeframe",
                    options=[t.value for t in TimePeriod],
                    value=TimePeriod.WEEK.value,
                ).classes("w-28")

                # Sort by
                with ui.column().classes("gap-1"):
                    ui.label("Sort by").classes("text-xs text-gray-400")
                    sort_toggle = ui.toggle(
                        {OrderBy.PNL.value: "PNL", OrderBy.VOLUME.value: "Volume"},
                        value=OrderBy.PNL.value,
                    )

                # Fetch button
                fetch_button = ui.button("Fetch Data", icon="download")

        # Leaderboard Card
        with ui.card().classes("w-full"):
            with ui.row().classes("w-full justify-between items-center mb-2"):
                ui.label("Leaderboard").classes("text-sm text-gray-400 uppercase tracking-wide")
                export_btn = ui.button("Export CSV", icon="download").props("flat")
                export_btn.disable()

            # AG Grid table
            grid = ui.aggrid({
                "columnDefs": LEADERBOARD_COLUMNS,
                "rowData": [],
                "rowSelection": "single",
                "defaultColDef": {
                    "resizable": True,
                    "sortable": True,
                },
            }).classes("w-full ag-theme-balham-dark").style("height: 550px;")

            ui.label("Click on a row to view user details").classes(
                "text-xs text-gray-500 text-center mt-2"
            )

    # Event handlers
    async def on_fetch_click():
        if state.is_loading:
            return
        state.is_loading = True

        fetch_button.disable()
        export_btn.disable()
        progress_bar.visible = True
        progress_bar.set_value(0)
        status_label.set_text("Fetching traders...")

        try:
            limit = int(top_users_input.value or DEFAULT_LEADERBOARD_LIMIT)
            category = Category(category_select.value)
            time_period = TimePeriod(timeframe_select.value)
            order_by = OrderBy(sort_toggle.value)

            def on_progress(fetched: int, total: int):
                progress_bar.set_value(fetched / total if total > 0 else 0)
                status_label.set_text(f"Fetching traders... {fetched}/{total}")

            # Run API call in thread pool
            entries = await run.io_bound(
                fetch_leaderboard,
                category,
                time_period,
                order_by,
                limit,
                on_progress,
            )

            state.entries = entries
            update_grid(grid, entries)

            status_label.set_text(f"Loaded {len(entries)} traders")
            export_btn.enable()

        except Exception as e:
            logger.error(f"Fetch error: {e}")
            ui.notify(f"Error: {e}", type="negative")
            status_label.set_text(f"Error: {e}")
        finally:
            state.is_loading = False
            fetch_button.enable()
            progress_bar.visible = False

    async def on_row_click(e):
        """Handle row click to navigate to user detail."""
        row_data = e.args.get("data", {})
        wallet = row_data.get("wallet")
        username = row_data.get("username", "")
        verified = row_data.get("verified", "")
        if wallet:
            # URL encode username in case of special characters
            from urllib.parse import quote
            ui.navigate.to(f"/user/{wallet}?username={quote(username)}&verified={quote(verified)}")

    async def on_export():
        if not state.entries:
            ui.notify("No data to export", type="warning")
            return

        from utils.export import export_leaderboard_csv
        from config import Category, TimePeriod
        from pathlib import Path
        import tempfile

        try:
            category = Category(category_select.value)
            time_period = TimePeriod(timeframe_select.value)
            temp_dir = Path(tempfile.gettempdir())

            filepath = await run.io_bound(
                export_leaderboard_csv,
                state.entries,
                category,
                time_period,
                temp_dir,
            )
            ui.download(str(filepath))
            ui.notify(f"Exported {len(state.entries)} traders", type="positive")
        except Exception as e:
            logger.error(f"Export error: {e}")
            ui.notify(f"Export error: {e}", type="negative")

    # Bind events
    fetch_button.on_click(on_fetch_click)
    grid.on("cellClicked", on_row_click)
    export_btn.on_click(on_export)


def fetch_leaderboard(category, time_period, order_by, limit, progress_callback):
    """Fetch leaderboard data (blocking, runs in thread pool)."""
    api = PolymarketAPI()
    try:
        entries = api.get_leaderboard_paginated(
            category=category,
            time_period=time_period,
            order_by=order_by,
            total_limit=limit,
            progress_callback=progress_callback,
        )
        return entries
    finally:
        api.close()


def update_grid(grid, entries: List[LeaderboardEntry]):
    """Update AG Grid with entry data."""
    row_data = []
    for entry in entries:
        pnl_formatted = format_currency(entry.pnl, include_sign=True)
        volume_formatted = format_currency(entry.volume)

        row_data.append({
            "rank": entry.rank,
            "username": entry.username,
            "pnl": pnl_formatted,
            "volume": volume_formatted,
            "verified": "✓" if entry.verified_badge else "",
            "wallet": entry.proxy_wallet,  # Hidden, for navigation
        })

    grid.options["rowData"] = row_data
    grid.update()
