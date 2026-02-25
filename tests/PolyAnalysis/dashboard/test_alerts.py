import pytest
from datetime import datetime, timedelta, timezone
from PolyAnalysis.dashboard.alerts import AlertEngine, Alert, Severity


def test_no_alerts_initially():
    engine = AlertEngine()
    assert engine.active_alerts == []


def test_price_stale_alert():
    engine = AlertEngine()
    engine.evaluate(
        btc_timestamp=datetime.now(timezone.utc) - timedelta(seconds=120),
        collection_runs=[],
        active_market_count=5,
        spreads=[0.02],
        liquidity_values=[1000],
    )
    active = engine.active_alerts
    assert len(active) == 1
    assert active[0].alert_type == "price_stale"
    assert active[0].severity == Severity.CRITICAL


def test_alert_auto_resolves():
    engine = AlertEngine()
    # Trigger stale
    engine.evaluate(
        btc_timestamp=datetime.now(timezone.utc) - timedelta(seconds=120),
        collection_runs=[],
        active_market_count=5,
        spreads=[0.02],
        liquidity_values=[1000],
    )
    assert len(engine.active_alerts) == 1
    # Resolve
    engine.evaluate(
        btc_timestamp=datetime.now(timezone.utc),
        collection_runs=[],
        active_market_count=5,
        spreads=[0.02],
        liquidity_values=[1000],
    )
    assert len(engine.active_alerts) == 0
    assert len(engine.history) >= 1
    assert engine.history[-1].resolved


def test_no_active_markets_alert():
    engine = AlertEngine()
    engine.evaluate(
        btc_timestamp=datetime.now(timezone.utc),
        collection_runs=[],
        active_market_count=0,
        spreads=[],
        liquidity_values=[],
    )
    types = [a.alert_type for a in engine.active_alerts]
    assert "no_active_markets" in types


def test_spread_spike_alert():
    engine = AlertEngine()
    engine.evaluate(
        btc_timestamp=datetime.now(timezone.utc),
        collection_runs=[],
        active_market_count=5,
        spreads=[0.10],  # high spread
        liquidity_values=[1000],
        avg_spread_baseline=0.02,
    )
    types = [a.alert_type for a in engine.active_alerts]
    assert "spread_spike" in types


def test_collection_failed_alert():
    engine = AlertEngine()
    engine.evaluate(
        btc_timestamp=datetime.now(timezone.utc),
        collection_runs=[{"errors": "timeout", "completed_at": None}],
        active_market_count=5,
        spreads=[0.02],
        liquidity_values=[1000],
    )
    types = [a.alert_type for a in engine.active_alerts]
    assert "collection_failed" in types


def test_market_collection_error_alert():
    engine = AlertEngine()
    engine.evaluate(
        btc_timestamp=datetime.now(timezone.utc),
        collection_runs=[],
        active_market_count=5,
        market_errors=[
            {"market_id": "m1", "error": "timeout", "timestamp": datetime.now(timezone.utc)},
        ],
    )
    types = [a.alert_type for a in engine.active_alerts]
    assert "market_collection_error" in types


def test_market_collection_error_auto_resolves():
    engine = AlertEngine()
    engine.evaluate(
        btc_timestamp=datetime.now(timezone.utc),
        collection_runs=[],
        active_market_count=5,
        market_errors=[
            {"market_id": "m1", "error": "timeout", "timestamp": datetime.now(timezone.utc)},
        ],
    )
    assert len(engine.active_alerts) == 1
    # Next cycle: no errors
    engine.evaluate(
        btc_timestamp=datetime.now(timezone.utc),
        collection_runs=[],
        active_market_count=5,
        market_errors=[],
    )
    assert len(engine.active_alerts) == 0
    assert any(a.alert_type == "market_collection_error" for a in engine.history)
