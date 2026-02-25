"""Tests for data collection scheduler."""

import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from PolyAnalysis.config import Config
from PolyAnalysis.scheduler import DataCollector


@pytest.mark.asyncio
async def test_collector_init():
    """Test DataCollector initialization."""
    config = Config()
    mock_db = MagicMock()
    mock_poly = MagicMock()
    mock_chain = MagicMock()

    collector = DataCollector(config, mock_db, mock_poly, mock_chain)

    assert collector.config == config
    assert collector.interval == 1


@pytest.mark.asyncio
async def test_collect_snapshot():
    """Test collecting a single snapshot."""
    config = Config()
    mock_db = MagicMock()
    mock_db.start_collection_run = AsyncMock(return_value=1)
    mock_db.complete_collection_run = AsyncMock()
    mock_db.insert_snapshot = AsyncMock()
    mock_db.ensure_market_exists = AsyncMock()
    mock_db.insert_market_outcome = AsyncMock()
    mock_db.update_market_outcome_strike = AsyncMock()

    mock_poly = MagicMock()
    mock_poly.get_all_active_markets = AsyncMock(return_value=[
        {"id": "123", "question": "BTC 15 Minute Up or Down?", "conditionId": "0xabc",
         "slug": "btc-updown-15m-1738065600",
         "clobTokenIds": '["tok_yes", "tok_no"]'}
    ])
    mock_poly._parse_clob_token_ids = MagicMock(return_value=("tok_yes", "tok_no"))
    mock_poly.fetch_order_books_batch = MagicMock(return_value={
        "tok_yes": {"hash": "h1", "timestamp": 1000, "token_id": "tok_yes",
                    "levels": [{"side": "bid", "level": 0, "price": 0.55, "size": 100},
                               {"side": "ask", "level": 0, "price": 0.57, "size": 80}]},
        "tok_no": {"hash": "h2", "timestamp": 1000, "token_id": "tok_no",
                   "levels": [{"side": "bid", "level": 0, "price": 0.43, "size": 90},
                              {"side": "ask", "level": 0, "price": 0.45, "size": 70}]},
    })
    mock_poly.get_market_snapshot = AsyncMock(return_value={
        "market_id": "123",
        "yes_price": 0.55,
        "strike_price": None,
        "event_start_ts": 1738065600,
    })
    mock_poly.parse_duration_from_slug = MagicMock(return_value=900)

    mock_db.get_btc_price_at = AsyncMock(return_value=67500.0)
    mock_db.get_strike_for_market = AsyncMock(return_value=None)

    mock_chain = MagicMock()
    mock_chain.get_btc_data = MagicMock(return_value={
        "btc_price": 67000.0, "btc_price_source": "chainlink_ds", "btc_report_ts": 1700000000.0,
    })
    mock_chain.get_price_at = MagicMock(return_value=67000.0)

    collector = DataCollector(config, mock_db, mock_poly, mock_chain)
    count, _ = await collector.collect_snapshot()

    assert count == 1
    mock_db.insert_snapshot.assert_called_once()
    # Verify batch fetch was called
    mock_poly.fetch_order_books_batch.assert_called_once_with(["tok_yes", "tok_no"])
    # Verify prefetched_books was passed to get_market_snapshot
    call_kwargs = mock_poly.get_market_snapshot.call_args[1]
    assert "prefetched_books" in call_kwargs
    assert call_kwargs["prefetched_books"] is not None


@pytest.mark.asyncio
async def test_collect_snapshot_warns_on_zero_markets():
    """Logs warning when no markets found."""
    config = Config()
    mock_db = MagicMock()
    mock_db.start_collection_run = AsyncMock(return_value=1)
    mock_db.complete_collection_run = AsyncMock()

    mock_poly = MagicMock()
    mock_poly.get_all_active_markets = AsyncMock(return_value=[])

    mock_price = MagicMock()
    mock_price.get_btc_data = MagicMock(return_value={
        "btc_price": 67000.0, "btc_price_source": "chainlink_ds", "btc_report_ts": 1700000000.0,
    })

    collector = DataCollector(config, mock_db, mock_poly, mock_price)

    with patch("PolyAnalysis.scheduler.logger") as mock_logger:
        count, _ = await collector.collect_snapshot()
        assert count == 0
        mock_logger.warning.assert_called()


