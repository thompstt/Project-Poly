"""Alerts Feed summary panel and drill-down."""
from typing import Callable
from nicegui import ui
from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.alerts import AlertEngine, Severity
from PolyAnalysis.dashboard.components.panel_card import panel_card
from PolyAnalysis.dashboard.components.drill_down import drill_down_dialog


SEVERITY_COLORS = {
    Severity.CRITICAL: "text-red-500",
    Severity.WARNING: "text-yellow-500",
    Severity.INFO: "text-blue-400",
}

SEVERITY_BADGES = {
    Severity.CRITICAL: "bg-red-900 text-red-300",
    Severity.WARNING: "bg-yellow-900 text-yellow-300",
    Severity.INFO: "bg-blue-900 text-blue-300",
}


def _severity_summary(active: list) -> str:
    if not active:
        return "All clear"
    crits = sum(1 for a in active if a.severity == Severity.CRITICAL)
    warns = sum(1 for a in active if a.severity == Severity.WARNING)
    parts = []
    if crits:
        parts.append(f"{crits} critical")
    if warns:
        parts.append(f"{warns} warning")
    return ", ".join(parts) or "All clear"


def _render_mini_list(container: ui.element, alert_engine: AlertEngine) -> None:
    container.clear()
    active = alert_engine.active_alerts
    with container:
        shown = active[:5]
        if not shown:
            ui.label("No active alerts").classes("text-xs text-gray-500")
            return
        for a in shown:
            color = SEVERITY_COLORS.get(a.severity, "text-gray-400")
            ui.label(f"● {a.message}").classes(f"text-xs {color}")


def render_panel(state: DashboardState, alert_engine: AlertEngine, pipeline=None) -> Callable:
    active = alert_engine.active_alerts

    def on_click():
        dialog = _build_drill_down(alert_engine, pipeline)
        dialog.open()

    els = panel_card(
        title="Alerts",
        kpi_value=str(len(active)),
        kpi_label="Active alerts",
        secondary_value=_severity_summary(active),
        on_click=on_click,
    )
    _render_mini_list(els.chart_container, alert_engine)
    _last_sig = [None]

    def _sig() -> tuple:
        return tuple(
            (
                a.alert_type,
                a.severity.value,
                a.message,
                a.timestamp,
                a.resolved,
                a.resolved_at,
            )
            for a in alert_engine.active_alerts
        )

    def update():
        sig = _sig()
        if sig == _last_sig[0]:
            return
        _last_sig[0] = sig
        active = alert_engine.active_alerts
        els.kpi_value.text = str(len(active))
        els.secondary_value.text = _severity_summary(active)
        _render_mini_list(els.chart_container, alert_engine)

    return update


def _build_drill_down(alert_engine: AlertEngine, pipeline=None) -> ui.dialog:
    def content():
        ui.label("Active Alerts").classes("text-lg font-semibold mb-2")
        active = alert_engine.active_alerts
        if not active:
            ui.label("No active alerts.").classes("text-gray-500")
        else:
            for a in active:
                badge_cls = SEVERITY_BADGES.get(a.severity, "")
                with ui.row().classes("items-center gap-2 mb-1"):
                    ui.badge(a.severity.value.upper()).classes(badge_cls)
                    ui.label(a.message)
                    ui.label(a.timestamp.strftime("%H:%M:%S")).classes("text-xs text-gray-500")

        ui.label("Alert History").classes("text-lg font-semibold mt-6 mb-2")
        history = alert_engine.history[-20:]
        if not history:
            ui.label("No alert history.").classes("text-gray-500")
        else:
            for a in reversed(history):
                with ui.row().classes("items-center gap-2 mb-1"):
                    ui.badge(a.severity.value.upper()).classes("bg-gray-700 text-gray-400")
                    ui.label(a.message).classes("text-gray-400")
                    resolved_str = a.resolved_at.strftime("%H:%M:%S") if a.resolved_at else ""
                    ui.label(f"Resolved {resolved_str}").classes("text-xs text-gray-600")

        # Collection error log
        ui.label("Collection Errors").classes("text-lg font-semibold mt-6 mb-2")
        if pipeline and pipeline._recent_errors:
            for e in reversed(pipeline._recent_errors[-20:]):
                ts = e.get("timestamp")
                ts_str = ts.strftime("%H:%M:%S") if ts else "??:??:??"
                market_id = e.get("market_id", "?")
                err_msg = e.get("error", "unknown")
                with ui.row().classes("items-center gap-2 mb-1"):
                    ui.label(ts_str).classes("text-xs text-gray-500 font-mono")
                    ui.badge(market_id).classes("bg-gray-700 text-gray-300")
                    ui.label(err_msg).classes("text-xs text-red-400")
        else:
            ui.label("No collection errors.").classes("text-gray-500")

    return drill_down_dialog("Alerts", content)


def render_drill_down(state: DashboardState, alert_engine: AlertEngine, pipeline=None) -> None:
    dialog = _build_drill_down(alert_engine, pipeline)
    dialog.open()
