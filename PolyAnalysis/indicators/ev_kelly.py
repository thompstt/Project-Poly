"""EV-Kelly decision engine — probability estimation + edge + Kelly sizing.

Replaces the multiplicative scoring chain with a principled 2-stage approach:
  Stage 1: Probability estimation (BS model + momentum + market blend)
  Stage 2: Edge computation + Kelly fraction gating

See docs/plans/2026-02-06-ev-kelly-engine-design.md for full rationale.
"""

import math
from dataclasses import dataclass
from typing import Optional

from PolyAnalysis.indicators.calculator import es_anchor_probability


def taker_fee_per_share(price: float) -> float:
    """Polymarket dynamic taker fee for 15-min crypto markets.

    fee_per_share = feeRate * (p * (1 - p))^exponent
    where feeRate=0.25, exponent=2.

    Returns fee per share (multiply by share count for total fee).
    """
    return 0.25 * (price * (1.0 - price)) ** 2


@dataclass
class EVKellyResult:
    """Output of the EV-Kelly decision engine."""

    # Stage 1: Probability estimation
    p_model: float          # raw BS probability (before adjustment)
    p_adjusted: float       # after momentum log-odds adjustment
    p_blended: float        # after market blend (possibly capped)
    p_blended_raw: float    # uncapped p_blended for analysis
    blend_alpha: float      # model weight (1.0 = full model, 0.0 = full market)
    momentum_logit: float   # log-odds adjustment applied
    t_eff_seconds: float    # effective time after floor

    # Stage 2: Edge + Kelly
    edge_yes: float         # P_blended - yes_price
    edge_no: float          # (1 - P_blended) - no_price
    kelly_yes: float        # quarter-Kelly fraction for YES
    kelly_no: float         # quarter-Kelly fraction for NO
    action: str             # "BUY YES", "BUY NO", "WAIT"
    size_tier: str          # "FULL", "SMALL", "NONE"

    # Pre-hysteresis signal for offline calibration analysis
    hypothetical_action: str
    hypothetical_tier: str

    # Inputs preserved for analysis
    yes_price: float
    no_price: float
    spot: float
    strike: float
    vol_raw: float          # unscaled historical vol
    vol_scaled: float       # scaled vol used by BS model
    t_remaining_seconds: float
    btc_momentum_pct: float

    # Fee estimates (log-only, not used for gating)
    entry_fee_estimate: float   # taker fee per share at entry price
    exit_fee_estimate: float    # taker fee per share at entry price (conservative proxy)
    edge_yes_net: float         # edge_yes minus round-trip fees
    edge_no_net: float          # edge_no minus round-trip fees
    fee_pct_of_edge: float      # round-trip fee / abs(winning edge) — ratio, not percent (0.17 = 17%)


def momentum_adjustment(
    btc_momentum_pct: float,
    t_remaining_seconds: float,
    momentum_scale: float,
    max_logit: float = 0.15,
) -> float:
    """Log-odds adjustment from momentum, fading near expiry.

    Returns logit adjustment in [-max_logit, +max_logit].
    Momentum is a second-order correction capturing directional velocity
    that the static BS model misses.
    """
    raw = max(-1.0, min(1.0, btc_momentum_pct / momentum_scale))
    time_scale = min(t_remaining_seconds / 300.0, 1.0)
    return raw * max_logit * time_scale


def blend_probability(
    p_adjusted: float,
    market_yes_price: float,
    t_remaining_seconds: float,
    blend_start: float = 180.0,
    blend_end: float = 60.0,
) -> float:
    """Blend model probability with market price near expiry.

    - T > blend_start: full model (alpha = 1.0)
    - blend_end < T <= blend_start: linear ramp
    - T <= blend_end: full market (alpha = 0.0)
    """
    if t_remaining_seconds > blend_start:
        alpha = 1.0
    elif t_remaining_seconds > blend_end:
        alpha = (t_remaining_seconds - blend_end) / (blend_start - blend_end)
    else:
        alpha = 0.0
    return alpha * p_adjusted + (1.0 - alpha) * market_yes_price


