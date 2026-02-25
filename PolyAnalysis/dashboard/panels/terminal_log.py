"""Terminal Log panel — captures Python logging output into a dashboard card."""
import html as html_mod
import logging
from collections import deque
from typing import Callable
from nicegui import ui


MAX_LINES = 500
_DISPLAY_LINES = 50  # number of lines shown in the panel

# Shared log buffer — the handler appends here, the panel reads from here.
_log_buffer: deque[str] = deque(maxlen=MAX_LINES)
_write_counter: int = 0  # monotonic counter incremented on every append


class _DashboardLogHandler(logging.Handler):
    """Logging handler that appends formatted records to the shared buffer."""

    def emit(self, record: logging.LogRecord) -> None:
        global _write_counter
        try:
            msg = self.format(record)
            _log_buffer.append(msg)
            _write_counter += 1
        except Exception:
            self.handleError(record)


_handler: _DashboardLogHandler | None = None


def install_log_handler() -> None:
    """Attach the dashboard log handler to the root logger (call once at startup)."""
    global _handler
    if _handler is not None:
        return
    _handler = _DashboardLogHandler()
    _handler.setFormatter(
        logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    )
    logging.getLogger().addHandler(_handler)


def render_panel() -> Callable:
    """Render a full-width terminal card and return an update callback."""
    collapsed = [False]

    with ui.card().classes("w-full p-4").style("background-color: #0d0d0d;"):
        with ui.row().classes("w-full justify-between items-center mb-2"):
            ui.label("Terminal").classes("text-sm text-gray-400 uppercase tracking-wide")
            toggle = ui.switch("Live", value=True).props("dense color=grey")

        log_area = ui.html("", sanitize=False).classes("w-full").style(
            "font-family: 'SF Mono', 'Fira Code', 'Consolas', monospace; "
            "font-size: 12px; line-height: 1.4; color: #a3a3a3; "
            "max-height: 300px; overflow-y: auto; white-space: pre-wrap; "
            "word-break: break-all;"
        )

    def _on_toggle(e):
        collapsed[0] = not e.value
        if collapsed[0]:
            log_area.content = ""
            log_area.set_visibility(False)
        else:
            log_area.set_visibility(True)

    toggle.on_value_change(_on_toggle)

    def _colorize(line: str) -> str:
        escaped = html_mod.escape(line)
        if " ERROR " in line:
            return f'<span style="color:#ef4444">{escaped}</span>'
        if " WARNING " in line:
            return f'<span style="color:#eab308">{escaped}</span>'
        if " INFO " in line:
            return f'<span style="color:#a3a3a3">{escaped}</span>'
        if " DEBUG " in line:
            return f'<span style="color:#6b7280">{escaped}</span>'
        return escaped

    last_seen = [0]  # tracks _write_counter to detect new log lines

    def update():
        if collapsed[0]:
            return

        if _write_counter == last_seen[0]:
            return  # no new log lines — skip the DOM update
        last_seen[0] = _write_counter

        lines = list(_log_buffer)
        content = "<br>".join(_colorize(l) for l in lines[-_DISPLAY_LINES:])
        log_area.content = content

    update()
    return update
