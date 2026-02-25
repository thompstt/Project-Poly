"""Up / Under price panel — side-by-side probability gauges."""
from typing import Callable
from nicegui import ui
from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.components.drill_down import drill_down_dialog
from PolyAnalysis.dashboard.components.charts import multi_line_chart
from PolyAnalysis.dashboard.panels._snapshot_utils import get_chart_yes_no_series


def _latest_prices(state: DashboardState) -> tuple[float | None, float | None]:
    """Return (up_price, under_price) from latest snapshot."""
    if not state.snapshots:
        return None, None
    latest = state.snapshots[0]
    return latest.get("yes_price"), latest.get("no_price")


def _price_series(state: DashboardState) -> tuple[list[str], list[float], list[float]]:
    """Return (times, up_prices, under_prices) from dedup'd snapshots."""
    return get_chart_yes_no_series(state)


def _gauge_color(price: float) -> str:
    """Return CSS color string based on probability strength."""
    if price >= 0.7:
        return "color: #22c55e"  # strong green
    if price >= 0.5:
        return "color: #86efac"  # light green
    if price >= 0.3:
        return "color: #fbbf24"  # amber
    return "color: #ef4444"  # red


def _bar_width_pct(price: float) -> float:
    """Clamp price to 5-95% for visual bar width."""
    return max(5.0, min(95.0, price * 100))


def render_panel(state: DashboardState) -> Callable:
    up, under = _latest_prices(state)

    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    card = ui.card().classes(
        "cursor-pointer hover:bg-gray-800 transition-colors p-4"
    ).style("min-height: 200px;")
    card.on("click", on_click)

    with card:
        title_el = ui.label("Up / Under").classes(
            "text-sm text-gray-400 uppercase tracking-wide"
        )

        # Side-by-side gauges
        with ui.row().classes("w-full mt-2 gap-4 justify-center"):
            # UP gauge
            with ui.column().classes("items-center flex-1"):
                up_label = ui.label("UP").classes("text-xs text-gray-500 tracking-wider")
                up_val = ui.label(
                    f"{up:.4f}" if up is not None else "—"
                ).classes("text-2xl font-bold")
                if up is not None:
                    up_val.style(_gauge_color(up))
                up_pct = ui.label(
                    f"{up * 100:.1f}%" if up is not None else ""
                ).classes("text-xs text-gray-500")

            # Divider
            ui.element("div").style(
                "width: 1px; background-color: #374151; align-self: stretch;"
            )

            # UNDER gauge
            with ui.column().classes("items-center flex-1"):
                under_label = ui.label("UNDER").classes("text-xs text-gray-500 tracking-wider")
                under_val = ui.label(
                    f"{under:.4f}" if under is not None else "—"
                ).classes("text-2xl font-bold")
                if under is not None:
                    under_val.style(_gauge_color(under))
                under_pct = ui.label(
                    f"{under * 100:.1f}%" if under is not None else ""
                ).classes("text-xs text-gray-500")

        # Probability bar
        bar_container = ui.element("div").classes("w-full mt-3").style(
            "height: 6px; border-radius: 3px; background-color: #374151; overflow: hidden; display: flex;"
        )
        up_width = _bar_width_pct(up) if up is not None else 50.0
        with bar_container:
            up_bar = ui.element("div").style(
                f"width: {up_width}%; background-color: #22c55e; height: 100%;"
            )
            under_bar = ui.element("div").style(
                f"width: {100 - up_width}%; background-color: #ef4444; height: 100%;"
            )

    _last_version = [-1]

    def update():
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version

        u, d = _latest_prices(state)

        up_val.text = f"{u:.4f}" if u is not None else "—"
        under_val.text = f"{d:.4f}" if d is not None else "—"
        up_pct.text = f"{u * 100:.1f}%" if u is not None else ""
        under_pct.text = f"{d * 100:.1f}%" if d is not None else ""

        if u is not None:
            up_val.style(_gauge_color(u))
        if d is not None:
            under_val.style(_gauge_color(d))

        w = _bar_width_pct(u) if u is not None else 50.0
        up_bar.style(f"width: {w}%; background-color: #22c55e; height: 100%;")
        under_bar.style(f"width: {100 - w}%; background-color: #ef4444; height: 100%;")

    return update


def _build_drill_down(state: DashboardState) -> ui.dialog:
    def content():
        times, ups, unders = _price_series(state)
        if ups:
            fig = multi_line_chart(
                [
                    {"x": times, "y": ups, "name": "Up", "color": "#22c55e"},
                    {"x": times, "y": unders, "name": "Under", "color": "#ef4444"},
                ],
                title="Up vs Under Price",
            )
            ui.plotly(fig).classes("w-full")
        else:
            ui.label("No price data.").classes("text-gray-500")

    return drill_down_dialog("Up / Under", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
