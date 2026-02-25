"""Price Source Health summary panel and drill-down."""
from typing import Callable
from nicegui import ui
from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.components.panel_card import panel_card
from PolyAnalysis.dashboard.components.drill_down import drill_down_dialog
from PolyAnalysis.dashboard.components.charts import (
    consume_chart_push_slot,
    mark_chart_pushed,
    pie_chart,
    update_pie_figure,
)


def _source_distribution(state: DashboardState) -> dict:
    counts = {"chainlink_ds": 0, "unknown": 0}
    for s in state.snapshots:
        src = (s.get("btc_price_source") or "unknown").lower()
        if src in counts:
            counts[src] += 1
        else:
            counts["unknown"] += 1
    return counts


def _staleness_str(state: DashboardState) -> str:
    if state.btc_timestamp:
        from datetime import datetime, timezone
        secs = (datetime.now(timezone.utc) - state.btc_timestamp).total_seconds()
        return f"{secs:.0f}s ago"
    return ""


def render_panel(state: DashboardState) -> Callable:
    source = state.btc_source or "—"

    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="Price Source",
        kpi_value=source.capitalize(),
        kpi_label="Active source",
        secondary_value=_staleness_str(state),
        secondary_label="Last update",
        on_click=on_click,
    )

    plotly_el = None
    pie_fig = None
    dist = _source_distribution(state)
    labels = [k for k, v in dist.items() if v > 0]
    values = [v for v in dist.values() if v > 0]
    pie_sig = [(tuple(labels), tuple(values))]
    if values:
        pie_fig = pie_chart(labels, values, height=100)
        with els.chart_container:
            plotly_el = ui.plotly(pie_fig).classes("w-full")
    _last_chart_push = [0.0]
    if plotly_el is not None:
        mark_chart_pushed(_last_chart_push)

    _last_version = [-1]

    def update():
        nonlocal plotly_el, pie_fig
        # Always update staleness (time-based, not data-based)
        els.secondary_value.text = _staleness_str(state)
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version
        src = state.btc_source or "—"
        els.kpi_value.text = src.capitalize()
        d = _source_distribution(state)
        lb = [k for k, v in d.items() if v > 0]
        vl = [v for v in d.values() if v > 0]
        sig = (tuple(lb), tuple(vl))
        if sig == pie_sig[0]:
            return
        if vl:
            if pie_fig is None:
                pie_fig = pie_chart(lb, vl, height=100)
            else:
                update_pie_figure(pie_fig, lb, vl, height=100)
            if plotly_el:
                if not consume_chart_push_slot(_last_chart_push):
                    return
                plotly_el.update_figure(pie_fig)
            else:
                els.chart_container.clear()
                with els.chart_container:
                    plotly_el = ui.plotly(pie_fig).classes("w-full")
                mark_chart_pushed(_last_chart_push)
            pie_sig[0] = sig
        elif plotly_el:
            els.chart_container.clear()
            plotly_el = None
            pie_fig = None
            pie_sig[0] = sig

    return update


def _build_drill_down(state: DashboardState) -> ui.dialog:
    def content():
        dist = _source_distribution(state)
        labels = list(dist.keys())
        values = list(dist.values())
        fig = pie_chart(labels, values)
        ui.plotly(fig).classes("w-full")
        ui.label("Source switch timeline coming in future update.").classes("text-gray-500 mt-4")

    return drill_down_dialog("Price Source Health", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
