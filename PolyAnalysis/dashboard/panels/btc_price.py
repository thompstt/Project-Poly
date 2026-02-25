"""BTC Price summary panel and drill-down."""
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
from PolyAnalysis.dashboard.panels._snapshot_utils import (
    get_chart_btc_series,
    get_deduped_snapshots,
)


def _btc_history(state: DashboardState) -> tuple:
    """Extract BTC price time series from snapshots."""
    return get_chart_btc_series(state)


def _get_strike(state: DashboardState) -> float | None:
    """Get strike price from most recent deduped snapshot."""
    deduped = get_deduped_snapshots(state)
    for s in reversed(deduped):
        strike = s.get("strike_price")
        if strike is not None:
            return strike
    return None


def _strike_str(state: DashboardState) -> str:
    strike = _get_strike(state)
    if strike is None:
        return "—"
    return f"${strike:,.0f}"


def _strike_indicator(state: DashboardState) -> tuple[str, str]:
    """Return (text, css_color_class) for strike distance indicator."""
    strike = _get_strike(state)
    if strike is None or state.btc_price is None:
        return "—", "text-gray-500"
    diff = state.btc_price - strike
    pct = (diff / strike) * 100 if strike else 0
    if diff > 0:
        return f"▲ +${diff:,.0f} (+{pct:.2f}%)", "text-green-400"
    elif diff < 0:
        return f"▼ -${abs(diff):,.0f} ({pct:.2f}%)", "text-red-400"
    else:
        return "● At strike", "text-gray-400"


def _hover_time_labels(times: list[str]) -> list[str]:
    """Format timestamps as local HH:MM:SS for compact hover display."""
    labels: list[str] = []
    for ts in times:
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            labels.append(dt.astimezone().strftime("%H:%M:%S"))
        except Exception:
            labels.append(ts)
    return labels


def render_panel(state: DashboardState) -> Callable:
    price_str = f"${state.btc_price:,.0f}" if state.btc_price else "—"

    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="BTC Price",
        kpi_value=price_str,
        kpi_label="Current price",
        secondary_value=_strike_str(state),
        secondary_label="Price to beat",
        on_click=on_click,
        card_classes="col-span-2",
        card_style="min-height: 280px;",
    )

    # Strike distance indicator
    ind_text, ind_color = _strike_indicator(state)
    with els.chart_container:
        indicator_el = ui.label(ind_text).classes(f"text-sm font-semibold {ind_color}")
        chart_holder = ui.element("div").classes("w-full mt-2")

    plotly_el = None
    spark_fig = None
    times, prices = _btc_history(state)
    strike = _get_strike(state)
    hover_times = _hover_time_labels(times)
    chart_sig = [(*series_signature(times, prices), strike)]
    if len(prices) >= 2:
        spark_fig = sparkline(
            times,
            prices,
            height=150,
            strike=strike,
            hover_times=hover_times,
            y_hover_template="$%{y:,.0f}",
        )
        with chart_holder:
            plotly_el = ui.plotly(spark_fig).classes("w-full")

    _last_version = [-1]
    _last_chart_push = [0.0]
    if plotly_el is not None:
        mark_chart_pushed(_last_chart_push)

    def update():
        nonlocal plotly_el, spark_fig
        # Always update live BTC price and delta (comes from CL DS client, not DB poll)
        els.kpi_value.text = f"${state.btc_price:,.0f}" if state.btc_price else "—"
        ind_text, ind_color = _strike_indicator(state)
        indicator_el.text = ind_text
        indicator_el.classes(replace=f"text-sm font-semibold {ind_color}")
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version
        els.secondary_value.text = _strike_str(state)
        t, p = _btc_history(state)
        strike_now = _get_strike(state)
        hover_t = _hover_time_labels(t)
        sig = (*series_signature(t, p), strike_now)
        if sig == chart_sig[0]:
            return
        if len(p) >= 2:
            if spark_fig is None:
                spark_fig = sparkline(
                    t,
                    p,
                    height=150,
                    strike=strike_now,
                    hover_times=hover_t,
                    y_hover_template="$%{y:,.0f}",
                )
            else:
                update_sparkline_figure(
                    spark_fig,
                    t,
                    p,
                    height=150,
                    strike=strike_now,
                    hover_times=hover_t,
                    y_hover_template="$%{y:,.0f}",
                )
            if plotly_el:
                if not consume_chart_push_slot(_last_chart_push):
                    return
                plotly_el.update_figure(spark_fig)
            else:
                chart_holder.clear()
                with chart_holder:
                    plotly_el = ui.plotly(spark_fig).classes("w-full")
                mark_chart_pushed(_last_chart_push)
            chart_sig[0] = sig
        elif plotly_el:
            chart_holder.clear()
            plotly_el = None
            spark_fig = None
            chart_sig[0] = sig

    return update


def _build_drill_down(state: DashboardState) -> ui.dialog:
    def content():
        times, prices = _btc_history(state)
        if prices:
            fig = line_chart(
                times,
                prices,
                title="BTC Price",
                y_label="USD",
                strike=_get_strike(state),
                hover_times=_hover_time_labels(times),
                y_hover_template="$%{y:,.0f}",
            )
            ui.plotly(fig).classes("w-full")
        else:
            ui.label("No BTC price data in selected range.").classes("text-gray-500")

    return drill_down_dialog("BTC Price", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
