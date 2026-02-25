#!/usr/bin/env python3
"""
PolyScraper - Polymarket Leaderboard Analyzer
A tool for analyzing Polymarket leaderboard data.
"""

import logging
import sys
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent))

from config import APP_NAME, LOG_DIR, LOG_FILE, LOG_FORMAT


def setup_logging():
    """Configure application logging."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format=LOG_FORMAT,
        handlers=[
            logging.FileHandler(LOG_FILE),
            logging.StreamHandler(),
        ],
    )


# Setup logging before NiceGUI imports
setup_logging()
logger = logging.getLogger(__name__)
logger.info(f"Starting {APP_NAME}...")

# Import NiceGUI
from nicegui import ui

# Import page content functions
from ui.pages.leaderboard import leaderboard_page
from ui.pages.user_detail import user_detail_page
from ui.theme import COLORS, CUSTOM_CSS


def setup_theme():
    """Apply custom theme colors and dark CSS - must be called inside a page context."""
    ui.colors(
        primary=COLORS["primary"],
        secondary=COLORS["secondary"],
        accent=COLORS["accent"],
        positive=COLORS["positive"],
        negative=COLORS["negative"],
        warning=COLORS["warning"],
        info=COLORS["info"],
    )
    ui.add_css(CUSTOM_CSS)


def create_header():
    """Create the app header."""
    with ui.header().classes("bg-[#1a1a1a] items-center justify-between px-6 py-2"):
        with ui.row().classes("items-center gap-3"):
            ui.link(APP_NAME, "/").classes("text-xl font-bold no-underline text-gray-200")
            ui.label("Polymarket Leaderboard Analyzer").classes("text-xs text-gray-500")


def create_footer(status_label, progress_bar):
    """Create the app footer with status area."""
    with ui.footer().classes("bg-[#1a1a1a] px-6 py-2"):
        with ui.row().classes("w-full items-center gap-4"):
            status_label
            progress_bar


@ui.page("/")
async def index():
    """Main leaderboard page."""
    setup_theme()
    create_header()

    # Status elements for footer
    status_label = ui.label("Ready").classes("text-sm text-gray-400")
    progress_bar = ui.linear_progress(value=0, show_value=False).classes("w-64")
    progress_bar.visible = False

    await leaderboard_page(status_label, progress_bar)
    create_footer(status_label, progress_bar)


@ui.page("/user/{wallet}")
async def user_page(wallet: str, username: str = "", verified: str = ""):
    """User detail page."""
    setup_theme()
    create_header()

    # Status elements for footer
    status_label = ui.label("Ready").classes("text-sm text-gray-400")
    progress_bar = ui.linear_progress(value=0, show_value=False).classes("w-64")
    progress_bar.visible = False

    await user_detail_page(wallet, username, verified == "✓", status_label, progress_bar)
    create_footer(status_label, progress_bar)


ui.run(
    title=APP_NAME,
    dark=True,
    reload=False,
    port=8080,
)
