"""Decision Signal — EV-Kelly edge display with action badge."""

from typing import Callable

from nicegui import ui

from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.panels._indicator_extract import extract_indicators
from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly, EVKellyResult

_ACTION_CLASS = {
    "BUY YES": "bg-green-600 text-white",
    "BUY NO": "bg-red-600 text-white",
    "WAIT": "bg-gray-600 text-gray-200",
}

SECS_PER_YEAR = 365.25 * 24 * 3600


def _evaluate(state: DashboardState) -> EVKellyResult:
    """Extract indicators from state and run EV-Kelly engine."""
    snap = extract_indicators(state)

    # Compute t_remaining_seconds
    t_remaining = snap.t_remaining_seconds
    if t_remaining is None and snap.t_years is not None and snap.t_years > 0:
        t_remaining = snap.t_years * SECS_PER_YEAR

    return evaluate_ev_kelly(
        spot=snap.btc_price,
        strike=snap.strike_price,
        vol=snap.vol,
        t_remaining_seconds=t_remaining,
        yes_price=snap.yes_price,
        no_price=snap.no_price,
        btc_momentum_pct=snap.btc_momentum_pct,
    )


def _tooltip_text(r: EVKellyResult) -> str:
    """Build tooltip from EV-Kelly diagnostic fields."""
    lines = [
        f"P(model): {r.p_model:.3f}",
        f"P(adjusted): {r.p_adjusted:.3f}",
        f"P(blended): {r.p_blended:.3f}",
        f"Blend α: {r.blend_alpha:.2f}",
        f"Momentum logit: {r.momentum_logit:+.4f}",
        f"T_eff: {r.t_eff_seconds:.0f}s",
        f"Edge YES: {r.edge_yes:+.4f}  NO: {r.edge_no:+.4f}",
        f"Kelly YES: {r.kelly_yes:.4f}  NO: {r.kelly_no:.4f}",
    ]
    return "\n".join(lines)


def render_panel(state: DashboardState) -> Callable:
    """Render the EV-Kelly decision signal panel and return an update closure."""
    result = _evaluate(state)

    with ui.card().classes("w-full mb-4").style(
        "background-color: #1e1e1e; border: 1px solid #333; padding: 12px 20px;"
    ).tooltip(_tooltip_text(result)):
        with ui.row().classes("w-full items-center gap-4"):
            # Edge bar: P_blended vs market price
            with ui.column().classes("flex-grow gap-1"):
                with ui.row().classes("w-full items-center gap-2"):
                    edge_pct = max(0, min(100, (result.p_blended - 0.3) / 0.4 * 100))
                    mkt_pct = max(0, min(100, (result.yes_price - 0.3) / 0.4 * 100))
                    with ui.row().classes("w-full h-6 rounded overflow-hidden gap-0 relative").style("background-color: #333;"):
                        edge_bar = ui.element("div").classes("h-full bg-blue-500 absolute").style(
                            f"width: {edge_pct:.1f}%; transition: width 0.3s; opacity: 0.7;"
                        )
                        mkt_marker = ui.element("div").classes("h-full bg-yellow-400 absolute").style(
                            f"left: {mkt_pct:.1f}%; width: 2px;"
                        )
                with ui.row().classes("w-full justify-between text-xs"):
                    edge_label = ui.label(
                        f"Edge: {result.edge_yes:+.1%}" if result.edge_yes > result.edge_no
                        else f"Edge: {result.edge_no:+.1%}" if result.edge_no > 0
                        else "Edge: 0.0%"
                    ).classes("text-blue-400")
                    kelly_label = ui.label(
                        f"Kelly: {max(result.kelly_yes, result.kelly_no):.3f}"
                    ).classes("text-gray-400")
                    tier_label = ui.label(f"Tier: {result.size_tier}").classes("text-gray-400")
                    blend_label = ui.label(f"α={result.blend_alpha:.2f}").classes("text-gray-500")

            # Action badge
            with ui.column().classes("items-center gap-0"):
                a_cls = _ACTION_CLASS.get(result.action, "bg-gray-600 text-gray-200")
                badge = ui.label(result.action).classes(
                    f"px-4 py-1 rounded font-bold text-sm whitespace-nowrap {a_cls}"
                )

    _last_version = [-1]

    def update():
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version
        r = _evaluate(state)

        # Update edge bar
        edge_pct = max(0, min(100, (r.p_blended - 0.3) / 0.4 * 100))
        mkt_pct = max(0, min(100, (r.yes_price - 0.3) / 0.4 * 100))
        edge_bar.style(f"width: {edge_pct:.1f}%; transition: width 0.3s; opacity: 0.7;")
        mkt_marker.style(f"left: {mkt_pct:.1f}%; width: 2px;")

        # Update labels
        if r.edge_yes > r.edge_no:
            edge_label.text = f"Edge: {r.edge_yes:+.1%}"
        elif r.edge_no > 0:
            edge_label.text = f"Edge: {r.edge_no:+.1%}"
        else:
            edge_label.text = "Edge: 0.0%"
        kelly_label.text = f"Kelly: {max(r.kelly_yes, r.kelly_no):.3f}"
        tier_label.text = f"Tier: {r.size_tier}"
        blend_label.text = f"α={r.blend_alpha:.2f}"

        # Update badge
        a_cls = _ACTION_CLASS.get(r.action, "bg-gray-600 text-gray-200")
        badge.classes(replace=f"px-4 py-1 rounded font-bold text-sm whitespace-nowrap {a_cls}")
        badge.text = r.action
        badge.update()

    return update
