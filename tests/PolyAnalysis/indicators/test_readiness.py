"""Tests for HysteresisTracker (kept from readiness module)."""

import pytest
from datetime import datetime, timezone, timedelta

from PolyAnalysis.indicators.readiness import (
    HysteresisTracker,
    HysteresisState,
)


# --- HysteresisTracker tests ---

def _make_hysteresis(**kwargs) -> HysteresisTracker:
    """Create HysteresisTracker with v2 features disabled for existing tests."""
    defaults = dict(
        entry_threshold=0.60,
        exit_threshold=0.45,
        cooldown_seconds=0.0,   # Disable cooldown for existing tests
        smoothing_alpha=1.0,    # alpha=1.0 means no smoothing (immediate response)
        flip_premium=0.0,       # Disable flip premium for existing tests
    )
    defaults.update(kwargs)
    return HysteresisTracker(**defaults)


class TestHysteresisInit:
    def test_starts_in_wait(self):
        h = _make_hysteresis()
        assert h.position == "WAIT"

    def test_custom_thresholds(self):
        h = _make_hysteresis(entry_threshold=0.70, exit_threshold=0.50)
        assert h.position == "WAIT"


class TestHysteresisFromWait:
    def test_below_entry_stays_wait(self):
        h = _make_hysteresis(entry_threshold=0.60)
        result = h.update(buy_yes=0.55, buy_no=0.10, wait=0.35)
        assert result.position == "WAIT"
        assert result.stable_action == "WAIT"

    def test_at_entry_enters_yes(self):
        h = _make_hysteresis(entry_threshold=0.60)
        result = h.update(buy_yes=0.60, buy_no=0.10, wait=0.30)
        assert result.position == "YES"
        assert result.stable_action == "BUY YES"

    def test_above_entry_enters_no(self):
        h = _make_hysteresis(entry_threshold=0.60)
        result = h.update(buy_yes=0.10, buy_no=0.65, wait=0.25)
        assert result.position == "NO"
        assert result.stable_action == "BUY NO"

    def test_both_above_entry_picks_higher(self):
        h = _make_hysteresis(entry_threshold=0.30)
        result = h.update(buy_yes=0.45, buy_no=0.35, wait=0.20)
        assert result.position == "YES"


class TestHysteresisHoldZone:
    def test_yes_holds_above_exit(self):
        """Once in YES, stays even if YES drops below entry but above exit."""
        h = _make_hysteresis(entry_threshold=0.60, exit_threshold=0.45)
        h.update(buy_yes=0.65, buy_no=0.10, wait=0.25)  # Enter YES
        result = h.update(buy_yes=0.50, buy_no=0.15, wait=0.35)  # Hold zone
        assert result.position == "YES"
        assert result.in_hold_zone is True

    def test_no_holds_above_exit(self):
        h = _make_hysteresis(entry_threshold=0.60, exit_threshold=0.45)
        h.update(buy_yes=0.10, buy_no=0.65, wait=0.25)  # Enter NO
        result = h.update(buy_yes=0.15, buy_no=0.50, wait=0.35)  # Hold zone
        assert result.position == "NO"
        assert result.in_hold_zone is True

    def test_above_entry_not_in_hold_zone(self):
        """Still above entry threshold → not a hold zone situation."""
        h = _make_hysteresis(entry_threshold=0.60, exit_threshold=0.45)
        h.update(buy_yes=0.65, buy_no=0.10, wait=0.25)  # Enter YES
        result = h.update(buy_yes=0.62, buy_no=0.10, wait=0.28)  # Still above entry
        assert result.position == "YES"
        assert result.in_hold_zone is False


class TestHysteresisExitToWait:
    def test_yes_exits_below_exit_threshold(self):
        h = _make_hysteresis(entry_threshold=0.60, exit_threshold=0.45)
        h.update(buy_yes=0.65, buy_no=0.10, wait=0.25)  # Enter YES
        result = h.update(buy_yes=0.40, buy_no=0.20, wait=0.40)  # Below exit
        assert result.position == "WAIT"

    def test_no_exits_below_exit_threshold(self):
        h = _make_hysteresis(entry_threshold=0.60, exit_threshold=0.45)
        h.update(buy_yes=0.10, buy_no=0.65, wait=0.25)  # Enter NO
        result = h.update(buy_yes=0.20, buy_no=0.40, wait=0.40)  # Below exit
        assert result.position == "WAIT"


class TestHysteresisReversal:
    def test_yes_to_no_reversal(self):
        """Direct reversal when opposite side crosses entry and dominates."""
        h = _make_hysteresis(entry_threshold=0.60, exit_threshold=0.45)
        h.update(buy_yes=0.65, buy_no=0.10, wait=0.25)  # Enter YES
        result = h.update(buy_yes=0.15, buy_no=0.65, wait=0.20)  # NO strong
        assert result.position == "NO"

    def test_no_to_yes_reversal(self):
        h = _make_hysteresis(entry_threshold=0.60, exit_threshold=0.45)
        h.update(buy_yes=0.10, buy_no=0.65, wait=0.25)  # Enter NO
        result = h.update(buy_yes=0.65, buy_no=0.15, wait=0.20)  # YES strong
        assert result.position == "YES"

    def test_exit_to_opposite_when_below_exit_but_other_strong(self):
        """YES drops below exit, but NO crosses entry → go to NO, not WAIT."""
        h = _make_hysteresis(entry_threshold=0.60, exit_threshold=0.45)
        h.update(buy_yes=0.65, buy_no=0.10, wait=0.25)  # Enter YES
        result = h.update(buy_yes=0.30, buy_no=0.60, wait=0.10)
        assert result.position == "NO"


