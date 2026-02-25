"""Shared snapshot utilities for dashboard panels."""
import math
from typing import TYPE_CHECKING

from PolyAnalysis.indicators.calculator import PERIODS_PER_YEAR_30S

if TYPE_CHECKING:
    from PolyAnalysis.dashboard.state import DashboardState

CHART_MAX_POINTS_BY_PRESET = {
    # Card sparklines: keep payload compact for 1Hz chart pushes.
    "Market": 360,
    "1H": 360,
    "6H": 480,
    "24H": 720,
    "7D": 960,
}
DEFAULT_CHART_MAX_POINTS = 360


def _series_cache_key(state: "DashboardState", suffix: str) -> tuple:
    """Cache key bound to snapshot window contents, not generic data_version."""
    return (state.snapshot_cache_key(), suffix)


def _chart_max_points(state: "DashboardState") -> int:
    return CHART_MAX_POINTS_BY_PRESET.get(state.time_range.preset, DEFAULT_CHART_MAX_POINTS)


def _sample_indexes(count: int, max_points: int) -> list[int]:
    """Evenly sample index positions while preserving first and last points."""
    if count <= max_points:
        return list(range(count))
    if max_points <= 1:
        return [count - 1]
    if max_points == 2:
        return [0, count - 1]

    step = (count - 1) / (max_points - 1)
    sampled: list[int] = []
    last = -1
    for i in range(max_points):
        idx = int(round(i * step))
        if idx <= last:
            idx = last + 1
        if idx >= count:
            idx = count - 1
        sampled.append(idx)
        last = idx
    sampled[-1] = count - 1
    return sampled


def downsample_series(times: list[str], *series: list[float], max_points: int) -> tuple:
    """Downsample parallel series to a point budget for UI rendering."""
    if not times:
        return ([], *([] for _ in series))
    if len(times) <= max_points:
        return (times, *series)

    idxs = _sample_indexes(len(times), max_points)
    sampled_times = [times[i] for i in idxs]
    sampled_series = [[vals[i] for i in idxs] for vals in series]
    return (sampled_times, *sampled_series)


def _downsample_rows(rows: list[dict], max_points: int) -> list[dict]:
    if len(rows) <= max_points:
        return rows
    return [rows[i] for i in _sample_indexes(len(rows), max_points)]


def dedup_snapshots(snapshots: list[dict]) -> list[dict]:
    """Collapse multi-market rows into one per timestamp.

    For each timestamp, keeps one row with:
    - btc_price from any row (same across all markets)
    - strike_price from the market with the latest event_start_ts
      (the currently active trading window)
    """
    by_ts: dict[str, dict] = {}
    for s in sorted(snapshots, key=lambda x: x.get("timestamp", "")):
        ts = s.get("timestamp")
        if not ts:
            continue
        existing = by_ts.get(ts)
        if existing is None:
            by_ts[ts] = dict(s)
        else:
            new_start = s.get("event_start_ts") or 0
            old_start = existing.get("event_start_ts") or 0
            if s.get("strike_price") is not None and new_start >= old_start:
                existing["strike_price"] = s["strike_price"]
                existing["event_start_ts"] = s.get("event_start_ts")
    return list(by_ts.values())


def get_deduped_snapshots(state: "DashboardState") -> list[dict]:
    """Deduplicated snapshots cached per snapshot window key."""
    return state.cached_on(
        "deduped_snapshots",
        _series_cache_key(state, "full"),
        lambda: dedup_snapshots(state.snapshots),
    )


def get_chart_deduped_snapshots(state: "DashboardState") -> list[dict]:
    """Downsampled deduped snapshots for chart rendering."""
    max_points = _chart_max_points(state)
    return state.cached_on(
        "chart_deduped_snapshots",
        _series_cache_key(state, f"chart:{max_points}"),
        lambda: _downsample_rows(get_deduped_snapshots(state), max_points),
    )


def get_btc_series(state: "DashboardState") -> tuple[list[str], list[float]]:
    """BTC time series from all snapshots (one point per timestamp)."""
    def _build() -> tuple[list[str], list[float]]:
        prices: dict[str, float] = {}
        for s in state.snapshots:
            ts = s.get("timestamp")
            price = s.get("btc_price")
            if ts and price:
                prices[ts] = price
        items = sorted(prices.items())
        return [t for t, _ in items], [p for _, p in items]

    return state.cached_on("series_btc", _series_cache_key(state, "full"), _build)


