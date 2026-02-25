"""Pure-function indicator calculators for PolyAnalysis."""

import math
from datetime import datetime
from typing import Sequence

from scipy.stats import norm


PERIODS_PER_YEAR_30S = 365.25 * 24 * 120  # 30-second intervals


def es_anchor_probability(
    spot: float, strike: float, vol: float, time_to_expiry: float
) -> float:
    """P(BTC > strike at expiry) under lognormal assumption.

    Args:
        spot: Current BTC price
        strike: Strike price
        vol: Annualized volatility (e.g., 0.60 for 60%)
        time_to_expiry: Time in years (15 min ≈ 0.0000285)
    """
    if time_to_expiry <= 0:
        return 1.0 if spot > strike else 0.0
    d = (math.log(spot / strike) - 0.5 * vol**2 * time_to_expiry) / (
        vol * math.sqrt(time_to_expiry)
    )
    return float(norm.cdf(d))


def distance_to_strike_pct(btc_price: float, strike: float) -> float:
    """Percentage distance from BTC price to strike."""
    if strike == 0:
        raise ValueError("strike cannot be zero")
    return (btc_price - strike) / strike * 100


def volatility_adjusted_distance(
    btc_price: float, strike: float, vol: float, time_to_expiry: float = 1.0
) -> float:
    """Distance to strike in vol-scaled units: ln(S/K) / (σ√T).

    Args:
        btc_price: Current BTC price
        strike: Strike price
        vol: Annualized volatility
        time_to_expiry: Time to expiry in years
    """
    if strike <= 0:
        raise ValueError("strike must be positive")
    if vol <= 0:
        raise ValueError("vol must be positive")
    if time_to_expiry <= 0:
        raise ValueError("time_to_expiry must be positive")
    return math.log(btc_price / strike) / (vol * math.sqrt(time_to_expiry))


def normalized_time_remaining(
    now: datetime, start: datetime, end: datetime
) -> float:
    """Fraction of time remaining in [0.0, 1.0]."""
    total = (end - start).total_seconds()
    if total <= 0:
        return 0.0
    remaining = (end - now).total_seconds()
    return max(0.0, min(1.0, remaining / total))


def probability_decay_rate(
    btc_price: float, strike: float, volatility: float,
    time_remaining_years: float,
) -> float:
    """Analytical dP/dt of ES anchor probability.

    Full derivative: φ(d) * (term1 + term2) where
      d     = (ln(S/K) - ½σ²T) / (σ√T)
      term1 = -ln(S/K) / (2σT^{3/2})
      term2 = -σ / (2√T)

    Returns rate in probability-per-year units.
    """
    if time_remaining_years <= 0 or volatility <= 0 or strike <= 0 or btc_price <= 0:
        return 0.0
    log_ratio = math.log(btc_price / strike)
    sqrt_t = math.sqrt(time_remaining_years)
    d = (log_ratio - 0.5 * volatility**2 * time_remaining_years) / (volatility * sqrt_t)
    phi = norm.pdf(d)
    term1 = -log_ratio / (2 * volatility * time_remaining_years ** 1.5)
    term2 = -volatility / (2 * sqrt_t)
    return phi * (term1 + term2)


def ema(prices: Sequence[float], span: int = 20) -> float:
    """Exponential moving average. alpha = 2/(span+1)."""
    if not prices:
        raise ValueError("Need at least 1 price")
    alpha = 2.0 / (span + 1)
    result = prices[0]
    for price in prices[1:]:
        result = alpha * price + (1 - alpha) * result
    return result


def ema_trend(current_ema: float, previous_ema: float, threshold: float = 0.001) -> str:
    """Classify EMA direction as Up, Down, or Flat."""
    diff = current_ema - previous_ema
    if diff > threshold:
        return "Up"
    elif diff < -threshold:
        return "Down"
    return "Flat"


def btc_momentum(prices: Sequence[float], lookback: int = 20) -> float:
    """Rate of change: (price_now - price_N_ago) / price_N_ago * 100."""
    if len(prices) <= lookback:
        raise ValueError(f"Need more than {lookback} prices, got {len(prices)}")
    old = prices[-(lookback + 1)]
    new = prices[-1]
    return (new - old) / old * 100


def volume_trend_ratio(recent_volume: float, session_avg_volume: float) -> float:
    """Ratio of recent volume to session average."""
    if session_avg_volume == 0:
        return 0.0
    return recent_volume / session_avg_volume
