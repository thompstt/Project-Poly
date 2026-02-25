"""Historical Volatility indicator panel."""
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
from PolyAnalysis.dashboard.panels._snapshot_utils import get_chart_volatility_series


def _vol_series(state: DashboardState) -> tuple:
    """Compute volatility time series from snapshots."""
    return get_chart_volatility_series(state)


def render_panel(state: DashboardState) -> Callable:
    times, vols = _vol_series(state)
    current_val = f"{vols[-1]:.1%}" if vols else "—"

    change_str = "—"
    if len(vols) >= 2:
        change = vols[-1] - vols[0]
        sign = "+" if change >= 0 else ""
        change_str = f"{sign}{change:.1%}"

    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="Historical Volatility",
        kpi_value=current_val,
        kpi_label="Annualized vol",
        secondary_value=change_str,
        secondary_label="Change in range",
        on_click=on_click,
    )

    plotly_el = None
    spark_fig = None
    if len(vols) >= 2:
        spark_fig = sparkline(times, vols, color="#ef4444")
        with els.chart_container:
            plotly_el = ui.plotly(spark_fig).classes("w-full")
    chart_sig = [series_signature(times, vols)]

    _last_version = [-1]
    _last_chart_push = [0.0]
    if plotly_el is not None:
        mark_chart_pushed(_last_chart_push)

    def update():
        nonlocal plotly_el, spark_fig
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version
        t, v = _vol_series(state)
        els.kpi_value.text = f"{v[-1]:.1%}" if v else "—"

        if len(v) >= 2:
            change = v[-1] - v[0]
            sign = "+" if change >= 0 else ""
            els.secondary_value.text = f"{sign}{change:.1%}"
        else:
            els.secondary_value.text = "—"

        sig = series_signature(t, v)
        if sig == chart_sig[0]:
            return
        if len(v) >= 2:
            if spark_fig is None:
                spark_fig = sparkline(t, v, color="#ef4444")
            else:
                update_sparkline_figure(spark_fig, t, v, color="#ef4444")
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
        times, vols = _vol_series(state)
        if vols:
            fig = line_chart(times, vols, title="Historical Volatility",
                           color="#ef4444", y_label="Volatility")
            ui.plotly(fig).classes("w-full")
        else:
            ui.label("No volatility data in selected range.").classes("text-gray-500")

    return drill_down_dialog("Historical Volatility", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
