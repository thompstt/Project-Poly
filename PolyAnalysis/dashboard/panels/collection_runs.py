"""Collection Runs summary panel and drill-down."""
from typing import Callable
from nicegui import ui
from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.components.panel_card import panel_card


def _run_stats(state: DashboardState) -> tuple:
    runs = state.collection_runs
    total = len(runs)
    success = sum(1 for r in runs if not r.get("errors"))
    rate = f"{success / total * 100:.0f}%" if total > 0 else "—"
    last_status = "OK" if runs and not runs[0].get("errors") else ("Error" if runs else "—")
    return last_status, rate, total


def _render_mini_dots(container: ui.element, state: DashboardState) -> None:
    container.clear()
    recent = state.collection_runs[:20]
    if not recent:
        return
    with container:
        with ui.row().classes("gap-1 flex-wrap"):
            for r in reversed(recent):
                color = "bg-green-500" if not r.get("errors") else "bg-red-500"
                ui.element("div").classes(f"w-3 h-3 rounded-full {color}")


def render_panel(state: DashboardState) -> Callable:
    last_status, rate, total = _run_stats(state)

    def on_click():
        dialog = _build_drill_down(state)
        dialog.open()

    els = panel_card(
        title="Collection Runs",
        kpi_value=last_status,
        kpi_label="Last run",
        secondary_value=rate,
        secondary_label=f"Success rate ({total} runs)",
        on_click=on_click,
    )
    _render_mini_dots(els.chart_container, state)

    _last_version = [-1]

    def update():
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version
        ls, rt, tot = _run_stats(state)
        els.kpi_value.text = ls
        els.secondary_value.text = rt
        els.secondary_label.text = f"Success rate ({tot} runs)"
        _render_mini_dots(els.chart_container, state)

    return update


_COLUMNS = [
    {"name": "started_at", "label": "Run Time", "field": "started_at", "sortable": True},
    {"name": "btc_price", "label": "BTC", "field": "btc_price", "sortable": True},
    {"name": "strike_price", "label": "Strike", "field": "strike_price"},
    {"name": "yes_price", "label": "Yes", "field": "yes_price"},
    {"name": "no_price", "label": "No", "field": "no_price"},
    {"name": "spread", "label": "Spread", "field": "spread"},
    {"name": "volume", "label": "Volume", "field": "volume"},
    {"name": "liquidity", "label": "Liquidity", "field": "liquidity"},
    {"name": "markets_collected", "label": "Markets", "field": "markets_collected"},
    {"name": "errors", "label": "Errors", "field": "errors"},
]


def _build_rows(state: DashboardState) -> list[dict]:
    """Build table rows from current state."""
    snaps_by_run: dict[int, list[dict]] = {}
    for s in state.snapshots:
        rid = s.get("collection_run_id")
        if rid is not None:
            snaps_by_run.setdefault(rid, []).append(s)

    rows = []
    for r in state.collection_runs:
        rid = r.get("id")
        run_snaps = snaps_by_run.get(rid, [])
        snap = run_snaps[0] if run_snaps else {}

        started = r.get("started_at", "")
        if started and " " in str(started):
            started = str(started).split(" ")[-1][:8]

        btc = snap.get("btc_price")
        strike = snap.get("strike_price")
        yes_p = snap.get("yes_price")
        no_p = snap.get("no_price")
        sp = snap.get("spread")
        vol = snap.get("volume")
        liq = snap.get("liquidity")

        rows.append({
            "started_at": started,
            "btc_price": f"${btc:,.0f}" if btc else "—",
            "strike_price": f"${strike:,.0f}" if strike else "—",
            "yes_price": f"{yes_p:.3f}" if yes_p is not None else "—",
            "no_price": f"{no_p:.3f}" if no_p is not None else "—",
            "spread": f"{sp:.2f}%" if sp is not None else "—",
            "volume": f"{vol:,.0f}" if vol else "—",
            "liquidity": f"{liq:,.0f}" if liq else "—",
            "markets_collected": r.get("markets_collected", 0),
            "errors": r.get("errors") or "—",
        })
    return rows


def _build_drill_down(state: DashboardState) -> ui.dialog:
    with ui.dialog().props("full-width full-height") as dialog:
        with ui.card().classes("w-full h-full"):
            with ui.row().classes("items-center justify-between w-full mb-4"):
                ui.label("Collection Runs").classes("text-2xl font-bold")
                ui.button(icon="close", on_click=dialog.close).props("flat round")
            with ui.element("div").classes("w-full flex-grow overflow-auto"):
                if not state.collection_runs:
                    ui.label("No collection runs.").classes("text-gray-500")
                else:
                    table = ui.table(
                        columns=_COLUMNS, rows=_build_rows(state)
                    ).classes("w-full").props("dense")
                    last_version = [state.data_version]

                    def _refresh():
                        if state.data_version == last_version[0]:
                            return
                        last_version[0] = state.data_version
                        table.rows = _build_rows(state)
                        table.update()

                    timer = ui.timer(1.0, _refresh)
                    dialog.on("close", lambda: setattr(timer, 'active', False))

    return dialog


def render_drill_down(state: DashboardState) -> None:
    dialog = _build_drill_down(state)
    dialog.open()