def evaluate_ev_kelly(
    spot: Optional[float] = None,
    strike: Optional[float] = None,
    vol: Optional[float] = None,
    t_remaining_seconds: Optional[float] = None,
    yes_price: Optional[float] = None,
    no_price: Optional[float] = None,
    btc_momentum_pct: Optional[float] = None,
    # Config parameters
    kelly_fraction: float = 0.25,
    min_edge: float = 0.03,
    kelly_full_threshold: float = 0.04,
    kelly_small_threshold: float = 0.01,
    momentum_scale: float = 0.20,
    momentum_max_logit: float = 0.15,
    vol_scaling_factor: float = 1.8,
    market_age_seconds: Optional[float] = None,
    startup_delay_seconds: float = 60.0,
    t_floor_seconds: float = 30.0,
    blend_start_seconds: float = 180.0,
    blend_end_seconds: float = 60.0,
    p_blended_cap: float = None,
) -> EVKellyResult:
    """Compute EV-Kelly decision from market state.

    Stage 1: Probability estimation (BS + momentum + blend)
    Stage 2: Edge + Kelly gate + tier sizing
    """
    # Handle missing data
    if spot is None or strike is None or yes_price is None:
        return EVKellyResult(
            p_model=0.5, p_adjusted=0.5, p_blended=0.5, p_blended_raw=0.5,
            blend_alpha=1.0, momentum_logit=0.0, t_eff_seconds=0.0,
            edge_yes=0.0, edge_no=0.0, kelly_yes=0.0, kelly_no=0.0,
            action="WAIT", size_tier="NONE",
            hypothetical_action="WAIT", hypothetical_tier="NONE",
            yes_price=yes_price or 0.5, no_price=no_price or 0.5,
            spot=spot or 0.0, strike=strike or 0.0,
            vol_raw=vol or 0.0, vol_scaled=vol or 0.0, t_remaining_seconds=t_remaining_seconds or 0.0,
            btc_momentum_pct=btc_momentum_pct or 0.0,
            entry_fee_estimate=0.0, exit_fee_estimate=0.0,
            edge_yes_net=0.0, edge_no_net=0.0, fee_pct_of_edge=0.0,
        )

    v = vol if vol is not None and vol > 0 else 0.60  # fallback vol
    vol_scaled = v * vol_scaling_factor
    t_sec = t_remaining_seconds if t_remaining_seconds is not None else 450.0
    mom = btc_momentum_pct if btc_momentum_pct is not None else 0.0
    np_ = no_price if no_price is not None else (1.0 - yes_price)

    # ── Stage 1: Probability Estimation ──────────────────────────

    # 1a. Time floor
    t_eff = max(t_sec, t_floor_seconds)
    seconds_per_year = 365.25 * 24 * 3600
    t_eff_years = t_eff / seconds_per_year

    # 1b. Model probability
    p_model = es_anchor_probability(spot, strike, vol_scaled, t_eff_years)

    # 1c. Momentum adjustment in log-odds space
    logit_adj = momentum_adjustment(mom, t_sec, momentum_scale, momentum_max_logit)

    # Clamp logit to ±10 (≈ probability 0.999955) to prevent overflow when BS
    # returns exactly 0.0 or 1.0 at extreme distances. The cap ensures no amount
    # of momentum adjustment can push past 0.999955 — never absolute certainty.
    if 0 < p_model < 1:
        p_model_logit = math.log(p_model / (1 - p_model))
    else:
        p_model_logit = 10.0 if p_model >= 1 else -10.0

    adjusted_logit = p_model_logit + logit_adj
    p_adjusted = 1.0 / (1.0 + math.exp(-adjusted_logit))

    # 1d. Model-to-market blend
    alpha = (
        1.0 if t_sec > blend_start_seconds
        else (t_sec - blend_end_seconds) / (blend_start_seconds - blend_end_seconds)
        if t_sec > blend_end_seconds
        else 0.0
    )
    p_blended = alpha * p_adjusted + (1.0 - alpha) * yes_price
    p_blended_raw = p_blended
    if p_blended_cap is not None:
        p_blended = min(p_blended, p_blended_cap)

    # ── Stage 2: Edge + Kelly Gate ───────────────────────────────

    edge_yes = p_blended - yes_price
    edge_no = (1.0 - p_blended) - np_

    # Fee estimates (log-only — does not affect gating)
    entry_fee_yes = taker_fee_per_share(yes_price)
    entry_fee_no = taker_fee_per_share(np_)
    exit_fee_yes = taker_fee_per_share(yes_price)   # conservative: exit ≈ entry price
    exit_fee_no = taker_fee_per_share(np_)
    edge_yes_net = edge_yes - entry_fee_yes - exit_fee_yes
    edge_no_net = edge_no - entry_fee_no - exit_fee_no

    # Kelly for binary token: f* = edge / (1 - price)
    # where f is fraction of bankroll to SPEND on tokens (total cost basis).
    # At token price c: pays (1-c) profit on win, loses c on loss.
    # Odds b = (1-c)/c, so f* = (p*b - q)/b = (p - c)/(1 - c) = edge/(1 - price).
    k_yes = kelly_fraction * edge_yes / (1.0 - yes_price) if edge_yes > 0 and yes_price < 1.0 else 0.0
    k_no = kelly_fraction * edge_no / (1.0 - np_) if edge_no > 0 and np_ < 1.0 else 0.0

    # Action selection
    if k_yes > k_no and k_yes > 0:
        action = "BUY YES"
        kelly = k_yes
        edge = edge_yes
    elif k_no > 0:
        action = "BUY NO"
        kelly = k_no
        edge = edge_no
    else:
        action = "WAIT"
        kelly = 0.0
        edge = 0.0

    # Combined gate: Kelly fraction AND minimum edge
    if kelly >= kelly_full_threshold and edge >= min_edge:
        size_tier = "FULL"
    elif kelly >= kelly_small_threshold and edge >= min_edge:
        size_tier = "SMALL"
    else:
        size_tier = "NONE"
        action = "WAIT"

    # Fee percentage of winning edge
    if action == "BUY YES":
        _entry_fee = entry_fee_yes
        _exit_fee = exit_fee_yes
        _winning_edge = edge_yes
    elif action == "BUY NO":
        _entry_fee = entry_fee_no
        _exit_fee = exit_fee_no
        _winning_edge = edge_no
    else:
        _entry_fee = entry_fee_yes  # default to YES side for WAIT ticks
        _exit_fee = exit_fee_yes
        _winning_edge = max(abs(edge_yes), abs(edge_no))
    fee_pct_of_edge = (_entry_fee + _exit_fee) / max(abs(_winning_edge), 0.001)

    # Preserve hypothetical (pre-delay) action for offline analysis
    hypothetical_action = action
    hypothetical_tier = size_tier

    # Apply startup delay — force WAIT during early market
    if market_age_seconds is not None and market_age_seconds < startup_delay_seconds:
        action = "WAIT"
        size_tier = "NONE"

    return EVKellyResult(
        p_model=p_model,
        p_adjusted=p_adjusted,
        p_blended=p_blended,
        p_blended_raw=p_blended_raw,
        blend_alpha=alpha,
        momentum_logit=logit_adj,
        t_eff_seconds=t_eff,
        edge_yes=edge_yes,
        edge_no=edge_no,
        kelly_yes=k_yes,
        kelly_no=k_no,
        action=action,
        size_tier=size_tier,
        hypothetical_action=hypothetical_action,
        hypothetical_tier=hypothetical_tier,
        yes_price=yes_price,
        no_price=np_,
        spot=spot,
        strike=strike,
        vol_raw=v,
        vol_scaled=vol_scaled,
        t_remaining_seconds=t_sec,
        btc_momentum_pct=mom,
        entry_fee_estimate=_entry_fee,
        exit_fee_estimate=_exit_fee,
        edge_yes_net=edge_yes_net,
        edge_no_net=edge_no_net,
        fee_pct_of_edge=fee_pct_of_edge,
    )
