"""Probability Decay (dP/dt) indicator panel."""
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
from PolyAnalysis.indicators.calculator import probability_decay_rate
from PolyAnalysis.dashboard.panels._snapshot_utils import (
    get_deduped_snapshots,
    get_volatility_series,
)

MINUTES_PER_YEAR = 365.25 * 24 * 60


def _compute_decay(state: DashboardState) -> float | None:
    """Compute current dP/dt in % per minute."""
    snaps = get_deduped_snapshots(state)
    if not snaps:
        return None
    latest = snaps[-1]
    btc = latest.get("btc_price")
    strike = latest.get("strike_price")
    end_raw = latest.get("end_time")
    if not btc or not strike or not end_raw:
        return None

    _, vols = get_volatility_series(state)
    if not vols:
        return None
    vol = vols[-1]
    if vol <= 0:
        return None

    end_dt = datetime.fromisoformat(end_raw.replace("Z", "+00:00"))
    if end_dt.tzinfo is None:
        end_dt = end_dt.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    t_years = max((end_dt - now).total_seconds() / (365.25 * 24 * 3600), 0)
    if t_years <= 0:
        return None

    rate_per_year = probability_decay_rate(btc, strike, vol, t_years)
    return rate_per_year / MINUTES_PER_YEAR * 100  # % per minute


def _decay_color(rate: float | None) -> str:
    if rate is None:
        return ""
    absrate = abs(rate)
    if absrate < 0.1:
        return "text-green-400"
    if absrate < 0.5:
        return "text-yellow-400"
    return "text-red-400"


def _decay_curve(state: DashboardState) -> tuple:
    """Project dP/dt at future time points over remaining life."""
    snaps = get_deduped_snapshots(state)
    if not snaps:
        return [], []
    latest = snaps[-1]
    btc = latest.get("btc_price")
    strike = latest.get("strike_price")
    end_raw = latest.get("end_time")
    if not btc or not strike or not end_raw:
        return [], []

    _, vols = get_volatility_series(state)
    if not vols:
        return [], []
    vol = vols[-1]
    if vol <= 0:
        return [], []

    end_dt = datetime.fromisoformat(end_raw.replace("Z", "+00:00"))
    if end_dt.tzinfo is None:
        end_dt = end_dt.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    total_secs = (end_dt - now).total_seconds()
    if total_secs <= 0:
        return [], []

    minutes, rates = [], []
    steps = 30
    for i in range(steps):
        secs = total_secs * (i + 1) / steps
        t_years = (total_secs - secs * i / steps) / (365.25 * 24 * 3600)
        if t_years <= 0:
            break
        t_years_point = (total_secs - total_secs * i / steps) / (365.25 * 24 * 3600)
        if t_years_point <= 0:
            break
        r = probability_decay_rate(btc, strike, vol, t_years_point)
        minutes.append(round(total_secs * i / steps / 60, 1))
        rates.append(r / MINUTES_PER_YEAR * 100)

    return minutes, rates


def render_panel(state: DashboardState) -> Callable:
    rate = _compute_decay(state)
    kpi = f"{rate:+.3f}%/min" if rate is not None else "—"

    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="Probability Decay",
        kpi_value=kpi,
        kpi_label="dP/dt",
        on_click=on_click,
    )

    color = _decay_color(rate)
    if color:
        els.kpi_value.classes(add=color)

    # Sparkline of projected decay
    plotly_el = None
    spark_fig = None
    mins, rates = _decay_curve(state)
    if len(rates) >= 2:
        spark_fig = sparkline(mins, rates, color="#f59e0b")
        with els.chart_container:
            plotly_el = ui.plotly(spark_fig).classes("w-full")
    chart_sig = [series_signature(mins, rates)]

    _last_version = [-1]
    _last_chart_push = [0.0]
    if plotly_el is not None:
        mark_chart_pushed(_last_chart_push)

    def update():
        nonlocal plotly_el, spark_fig
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version

        r = _compute_decay(state)
        els.kpi_value.text = f"{r:+.3f}%/min" if r is not None else "—"

        for c in ("text-green-400", "text-yellow-400", "text-red-400"):
            els.kpi_value.classes(remove=c)
        c = _decay_color(r)
        if c:
            els.kpi_value.classes(add=c)

        if r is not None and abs(r) > 5.0:
            els.secondary_value.text = "Expiry imminent"
            els.secondary_label.text = ""
        else:
            els.secondary_value.text = ""
            els.secondary_label.text = ""

        m, rt = _decay_curve(state)
        sig = series_signature(m, rt)
        if sig == chart_sig[0]:
            return
        if len(rt) >= 2:
            if spark_fig is None:
                spark_fig = sparkline(m, rt, color="#f59e0b")
            else:
                update_sparkline_figure(spark_fig, m, rt, color="#f59e0b")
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
        mins, rates = _decay_curve(state)
        if rates:
            fig = line_chart(
                mins, rates,
                title="Projected Probability Decay",
                color="#f59e0b",
                y_label="dP/dt (%/min)",
            )
            ui.plotly(fig).classes("w-full")
        else:
            ui.label("No decay data available.").classes("text-gray-500")

    return drill_down_dialog("Probability Decay", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
