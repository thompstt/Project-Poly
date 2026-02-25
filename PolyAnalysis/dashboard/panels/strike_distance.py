"""Strike Distance summary panel and drill-down."""
from typing import Callable
from nicegui import ui
from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.components.panel_card import panel_card
from PolyAnalysis.dashboard.components.drill_down import drill_down_dialog
from PolyAnalysis.dashboard.components.charts import sparkline, line_chart
from PolyAnalysis.indicators.calculator import distance_to_strike_pct


def _distance_series(state: DashboardState) -> tuple:
    times, dists = [], []
    for s in sorted(state.snapshots, key=lambda x: x.get("timestamp", "")):
        btc = s.get("btc_price")
        strike = s.get("strike_price")
        ts = s.get("timestamp")
        if btc and strike and strike > 0 and ts:
            times.append(ts)
            dists.append(distance_to_strike_pct(btc, strike))
    return times, dists


def render_panel(state: DashboardState) -> Callable:
    times, dists = _distance_series(state)
    current = f"{dists[-1]:.2f}%" if dists else "—"
    direction = ""
    if dists:
        direction = "Above" if dists[-1] > 0 else "Below" if dists[-1] < 0 else "At strike"

    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="Strike Distance",
        kpi_value=current,
        kpi_label="Distance to strike",
        secondary_value=direction,
        on_click=on_click,
    )

    plotly_el = None
    if len(dists) >= 2:
        with els.chart_container:
            plotly_el = ui.plotly(sparkline(times, dists, color="#a78bfa")).classes("w-full")

    def update():
        nonlocal plotly_el
        t, d = _distance_series(state)
        els.kpi_value.text = f"{d[-1]:.2f}%" if d else "—"
        els.secondary_value.text = ("Above" if d[-1] > 0 else "Below" if d[-1] < 0 else "At strike") if d else ""
        if len(d) >= 2:
            fig = sparkline(t, d, color="#a78bfa")
            if plotly_el:
                plotly_el.update_figure(fig)
            else:
                els.chart_container.clear()
                with els.chart_container:
                    plotly_el = ui.plotly(fig).classes("w-full")

    return update


def _build_drill_down(state: DashboardState) -> ui.dialog:
    def content():
        times, dists = _distance_series(state)
        if dists:
            fig = line_chart(times, dists, title="Distance to Strike %", color="#a78bfa", y_label="%")
            ui.plotly(fig).classes("w-full")
        else:
            ui.label("No strike distance data.").classes("text-gray-500")

    return drill_down_dialog("Strike Distance", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
