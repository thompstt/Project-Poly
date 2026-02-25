"""Tests for Polymarket API client."""

import pytest
from unittest.mock import MagicMock, patch

from api.polymarket import PolymarketAPI
from config import Category, OrderBy, TimePeriod


class TestPolymarketAPI:
    """Tests for PolymarketAPI class."""

    @patch("api.polymarket.APIClient")
    def test_get_leaderboard(self, mock_client_class):
        """Test fetching leaderboard data."""
        mock_client = MagicMock()
        mock_client.get.return_value = [
            {
                "rank": "1",
                "proxyWallet": "0x123",
                "userName": "TopTrader",
                "vol": 100000.0,
                "pnl": 5000.0,
            },
            {
                "rank": "2",
                "proxyWallet": "0x456",
                "userName": "SecondPlace",
                "vol": 80000.0,
                "pnl": 4000.0,
            },
        ]
        mock_client_class.return_value = mock_client

        api = PolymarketAPI()
        entries = api.get_leaderboard(
            category=Category.POLITICS,
            time_period=TimePeriod.WEEK,
            order_by=OrderBy.PNL,
            limit=10,
        )

        assert len(entries) == 2
        assert entries[0].username == "TopTrader"
        assert entries[0].pnl == 5000.0
        assert entries[1].username == "SecondPlace"

    @patch("api.polymarket.APIClient")
    def test_get_leaderboard_empty(self, mock_client_class):
        """Test handling empty leaderboard response."""
        mock_client = MagicMock()
        mock_client.get.return_value = []
        mock_client_class.return_value = mock_client

        api = PolymarketAPI()
        entries = api.get_leaderboard()

        assert entries == []

    @patch("api.polymarket.APIClient")
    def test_get_leaderboard_paginated(self, mock_client_class):
        """Test paginated leaderboard fetching."""
        mock_client = MagicMock()

        # First call returns 50 entries
        first_batch = [
            {"rank": str(i), "proxyWallet": f"0x{i}", "userName": f"User{i}", "vol": 100.0, "pnl": 10.0}
            for i in range(1, 51)
        ]
        # Second call returns 25 more
        second_batch = [
            {"rank": str(i), "proxyWallet": f"0x{i}", "userName": f"User{i}", "vol": 100.0, "pnl": 10.0}
            for i in range(51, 76)
        ]

        mock_client.get.side_effect = [first_batch, second_batch]
        mock_client_class.return_value = mock_client

        api = PolymarketAPI()
        entries = api.get_leaderboard_paginated(total_limit=75)

        assert len(entries) == 75
        assert mock_client.get.call_count == 2

    @patch("api.polymarket.APIClient")
    def test_get_user_positions(self, mock_client_class):
        """Test fetching user positions."""
        mock_client = MagicMock()
        mock_client.get.return_value = [
            {
                "conditionId": "0xabc",
                "title": "Test Market",
                "outcome": "Yes",
                "size": 1000.0,
                "cashPnl": 200.0,
                "percentPnl": 0.2,
                "avgPrice": 0.5,
            },
        ]
        mock_client_class.return_value = mock_client

        api = PolymarketAPI()
        positions = api.get_user_positions("0x123456")

        assert len(positions) == 1
        assert positions[0].title == "Test Market"
        assert positions[0].cash_pnl == 200.0

    @patch("api.polymarket.APIClient")
    def test_get_markets(self, mock_client_class):
        """Test fetching markets."""
        mock_client = MagicMock()
        mock_client.get.return_value = [
            {
                "id": 1,
                "question": "Will X happen?",
                "conditionId": "0xdef",
                "slug": "will-x-happen",
                "active": True,
                "closed": False,
            },
        ]
        mock_client_class.return_value = mock_client

        api = PolymarketAPI()
        markets = api.get_markets(limit=10)

        assert len(markets) == 1
        assert markets[0].question == "Will X happen?"
        assert markets[0].active is True

    @patch("api.polymarket.APIClient")
    def test_context_manager(self, mock_client_class):
        """Test API as context manager."""
        mock_client = MagicMock()
        mock_client.get.return_value = []
        mock_client_class.return_value = mock_client

        with PolymarketAPI() as api:
            api.get_leaderboard()

        mock_client.close.assert_called()

    @patch("api.polymarket.APIClient")
    def test_handles_invalid_entry(self, mock_client_class):
        """Test that invalid entries are skipped."""
        mock_client = MagicMock()
        mock_client.get.return_value = [
            {"invalid": "data"},  # Missing required fields
            {
                "rank": "1",
                "proxyWallet": "0x123",
                "userName": "ValidUser",
                "vol": 100.0,
                "pnl": 10.0,
            },
        ]
        mock_client_class.return_value = mock_client

        api = PolymarketAPI()
        entries = api.get_leaderboard()

        # Should only return the valid entry
        assert len(entries) == 1
        assert entries[0].username == "ValidUser"

    @patch("api.polymarket.APIClient")
    def test_compute_user_stats(self, mock_client_class):
        """Test computing user stats from positions."""
        mock_client = MagicMock()
        # Simulate positions: 3 total, 2 profitable
        mock_client.get.return_value = [
            {
                "conditionId": "0xabc",
                "title": "Market A",
                "size": 100.0,
                "cashPnl": 50.0,  # Profitable
            },
            {
                "conditionId": "0xdef",
                "title": "Market B",
                "size": 100.0,
                "cashPnl": -30.0,  # Loss
            },
            {
                "conditionId": "0xghi",
                "title": "Market C",
                "size": 100.0,
                "cashPnl": 20.0,  # Profitable
            },
        ]
        mock_client_class.return_value = mock_client

        api = PolymarketAPI()
        stats = api.compute_user_stats("0x123456")

        assert stats["trade_count"] == 3
        assert stats["win_ratio"] == pytest.approx(66.67, rel=0.01)  # 2/3 = 66.67%
        assert len(stats["market_condition_ids"]) == 3
        assert "0xabc" in stats["market_condition_ids"]

    @patch("api.polymarket.APIClient")
    def test_compute_user_stats_no_positions(self, mock_client_class):
        """Test computing stats for user with no positions."""
        mock_client = MagicMock()
        mock_client.get.return_value = []
        mock_client_class.return_value = mock_client

        api = PolymarketAPI()
        stats = api.compute_user_stats("0x123456")

        assert stats["trade_count"] == 0
        assert stats["win_ratio"] == 0.0
        assert stats["market_condition_ids"] == []

    @patch("api.polymarket.APIClient")
    def test_compute_user_stats_all_losses(self, mock_client_class):
        """Test computing stats when all positions are losses."""
        mock_client = MagicMock()
        mock_client.get.return_value = [
            {"conditionId": "0xabc", "size": 100.0, "cashPnl": -50.0},
            {"conditionId": "0xdef", "size": 100.0, "cashPnl": -30.0},
        ]
        mock_client_class.return_value = mock_client

        api = PolymarketAPI()
        stats = api.compute_user_stats("0x123456")

        assert stats["trade_count"] == 2
        assert stats["win_ratio"] == 0.0  # 0/2 = 0%

    @patch("api.polymarket.APIClient")
    def test_compute_user_stats_break_even(self, mock_client_class):
        """Test that break-even positions (cashPnl=0) are counted as wins."""
        mock_client = MagicMock()
        mock_client.get.return_value = [
            {"conditionId": "0xabc", "size": 100.0, "cashPnl": 0.0},  # Break-even
            {"conditionId": "0xdef", "size": 100.0, "cashPnl": -30.0},  # Loss
        ]
        mock_client_class.return_value = mock_client

        api = PolymarketAPI()
        stats = api.compute_user_stats("0x123456")

        assert stats["trade_count"] == 2
        assert stats["win_ratio"] == 50.0  # 1/2 = 50% (break-even counts as win)
