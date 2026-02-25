"""Tests for paper trader MarketResolver — resolution detection and outcome logic."""

import pytest
from unittest.mock import patch, MagicMock
from datetime import datetime

from PolyAnalysis.paper_trader.market_resolver import MarketResolver
from PolyAnalysis.storage.database import Database


@pytest.fixture
async def db(tmp_path):
    async with Database(tmp_path / "test.db") as db:
        yield db


async def _seed_market(db, market_id, btc_price, event_start_ts):
    """Insert a market + snapshot for testing."""
    await db.db.execute(
        "INSERT OR IGNORE INTO markets (market_id, condition_id, title) VALUES (?, ?, ?)",
        (market_id, "cond_1", "Test Market"),
    )
    await db.db.execute(
        """INSERT INTO market_snapshots
           (timestamp, market_id, condition_id, btc_price, strike_price, event_start_ts)
           VALUES (datetime(?, 'unixepoch'), ?, ?, ?, ?, ?)""",
        (event_start_ts + 800, market_id, "cond_1", btc_price, 100000.0, event_start_ts),
    )
    await db.db.commit()


# ── Resolution timing tests ─────────────────────────────────────────


async def test_not_resolved_before_end(db):
    """Market should not resolve when current time is before event_end_ts."""
    resolver = MarketResolver(db)
    # event_end_ts far in the future so utcnow() < event_end_ts
    event_end_ts = int(datetime(2099, 1, 1).timestamp())
    await _seed_market(db, "mkt_future", 100100.0, event_end_ts - 900)

    is_resolved, outcome, source = await resolver.check_resolution(
        "mkt_future", "cond_1", event_end_ts, 100000.0,
    )

    assert not is_resolved
    assert outcome is None
    assert source is None


async def test_grace_period_blocks_resolution(db):
    """Market should not resolve during the grace period after end."""
    resolver = MarketResolver(db)
    # Set event_end_ts to ~15 seconds ago so we're inside the 60s grace window
    now_ts = int(datetime.utcnow().timestamp())
    event_end_ts = now_ts - 15
    event_start_ts = event_end_ts - 900

    await _seed_market(db, "mkt_grace", 100100.0, event_start_ts)

    is_resolved, outcome, source = await resolver.check_resolution(
        "mkt_grace", "cond_1", event_end_ts, 100000.0,
    )

    assert not is_resolved
    assert outcome is None
    assert source is None


# ── Chainlink fallback tests (no CLOB collector) ────────────────────


async def test_yes_resolution(db):
    """YES outcome when final BTC price > strike price (Chainlink fallback)."""
    resolver = MarketResolver(db)
    event_start_ts = 1_000_000  # Far past (1970)
    event_end_ts = event_start_ts + 900
    strike = 100000.0

    # Seed BTC price above strike
    await _seed_market(db, "mkt_yes", 100100.0, event_start_ts)

    is_resolved, outcome, source = await resolver.check_resolution(
        "mkt_yes", "cond_1", event_end_ts, strike,
    )

    assert is_resolved
    assert outcome == "YES"
    assert source == "chainlink_fallback"


async def test_no_resolution(db):
    """NO outcome when final BTC price <= strike price (Chainlink fallback)."""
    resolver = MarketResolver(db)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900
    strike = 100000.0

    # Seed BTC price below strike
    await _seed_market(db, "mkt_no", 99900.0, event_start_ts)

    is_resolved, outcome, source = await resolver.check_resolution(
        "mkt_no", "cond_1", event_end_ts, strike,
    )

    assert is_resolved
    assert outcome == "NO"
    assert source == "chainlink_fallback"


# ── Edge case tests ──────────────────────────────────────────────────


