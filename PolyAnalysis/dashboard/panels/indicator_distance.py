"""Distance to Strike % indicator panel."""
from typing import Callable
from nicegui import ui
from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.components.panel_card import panel_card
from PolyAnalysis.dashboard.components.drill_down import drill_down_dialog
from PolyAnalysis.dashboard.components.charts import (
    sparkline,
    line_chart,
    consume_chart_push_slot,
    mark_chart_pushed,
    series_signature,
    update_sparkline_figure,
)
from PolyAnalysis.indicators.calculator import distance_to_strike_pct
from PolyAnalysis.dashboard.panels._snapshot_utils import get_chart_deduped_snapshots


def _distance_pct_series(state: DashboardState) -> tuple:
    """Compute distance to strike % time series from snapshots."""
    times, dists = [], []

    for s in get_chart_deduped_snapshots(state):
        btc = s.get("btc_price")
        strike = s.get("strike_price")
        ts = s.get("timestamp")

        if btc and strike and strike > 0 and ts:
            try:
                dist = distance_to_strike_pct(btc, strike)
                times.append(ts)
                dists.append(dist)
            except (ValueError, ZeroDivisionError):
                pass

    return times, dists


def render_panel(state: DashboardState) -> Callable:
    times, dists = _distance_pct_series(state)
    current_val = f"{dists[-1]:.2f}%" if dists else "—"

    direction = "—"
    if dists:
        if dists[-1] > 0:
            direction = "Above strike"
        elif dists[-1] < 0:
            direction = "Below strike"
        else:
            direction = "At strike"

    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="Distance to Strike",
        kpi_value=current_val,
        kpi_label="% from strike",
        secondary_value=direction,
        secondary_label="Position",
        on_click=on_click,
    )

    plotly_el = None
    spark_fig = None
    if len(dists) >= 2:
        spark_fig = sparkline(times, dists, color="#f59e0b")
        with els.chart_container:
            plotly_el = ui.plotly(spark_fig).classes("w-full")
    chart_sig = [series_signature(times, dists)]

    _last_version = [-1]
    _last_chart_push = [0.0]
    if plotly_el is not None:
        mark_chart_pushed(_last_chart_push)

    def update():
        nonlocal plotly_el, spark_fig
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version
        t, d = _distance_pct_series(state)
        els.kpi_value.text = f"{d[-1]:.2f}%" if d else "—"

        if d:
            if d[-1] > 0:
                els.secondary_value.text = "Above strike"
            elif d[-1] < 0:
                els.secondary_value.text = "Below strike"
            else:
                els.secondary_value.text = "At strike"
        else:
            els.secondary_value.text = "—"

        sig = series_signature(t, d)
        if sig == chart_sig[0]:
            return
        if len(d) >= 2:
            if spark_fig is None:
                spark_fig = sparkline(t, d, color="#f59e0b")
            else:
                update_sparkline_figure(spark_fig, t, d, color="#f59e0b")
            if plotly_el:
                if not consume_chart_push_slot(_last_chart_push):
                    return
                plotly_el.update_figure(spark_fig)
            else:
                els.chart_container.clear()
                with els.chart_container:
                    plotly_el = ui.plotly(spark_fig).classes("w-full")
                mark_chart_pushed(_last_chart_push)
            chart_sig[0] = sig
        elif plotly_el:
            els.chart_container.clear()
            plotly_el = None
            spark_fig = None
            chart_sig[0] = sig

    return update


def _build_drill_down(state: DashboardState) -> ui.dialog:
    def content():
        times, dists = _distance_pct_series(state)
        if dists:
            fig = line_chart(times, dists, title="Distance to Strike %",
                           color="#f59e0b", y_label="Percentage (%)")
            ui.plotly(fig).classes("w-full")
        else:
            ui.label("No distance data in selected range.").classes("text-gray-500")

    return drill_down_dialog("Distance to Strike %", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