def get_chart_btc_series(state: "DashboardState") -> tuple[list[str], list[float]]:
    """Downsampled BTC series for sparkline rendering."""
    max_points = _chart_max_points(state)

    def _build() -> tuple[list[str], list[float]]:
        t, p = get_btc_series(state)
        st, sp = downsample_series(t, p, max_points=max_points)
        return st, sp

    return state.cached_on(
        "series_btc_chart",
        _series_cache_key(state, f"chart:{max_points}"),
        _build,
    )


def get_spread_avg_series(state: "DashboardState") -> tuple[list[str], list[float]]:
    """Average spread per timestamp from raw snapshots."""
    def _build() -> tuple[list[str], list[float]]:
        by_ts: dict[str, list[float]] = {}
        for s in state.snapshots:
            ts = s.get("timestamp")
            spread = s.get("spread")
            if ts and spread is not None:
                by_ts.setdefault(ts, []).append(spread)
        items = sorted(by_ts.items())
        return [t for t, _ in items], [sum(v) / len(v) for _, v in items]

    return state.cached_on("series_spread_avg", _series_cache_key(state, "full"), _build)


def get_chart_spread_avg_series(state: "DashboardState") -> tuple[list[str], list[float]]:
    """Downsampled spread series for sparkline rendering."""
    max_points = _chart_max_points(state)

    def _build() -> tuple[list[str], list[float]]:
        t, a = get_spread_avg_series(state)
        st, sa = downsample_series(t, a, max_points=max_points)
        return st, sa

    return state.cached_on(
        "series_spread_avg_chart",
        _series_cache_key(state, f"chart:{max_points}"),
        _build,
    )


def get_volume_total_series(state: "DashboardState") -> tuple[list[str], list[float]]:
    """Total volume per timestamp from raw snapshots."""
    def _build() -> tuple[list[str], list[float]]:
        by_ts: dict[str, list[float]] = {}
        for s in state.snapshots:
            ts = s.get("timestamp")
            vol = s.get("volume")
            if ts and vol is not None:
                by_ts.setdefault(ts, []).append(vol)
        items = sorted(by_ts.items())
        return [t for t, _ in items], [sum(v) for _, v in items]

    return state.cached_on("series_volume_total", _series_cache_key(state, "full"), _build)


def get_chart_volume_total_series(state: "DashboardState") -> tuple[list[str], list[float]]:
    """Downsampled volume series for sparkline rendering."""
    max_points = _chart_max_points(state)

    def _build() -> tuple[list[str], list[float]]:
        t, v = get_volume_total_series(state)
        st, sv = downsample_series(t, v, max_points=max_points)
        return st, sv

    return state.cached_on(
        "series_volume_total_chart",
        _series_cache_key(state, f"chart:{max_points}"),
        _build,
    )


def get_yes_no_series(state: "DashboardState") -> tuple[list[str], list[float], list[float]]:
    """YES/NO price series from deduplicated snapshots."""
    def _build() -> tuple[list[str], list[float], list[float]]:
        times: list[str] = []
        yes_prices: list[float] = []
        no_prices: list[float] = []
        for s in get_deduped_snapshots(state):
            ts = s.get("timestamp")
            yes = s.get("yes_price")
            no = s.get("no_price")
            if ts and yes is not None and no is not None:
                times.append(ts)
                yes_prices.append(yes)
                no_prices.append(no)
        return times, yes_prices, no_prices

    return state.cached_on("series_yes_no", _series_cache_key(state, "full"), _build)


def get_chart_yes_no_series(state: "DashboardState") -> tuple[list[str], list[float], list[float]]:
    """Downsampled YES/NO series for charts."""
    max_points = _chart_max_points(state)

    def _build() -> tuple[list[str], list[float], list[float]]:
        t, y, n = get_yes_no_series(state)
        st, sy, sn = downsample_series(t, y, n, max_points=max_points)
        return st, sy, sn

    return state.cached_on(
        "series_yes_no_chart",
        _series_cache_key(state, f"chart:{max_points}"),
        _build,
    )


