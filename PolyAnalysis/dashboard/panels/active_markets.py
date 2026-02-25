"""Active Markets summary panel and drill-down."""
from typing import Callable
from nicegui import ui
from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.components.panel_card import panel_card
from PolyAnalysis.dashboard.components.drill_down import drill_down_dialog


def _latest_market_data(state: DashboardState) -> list:
    latest = {}
    for s in state.snapshots:
        mid = s.get("market_id")
        if mid and mid not in latest:
            latest[mid] = s
    return list(latest.values())


def _render_mini_table(container: ui.element, state: DashboardState) -> None:
    container.clear()
    data = _latest_market_data(state)[:5]
    if data:
        with container:
            with ui.element("div").classes("text-xs"):
                for d in data:
                    yes = d.get("yes_price")
                    no = d.get("no_price")
                    mid = (d.get("market_id") or "")[:12]
                    yes_str = f"{yes:.3f}" if yes else "—"
                    no_str = f"{no:.3f}" if no else "—"
                    ui.label(f"{mid}  Y:{yes_str}  N:{no_str}").classes("text-gray-400")


def render_panel(state: DashboardState) -> Callable:
    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="Active Markets",
        kpi_value=str(len(state.active_markets)),
        kpi_label="Markets in range",
        on_click=on_click,
    )
    _render_mini_table(els.chart_container, state)

    _last_version = [-1]

    def update():
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version
        els.kpi_value.text = str(len(state.active_markets))
        _render_mini_table(els.chart_container, state)

    return update


def _build_drill_down(state: DashboardState) -> ui.dialog:
    def content():
        data = _latest_market_data(state)
        if not data:
            ui.label("No market data.").classes("text-gray-500")
            return
        columns = [
            {"name": "market_id", "label": "Market ID", "field": "market_id"},
            {"name": "yes_price", "label": "Yes", "field": "yes_price"},
            {"name": "no_price", "label": "No", "field": "no_price"},
            {"name": "spread", "label": "Spread", "field": "spread"},
            {"name": "volume", "label": "Volume", "field": "volume"},
            {"name": "liquidity", "label": "Liquidity", "field": "liquidity"},
        ]
        rows = []
        for d in data:
            rows.append({
                "market_id": d.get("market_id", ""),
                "yes_price": f"{d.get('yes_price', 0):.4f}",
                "no_price": f"{d.get('no_price', 0):.4f}",
                "spread": f"{d.get('spread', 0):.4f}",
                "volume": f"{d.get('volume', 0):,.0f}",
                "liquidity": f"{d.get('liquidity', 0):,.0f}",
            })
        ui.table(columns=columns, rows=rows).classes("w-full")

    return drill_down_dialog("Active Markets", content)


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