@pytest.mark.asyncio
async def test_collect_snapshot_source_is_chainlink_ds():
    """Verifies price source is always chainlink_ds."""
    config = Config()
    mock_db = MagicMock()
    mock_db.start_collection_run = AsyncMock(return_value=1)
    mock_db.complete_collection_run = AsyncMock()
    mock_db.insert_snapshot = AsyncMock()
    mock_db.ensure_market_exists = AsyncMock()
    mock_db.insert_market_outcome = AsyncMock()
    mock_db.update_market_outcome_strike = AsyncMock()

    mock_poly = MagicMock()
    mock_poly.get_all_active_markets = AsyncMock(return_value=[
        {"id": "123", "question": "BTC 15 Minute Up or Down?", "conditionId": "0xabc", "slug": "btc-updown-15m-1738065600"}
    ])
    mock_poly._parse_clob_token_ids = MagicMock(return_value=(None, None))
    mock_poly.fetch_order_books_batch = MagicMock(return_value={})
    mock_poly.get_market_snapshot = AsyncMock(return_value={
        "market_id": "123", "yes_price": 0.55,
        "strike_price": None,
        "event_start_ts": 1738065600,
    })

    mock_db.get_btc_price_at = AsyncMock(return_value=67500.0)
    mock_db.get_strike_for_market = AsyncMock(return_value=None)

    mock_price = MagicMock()
    mock_price.get_btc_data = MagicMock(return_value={
        "btc_price": 67000.0, "btc_price_source": "chainlink_ds", "btc_report_ts": 1700000000.0,
    })
    mock_price.get_price_at = MagicMock(return_value=67000.0)

    collector = DataCollector(config, mock_db, mock_poly, mock_price)
    await collector.collect_snapshot()

    call_args = mock_db.insert_snapshot.call_args[0][0]
    assert call_args["btc_price_source"] == "chainlink_ds"


@pytest.mark.asyncio
async def test_collect_snapshot_derives_strike_from_db():
    """Strike price is derived from BTC price at event start time."""
    config = Config()
    mock_db = MagicMock()
    mock_db.start_collection_run = AsyncMock(return_value=1)
    mock_db.complete_collection_run = AsyncMock()
    mock_db.insert_snapshot = AsyncMock()
    mock_db.ensure_market_exists = AsyncMock()
    mock_db.insert_market_outcome = AsyncMock()
    mock_db.update_market_outcome_strike = AsyncMock()
    mock_db.get_btc_price_at = AsyncMock(return_value=67500.0)
    mock_db.get_strike_for_market = AsyncMock(return_value=None)

    mock_poly = MagicMock()
    mock_poly.get_all_active_markets = AsyncMock(return_value=[
        {"id": "123", "question": "BTC Up or Down?", "conditionId": "0xabc", "slug": "btc-updown-15m-1738065600"}
    ])
    mock_poly._parse_clob_token_ids = MagicMock(return_value=(None, None))
    mock_poly.fetch_order_books_batch = MagicMock(return_value={})
    mock_poly.get_market_snapshot = AsyncMock(return_value={
        "market_id": "123",
        "yes_price": 0.55,
        "strike_price": None,
        "event_start_ts": 1738065600,
    })

    mock_price = MagicMock()
    mock_price.get_btc_data = MagicMock(return_value={
        "btc_price": 67600.0, "btc_price_source": "chainlink_ds", "btc_report_ts": 1700000000.0,
    })
    mock_price.get_price_at = MagicMock(return_value=None)  # REST API fails -> DB fallback

    collector = DataCollector(config, mock_db, mock_poly, mock_price)
    await collector.collect_snapshot()

    call_args = mock_db.insert_snapshot.call_args[0][0]
    assert call_args["strike_price"] == 67500.0


