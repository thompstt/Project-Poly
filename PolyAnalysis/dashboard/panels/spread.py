"""Spread & Liquidity summary panel and drill-down."""
from dataclasses import dataclass
from typing import Callable
from nicegui import ui
from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.components.panel_card import panel_card
from PolyAnalysis.dashboard.components.drill_down import drill_down_dialog
from PolyAnalysis.dashboard.components.charts import multi_line_chart
from PolyAnalysis.dashboard.panels._snapshot_utils import get_chart_spread_avg_series


def _spread_series(state: DashboardState) -> tuple:
    return get_chart_spread_avg_series(state)


def _size_bar(shares: float, max_shares: float) -> str:
    if max_shares <= 0:
        return ""
    units = max(1, min(10, int(round((shares / max_shares) * 10))))
    return "█" * units


@dataclass
class _OrderBookRowRefs:
    row: ui.element
    visual: ui.label
    price: ui.label
    shares: ui.label
    total: ui.label


@dataclass
class _OrderBookTableRefs:
    empty_label: ui.label
    rows: list[_OrderBookRowRefs]


def _create_order_book_table(container: ui.element) -> _OrderBookTableRefs:
    container.clear()
    row_refs: list[_OrderBookRowRefs] = []
    with container:
        with ui.row().classes("w-full items-center text-[10px] text-gray-500 uppercase tracking-wide mb-1"):
            ui.label("").classes("w-2/5")
            ui.label("Price").classes("w-1/5 text-right")
            ui.label("Shares").classes("w-1/5 text-right")
            ui.label("Total").classes("w-1/5 text-right")
        empty = ui.label("No order book levels available").classes("text-xs text-gray-500")
        for _ in range(10):
            with ui.row().classes("w-full items-center text-xs font-mono") as row:
                visual = ui.label("").classes("w-2/5")
                price = ui.label("").classes("w-1/5 text-right")
                shares = ui.label("").classes("w-1/5 text-right")
                total = ui.label("").classes("w-1/5 text-right")
            row.set_visibility(False)
            row_refs.append(
                _OrderBookRowRefs(
                    row=row,
                    visual=visual,
                    price=price,
                    shares=shares,
                    total=total,
                )
            )
    return _OrderBookTableRefs(empty_label=empty, rows=row_refs)


def _update_order_book_table(table: _OrderBookTableRefs, state: DashboardState, direction: str) -> None:
    rows = state.order_book_levels.get(direction, [])
    if not rows:
        table.empty_label.set_visibility(True)
        for refs in table.rows:
            refs.row.set_visibility(False)
        return

    asks = [r for r in rows if r["side"] == "ask"][:5]
    bids = [r for r in rows if r["side"] == "bid"][:5]
    display_rows = asks + bids
    max_shares = max((r["shares"] for r in display_rows), default=0.0)
    table.empty_label.set_visibility(False)
    for idx, refs in enumerate(table.rows):
        if idx >= len(display_rows):
            refs.row.set_visibility(False)
            continue
        refs.row.set_visibility(True)
        row = display_rows[idx]
        is_ask = row["side"] == "ask"
        row_color = "text-red-400" if is_ask else "text-green-400"
        side_text = "▼" if is_ask else "▲"
        refs.visual.text = f"{side_text} {_size_bar(row['shares'], max_shares)}"
        refs.visual.classes(replace=f"w-2/5 {row_color}")
        refs.price.text = f"{row['price']:.4f}"
        refs.price.classes(replace=f"w-1/5 text-right {row_color}")
        refs.shares.text = f"{row['shares']:.2f}"
        refs.shares.classes(replace=f"w-1/5 text-right {row_color}")
        refs.total.text = f"{row['total']:.2f}"
        refs.total.classes(replace=f"w-1/5 text-right {row_color}")


def render_panel(state: DashboardState) -> Callable:
    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="Spread & Liquidity",
        kpi_value=f"{state.avg_spread:.4f}" if state.avg_spread else "—",
        kpi_label="Avg spread",
        secondary_value=f"${state.total_liquidity:,.0f}" if state.total_liquidity else "—",
        secondary_label="Total liquidity",
        on_click=on_click,
    )

    with els.chart_container:
        with ui.tabs().classes("w-full mt-1 mb-2 text-xs") as tabs:
            up_tab = ui.tab("UP")
            down_tab = ui.tab("DOWN")
        with ui.tab_panels(tabs, value=up_tab).classes("w-full"):
            with ui.tab_panel(up_tab):
                up_table = ui.element("div").classes("w-full")
            with ui.tab_panel(down_tab):
                down_table = ui.element("div").classes("w-full")
    up_table_refs = _create_order_book_table(up_table)
    down_table_refs = _create_order_book_table(down_table)
    _update_order_book_table(up_table_refs, state, "up")
    _update_order_book_table(down_table_refs, state, "down")

    rows_sig = [(
        tuple(
            (
                r.get("side"),
                round(float(r.get("price", 0.0)), 6),
                round(float(r.get("shares", 0.0)), 3),
            )
            for r in state.order_book_levels.get("up", [])
        ),
        tuple(
            (
                r.get("side"),
                round(float(r.get("price", 0.0)), 6),
                round(float(r.get("shares", 0.0)), 3),
            )
            for r in state.order_book_levels.get("down", [])
        ),
    )]

    _last_version = [-1]

    def update():
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version
        els.kpi_value.text = f"{state.avg_spread:.4f}" if state.avg_spread else "—"
        els.secondary_value.text = f"${state.total_liquidity:,.0f}" if state.total_liquidity else "—"
        sig = (
            tuple(
                (
                    r.get("side"),
                    round(float(r.get("price", 0.0)), 6),
                    round(float(r.get("shares", 0.0)), 3),
                )
                for r in state.order_book_levels.get("up", [])
            ),
            tuple(
                (
                    r.get("side"),
                    round(float(r.get("price", 0.0)), 6),
                    round(float(r.get("shares", 0.0)), 3),
                )
                for r in state.order_book_levels.get("down", [])
            ),
        )
        if sig == rows_sig[0]:
            return
        rows_sig[0] = sig
        _update_order_book_table(up_table_refs, state, "up")
        _update_order_book_table(down_table_refs, state, "down")

    return update


def _build_drill_down(state: DashboardState) -> ui.dialog:
    def content():
        times, avgs = _spread_series(state)
        if avgs:
            fig = multi_line_chart(
                [{"x": times, "y": avgs, "name": "Avg Spread", "color": "#f59e0b"}],
                title="Spread Over Time",
            )
            ui.plotly(fig).classes("w-full")
        else:
            ui.label("No spread data.").classes("text-gray-500")

    return drill_down_dialog("Spread & Liquidity", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
