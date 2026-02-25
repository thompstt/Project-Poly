"""Global time range selector component."""
from nicegui import ui
from typing import Callable
from PolyAnalysis.dashboard.state import DashboardState

PRESETS = ["Market", "1H", "6H", "24H", "7D"]


def time_range_selector(state: DashboardState, on_change: Callable) -> None:
    """Render time range preset buttons.

    Args:
        state: Dashboard state (reads current preset).
        on_change: Callback when preset changes, receives preset string.
    """
    with ui.row().classes("items-center gap-1"):
        for preset in PRESETS:
            btn = ui.button(preset, on_click=lambda p=preset: on_change(p))
            btn.props("flat dense")
            if state.time_range.preset == preset:
                btn.classes("bg-primary text-white")
            else:
                btn.classes("text-gray-400")