@pytest.mark.asyncio
async def test_collect_snapshot_defers_strike_when_event_in_future():
    """Strike is NOT set when event_start_ts is in the future."""
    config = Config()
    mock_db = MagicMock()
    mock_db.start_collection_run = AsyncMock(return_value=1)
    mock_db.complete_collection_run = AsyncMock()
    mock_db.insert_snapshot = AsyncMock()
    mock_db.ensure_market_exists = AsyncMock()
    mock_db.insert_market_outcome = AsyncMock()
    mock_db.update_market_outcome_strike = AsyncMock()
    mock_db.get_btc_price_at = AsyncMock(return_value=67500.0)
    mock_db.get_strike_for_market = AsyncMock(return_value=None)

    # event_start_ts 15 minutes in the future
    future_ts = int((datetime.utcnow() + timedelta(minutes=15)).timestamp())

    mock_poly = MagicMock()
    mock_poly.get_all_active_markets = AsyncMock(return_value=[
        {"id": "456", "question": "BTC Up or Down?", "conditionId": "0xdef",
         "slug": f"btc-updown-15m-{future_ts}"}
    ])
    mock_poly._parse_clob_token_ids = MagicMock(return_value=(None, None))
    mock_poly.fetch_order_books_batch = MagicMock(return_value={})
    mock_poly.get_market_snapshot = AsyncMock(return_value={
        "market_id": "456",
        "yes_price": 0.55,
        "strike_price": None,
        "event_start_ts": future_ts,
    })

    mock_price = MagicMock()
    mock_price.get_btc_data = MagicMock(return_value={
        "btc_price": 67600.0, "btc_price_source": "chainlink_ds", "btc_report_ts": 1700000000.0,
    })

    collector = DataCollector(config, mock_db, mock_poly, mock_price)
    await collector.collect_snapshot()

    call_args = mock_db.insert_snapshot.call_args[0][0]
    # Strike should NOT be set — event hasn't started
    assert call_args.get("strike_price") is None
    # get_btc_price_at should NOT have been called
    mock_db.get_btc_price_at.assert_not_called()
    # Strike should NOT be cached
    assert "456" not in collector._strike_cache


@pytest.mark.asyncio
async def test_collect_snapshot_isolates_market_errors():
    """One market failing doesn't prevent others from being collected."""
    config = Config()
    mock_db = MagicMock()
    mock_db.start_collection_run = AsyncMock(return_value=1)
    mock_db.complete_collection_run = AsyncMock()
    mock_db.insert_snapshot = AsyncMock()
    mock_db.ensure_market_exists = AsyncMock()
    mock_db.insert_market_outcome = AsyncMock()
    mock_db.update_market_outcome_strike = AsyncMock()
    mock_db.get_strike_for_market = AsyncMock(return_value=None)

    mock_poly = MagicMock()
    mock_poly.get_all_active_markets = AsyncMock(return_value=[
        {"id": "good1", "question": "BTC Up or Down?", "conditionId": "0xaaa", "slug": "btc-updown-15m-1738065600"},
        {"id": "bad", "question": "BTC Up or Down?", "conditionId": "0xbbb", "slug": "btc-updown-15m-1738065600"},
        {"id": "good2", "question": "BTC Up or Down?", "conditionId": "0xccc", "slug": "btc-updown-15m-1738065600"},
    ])
    mock_poly._parse_clob_token_ids = MagicMock(return_value=(None, None))
    mock_poly.fetch_order_books_batch = MagicMock(return_value={})
    async def snapshot_side_effect(market, prefetched_books=None):
        if market["id"] == "bad":
            raise RuntimeError("CLOB timeout")
        return {
            "market_id": market["id"], "yes_price": 0.55,
            "strike_price": None, "event_start_ts": 1738065600,
        }
    mock_poly.get_market_snapshot = AsyncMock(side_effect=snapshot_side_effect)

    mock_price = MagicMock()
    mock_price.get_btc_data = MagicMock(return_value={
        "btc_price": 67000.0, "btc_price_source": "chainlink_ds", "btc_report_ts": 1700000000.0,
    })
    mock_price.get_price_at = MagicMock(return_value=67000.0)

    collector = DataCollector(config, mock_db, mock_poly, mock_price)
    count, errors = await collector.collect_snapshot()

    assert count == 2
    assert len(errors) == 1
    assert errors[0]["market_id"] == "bad"
    assert "CLOB timeout" in errors[0]["error"]
    assert mock_db.insert_snapshot.call_count == 2


