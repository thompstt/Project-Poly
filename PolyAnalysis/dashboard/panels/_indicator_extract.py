"""Shared indicator extraction from dashboard state."""

from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Optional

from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.panels._snapshot_utils import (
    get_deduped_snapshots,
    get_volatility_series,
)
from PolyAnalysis.indicators.calculator import (
    es_anchor_probability,
    volatility_adjusted_distance,
    normalized_time_remaining,
    probability_decay_rate,
    btc_momentum,
    ema,
    ema_trend,
    volume_trend_ratio,
)

SECS_PER_YEAR = 365.25 * 24 * 3600


@dataclass
class IndicatorSnapshot:
    """All indicator values extracted from current state."""
    es_prob: Optional[float] = None
    yes_price: Optional[float] = None
    no_price: Optional[float] = None
    spread: Optional[float] = None
    btc_price: Optional[float] = None
    strike_price: Optional[float] = None
    vol: Optional[float] = None
    vol_adj_dist: Optional[float] = None
    btc_momentum_pct: Optional[float] = None
    ema_direction: Optional[str] = None
    ema_current: Optional[float] = None
    ema_previous: Optional[float] = None
    volume_ratio: Optional[float] = None
    t_norm: Optional[float] = None
    t_years: Optional[float] = None
    t_remaining_seconds: Optional[float] = None  # seconds until expiry
    prob_decay_rate: Optional[float] = None
    time_remaining_str: Optional[str] = None


def extract_indicators(state: DashboardState) -> IndicatorSnapshot:
    """Extract all indicator values from current state snapshots.

    Used by decision_signal and summary_card panels.
    """
    def _build() -> IndicatorSnapshot:
        snap = IndicatorSnapshot()
        snaps = get_deduped_snapshots(state)
        if not snaps:
            return snap

        latest = snaps[-1]
        snap.yes_price = latest.get("yes_price")
        snap.no_price = latest.get("no_price")
        snap.spread = latest.get("spread")
        snap.btc_price = latest.get("btc_price")
        snap.strike_price = latest.get("strike_price")

        # Build price histories
        price_history = [s["btc_price"] for s in snaps if s.get("btc_price") is not None]
        yes_prices = [s["yes_price"] for s in snaps if s.get("yes_price") is not None]

        # Volume ratio
        volumes = [s["volume"] for s in snaps if s.get("volume") is not None]
        if volumes and len(volumes) >= 2:
            session_avg = sum(volumes) / len(volumes)
            snap.volume_ratio = volume_trend_ratio(volumes[-1], session_avg)

        # Volatility
        _, vols = get_volatility_series(state)
        if vols and vols[-1] > 0:
            snap.vol = vols[-1]

        # Time to expiry + normalized time
        end_raw = latest.get("end_time")
        ts_raw = latest.get("timestamp")
        start_raw = snaps[0].get("timestamp") if snaps else None
        if end_raw and ts_raw:
            try:
                end_dt = datetime.fromisoformat(end_raw.replace("Z", "+00:00"))
                if end_dt.tzinfo is None:
                    end_dt = end_dt.replace(tzinfo=timezone.utc)
                now_dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                if now_dt.tzinfo is None:
                    now_dt = now_dt.replace(tzinfo=timezone.utc)
                t_years = (end_dt - now_dt).total_seconds() / SECS_PER_YEAR
                if t_years > 0:
                    snap.t_years = t_years
                remaining_secs = (end_dt - now_dt).total_seconds()
                if remaining_secs > 0:
                    snap.t_remaining_seconds = remaining_secs
                    mins, secs = divmod(int(remaining_secs), 60)
                    snap.time_remaining_str = f"{mins}m {secs:02d}s"
                if start_raw:
                    start_dt = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
                    if start_dt.tzinfo is None:
                        start_dt = start_dt.replace(tzinfo=timezone.utc)
                    snap.t_norm = normalized_time_remaining(now_dt, start_dt, end_dt)
            except (ValueError, TypeError):
                pass

        # ES probability
        if snap.btc_price and snap.strike_price and snap.strike_price > 0 and snap.vol and snap.t_years:
            try:
                snap.es_prob = es_anchor_probability(snap.btc_price, snap.strike_price, snap.vol, snap.t_years)
            except (ValueError, ZeroDivisionError):
                pass

        # Vol-adjusted distance
        if snap.btc_price and snap.strike_price and snap.strike_price > 0 and snap.vol and snap.t_years:
            try:
                snap.vol_adj_dist = volatility_adjusted_distance(
                    snap.btc_price, snap.strike_price, snap.vol, snap.t_years
                )
            except (ValueError, ZeroDivisionError):
                pass

        # BTC momentum
        if len(price_history) >= 2:
            try:
                snap.btc_momentum_pct = btc_momentum(price_history, lookback=20)
            except (ValueError, ZeroDivisionError):
                pass

        # EMA direction
        if len(yes_prices) >= 2:
            try:
                snap.ema_current = ema(yes_prices)
                snap.ema_previous = ema(yes_prices[:-1])
                snap.ema_direction = ema_trend(snap.ema_current, snap.ema_previous)
            except (ValueError, ZeroDivisionError):
                pass

        # Probability decay rate
        if snap.btc_price and snap.strike_price and snap.strike_price > 0 and snap.vol and snap.t_years:
            try:
                snap.prob_decay_rate = probability_decay_rate(
                    snap.btc_price, snap.strike_price, snap.vol, snap.t_years,
                )
            except (ValueError, ZeroDivisionError):
                pass

        return snap

    return state.cached("indicator_snapshot", _build)
