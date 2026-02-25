"""Tests for CSV export utilities."""

import csv
import tempfile
from pathlib import Path

import pytest

from api.models import LeaderboardEntry, Position
from utils.export import export_leaderboard_csv, export_positions_csv


class TestExportLeaderboardCSV:
    """Tests for leaderboard CSV export."""

    def test_export_creates_file(self):
        """Test that export creates a CSV file."""
        entries = [
            LeaderboardEntry.model_validate({
                "rank": "1",
                "proxyWallet": "0x123",
                "userName": "User1",
                "vol": 1000.0,
                "pnl": 100.0,
            }),
            LeaderboardEntry.model_validate({
                "rank": "2",
                "proxyWallet": "0x456",
                "userName": "User2",
                "vol": 500.0,
                "pnl": 50.0,
            }),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            filepath = export_leaderboard_csv(
                entries,
                category="OVERALL",
                time_period="WEEK",
                output_dir=Path(tmpdir),
            )

            assert filepath.exists()
            assert filepath.suffix == ".csv"
            assert "PolyScraper_leaderboard" in filepath.name

    def test_export_content(self):
        """Test that exported CSV has correct content."""
        entries = [
            LeaderboardEntry.model_validate({
                "rank": "1",
                "proxyWallet": "0x123abc",
                "userName": "TestTrader",
                "vol": 5000.50,
                "pnl": 250.25,
                "verifiedBadge": True,
            }),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            filepath = export_leaderboard_csv(
                entries,
                category="POLITICS",
                time_period="MONTH",
                output_dir=Path(tmpdir),
            )

            with open(filepath, "r", newline="") as f:
                reader = csv.DictReader(f)
                rows = list(reader)

            assert len(rows) == 1
            assert rows[0]["Rank"] == "1"
            assert rows[0]["Username"] == "TestTrader"
            assert rows[0]["Proxy Wallet"] == "0x123abc"
            assert float(rows[0]["PNL"]) == 250.25
            assert float(rows[0]["Volume"]) == 5000.50
            assert rows[0]["Verified"] == "True"

    def test_export_custom_filename(self):
        """Test export with custom filename."""
        entries = [
            LeaderboardEntry.model_validate({
                "rank": "1",
                "proxyWallet": "0x123",
                "userName": "User",
                "vol": 100.0,
                "pnl": 10.0,
            }),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            filepath = export_leaderboard_csv(
                entries,
                category="OVERALL",
                time_period="DAY",
                output_dir=Path(tmpdir),
                filename="custom_export.csv",
            )

            assert filepath.name == "custom_export.csv"


class TestExportPositionsCSV:
    """Tests for positions CSV export."""

    def test_export_creates_file(self):
        """Test that export creates a CSV file."""
        positions = [
            Position.model_validate({
                "conditionId": "0xabc",
                "title": "Test Market",
                "outcome": "Yes",
                "size": 100.0,
                "cashPnl": 25.0,
                "percentPnl": 0.25,
                "avgPrice": 0.5,
            }),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            filepath = export_positions_csv(
                positions,
                username="TestUser",
                output_dir=Path(tmpdir),
            )

            assert filepath.exists()
            assert filepath.suffix == ".csv"
            assert "TestUser" in filepath.name

    def test_export_content(self):
        """Test that exported CSV has correct content."""
        positions = [
            Position.model_validate({
                "conditionId": "0xdef456",
                "marketSlug": "test-market",
                "title": "Will it rain?",
                "outcome": "Yes",
                "outcomeIndex": 0,
                "size": 500.0,
                "initialValue": 500.0,
                "currentValue": 650.0,
                "avgPrice": 0.45,
                "curPrice": 0.60,
                "cashPnl": 150.0,
                "percentPnl": 0.30,
                "redeemable": False,
                "resolved": True,
            }),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            filepath = export_positions_csv(
                positions,
                username="Trader123",
                output_dir=Path(tmpdir),
            )

            with open(filepath, "r", newline="") as f:
                reader = csv.DictReader(f)
                rows = list(reader)

            assert len(rows) == 1
            assert rows[0]["Market"] == "Will it rain?"
            assert rows[0]["Outcome"] == "Yes"
            assert float(rows[0]["Size"]) == 500.0
            assert float(rows[0]["Cash PNL"]) == 150.0
            assert float(rows[0]["% PNL"]) == 30.0
            assert rows[0]["Resolved"] == "True"

    def test_export_sanitizes_username(self):
        """Test that special characters in username are sanitized."""
        positions = [
            Position.model_validate({
                "conditionId": "0x123",
                "size": 100.0,
            }),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            filepath = export_positions_csv(
                positions,
                username="User/With\\Special:Chars",
                output_dir=Path(tmpdir),
            )

            # Should not contain special characters
            assert "/" not in filepath.name
            assert "\\" not in filepath.name
            assert ":" not in filepath.name
