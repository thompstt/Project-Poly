"""Time Remaining dashboard panel."""
from datetime import datetime, timezone, timedelta
from typing import Callable

from nicegui import ui

from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.components.panel_card import panel_card
from PolyAnalysis.dashboard.components.drill_down import drill_down_dialog
from PolyAnalysis.dashboard.components.charts import (
    sparkline,
    line_chart,
    series_signature,
    update_sparkline_figure,
)
from PolyAnalysis.indicators.calculator import normalized_time_remaining
from PolyAnalysis.dashboard.panels._snapshot_utils import get_chart_deduped_snapshots


def _parse_start_time(state: DashboardState) -> datetime | None:
    """Extract start time from latest snapshot's event_start_ts (unix epoch int)."""
    if not state.snapshots:
        return None
    latest = state.snapshots[-1]
    ts = latest.get("event_start_ts")
    if ts is None:
        return None
    return datetime.fromtimestamp(int(ts), tz=timezone.utc)


def _parse_end_time(state: DashboardState) -> datetime | None:
    """Extract end time from latest snapshot's end_time (ISO string)."""
    if not state.snapshots:
        return None
    latest = state.snapshots[-1]
    raw = latest.get("end_time")
    if not raw:
        # Fallback: start + market_duration
        start = _parse_start_time(state)
        if start:
            duration = latest.get("market_duration", 900)
            return start + timedelta(seconds=duration)
        return None
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _format_time_left(seconds: float) -> str:
    """Format remaining seconds as 'Xh Xm' or 'Xm Xs'."""
    if seconds <= 0:
        return "0m 0s"
    total = int(seconds)
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    if h > 0:
        return f"{h}h {m}m"
    return f"{m}m {s}s"


def _time_color(frac: float) -> str:
    """Return tailwind text color class based on time fraction."""
    if frac > 0.5:
        return "text-green-400"
    if frac > 0.2:
        return "text-yellow-400"
    return "text-red-400"


def _time_series(state: DashboardState) -> tuple[list[str], list[float]]:
    """Compute time remaining fraction over snapshot history."""
    times: list[str] = []
    fracs: list[float] = []
    for s in get_chart_deduped_snapshots(state):
        ts = s.get("timestamp")
        start_ts = s.get("event_start_ts")
        end_raw = s.get("end_time")
        if not ts or start_ts is None:
            continue
        start = datetime.fromtimestamp(int(start_ts), tz=timezone.utc)
        if end_raw:
            end = datetime.fromisoformat(end_raw.replace("Z", "+00:00"))
            if end.tzinfo is None:
                end = end.replace(tzinfo=timezone.utc)
        else:
            duration = s.get("market_duration", 900)
            end = start + timedelta(seconds=duration)
        # Parse snapshot timestamp as UTC
        now = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        frac = normalized_time_remaining(now, start, end)
        times.append(ts)
        fracs.append(frac)
    return times, fracs


def _current_values(state: DashboardState) -> tuple[float | None, float]:
    """Return (fraction, seconds_left) for right now."""
    start = _parse_start_time(state)
    end = _parse_end_time(state)
    if start is None or end is None:
        return None, 0.0
    now = datetime.now(timezone.utc)
    frac = normalized_time_remaining(now, start, end)
    secs = max(0.0, (end - now).total_seconds())
    return frac, secs


def render_panel(state: DashboardState) -> Callable:
    frac, secs = _current_values(state)
    times, fracs = _time_series(state)

    kpi_text = f"{frac:.0%}" if frac is not None else "—"
    sec_text = _format_time_left(secs) if frac is not None else "—"
    color = _time_color(frac) if frac is not None else ""
    title_classes = "text-red-400" if (frac is not None and frac < 0.1) else ""

    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="Time Remaining",
        kpi_value=kpi_text,
        kpi_label="of market window",
        secondary_value=sec_text,
        secondary_label="time left",
        on_click=on_click,
    )

    if color:
        els.kpi_value.classes(color)
    if title_classes:
        els.title.classes(title_classes)

    plotly_el = None
    spark_fig = None
    if len(fracs) >= 2:
        spark_fig = sparkline(times, fracs, color="#22c55e")
        with els.chart_container:
            plotly_el = ui.plotly(spark_fig).classes("w-full")
    chart_sig = [series_signature(times, fracs)]

    _last_version = [-1]

    def update():
        nonlocal plotly_el, spark_fig
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version

        f, s = _current_values(state)
        els.kpi_value.text = f"{f:.0%}" if f is not None else "—"
        els.secondary_value.text = _format_time_left(s) if f is not None else "—"

        # Update color classes
        els.kpi_value.classes(replace=_time_color(f) if f is not None else "")
        if f is not None and f < 0.1:
            els.title.classes(add="text-red-400")
        else:
            els.title.classes(remove="text-red-400")

        t, p = _time_series(state)
        sig = series_signature(t, p)
        if sig == chart_sig[0]:
            return
        chart_sig[0] = sig
        if len(p) >= 2:
            if spark_fig is None:
                spark_fig = sparkline(t, p, color="#22c55e")
            else:
                update_sparkline_figure(spark_fig, t, p, color="#22c55e")
            if plotly_el:
                plotly_el.update_figure(spark_fig)
            else:
                els.chart_container.clear()
                with els.chart_container:
                    plotly_el = ui.plotly(spark_fig).classes("w-full")
        elif plotly_el:
            els.chart_container.clear()
            plotly_el = None
            spark_fig = None

    return update


def _build_drill_down(state: DashboardState) -> ui.dialog:
    def content():
        times, fracs = _time_series(state)
        if fracs:
            fig = line_chart(times, fracs, title="Time Remaining",
                           color="#22c55e", y_label="Fraction Remaining")
            ui.plotly(fig).classes("w-full")
        else:
            ui.label("No time remaining data in selected range.").classes("text-gray-500")

    return drill_down_dialog("Time Remaining", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
