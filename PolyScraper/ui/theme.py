"""Theme and styling constants for PolyScraper."""

# Color palette
COLORS = {
    "primary": "#3b82f6",      # Blue
    "secondary": "#6366f1",    # Indigo
    "accent": "#8b5cf6",       # Violet
    "positive": "#22c55e",     # Green (profit)
    "negative": "#ef4444",     # Red (loss)
    "warning": "#f59e0b",      # Amber
    "info": "#06b6d4",         # Cyan
}

# Global dark-theme CSS injected via ui.add_css()
CUSTOM_CSS = """
.nicegui-content { background: #121212 !important; }
.q-card { background: #1e1e1e !important; border: 1px solid #333 !important; }

/* AG Grid dark overrides */
.ag-theme-balham-dark {
    --ag-background-color: #1e1e1e;
    --ag-header-background-color: #252525;
    --ag-odd-row-background-color: #1e1e1e;
    --ag-row-hover-color: #2a2a2a;
    --ag-border-color: #333;
    --ag-header-foreground-color: #9ca3af;
    --ag-foreground-color: #e5e7eb;
}

/* PNL cell coloring inside AG Grid */
.ag-cell.text-green-400 { color: #4ade80 !important; }
.ag-cell.text-red-400 { color: #f87171 !important; }
"""

# Leaderboard table columns
LEADERBOARD_COLUMNS = [
    {"field": "rank", "headerName": "Rank", "width": 70, "sortable": True},
    {"field": "username", "headerName": "Username", "width": 150, "sortable": True},
    {"field": "pnl", "headerName": "PNL", "width": 120, "sortable": True,
     "cellStyle": {"textAlign": "right"}},
    {"field": "volume", "headerName": "Volume", "width": 120, "sortable": True,
     "cellStyle": {"textAlign": "right"}},
    {"field": "verified", "headerName": "Verified", "width": 80},
]

# Cell class rules for PNL coloring
PNL_CELL_CLASS_RULES = {
    "text-green-400": "x && x.toString().includes('+')",
    "text-red-400": "x && x.toString().includes('-')",
}

# Open positions table columns
OPEN_POSITIONS_COLUMNS = [
    {"field": "market", "headerName": "Market", "width": 600, "sortable": True},
    {"field": "outcome", "headerName": "Outcome", "sortable": True},
    {"field": "size", "headerName": "Size", "sortable": True,
     "cellStyle": {"textAlign": "right"}},
    {"field": "avg_price", "headerName": "Avg Price", "sortable": True,
     "cellStyle": {"textAlign": "right"}},
    {"field": "cur_price", "headerName": "Cur Price", "sortable": True,
     "cellStyle": {"textAlign": "right"}},
    {"field": "initial_value", "headerName": "Initial Value", "sortable": True,
     "cellStyle": {"textAlign": "right"}},
    {"field": "value", "headerName": "Value", "sortable": True,
     "cellStyle": {"textAlign": "right"}},
    {"field": "cash_pnl", "headerName": "Cash PNL", "sortable": True,
     "cellStyle": {"textAlign": "right"}, "cellClassRules": PNL_CELL_CLASS_RULES},
    {"field": "pct_pnl", "headerName": "% PNL", "sortable": True,
     "cellStyle": {"textAlign": "right"}, "cellClassRules": PNL_CELL_CLASS_RULES},
]

# Closed positions table columns
CLOSED_POSITIONS_COLUMNS = [
    {"field": "market", "headerName": "Market", "width": 600, "sortable": True},
    {"field": "outcome", "headerName": "Outcome", "sortable": True},
    {"field": "size", "headerName": "Size", "sortable": True,
     "cellStyle": {"textAlign": "right"}},
    {"field": "avg_price", "headerName": "Avg Price", "sortable": True,
     "cellStyle": {"textAlign": "right"}},
    {"field": "total_bet", "headerName": "Total Bet", "sortable": True,
     "cellStyle": {"textAlign": "right"}},
    {"field": "payout", "headerName": "Payout", "sortable": True,
     "cellStyle": {"textAlign": "right"}},
    {"field": "cash_pnl", "headerName": "Cash PNL", "sortable": True,
     "cellStyle": {"textAlign": "right"}, "cellClassRules": PNL_CELL_CLASS_RULES},
    {"field": "pct_pnl", "headerName": "% PNL", "sortable": True,
     "cellStyle": {"textAlign": "right"}, "cellClassRules": PNL_CELL_CLASS_RULES},
    {"field": "end_date", "headerName": "End Date", "sortable": True},
]


def format_currency(value: float, include_sign: bool = False) -> str:
    """Format a number as currency."""
    if abs(value) >= 1_000_000:
        formatted = f"${abs(value) / 1_000_000:.2f}M"
    elif abs(value) >= 1_000:
        formatted = f"${abs(value) / 1_000:.1f}K"
    else:
        formatted = f"${abs(value):,.2f}"

    if value < 0:
        return f"-{formatted}"
    if include_sign and value > 0:
        return f"+{formatted}"
    return formatted


def format_percentage(value: float, include_sign: bool = False) -> str:
    """Format a number as percentage."""
    formatted = f"{abs(value):.1f}%"
    if value < 0:
        return f"-{formatted}"
    if include_sign and value > 0:
        return f"+{formatted}"
    return formatted


def pnl_color(value: float) -> str:
    """Return color class based on PNL value."""
    if value > 0:
        return "text-green-400"
    elif value < 0:
        return "text-red-400"
    return "text-gray-400"