def get_deduped_btc_series(state: "DashboardState") -> tuple[list[str], list[float]]:
    """BTC series from deduped snapshots (indicator-grade series)."""
    def _build() -> tuple[list[str], list[float]]:
        times: list[str] = []
        prices: list[float] = []
        for s in get_deduped_snapshots(state):
            ts = s.get("timestamp")
            btc = s.get("btc_price")
            if ts and btc is not None:
                times.append(ts)
                prices.append(btc)
        return times, prices

    return state.cached_on("series_dedup_btc", _series_cache_key(state, "full"), _build)


def get_chart_deduped_btc_series(state: "DashboardState") -> tuple[list[str], list[float]]:
    """Downsampled deduped BTC series for charts."""
    max_points = _chart_max_points(state)

    def _build() -> tuple[list[str], list[float]]:
        t, p = get_deduped_btc_series(state)
        st, sp = downsample_series(t, p, max_points=max_points)
        return st, sp

    return state.cached_on(
        "series_dedup_btc_chart",
        _series_cache_key(state, f"chart:{max_points}"),
        _build,
    )


def get_deduped_yes_series(state: "DashboardState") -> tuple[list[str], list[float]]:
    """YES price series from deduped snapshots."""
    def _build() -> tuple[list[str], list[float]]:
        times: list[str] = []
        yes_prices: list[float] = []
        for s in get_deduped_snapshots(state):
            ts = s.get("timestamp")
            yes = s.get("yes_price")
            if ts and yes is not None:
                times.append(ts)
                yes_prices.append(yes)
        return times, yes_prices

    return state.cached_on("series_dedup_yes", _series_cache_key(state, "full"), _build)


def get_chart_deduped_yes_series(state: "DashboardState") -> tuple[list[str], list[float]]:
    """Downsampled deduped YES series for charts."""
    max_points = _chart_max_points(state)

    def _build() -> tuple[list[str], list[float]]:
        t, y = get_deduped_yes_series(state)
        st, sy = downsample_series(t, y, max_points=max_points)
        return st, sy

    return state.cached_on(
        "series_dedup_yes_chart",
        _series_cache_key(state, f"chart:{max_points}"),
        _build,
    )


def get_volatility_series(state: "DashboardState") -> tuple[list[str], list[float]]:
    """Annualized historical volatility over time in O(n)."""
    def _build() -> tuple[list[str], list[float]]:
        times, prices = get_deduped_btc_series(state)
        if len(prices) < 3:
            return [], []

        vol_times: list[str] = []
        vols: list[float] = []
        n = 0
        mean = 0.0
        m2 = 0.0
        prev = prices[0]

        for i in range(1, len(prices)):
            price = prices[i]
            if prev <= 0 or price <= 0:
                prev = price
                continue
            ret = math.log(price / prev)
            prev = price

            n += 1
            delta = ret - mean
            mean += delta / n
            m2 += delta * (ret - mean)

            if n >= 2:
                variance = m2 / (n - 1)
                vol_times.append(times[i])
                vols.append(math.sqrt(max(variance, 0.0)) * math.sqrt(PERIODS_PER_YEAR_30S))

        return vol_times, vols

    return state.cached_on("series_volatility", _series_cache_key(state, "full"), _build)


def get_chart_volatility_series(state: "DashboardState") -> tuple[list[str], list[float]]:
    """Downsampled volatility series for charts."""
    max_points = _chart_max_points(state)

    def _build() -> tuple[list[str], list[float]]:
        t, v = get_volatility_series(state)
        st, sv = downsample_series(t, v, max_points=max_points)
        return st, sv

    return state.cached_on(
        "series_volatility_chart",
        _series_cache_key(state, f"chart:{max_points}"),
        _build,
    )


def get_volatility_by_timestamp(state: "DashboardState") -> dict[str, float]:
    """Map timestamp -> annualized historical volatility."""
    def _build() -> dict[str, float]:
        times, vols = get_volatility_series(state)
        return dict(zip(times, vols))

    return state.cached_on(
        "series_volatility_map",
        _series_cache_key(state, "full"),
        _build,
    )
