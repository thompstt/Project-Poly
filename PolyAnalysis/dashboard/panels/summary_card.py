"""Summary Card — 6 sub-cards answering the 4 mental model questions."""

from typing import Callable, Optional

from nicegui import ui

from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.panels._indicator_extract import extract_indicators
from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly

SECS_PER_YEAR = 365.25 * 24 * 3600


def _color_edge(edge: Optional[float]) -> str:
    if edge is None:
        return "text-gray-400"
    if edge > 0.02:
        return "text-green-400"
    if edge < -0.02:
        return "text-red-400"
    return "text-gray-400"


def _fmt(val: Optional[float], fmt: str = ".2f", suffix: str = "") -> str:
    if val is None:
        return "—"
    return f"{val:{fmt}}{suffix}"


def _fmt_pct(val: Optional[float]) -> str:
    if val is None:
        return "—"
    return f"{val:+.1%}"


def _fmt_price(val: Optional[float]) -> str:
    if val is None:
        return "—"
    return f"${val:,.0f}"


def render_panel(state: DashboardState) -> Callable:
    """Render the 6-sub-card summary and return an update closure."""

    card_style = "background-color: #252525; border: 1px solid #333; border-radius: 8px; padding: 10px;"
    header_cls = "text-sm font-semibold text-gray-500 uppercase tracking-wide"
    hero_cls = "text-2xl font-bold"
    hero_label_cls = "text-xs text-gray-500"
    metric_cls = "text-xs text-gray-400"

    with ui.card().classes("w-full mb-4").style(
        "background-color: #1e1e1e; border: 1px solid #333; padding: 16px;"
    ):
        with ui.grid(columns=6).classes("w-full gap-3"):

            # --- Sub-card 1: Market State ---
            with ui.column().style(card_style):
                ui.label("MARKET STATE").classes(header_cls)
                ui.label("BTC Price").classes(hero_label_cls)
                hero_market = ui.label("—").classes(f"{hero_cls} text-gray-200")
                m_strike = ui.label("Strike: —").classes(metric_cls)
                m_yes_no = ui.label("YES/NO: —").classes(metric_cls)
                m_time = ui.label("Time: —").classes(metric_cls)
                m_spread = ui.label("Spread: —").classes(metric_cls)

            # --- Sub-card 2: Theoretical Edge ---
            with ui.column().style(card_style):
                ui.label("THEORETICAL EDGE").classes(header_cls)
                ui.label("Raw Edge").classes(hero_label_cls)
                hero_edge = ui.label("—").classes(f"{hero_cls} text-gray-400")
                m_es = ui.label("ES Prob: —").classes(metric_cls)
                m_mkt = ui.label("Market: —").classes(metric_cls)
                m_vol = ui.label("Vol: —").classes(metric_cls)
                m_vad = ui.label("Vol-Adj Dist: —").classes(metric_cls)

            # --- Sub-card 3: Momentum & Flow ---
            with ui.column().style(card_style):
                ui.label("MOMENTUM & FLOW").classes(header_cls)
                ui.label("BTC Momentum").classes(hero_label_cls)
                hero_mom = ui.label("—").classes(f"{hero_cls} text-gray-400")
                m_ema_trend = ui.label("EMA: —").classes(metric_cls)
                m_ema_slope = ui.label("EMA Slope: —").classes(metric_cls)
                m_volratio = ui.label("Vol Ratio: —").classes(metric_cls)

            # --- Sub-card 4: Time & Decay ---
            with ui.column().style(card_style):
                ui.label("TIME & DECAY").classes(header_cls)
                ui.label("T_eff").classes(hero_label_cls)
                hero_teff = ui.label("—").classes(f"{hero_cls} text-gray-400")
                m_decay_rate = ui.label("Decay Rate: —").classes(metric_cls)
                m_t_norm = ui.label("Time Norm: —").classes(metric_cls)
                m_blend_alpha = ui.label("Blend α: —").classes(metric_cls)

            # --- Sub-card 5: EV-Kelly Engine ---
            with ui.column().style(card_style):
                ui.label("EV-KELLY ENGINE").classes(header_cls)
                ui.label("Kelly Fraction").classes(hero_label_cls)
                hero_kelly = ui.label("—").classes(f"{hero_cls} text-gray-400")
                m_edge_yes = ui.label("Edge YES: —").classes(metric_cls)
                m_edge_no = ui.label("Edge NO: —").classes(metric_cls)
                m_size_tier = ui.label("Tier: —").classes(metric_cls)
                m_action = ui.label("Action: —").classes(metric_cls)

            # --- Sub-card 6: Probability Model ---
            with ui.column().style(card_style):
                ui.label("PROBABILITY MODEL").classes(header_cls)
                ui.label("P(blended)").classes(hero_label_cls)
                hero_pblend = ui.label("—").classes(f"{hero_cls} text-gray-400")
                m_pmodel = ui.label("P(model): —").classes(metric_cls)
                m_padj = ui.label("P(adjusted): —").classes(metric_cls)
                m_mom_logit = ui.label("Mom Logit: —").classes(metric_cls)

    _last_version = [-1]

    def update():
        if state.data_version == _last_version[0]:
            return
        _last_version[0] = state.data_version

        snap = extract_indicators(state)

        # --- Card 1: Market State ---
        if snap.btc_price and snap.strike_price:
            dist = snap.btc_price - snap.strike_price
            color = "text-green-400" if dist >= 0 else "text-red-400"
            hero_market.text = _fmt_price(snap.btc_price)
            hero_market.classes(replace=f"{hero_cls} {color}")
        else:
            hero_market.text = _fmt_price(snap.btc_price)
        m_strike.text = f"Strike: {_fmt_price(snap.strike_price)}"
        m_yes_no.text = f"YES/NO: {_fmt(snap.yes_price)} / {_fmt(snap.no_price)}"
        m_time.text = f"Time: {snap.time_remaining_str or '—'}"
        m_spread.text = f"Spread: {_fmt(snap.spread, '.3f')}"

        # --- Card 2: Theoretical Edge ---
        raw_edge = None
        if snap.es_prob is not None and snap.yes_price is not None:
            raw_edge = snap.es_prob - snap.yes_price
        hero_edge.text = _fmt_pct(raw_edge)
        hero_edge.classes(replace=f"{hero_cls} {_color_edge(raw_edge)}")
        m_es.text = f"ES Prob: {_fmt(snap.es_prob)}"
        m_mkt.text = f"Market: {_fmt(snap.yes_price)}"
        m_vol.text = f"Vol: {_fmt(snap.vol, '.0%') if snap.vol else '—'}"
        m_vad.text = f"Vol-Adj Dist: {_fmt(snap.vol_adj_dist)}σ"

        # --- Card 3: Momentum & Flow ---
        hero_mom.text = f"{_fmt(snap.btc_momentum_pct, '+.2f')}%"
        if snap.btc_momentum_pct is not None and raw_edge is not None:
            aligned = (snap.btc_momentum_pct > 0) == (raw_edge > 0)
            mom_color = "text-green-400" if aligned else "text-red-400"
        else:
            mom_color = "text-gray-400"
        hero_mom.classes(replace=f"{hero_cls} {mom_color}")
        m_ema_trend.text = f"EMA: {snap.ema_direction or '—'}"
        ema_slope = None
        if snap.ema_current is not None and snap.ema_previous is not None:
            ema_slope = snap.ema_current - snap.ema_previous
        m_ema_slope.text = f"EMA Slope: {_fmt(ema_slope, '+.4f')}"
        m_volratio.text = f"Vol Ratio: {_fmt(snap.volume_ratio, '.1f')}x"

        # --- Run EV-Kelly engine ---
        t_remaining = snap.t_remaining_seconds
        if t_remaining is None and snap.t_years is not None and snap.t_years > 0:
            t_remaining = snap.t_years * SECS_PER_YEAR

        ev = evaluate_ev_kelly(
            spot=snap.btc_price,
            strike=snap.strike_price,
            vol=snap.vol,
            t_remaining_seconds=t_remaining,
            yes_price=snap.yes_price,
            no_price=snap.no_price,
            btc_momentum_pct=snap.btc_momentum_pct,
        )

        # --- Card 4: Time & Decay ---
        if t_remaining is not None:
            hero_teff.text = f"{ev.t_eff_seconds:.0f}s"
            teff_color = "text-green-400" if ev.t_eff_seconds > 180 else "text-yellow-400" if ev.t_eff_seconds > 60 else "text-red-400"
            hero_teff.classes(replace=f"{hero_cls} {teff_color}")
        else:
            hero_teff.text = "—"
        m_decay_rate.text = f"Decay Rate: {_fmt(snap.prob_decay_rate, '.1f')}"
        m_t_norm.text = f"Time Norm: {_fmt(snap.t_norm)}"
        m_blend_alpha.text = f"Blend α: {ev.blend_alpha:.2f}"

        # --- Card 5: EV-Kelly Engine ---
        best_kelly = max(ev.kelly_yes, ev.kelly_no)
        hero_kelly.text = f"{best_kelly:.4f}"
        if best_kelly >= 0.04:
            kelly_color = "text-green-400"
        elif best_kelly >= 0.01:
            kelly_color = "text-blue-400"
        elif best_kelly > 0:
            kelly_color = "text-yellow-400"
        else:
            kelly_color = "text-gray-400"
        hero_kelly.classes(replace=f"{hero_cls} {kelly_color}")
        m_edge_yes.text = f"Edge YES: {ev.edge_yes:+.4f}"
        m_edge_no.text = f"Edge NO: {ev.edge_no:+.4f}"
        m_size_tier.text = f"Tier: {ev.size_tier}"
        action_color = "text-green-400" if ev.action == "BUY YES" else "text-red-400" if ev.action == "BUY NO" else "text-gray-400"
        m_action.text = f"Action: {ev.action}"
        m_action.classes(replace=f"text-xs {action_color}")

        # --- Card 6: Probability Model ---
        hero_pblend.text = f"{ev.p_blended:.3f}"
        pblend_color = "text-green-400" if ev.p_blended > 0.6 else "text-red-400" if ev.p_blended < 0.4 else "text-gray-400"
        hero_pblend.classes(replace=f"{hero_cls} {pblend_color}")
        m_pmodel.text = f"P(model): {ev.p_model:.3f}"
        m_padj.text = f"P(adjusted): {ev.p_adjusted:.3f}"
        m_mom_logit.text = f"Mom Logit: {ev.momentum_logit:+.4f}"

    return update