async def test_already_resolved_returns_true_none(db):
    """Second call for the same market returns (True, None, None) without re-querying."""
    resolver = MarketResolver(db)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900
    strike = 100000.0

    await _seed_market(db, "mkt_dup", 100100.0, event_start_ts)

    # First call resolves normally
    is_resolved_1, outcome_1, source_1 = await resolver.check_resolution(
        "mkt_dup", "cond_1", event_end_ts, strike,
    )
    assert is_resolved_1
    assert outcome_1 == "YES"

    # Second call returns already-resolved sentinel
    is_resolved_2, outcome_2, source_2 = await resolver.check_resolution(
        "mkt_dup", "cond_1", event_end_ts, strike,
    )
    assert is_resolved_2
    assert outcome_2 is None
    assert source_2 is None


async def test_missing_price_data(db):
    """Market with no snapshots returns (False, None, None)."""
    resolver = MarketResolver(db)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900

    # Insert market row but NO snapshots
    await db.db.execute(
        "INSERT OR IGNORE INTO markets (market_id, condition_id, title) VALUES (?, ?, ?)",
        ("mkt_empty", "cond_1", "Empty Market"),
    )
    await db.db.commit()

    is_resolved, outcome, source = await resolver.check_resolution(
        "mkt_empty", "cond_1", event_end_ts, 100000.0,
    )

    assert not is_resolved
    assert outcome is None
    assert source is None


async def test_caching_after_resolution(db):
    """Resolved market_id is added to the internal _resolved_markets set."""
    resolver = MarketResolver(db)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900
    strike = 100000.0

    await _seed_market(db, "mkt_cache", 100100.0, event_start_ts)

    assert "mkt_cache" not in resolver._resolved_markets

    await resolver.check_resolution("mkt_cache", "cond_1", event_end_ts, strike)

    assert "mkt_cache" in resolver._resolved_markets


async def test_no_resolution_at_exact_strike(db):
    """BTC price exactly equal to strike resolves as NO (<=)."""
    resolver = MarketResolver(db)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900
    strike = 100000.0

    # Seed BTC price exactly at strike
    await _seed_market(db, "mkt_exact", 100000.0, event_start_ts)

    is_resolved, outcome, source = await resolver.check_resolution(
        "mkt_exact", "cond_1", event_end_ts, strike,
    )

    assert is_resolved
    assert outcome == "NO"
    assert source == "chainlink_fallback"


# ── CLOB ground truth tests ─────────────────────────────────────────


async def test_clob_resolution_yes(db):
    """CLOB API returns Up winner -> resolver returns YES."""
    resolver = MarketResolver(db)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900
    await _seed_market(db, "mkt_clob_yes", 100100.0, event_start_ts)

    mock_collector = MagicMock()
    mock_collector.query_market_resolution.return_value = "YES"
    resolver.set_clob_collector(mock_collector)

    is_resolved, outcome, source = await resolver.check_resolution(
        market_id="mkt_clob_yes",
        condition_id="cond_1",
        event_end_ts=event_end_ts,
        strike_price=100000.0,
    )
    assert is_resolved
    assert outcome == "YES"
    assert source == "clob_ground_truth"


async def test_clob_resolution_no(db):
    """CLOB API returns Down winner -> resolver returns NO."""
    resolver = MarketResolver(db)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900
    await _seed_market(db, "mkt_clob_no", 99900.0, event_start_ts)

    mock_collector = MagicMock()
    mock_collector.query_market_resolution.return_value = "NO"
    resolver.set_clob_collector(mock_collector)

    is_resolved, outcome, source = await resolver.check_resolution(
        market_id="mkt_clob_no",
        condition_id="cond_1",
        event_end_ts=event_end_ts,
        strike_price=100000.0,
    )
    assert is_resolved
    assert outcome == "NO"
    assert source == "clob_ground_truth"


async def test_clob_not_resolved_yet(db):
    """CLOB returns None (no winner yet) -> retry, not immediate fallback."""
    resolver = MarketResolver(db)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900
    await _seed_market(db, "mkt_clob_pending", 100100.0, event_start_ts)

    mock_collector = MagicMock()
    mock_collector.query_market_resolution.return_value = None
    resolver.set_clob_collector(mock_collector)

    is_resolved, outcome, source = await resolver.check_resolution(
        market_id="mkt_clob_pending",
        condition_id="cond_1",
        event_end_ts=event_end_ts,
        strike_price=100000.0,
    )
    # With retry logic, first None means "still retrying" — no immediate fallback
    assert not is_resolved
    assert outcome is None


