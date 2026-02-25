"""Tests for pipeline resilience under failure conditions."""

import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from PolyAnalysis.config import Config
from PolyAnalysis.storage.database import Database
from PolyAnalysis.scheduler import DataCollector


@pytest.mark.asyncio
async def test_api_failure_records_error():
    """Gamma API failure is recorded in collection_runs and re-raised."""
    config = Config()
    mock_db = MagicMock()
    mock_db.start_collection_run = AsyncMock(return_value=1)
    mock_db.complete_collection_run = AsyncMock()

    mock_poly = MagicMock()
    mock_poly.get_all_active_markets = AsyncMock(
        side_effect=Exception("HTTP 429: Rate limited")
    )

    mock_price = MagicMock()
    mock_price.get_btc_data = MagicMock(return_value={
        "btc_price": 67000.0, "btc_price_source": "chainlink_ds", "btc_report_ts": 1700000000.0,
    })

    collector = DataCollector(config, mock_db, mock_poly, mock_price)

    with pytest.raises(Exception, match="429"):
        await collector.collect_snapshot()

    # Error recorded in collection run
    mock_db.complete_collection_run.assert_called_once_with(
        1, 0, errors="HTTP 429: Rate limited"
    )


@pytest.mark.asyncio
async def test_collection_run_always_completed():
    """Collection run is always marked complete, even on error."""
    config = Config()
    mock_db = MagicMock()
    mock_db.start_collection_run = AsyncMock(return_value=1)
    mock_db.complete_collection_run = AsyncMock()

    mock_poly = MagicMock()
    mock_poly.get_all_active_markets = AsyncMock(
        side_effect=RuntimeError("network down")
    )

    mock_price = MagicMock()

    collector = DataCollector(config, mock_db, mock_poly, mock_price)

    with pytest.raises(RuntimeError):
        await collector.collect_snapshot()

    mock_db.complete_collection_run.assert_called_once()
    call_args = mock_db.complete_collection_run.call_args
    assert call_args[0][1] == 0  # markets_collected
    assert "network down" in call_args[1]["errors"]


@pytest.mark.asyncio
async def test_consecutive_zero_markets_escalates_warning():
    """Multiple zero-market runs produce escalating warnings."""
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
        await collector.collect_snapshot()
        await collector.collect_snapshot()
        await collector.collect_snapshot()

        # Should have warnings including consecutive count
        warning_calls = [str(c) for c in mock_logger.warning.call_args_list]
        assert any("consecutive" in s.lower() for s in warning_calls)
