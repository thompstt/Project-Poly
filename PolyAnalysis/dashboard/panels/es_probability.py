"""ES Anchor Probability indicator panel."""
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
from PolyAnalysis.indicators.calculator import es_anchor_probability
from PolyAnalysis.dashboard.panels._snapshot_utils import (
    get_chart_deduped_snapshots,
    get_volatility_by_timestamp,
)

TIME_TO_EXPIRY = 15 / 525960  # 15 minutes in years


def _es_prob_series(state: DashboardState) -> tuple:
    """Compute ES probability time series from snapshots."""
    times, probs = [], []
    vols_by_ts = get_volatility_by_timestamp(state)

    for s in get_chart_deduped_snapshots(state):
        btc = s.get("btc_price")
        strike = s.get("strike_price")
        ts = s.get("timestamp")

        if btc and strike and strike > 0 and ts:
            try:
                vol = vols_by_ts.get(ts)
                if vol > 0:
                    prob = es_anchor_probability(btc, strike, vol, TIME_TO_EXPIRY)
                    times.append(ts)
                    probs.append(prob)
            except (TypeError, ValueError, ZeroDivisionError):
                pass

    return times, probs


def render_panel(state: DashboardState) -> Callable:
    times, probs = _es_prob_series(state)
    current_val = f"{probs[-1]:.1%}" if probs else "—"

    change_str = "—"
    if len(probs) >= 2:
        change = probs[-1] - probs[0]
        sign = "+" if change >= 0 else ""
        change_str = f"{sign}{change:.1%}"

    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="ES Anchor Probability",
        kpi_value=current_val,
        kpi_label="P(BTC > Strike)",
        secondary_value=change_str,
        secondary_label="Change in range",
        on_click=on_click,
    )

    plotly_el = None
    spark_fig = None
    if len(probs) >= 2:
        spark_fig = sparkline(times, probs, color="#3b82f6")
        with els.chart_container:
            plotly_el = ui.plotly(spark_fig).classes("w-full")
    chart_sig = [series_signature(times, probs)]

    _last_version = [-1]
    _last_chart_push = [0.0]
    if plotly_el is not None:
        mark_chart_pushed(_last_chart_push)

    def update():
        nonlocal plotly_el, spark_fig
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version
        t, p = _es_prob_series(state)
        els.kpi_value.text = f"{p[-1]:.1%}" if p else "—"

        if len(p) >= 2:
            change = p[-1] - p[0]
            sign = "+" if change >= 0 else ""
            els.secondary_value.text = f"{sign}{change:.1%}"
        else:
            els.secondary_value.text = "—"

        sig = series_signature(t, p)
        if sig == chart_sig[0]:
            return
        if len(p) >= 2:
            if spark_fig is None:
                spark_fig = sparkline(t, p, color="#3b82f6")
            else:
                update_sparkline_figure(spark_fig, t, p, color="#3b82f6")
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
        times, probs = _es_prob_series(state)
        if probs:
            fig = line_chart(times, probs, title="ES Anchor Probability",
                           color="#3b82f6", y_label="Probability")
            ui.plotly(fig).classes("w-full")
        else:
            ui.label("No ES probability data in selected range.").classes("text-gray-500")

    return drill_down_dialog("ES Anchor Probability", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