@pytest.mark.asyncio
async def test_collect_snapshot_returns_tuple():
    """collect_snapshot returns (count, errors) tuple."""
    config = Config()
    mock_db = MagicMock()
    mock_db.start_collection_run = AsyncMock(return_value=1)
    mock_db.complete_collection_run = AsyncMock()
    mock_db.insert_snapshot = AsyncMock()
    mock_db.ensure_market_exists = AsyncMock()
    mock_db.insert_market_outcome = AsyncMock()
    mock_db.update_market_outcome_strike = AsyncMock()
    mock_db.get_strike_for_market = AsyncMock(return_value=None)

    mock_poly = MagicMock()
    mock_poly.get_all_active_markets = AsyncMock(return_value=[
        {"id": "123", "question": "BTC Up or Down?", "conditionId": "0xabc", "slug": "btc-updown-15m-1738065600"}
    ])
    mock_poly._parse_clob_token_ids = MagicMock(return_value=(None, None))
    mock_poly.fetch_order_books_batch = MagicMock(return_value={})
    mock_poly.get_market_snapshot = AsyncMock(return_value={
        "market_id": "123", "yes_price": 0.55,
        "strike_price": None, "event_start_ts": 1738065600,
    })

    mock_price = MagicMock()
    mock_price.get_btc_data = MagicMock(return_value={
        "btc_price": 67000.0, "btc_price_source": "chainlink_ds", "btc_report_ts": 1700000000.0,
    })
    mock_price.get_price_at = MagicMock(return_value=67000.0)

    collector = DataCollector(config, mock_db, mock_poly, mock_price)
    result = await collector.collect_snapshot()

    assert isinstance(result, tuple)
    assert result[0] == 1
    assert result[1] == []


@pytest.mark.asyncio
async def test_collect_snapshot_batch_failure_falls_back():
    """When batch book fetch fails, prefetched_books is None (per-market fallback)."""
    config = Config()
    mock_db = MagicMock()
    mock_db.start_collection_run = AsyncMock(return_value=1)
    mock_db.complete_collection_run = AsyncMock()
    mock_db.insert_snapshot = AsyncMock()
    mock_db.ensure_market_exists = AsyncMock()
    mock_db.insert_market_outcome = AsyncMock()
    mock_db.update_market_outcome_strike = AsyncMock()
    mock_db.get_strike_for_market = AsyncMock(return_value=None)

    mock_poly = MagicMock()
    mock_poly.get_all_active_markets = AsyncMock(return_value=[
        {"id": "123", "question": "BTC Up or Down?", "conditionId": "0xabc",
         "slug": "btc-updown-15m-1738065600",
         "clobTokenIds": '["tok_yes", "tok_no"]'}
    ])
    mock_poly._parse_clob_token_ids = MagicMock(return_value=("tok_yes", "tok_no"))
    mock_poly.fetch_order_books_batch = MagicMock(side_effect=Exception("batch timeout"))
    mock_poly.get_market_snapshot = AsyncMock(return_value={
        "market_id": "123", "yes_price": 0.55,
        "strike_price": None, "event_start_ts": 1738065600,
    })
    mock_poly.parse_duration_from_slug = MagicMock(return_value=900)

    mock_price = MagicMock()
    mock_price.get_btc_data = MagicMock(return_value={
        "btc_price": 67000.0, "btc_price_source": "chainlink_ds", "btc_report_ts": 1700000000.0,
    })
    mock_price.get_price_at = MagicMock(return_value=67000.0)

    collector = DataCollector(config, mock_db, mock_poly, mock_price)
    count, errors = await collector.collect_snapshot()

    assert count == 1
    # prefetched_books should be None (batch failed, books_by_token is empty dict -> `or None`)
    call_kwargs = mock_poly.get_market_snapshot.call_args[1]
    assert call_kwargs["prefetched_books"] is None
