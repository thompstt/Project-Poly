"""Plotly chart builder helpers with dark theme."""
from datetime import datetime, timezone
import time
import plotly.graph_objects as go
from typing import Any, List

DARK_LAYOUT = dict(
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
    font=dict(color="#9ca3af"),
    margin=dict(l=0, r=0, t=0, b=0),
    xaxis=dict(gridcolor="#374151", showgrid=True),
    yaxis=dict(gridcolor="#374151", showgrid=True),
)

# Target: one chart push per dashboard tick (1s), while still avoiding
# duplicate pushes inside the same tick burst.
DEFAULT_CHART_PUSH_INTERVAL_SECONDS = 1.0


def consume_chart_push_slot(
    last_push_at: list[float],
    min_interval_seconds: float = DEFAULT_CHART_PUSH_INTERVAL_SECONDS,
) -> bool:
    """Rate-limit expensive plotly figure pushes from UI panels.

    last_push_at must be a single-item mutable list (e.g. [0.0]) held by panel closure.
    """
    now = time.monotonic()
    if now - last_push_at[0] < min_interval_seconds:
        return False
    last_push_at[0] = now
    return True


def mark_chart_pushed(last_push_at: list[float]) -> None:
    """Mark now as the latest chart push timestamp."""
    last_push_at[0] = time.monotonic()


def sparkline(
    x: list,
    y: list,
    color: str = "#3b82f6",
    height: int = 80,
    strike: float | None = None,
    hover_times: list[str] | None = None,
    y_hover_template: str = "%{y}",
) -> go.Figure:
    """Small inline chart with no axes or labels."""
    fig = go.Figure()
    update_sparkline_figure(
        fig,
        x,
        y,
        color=color,
        height=height,
        strike=strike,
        hover_times=hover_times,
        y_hover_template=y_hover_template,
    )
    return fig


def update_sparkline_figure(
    fig: go.Figure,
    x: list,
    y: list,
    color: str = "#3b82f6",
    height: int = 80,
    strike: float | None = None,
    hover_times: list[str] | None = None,
    y_hover_template: str = "%{y}",
) -> go.Figure:
    """Update an existing sparkline figure in place (avoids rebuilding objects)."""
    line = dict(color=color, width=2)
    customdata = _hover_time_labels(x, hover_times)
    hovertemplate = f"%{{customdata}}<br>{y_hover_template}<extra></extra>"
    if fig.data:
        fig.data[0].x = x
        fig.data[0].y = y
        fig.data[0].line = line
        fig.data[0].customdata = customdata
        fig.data[0].hovertemplate = hovertemplate
    else:
        fig.add_trace(
            go.Scatter(
                x=x,
                y=y,
                mode="lines",
                line=line,
                customdata=customdata,
                hovertemplate=hovertemplate,
            )
        )
    fig.update_layout(
        **{**DARK_LAYOUT,
           "xaxis": dict(visible=False),
           "yaxis": dict(visible=False),
           "margin": dict(l=0, r=0, t=0, b=0)},
        height=height,
        showlegend=False,
    )
    _set_strike_shape(fig, strike)
    return fig


def series_signature(*series: list[Any]) -> tuple:
    """Cheap change signature for time-series UI updates."""
    sig: list[tuple[int, Any, Any]] = []
    for values in series:
        if not values:
            sig.append((0, None, None))
        else:
            sig.append((len(values), values[0], values[-1]))
    return tuple(sig)


def line_chart(
    x: list,
    y: list,
    title: str = "",
    color: str = "#3b82f6",
    height: int = 400,
    y_label: str = "",
    strike: float | None = None,
    hover_times: list[str] | None = None,
    y_hover_template: str = "%{y}",
) -> go.Figure:
    """Standard line chart with dark theme."""
    customdata = _hover_time_labels(x, hover_times)
    fig = go.Figure(
        go.Scatter(
            x=x,
            y=y,
            mode="lines",
            line=dict(color=color, width=2),
            customdata=customdata,
            hovertemplate=f"%{{customdata}}<br>{y_hover_template}<extra></extra>",
        )
    )
    fig.update_layout(**DARK_LAYOUT, height=height, title=title, yaxis_title=y_label)
    _set_strike_shape(fig, strike)
    return fig


def bar_chart(
    x: list,
    y: list,
    color: str = "#3b82f6",
    height: int = 400,
    hover_times: list[str] | None = None,
    y_hover_template: str = "%{y}",
) -> go.Figure:
    """Bar chart with dark theme."""
    fig = go.Figure(
        go.Bar(
            x=x,
            y=y,
            marker_color=color,
            customdata=_hover_time_labels(x, hover_times),
            hovertemplate=f"%{{customdata}}<br>{y_hover_template}<extra></extra>",
        )
    )
    fig.update_layout(**DARK_LAYOUT, height=height)
    return fig


def pie_chart(labels: list, values: list, height: int = 300) -> go.Figure:
    """Pie/donut chart."""
    fig = go.Figure()
    update_pie_figure(fig, labels, values, height=height)
    return fig


def update_pie_figure(fig: go.Figure, labels: list, values: list, height: int = 300) -> go.Figure:
    """Update an existing pie figure in place."""
    marker = dict(colors=["#3b82f6", "#f59e0b", "#ef4444", "#22c55e"])
    if fig.data:
        fig.data[0].labels = labels
        fig.data[0].values = values
        fig.data[0].hole = 0.4
        fig.data[0].marker = marker
        fig.data[0].hovertemplate = "%{label}<br>%{value}<extra></extra>"
    else:
        fig.add_trace(
            go.Pie(
                labels=labels,
                values=values,
                hole=0.4,
                marker=marker,
                hovertemplate="%{label}<br>%{value}<extra></extra>",
            )
        )
    fig.update_layout(**DARK_LAYOUT, height=height, showlegend=True)
    return fig


def multi_line_chart(
    traces: List[dict],
    height: int = 400,
    title: str = "",
    y_hover_template: str = "%{y}",
) -> go.Figure:
    """Multiple line traces on one chart.

    traces: list of {"x": [], "y": [], "name": str, "color": str}
    """
    fig = go.Figure()
    for t in traces:
        x = t["x"]
        fig.add_trace(
            go.Scatter(
                x=x,
                y=t["y"],
                name=t.get("name", ""),
                mode="lines",
                line=dict(color=t.get("color", "#3b82f6"), width=2),
                customdata=_hover_time_labels(x, t.get("hover_times")),
                hovertemplate=f"%{{customdata}}<br>{y_hover_template}<extra></extra>",
            )
        )
    fig.update_layout(**DARK_LAYOUT, height=height, title=title, showlegend=True)
    return fig


def _set_strike_shape(fig: go.Figure, strike: float | None) -> None:
    """Set or clear a horizontal strike reference line."""
    if strike is None:
        fig.layout.shapes = ()
        return
    fig.update_layout(
        shapes=[
            dict(
                type="line",
                xref="paper",
                x0=0,
                x1=1,
                yref="y",
                y0=strike,
                y1=strike,
                line=dict(color="#f59e0b", width=1.5, dash="dash"),
            )
        ]
    )


def _hover_time_labels(x: list, hover_times: list[str] | None) -> list[str]:
    if hover_times is not None:
        return hover_times
    return [_format_hover_time(v) for v in x]


def _format_hover_time(value: Any) -> str:
    if isinstance(value, datetime):
        dt = value
    else:
        raw = str(value)
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except Exception:
            return raw
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone().strftime("%H:%M:%S")
