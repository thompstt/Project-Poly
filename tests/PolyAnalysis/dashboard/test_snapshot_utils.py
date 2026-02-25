from datetime import datetime, timedelta, timezone

from PolyAnalysis.dashboard.state import DashboardState
from PolyAnalysis.dashboard.panels._snapshot_utils import (
    downsample_series,
    get_chart_btc_series,
)


def _ts(base: datetime, i: int) -> str:
    return (base + timedelta(seconds=i)).replace(tzinfo=None).isoformat(sep=" ")


def test_downsample_series_preserves_edges():
    times = [str(i) for i in range(100)]
    vals = [float(i) for i in range(100)]

    sampled_t, sampled_v = downsample_series(times, vals, max_points=10)

    assert len(sampled_t) == 10
    assert len(sampled_v) == 10
    assert sampled_t[0] == times[0]
    assert sampled_t[-1] == times[-1]
    assert sampled_v[0] == vals[0]
    assert sampled_v[-1] == vals[-1]


def test_chart_series_downsamples_for_long_ranges():
    state = DashboardState()
    state.time_range.preset = "7D"

    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    state.snapshots = [
        {"id": i + 1, "timestamp": _ts(base, i), "btc_price": 90000.0 + i}
        for i in range(5000)
    ]

    t, p = get_chart_btc_series(state)

    assert len(t) <= 2400
    assert len(t) == len(p)
    assert t[0] == state.snapshots[0]["timestamp"]
    assert t[-1] == state.snapshots[-1]["timestamp"]


def test_chart_series_cache_not_invalidated_by_data_version_only():
    state = DashboardState()
    state.time_range.preset = "1H"

    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    state.snapshots = [
        {"id": i + 1, "timestamp": _ts(base, i), "btc_price": 90000.0 + i}
        for i in range(50)
    ]

    first = get_chart_btc_series(state)
    state.data_version += 1  # unrelated to snapshot window key
    second = get_chart_btc_series(state)

    assert first is second
