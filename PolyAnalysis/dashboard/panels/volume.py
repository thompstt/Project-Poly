"""Volume Tracker summary panel and drill-down."""
from typing import Callable
from nicegui import ui
from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.components.panel_card import panel_card
from PolyAnalysis.dashboard.components.drill_down import drill_down_dialog
from PolyAnalysis.dashboard.components.charts import (
    sparkline,
    bar_chart,
    consume_chart_push_slot,
    mark_chart_pushed,
    series_signature,
    update_sparkline_figure,
)
from PolyAnalysis.dashboard.panels._snapshot_utils import get_chart_volume_total_series
from PolyAnalysis.indicators.calculator import volume_trend_ratio


def _volume_series(state: DashboardState) -> tuple:
    return get_chart_volume_total_series(state)


def _volume_ratio(state: DashboardState) -> float | None:
    """Recent volume / session average."""
    times, totals = _volume_series(state)
    if len(totals) < 2:
        return None
    session_avg = sum(totals) / len(totals)
    return volume_trend_ratio(totals[-1], session_avg)


def render_panel(state: DashboardState) -> Callable:
    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="Volume",
        kpi_value=f"${state.total_volume:,.0f}" if state.total_volume else "—",
        kpi_label="Total volume",
        on_click=on_click,
    )

    ratio = _volume_ratio(state)
    if ratio is not None:
        els.secondary_value.text = f"{ratio:.1f}x avg"
        els.secondary_label.text = "vs session"
        if ratio > 1.5:
            els.secondary_value.classes(add="text-green-400")
        elif ratio < 0.7:
            els.secondary_value.classes(add="text-red-400")

    plotly_el = None
    spark_fig = None
    times, totals = _volume_series(state)
    chart_sig = [series_signature(times, totals)]
    if len(totals) >= 2:
        spark_fig = sparkline(times, totals, color="#22c55e")
        with els.chart_container:
            plotly_el = ui.plotly(spark_fig).classes("w-full")
    _last_chart_push = [0.0]
    if plotly_el is not None:
        mark_chart_pushed(_last_chart_push)

    _last_version = [-1]

    def update():
        nonlocal plotly_el, spark_fig
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version
        els.kpi_value.text = f"${state.total_volume:,.0f}" if state.total_volume else "—"
        t, tot = _volume_series(state)
        sig = series_signature(t, tot)
        if len(tot) >= 2:
            if sig != chart_sig[0]:
                if spark_fig is None:
                    spark_fig = sparkline(t, tot, color="#22c55e")
                else:
                    update_sparkline_figure(spark_fig, t, tot, color="#22c55e")
                if plotly_el:
                    if consume_chart_push_slot(_last_chart_push):
                        plotly_el.update_figure(spark_fig)
                        chart_sig[0] = sig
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

        ratio = _volume_ratio(state)
        if ratio is not None:
            els.secondary_value.text = f"{ratio:.1f}x avg"
            for c in ("text-green-400", "text-red-400"):
                els.secondary_value.classes(remove=c)
            if ratio > 1.5:
                els.secondary_value.classes(add="text-green-400")
            elif ratio < 0.7:
                els.secondary_value.classes(add="text-red-400")

    return update


def _build_drill_down(state: DashboardState) -> ui.dialog:
    def content():
        times, totals = _volume_series(state)
        if totals:
            fig = bar_chart(times, totals, color="#22c55e")
            ui.plotly(fig).classes("w-full")
        else:
            ui.label("No volume data.").classes("text-gray-500")

    return drill_down_dialog("Volume Tracker", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
