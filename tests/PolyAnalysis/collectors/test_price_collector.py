"""Tests for PriceCollector — thin wrapper around ChainlinkDSClient."""

import time
import asyncio
from unittest.mock import AsyncMock, patch, MagicMock
import pytest

from PolyAnalysis.collectors.price_collector import PriceCollector
from PolyAnalysis.config import Config


class TestPriceCollectorGetBtcData:
    def test_returns_correct_keys(self):
        config = Config()
        config.chainlink_ds_api_key = "k"
        config.chainlink_ds_api_secret = "s"
        config.chainlink_ds_feed_id = "0xABCD"
        config.chainlink_ds_ws_url = "wss://example.com"
        pc = PriceCollector(config)
        pc.client.latest_price = 97000.0
        pc.client.latest_timestamp = 1700000000.0
        data = pc.get_btc_data()
        assert data["btc_price"] == 97000.0
        assert data["btc_price_source"] == "chainlink_ds"
        assert data["btc_report_ts"] == 1700000000.0
        assert "btc_open" not in data
        assert "btc_high" not in data

    def test_returns_none_price_when_no_update(self):
        config = Config()
        config.chainlink_ds_api_key = "k"
        config.chainlink_ds_api_secret = "s"
        config.chainlink_ds_feed_id = "0xABCD"
        config.chainlink_ds_ws_url = "wss://example.com"
        pc = PriceCollector(config)
        data = pc.get_btc_data()
        assert data["btc_price"] is None
        assert data["btc_price_source"] == "chainlink_ds"
        assert data["btc_report_ts"] is None


class TestPriceCollectorFreshness:
    def test_is_fresh_delegates_to_client(self):
        config = Config()
        config.chainlink_ds_api_key = "k"
        config.chainlink_ds_api_secret = "s"
        config.chainlink_ds_feed_id = "0xABCD"
        config.chainlink_ds_ws_url = "wss://example.com"
        pc = PriceCollector(config)
        assert pc.is_fresh(10) is False
        pc.client.last_update = time.time()
        assert pc.is_fresh(10) is True


class TestPriceCollectorLifecycle:
    @pytest.mark.asyncio
    async def test_start_creates_one_task(self):
        config = Config()
        config.chainlink_ds_api_key = "k"
        config.chainlink_ds_api_secret = "s"
        config.chainlink_ds_feed_id = "0xABCD"
        config.chainlink_ds_ws_url = "wss://example.com"
        pc = PriceCollector(config)
        with patch.object(pc.client, 'start', new_callable=AsyncMock) as mock_start:
            await pc.start()
            mock_start.assert_called_once()
