"""YES EMA panel with trend direction and drill-down."""
from typing import Callable
from nicegui import ui
from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.components.panel_card import panel_card
from PolyAnalysis.dashboard.components.drill_down import drill_down_dialog
from PolyAnalysis.dashboard.components.charts import (
    sparkline,
    consume_chart_push_slot,
    mark_chart_pushed,
    multi_line_chart,
    series_signature,
    update_sparkline_figure,
)
from PolyAnalysis.dashboard.panels._snapshot_utils import get_chart_deduped_yes_series
from PolyAnalysis.indicators.calculator import ema_trend


def _yes_ema_series(state: DashboardState, span: int = 20):
    """Return (times, yes_prices, ema_values) from dedup'd snapshots."""
    times, yes_prices = get_chart_deduped_yes_series(state)
    if not yes_prices:
        return [], [], []

    alpha = 2.0 / (span + 1)
    ema_values: list[float] = [yes_prices[0]]
    ema_value = yes_prices[0]
    for price in yes_prices[1:]:
        ema_value = alpha * price + (1 - alpha) * ema_value
        ema_values.append(ema_value)
    return times, yes_prices, ema_values


def _trend_badge(trend: str) -> tuple[str, str]:
    """Return (label_text, css_class) for a trend string."""
    if trend == "Up":
        return "\u25b2 Up", "color: #22c55e"
    elif trend == "Down":
        return "\u25bc Down", "color: #ef4444"
    return "\u2014 Flat", "color: #9ca3af"


def render_panel(state: DashboardState) -> Callable:
    times, yes_prices, ema_values = _yes_ema_series(state)

    cur_ema = ema_values[-1] if ema_values else None
    prev_ema = ema_values[-2] if len(ema_values) >= 2 else None
    cur_yes = yes_prices[-1] if yes_prices else None

    trend = ema_trend(cur_ema, prev_ema) if cur_ema is not None and prev_ema is not None else "Flat"
    badge_text, badge_style = _trend_badge(trend)

    secondary_label = ""
    if cur_yes is not None and cur_ema is not None:
        secondary_label = f"YES {cur_yes:.4f} vs EMA {cur_ema:.4f}"

    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="YES EMA",
        kpi_value=f"{cur_ema:.4f}" if cur_ema is not None else "\u2014",
        kpi_label="EMA value",
        secondary_value=badge_text,
        secondary_label=secondary_label,
        on_click=on_click,
    )

    # Apply trend color to secondary value
    els.secondary_value.style(badge_style)

    plotly_el = None
    spark_fig = None
    if len(ema_values) >= 2:
        spark_fig = sparkline(times, ema_values, color="#a855f7")
        with els.chart_container:
            plotly_el = ui.plotly(spark_fig).classes("w-full")
    chart_sig = [series_signature(times, ema_values)]

    _last_version = [-1]
    _last_chart_push = [0.0]
    if plotly_el is not None:
        mark_chart_pushed(_last_chart_push)

    def update():
        nonlocal plotly_el, spark_fig
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version

        t, yp, ev = _yes_ema_series(state)
        ce = ev[-1] if ev else None
        pe = ev[-2] if len(ev) >= 2 else None
        cy = yp[-1] if yp else None

        els.kpi_value.text = f"{ce:.4f}" if ce is not None else "\u2014"

        tr = ema_trend(ce, pe) if ce is not None and pe is not None else "Flat"
        bt, bs = _trend_badge(tr)
        els.secondary_value.text = bt
        els.secondary_value.style(bs)

        if cy is not None and ce is not None:
            els.secondary_label.text = f"YES {cy:.4f} vs EMA {ce:.4f}"

        sig = series_signature(t, ev)
        if sig == chart_sig[0]:
            return
        if len(ev) >= 2:
            if spark_fig is None:
                spark_fig = sparkline(t, ev, color="#a855f7")
            else:
                update_sparkline_figure(spark_fig, t, ev, color="#a855f7")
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
        times, yes_prices, ema_values = _yes_ema_series(state)
        if yes_prices:
            fig = multi_line_chart(
                [
                    {"x": times, "y": yes_prices, "name": "YES Price", "color": "#3b82f6"},
                    {"x": times, "y": ema_values, "name": "EMA", "color": "#a855f7"},
                ],
                title="YES Price vs EMA",
            )
            ui.plotly(fig).classes("w-full")
        else:
            ui.label("No YES price data.").classes("text-gray-500")

    return drill_down_dialog("YES EMA", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
