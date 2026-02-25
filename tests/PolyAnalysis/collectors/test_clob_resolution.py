"""Tests for CLOB API resolution query."""

import pytest
from unittest.mock import patch, MagicMock

from PolyAnalysis.collectors.polymarket import PolymarketCollector
from PolyAnalysis.config import Config


@pytest.fixture
def collector():
    return PolymarketCollector(Config())


class TestQueryMarketResolution:
    def test_up_winner_maps_to_yes(self, collector):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "condition_id": "0xabc",
            "tokens": [
                {"outcome": "Up", "winner": True},
                {"outcome": "Down", "winner": False},
            ],
        }
        mock_resp.raise_for_status = MagicMock()
        with patch("requests.get", return_value=mock_resp):
            result = collector.query_market_resolution("0xabc")
        assert result == "YES"

    def test_down_winner_maps_to_no(self, collector):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "condition_id": "0xabc",
            "tokens": [
                {"outcome": "Up", "winner": False},
                {"outcome": "Down", "winner": True},
            ],
        }
        mock_resp.raise_for_status = MagicMock()
        with patch("requests.get", return_value=mock_resp):
            result = collector.query_market_resolution("0xabc")
        assert result == "NO"

    def test_no_winner_yet_returns_none(self, collector):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "condition_id": "0xabc",
            "tokens": [
                {"outcome": "Up", "winner": False},
                {"outcome": "Down", "winner": False},
            ],
        }
        mock_resp.raise_for_status = MagicMock()
        with patch("requests.get", return_value=mock_resp):
            result = collector.query_market_resolution("0xabc")
        assert result is None

    def test_api_error_returns_none(self, collector):
        with patch("requests.get", side_effect=Exception("timeout")):
            result = collector.query_market_resolution("0xabc")
        assert result is None

    def test_empty_tokens_returns_none(self, collector):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"condition_id": "0xabc", "tokens": []}
        mock_resp.raise_for_status = MagicMock()
        with patch("requests.get", return_value=mock_resp):
            result = collector.query_market_resolution("0xabc")
        assert result is None
