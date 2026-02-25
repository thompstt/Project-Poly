"""Volatility-Adjusted Distance indicator panel."""
from datetime import datetime, timezone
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
from PolyAnalysis.indicators.calculator import volatility_adjusted_distance
from PolyAnalysis.dashboard.panels._snapshot_utils import (
    get_chart_deduped_snapshots,
    get_volatility_by_timestamp,
)

SECS_PER_YEAR = 365.25 * 24 * 3600


def _vol_adj_dist_series(state: DashboardState) -> tuple:
    """Compute vol-adjusted distance time series from snapshots."""
    times, dists = [], []
    vols_by_ts = get_volatility_by_timestamp(state)

    for s in get_chart_deduped_snapshots(state):
        btc = s.get("btc_price")
        strike = s.get("strike_price")
        ts = s.get("timestamp")
        end_raw = s.get("end_time")

        if btc and strike and strike > 0 and ts and end_raw:
            try:
                vol = vols_by_ts.get(ts)
                if vol > 0:
                    end_dt = datetime.fromisoformat(end_raw.replace("Z", "+00:00"))
                    if end_dt.tzinfo is None:
                        end_dt = end_dt.replace(tzinfo=timezone.utc)
                    now_dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                    if now_dt.tzinfo is None:
                        now_dt = now_dt.replace(tzinfo=timezone.utc)
                    t_years = (end_dt - now_dt).total_seconds() / SECS_PER_YEAR
                    if t_years > 0:
                        dist = volatility_adjusted_distance(btc, strike, vol, t_years)
                        times.append(ts)
                        dists.append(dist)
            except (TypeError, ValueError, ZeroDivisionError):
                pass

    return times, dists


def render_panel(state: DashboardState) -> Callable:
    times, dists = _vol_adj_dist_series(state)
    current_val = f"{dists[-1]:.2f}" if dists else "—"

    change_str = "—"
    if len(dists) >= 2:
        change = dists[-1] - dists[0]
        sign = "+" if change >= 0 else ""
        change_str = f"{sign}{change:.2f}"

    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="Vol-Adjusted Distance",
        kpi_value=current_val,
        kpi_label="Normalized distance",
        secondary_value=change_str,
        secondary_label="Change in range",
        on_click=on_click,
    )

    plotly_el = None
    spark_fig = None
    if len(dists) >= 2:
        spark_fig = sparkline(times, dists, color="#22c55e")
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
        t, d = _vol_adj_dist_series(state)
        els.kpi_value.text = f"{d[-1]:.2f}" if d else "—"

        if len(d) >= 2:
            change = d[-1] - d[0]
            sign = "+" if change >= 0 else ""
            els.secondary_value.text = f"{sign}{change:.2f}"
        else:
            els.secondary_value.text = "—"

        sig = series_signature(t, d)
        if sig == chart_sig[0]:
            return
        if len(d) >= 2:
            if spark_fig is None:
                spark_fig = sparkline(t, d, color="#22c55e")
            else:
                update_sparkline_figure(spark_fig, t, d, color="#22c55e")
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
        times, dists = _vol_adj_dist_series(state)
        if dists:
            fig = line_chart(times, dists, title="Vol-Adjusted Distance",
                           color="#22c55e", y_label="Distance (σ units)")
            ui.plotly(fig).classes("w-full")
        else:
            ui.label("No vol-adjusted distance data in selected range.").classes("text-gray-500")

    return drill_down_dialog("Volatility-Adjusted Distance", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
