"""BTC Momentum indicator panel."""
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
from PolyAnalysis.dashboard.panels._snapshot_utils import get_chart_deduped_btc_series

DEFAULT_LOOKBACK = 20


def _momentum_color(mom: float, btc_price: float, strike: float) -> str:
    """Return tailwind class based on momentum direction relative to strike."""
    if btc_price < strike:
        # Below strike: positive momentum = green (moving toward), negative = red
        return "text-green-400" if mom >= 0 else "text-red-400"
    else:
        # Above strike: positive = green, negative = yellow
        return "text-green-400" if mom >= 0 else "text-yellow-400"


def _momentum_series(state: DashboardState, lookback: int = DEFAULT_LOOKBACK) -> tuple:
    """Compute momentum time series from snapshots."""
    all_times, prices = get_chart_deduped_btc_series(state)
    times: list[str] = []
    momentums: list[float] = []
    for i in range(lookback + 1, len(prices)):
        old = prices[i - lookback]
        new = prices[i]
        if old:
            times.append(all_times[i])
            momentums.append((new - old) / old * 100.0)

    return times, momentums


def render_panel(state: DashboardState) -> Callable:
    times, moms = _momentum_series(state)
    _, prices = get_chart_deduped_btc_series(state)

    current_val = "—"
    secondary_val = "—"
    if moms and len(prices) >= 2:
        sign = "+" if moms[-1] >= 0 else ""
        current_val = f"{sign}{moms[-1]:.3f}%"
        # Absolute price change: current - price lookback ago
        if len(prices) > DEFAULT_LOOKBACK:
            abs_change = prices[-1] - prices[-(DEFAULT_LOOKBACK + 1)]
        else:
            abs_change = prices[-1] - prices[0]
        abs_sign = "+" if abs_change >= 0 else ""
        secondary_val = f"${abs_sign}{abs_change:.0f}"

    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="BTC Momentum",
        kpi_value=current_val,
        kpi_label="rate of change",
        secondary_value=secondary_val,
        secondary_label="over 20 snapshots",
        on_click=on_click,
    )

    plotly_el = None
    spark_fig = None
    if len(moms) >= 2:
        spark_fig = sparkline(times, moms, color="#06b6d4")
        with els.chart_container:
            plotly_el = ui.plotly(spark_fig).classes("w-full")
    chart_sig = [series_signature(times, moms)]

    _last_version = [-1]
    _last_chart_push = [0.0]
    if plotly_el is not None:
        mark_chart_pushed(_last_chart_push)

    def update():
        nonlocal plotly_el, spark_fig
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version
        t, m = _momentum_series(state)
        _, p = get_chart_deduped_btc_series(state)

        if m and len(p) >= 2:
            sign = "+" if m[-1] >= 0 else ""
            els.kpi_value.text = f"{sign}{m[-1]:.3f}%"
            if len(p) > DEFAULT_LOOKBACK:
                abs_change = p[-1] - p[-(DEFAULT_LOOKBACK + 1)]
            else:
                abs_change = p[-1] - p[0]
            abs_sign = "+" if abs_change >= 0 else ""
            els.secondary_value.text = f"${abs_sign}{abs_change:.0f}"
        else:
            els.kpi_value.text = "—"
            els.secondary_value.text = "—"

        sig = series_signature(t, m)
        if sig == chart_sig[0]:
            return
        if len(m) >= 2:
            if spark_fig is None:
                spark_fig = sparkline(t, m, color="#06b6d4")
            else:
                update_sparkline_figure(spark_fig, t, m, color="#06b6d4")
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
        times, moms = _momentum_series(state)
        if moms:
            fig = line_chart(times, moms, title="BTC Momentum",
                           color="#06b6d4", y_label="Momentum (%)")
            ui.plotly(fig).classes("w-full")
        else:
            ui.label("No momentum data in selected range.").classes("text-gray-500")

    return drill_down_dialog("BTC Momentum", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
