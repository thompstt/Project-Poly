"""Reusable panel card with KPI display and click-to-drill-down."""
from dataclasses import dataclass
from nicegui import ui
from typing import Callable, Optional


@dataclass
class PanelElements:
    """References to updatable UI elements within a panel card."""
    card: ui.card
    title: ui.label
    kpi_value: ui.label
    kpi_label: ui.label
    secondary_value: ui.label
    secondary_label: ui.label
    chart_container: ui.element


def panel_card(
    title: str,
    kpi_value: str,
    kpi_label: str,
    on_click: Optional[Callable] = None,
    secondary_value: Optional[str] = None,
    secondary_label: Optional[str] = None,
    chart_slot: Optional[Callable] = None,
    card_classes: str = "",
    card_style: str = "",
) -> PanelElements:
    """Render a summary panel card and return element references for live updates.

    Args:
        title: Panel title.
        kpi_value: Primary KPI value string.
        kpi_label: Label for primary KPI.
        on_click: Callback when card is clicked (opens drill-down).
        secondary_value: Optional secondary metric.
        secondary_label: Label for secondary metric.
        chart_slot: Optional callable that renders a mini-chart inside the card.
    """
    card = ui.card().classes(
        f"cursor-pointer hover:bg-gray-800 transition-colors p-4 {card_classes}".strip()
    ).style(f"min-height: 200px; {card_style}".strip())

    if on_click:
        card.on("click", on_click)

    with card:
        title_el = ui.label(title).classes("text-sm text-gray-400 uppercase tracking-wide")
        kpi_val_el = ui.label(kpi_value).classes("text-3xl font-bold mt-1")
        kpi_lbl_el = ui.label(kpi_label).classes("text-xs text-gray-500")

        with ui.row().classes("mt-2 items-baseline gap-2"):
            sec_val_el = ui.label(secondary_value or "").classes("text-lg font-semibold")
            sec_lbl_el = ui.label(secondary_label or "").classes("text-xs text-gray-500")

        chart_el = ui.element("div").classes("mt-3 w-full")
        if chart_slot:
            with chart_el:
                chart_slot()

    return PanelElements(
        card=card,
        title=title_el,
        kpi_value=kpi_val_el,
        kpi_label=kpi_lbl_el,
        secondary_value=sec_val_el,
        secondary_label=sec_lbl_el,
        chart_container=chart_el,
    )