async def test_clob_unavailable_falls_back(db):
    """CLOB API error -> retries then falls back to Chainlink after max_retries."""
    # Use max_retries=1 so first attempt exhausts retries immediately
    resolver = MarketResolver(db, retry_interval=0.0, max_retries=1)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900
    await _seed_market(db, "mkt_clob_error", 99900.0, event_start_ts)

    mock_collector = MagicMock()
    mock_collector.query_market_resolution.return_value = None
    resolver.set_clob_collector(mock_collector)

    is_resolved, outcome, source = await resolver.check_resolution(
        market_id="mkt_clob_error",
        condition_id="cond_1",
        event_end_ts=event_end_ts,
        strike_price=100000.0,
    )
    assert is_resolved
    assert outcome == "NO"  # BTC 99900 <= strike 100000
    assert source == "chainlink_fallback"


async def test_no_collector_uses_chainlink(db):
    """No CLOB collector set -> Chainlink used directly."""
    resolver = MarketResolver(db)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900
    await _seed_market(db, "mkt_no_coll", 100100.0, event_start_ts)

    is_resolved, outcome, source = await resolver.check_resolution(
        market_id="mkt_no_coll",
        condition_id="cond_1",
        event_end_ts=event_end_ts,
        strike_price=100000.0,
    )
    assert is_resolved
    assert outcome == "YES"
    assert source == "chainlink_fallback"


# ── CLOB retry logic tests ────────────────────────────────────────


async def test_clob_resolves_on_first_attempt(db):
    """CLOB returns winner immediately → source = 'clob_ground_truth'."""
    resolver = MarketResolver(db, retry_interval=30.0, max_retries=20)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900
    await _seed_market(db, "mkt_retry_1st", 100100.0, event_start_ts)

    mock_collector = MagicMock()
    mock_collector.query_market_resolution.return_value = "YES"
    resolver.set_clob_collector(mock_collector)

    is_resolved, outcome, source = await resolver.check_resolution(
        market_id="mkt_retry_1st",
        condition_id="cond_1",
        event_end_ts=event_end_ts,
        strike_price=100000.0,
    )
    assert is_resolved
    assert outcome == "YES"
    assert source == "clob_ground_truth"
    mock_collector.query_market_resolution.assert_called_once()


async def test_clob_retry_resolves_on_third_attempt(db):
    """CLOB returns None twice, then winner → resolved after 3 attempts."""
    resolver = MarketResolver(db, retry_interval=0.0, max_retries=20)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900
    await _seed_market(db, "mkt_retry_3rd", 100100.0, event_start_ts)

    mock_collector = MagicMock()
    mock_collector.query_market_resolution.side_effect = [None, None, "YES"]
    resolver.set_clob_collector(mock_collector)

    # First call: None -> returns (False, None, None) — still retrying
    is_resolved, outcome, source = await resolver.check_resolution(
        market_id="mkt_retry_3rd",
        condition_id="cond_1",
        event_end_ts=event_end_ts,
        strike_price=100000.0,
    )
    assert not is_resolved
    assert outcome is None

    # Second call: None -> still retrying
    is_resolved, outcome, source = await resolver.check_resolution(
        market_id="mkt_retry_3rd",
        condition_id="cond_1",
        event_end_ts=event_end_ts,
        strike_price=100000.0,
    )
    assert not is_resolved

    # Third call: "YES" -> resolved
    is_resolved, outcome, source = await resolver.check_resolution(
        market_id="mkt_retry_3rd",
        condition_id="cond_1",
        event_end_ts=event_end_ts,
        strike_price=100000.0,
    )
    assert is_resolved
    assert outcome == "YES"
    assert source == "clob_ground_truth"


