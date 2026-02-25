"""Tests for Pydantic data models."""

import pytest

from api.models import Activity, LeaderboardEntry, Market, Position


class TestLeaderboardEntry:
    """Tests for LeaderboardEntry model."""

    def test_parse_valid_entry(self):
        """Test parsing a valid leaderboard entry."""
        data = {
            "rank": "1",
            "proxyWallet": "0x1234567890abcdef1234567890abcdef12345678",
            "userName": "TestTrader",
            "vol": 1000000.50,
            "pnl": 50000.25,
            "profileImage": "https://example.com/image.png",
            "xUsername": "testtrader",
            "verifiedBadge": True,
        }

        entry = LeaderboardEntry.model_validate(data)

        assert entry.rank == "1"
        assert entry.proxy_wallet == "0x1234567890abcdef1234567890abcdef12345678"
        assert entry.username == "TestTrader"
        assert entry.volume == 1000000.50
        assert entry.pnl == 50000.25
        assert entry.profile_image == "https://example.com/image.png"
        assert entry.x_username == "testtrader"
        assert entry.verified_badge is True

    def test_parse_minimal_entry(self):
        """Test parsing an entry with minimal fields."""
        data = {
            "rank": "5",
            "proxyWallet": "0xabcd",
            "userName": "MinimalUser",
            "vol": 100.0,
            "pnl": 10.0,
        }

        entry = LeaderboardEntry.model_validate(data)

        assert entry.rank == "5"
        assert entry.username == "MinimalUser"
        assert entry.profile_image is None
        assert entry.x_username is None
        assert entry.verified_badge is False

    def test_rank_int_property(self):
        """Test the rank_int property."""
        data = {
            "rank": "42",
            "proxyWallet": "0x123",
            "userName": "User",
            "vol": 100.0,
            "pnl": 10.0,
        }

        entry = LeaderboardEntry.model_validate(data)
        assert entry.rank_int == 42

    def test_computed_fields_default_none(self):
        """Test that computed fields default to None."""
        data = {
            "rank": "1",
            "proxyWallet": "0x123",
            "userName": "User",
            "vol": 100.0,
            "pnl": 10.0,
        }

        entry = LeaderboardEntry.model_validate(data)

        assert entry.trade_count is None
        assert entry.win_ratio is None
        assert entry.market_condition_ids is None
        assert entry.stats_loaded is False

    def test_computed_fields_can_be_set(self):
        """Test that computed fields can be set after creation."""
        data = {
            "rank": "1",
            "proxyWallet": "0x123",
            "userName": "User",
            "vol": 100.0,
            "pnl": 10.0,
        }

        entry = LeaderboardEntry.model_validate(data)

        # Set computed stats
        entry.trade_count = 50
        entry.win_ratio = 72.5
        entry.market_condition_ids = ["0xabc", "0xdef"]
        entry.stats_loaded = True

        assert entry.trade_count == 50
        assert entry.win_ratio == 72.5
        assert len(entry.market_condition_ids) == 2
        assert entry.stats_loaded is True


class TestPosition:
    """Tests for Position model."""

    def test_parse_valid_position(self):
        """Test parsing a valid position."""
        data = {
            "conditionId": "0xabc123",
            "marketSlug": "test-market",
            "title": "Test Market Question",
            "outcome": "Yes",
            "outcomeIndex": 0,
            "size": 1000.0,
            "currentValue": 1200.0,
            "initialValue": 1000.0,
            "cashPnl": 200.0,
            "percentPnl": 0.2,
            "avgPrice": 0.5,
            "curPrice": 0.6,
            "redeemable": False,
            "mergeable": False,
            "resolved": False,
        }

        position = Position.model_validate(data)

        assert position.condition_id == "0xabc123"
        assert position.title == "Test Market Question"
        assert position.cash_pnl == 200.0
        assert position.roi_percentage == 20.0

    def test_roi_percentage_calculation(self):
        """Test ROI percentage property."""
        data = {
            "conditionId": "0x123",
            "percentPnl": 0.35,
        }

        position = Position.model_validate(data)
        assert position.roi_percentage == 35.0


class TestActivity:
    """Tests for Activity model."""

    def test_parse_valid_activity(self):
        """Test parsing a valid activity."""
        data = {
            "proxyWallet": "0x1234",
            "timestamp": 1705555200,
            "conditionId": "0xabc",
            "type": "TRADE",
            "size": 100.0,
            "usdcSize": 50.0,
            "price": 0.5,
            "side": "BUY",
        }

        activity = Activity.model_validate(data)

        assert activity.proxy_wallet == "0x1234"
        assert activity.activity_type == "TRADE"
        assert activity.price == 0.5

    def test_timestamp_datetime_property(self):
        """Test timestamp_datetime property."""
        data = {
            "proxyWallet": "0x1234",
            "timestamp": 1705555200,
            "conditionId": "0xabc",
            "type": "TRADE",
        }

        activity = Activity.model_validate(data)
        dt = activity.timestamp_datetime

        assert dt.year == 2024
        assert dt.month == 1


class TestMarket:
    """Tests for Market model."""

    def test_parse_valid_market(self):
        """Test parsing a valid market."""
        data = {
            "id": 123,
            "question": "Will X happen?",
            "conditionId": "0xdef456",
            "slug": "will-x-happen",
            "active": True,
            "closed": False,
            "liquidity": 50000.0,
            "volume": 100000.0,
        }

        market = Market.model_validate(data)

        assert market.id == 123
        assert market.question == "Will X happen?"
        assert market.active is True
        assert market.closed is False
