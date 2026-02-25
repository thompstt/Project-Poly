"""Full-screen drill-down dialog wrapper."""
from nicegui import ui
from typing import Callable


def drill_down_dialog(title: str, content_builder: Callable) -> ui.dialog:
    """Create a full-screen dialog for detailed panel views.

    Args:
        title: Dialog title.
        content_builder: Callable that builds the dialog content.
    """
    with ui.dialog().props("full-width full-height") as dialog:
        with ui.card().classes("w-full h-full"):
            with ui.row().classes("items-center justify-between w-full mb-4"):
                ui.label(title).classes("text-2xl font-bold")
                ui.button(icon="close", on_click=dialog.close).props("flat round")
            with ui.element("div").classes("w-full flex-grow overflow-auto"):
                content_builder()
    return dialog