async def test_clob_exhausted_falls_back_to_chainlink(db):
    """CLOB returns None for max_retries → falls back to Chainlink."""
    max_retries = 3
    resolver = MarketResolver(db, retry_interval=0.0, max_retries=max_retries)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900
    await _seed_market(db, "mkt_retry_exhaust", 100100.0, event_start_ts)

    mock_collector = MagicMock()
    mock_collector.query_market_resolution.return_value = None
    resolver.set_clob_collector(mock_collector)

    # Calls 1 through max_retries-1 should return (False, None, None)
    for i in range(max_retries - 1):
        is_resolved, outcome, source = await resolver.check_resolution(
            market_id="mkt_retry_exhaust",
            condition_id="cond_1",
            event_end_ts=event_end_ts,
            strike_price=100000.0,
        )
        assert not is_resolved, f"Resolved prematurely on attempt {i + 1}"

    # Final call exhausts retries → falls back to Chainlink
    is_resolved, outcome, source = await resolver.check_resolution(
        market_id="mkt_retry_exhaust",
        condition_id="cond_1",
        event_end_ts=event_end_ts,
        strike_price=100000.0,
    )
    assert is_resolved
    assert outcome == "YES"  # BTC 100100 > strike 100000
    assert source == "chainlink_fallback"


async def test_clob_rate_limited(db):
    """Two calls within retry_interval → second call returns (False, None, None) without querying CLOB."""
    resolver = MarketResolver(db, retry_interval=999.0, max_retries=20)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900
    await _seed_market(db, "mkt_rate_limit", 100100.0, event_start_ts)

    mock_collector = MagicMock()
    mock_collector.query_market_resolution.return_value = None
    resolver.set_clob_collector(mock_collector)

    # First call: queries CLOB, gets None, returns (False, None, None)
    is_resolved, _, _ = await resolver.check_resolution(
        market_id="mkt_rate_limit",
        condition_id="cond_1",
        event_end_ts=event_end_ts,
        strike_price=100000.0,
    )
    assert not is_resolved
    assert mock_collector.query_market_resolution.call_count == 1

    # Second call: within retry_interval → should NOT query CLOB again
    is_resolved, _, _ = await resolver.check_resolution(
        market_id="mkt_rate_limit",
        condition_id="cond_1",
        event_end_ts=event_end_ts,
        strike_price=100000.0,
    )
    assert not is_resolved
    # CLOB should only have been called once (rate limited)
    assert mock_collector.query_market_resolution.call_count == 1


async def test_clob_retry_between_ticks(db):
    """Simulate multiple ticks; CLOB queried only when interval elapsed."""
    resolver = MarketResolver(db, retry_interval=0.0, max_retries=20)
    event_start_ts = 1_000_000
    event_end_ts = event_start_ts + 900
    await _seed_market(db, "mkt_retry_ticks", 100100.0, event_start_ts)

    mock_collector = MagicMock()
    # Returns None for first 4 calls, then resolves
    mock_collector.query_market_resolution.side_effect = [None, None, None, None, "YES"]
    resolver.set_clob_collector(mock_collector)

    # Ticks 1-4: still retrying
    for i in range(4):
        is_resolved, _, _ = await resolver.check_resolution(
            market_id="mkt_retry_ticks",
            condition_id="cond_1",
            event_end_ts=event_end_ts,
            strike_price=100000.0,
        )
        assert not is_resolved, f"Resolved prematurely on tick {i + 1}"

    # Tick 5: resolves
    is_resolved, outcome, source = await resolver.check_resolution(
        market_id="mkt_retry_ticks",
        condition_id="cond_1",
        event_end_ts=event_end_ts,
        strike_price=100000.0,
    )
    assert is_resolved
    assert outcome == "YES"
    assert source == "clob_ground_truth"
    assert mock_collector.query_market_resolution.call_count == 5
