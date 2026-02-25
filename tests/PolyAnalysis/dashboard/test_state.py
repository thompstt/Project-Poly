import pytest
from datetime import datetime, timedelta, timezone
from PolyAnalysis.dashboard.state import DashboardState, TimeRange


def test_time_range_preset_1h():
    tr = TimeRange.from_preset("1H")
    assert (datetime.now(timezone.utc) - tr.start).total_seconds() < 3700
    assert (datetime.now(timezone.utc) - tr.end).total_seconds() < 5


def test_time_range_preset_24h():
    tr = TimeRange.from_preset("24H")
    delta = (tr.end - tr.start).total_seconds()
    assert 86000 < delta < 87000


def test_state_initial_values():
    state = DashboardState()
    assert state.btc_price is None
    assert state.active_markets == []
    assert state.snapshots == []
    assert state.time_range.preset == "Market"


def test_state_update_from_db_row():
    state = DashboardState()
    state.update_btc(price=97500.0, source="chainlink", timestamp=datetime.now())
    assert state.btc_price == 97500.0
    assert state.btc_source == "chainlink"