class TestHysteresisReset:
    def test_reset_returns_to_wait(self):
        h = _make_hysteresis()
        h.update(buy_yes=0.70, buy_no=0.10, wait=0.20)
        assert h.position == "YES"
        h.reset()
        assert h.position == "WAIT"


class TestHysteresisStateFields:
    def test_entry_distance_negative_when_below(self):
        h = _make_hysteresis(entry_threshold=0.60)
        result = h.update(buy_yes=0.50, buy_no=0.15, wait=0.35)
        assert result.entry_distance < 0

    def test_exit_distance_positive_when_above(self):
        h = _make_hysteresis(entry_threshold=0.60, exit_threshold=0.45)
        h.update(buy_yes=0.65, buy_no=0.10, wait=0.25)  # Enter YES
        result = h.update(buy_yes=0.55, buy_no=0.10, wait=0.35)  # Above exit
        assert result.exit_distance > 0

    def test_stable_action_mapping(self):
        h = _make_hysteresis(entry_threshold=0.60)
        r1 = h.update(buy_yes=0.50, buy_no=0.10, wait=0.40)
        assert r1.stable_action == "WAIT"
        r2 = h.update(buy_yes=0.65, buy_no=0.10, wait=0.25)
        assert r2.stable_action == "BUY YES"


class TestAsymmetricCooldown:
    """Entry from WAIT uses shorter cooldown than exits/flips."""

    def test_entry_uses_short_cooldown(self):
        """After exiting to WAIT, re-entry allowed after entry cooldown (10s)."""
        tracker = HysteresisTracker(
            entry_threshold=0.60,
            exit_threshold=0.35,
            cooldown_seconds=30.0,
            cooldown_enter_seconds=10.0,
            smoothing_alpha=1.0,  # no smoothing
        )
        t0 = datetime(2026, 2, 6, 12, 0, 0, tzinfo=timezone.utc)

        # Enter YES
        tracker.update(0.70, 0.10, 0.20, timestamp=t0)
        assert tracker.position == "YES"

        # Exit to WAIT (drop below exit threshold)
        t1 = t0 + timedelta(seconds=31)  # past exit cooldown
        tracker.update(0.20, 0.10, 0.70, timestamp=t1)
        assert tracker.position == "WAIT"

        # Try re-entry at t1+5s — should be blocked (< 10s entry cooldown)
        t2 = t1 + timedelta(seconds=5)
        tracker.update(0.70, 0.10, 0.20, timestamp=t2)
        assert tracker.position == "WAIT"

        # Try re-entry at t1+11s — should succeed (> 10s entry cooldown)
        t3 = t1 + timedelta(seconds=11)
        tracker.update(0.70, 0.10, 0.20, timestamp=t3)
        assert tracker.position == "YES"

    def test_exit_uses_full_cooldown(self):
        """Exit from YES uses the full 30s cooldown."""
        tracker = HysteresisTracker(
            entry_threshold=0.60,
            exit_threshold=0.35,
            cooldown_seconds=30.0,
            cooldown_enter_seconds=10.0,
            smoothing_alpha=1.0,
        )
        t0 = datetime(2026, 2, 6, 12, 0, 0, tzinfo=timezone.utc)

        # Enter YES
        tracker.update(0.70, 0.10, 0.20, timestamp=t0)
        assert tracker.position == "YES"

        # Try to exit at t0+15s (< 30s) — cooldown blocks exit
        t1 = t0 + timedelta(seconds=15)
        tracker.update(0.20, 0.10, 0.70, timestamp=t1)
        assert tracker.position == "YES"  # held by cooldown

    def test_flip_uses_full_cooldown(self):
        """Flip from YES->NO uses full 30s cooldown."""
        tracker = HysteresisTracker(
            entry_threshold=0.60,
            exit_threshold=0.35,
            cooldown_seconds=30.0,
            cooldown_enter_seconds=10.0,
            smoothing_alpha=1.0,
            flip_premium=0.10,
        )
        t0 = datetime(2026, 2, 6, 12, 0, 0, tzinfo=timezone.utc)

        # Enter YES
        tracker.update(0.70, 0.10, 0.20, timestamp=t0)
        assert tracker.position == "YES"

        # Try to flip at t0+15s (< 30s) — cooldown blocks flip
        t1 = t0 + timedelta(seconds=15)
        tracker.update(0.05, 0.80, 0.15, timestamp=t1)
        assert tracker.position == "YES"

    def test_default_enter_cooldown_matches_full(self):
        """When cooldown_enter_seconds not provided, defaults to cooldown_seconds."""
        tracker = HysteresisTracker(
            entry_threshold=0.60,
            exit_threshold=0.35,
            cooldown_seconds=30.0,
            smoothing_alpha=1.0,
        )
        assert tracker._cooldown_enter == 30.0
