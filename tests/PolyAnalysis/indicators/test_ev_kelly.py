"""Tests for EV-Kelly decision engine."""

import math
import pytest
from dataclasses import dataclass


# === momentum_adjustment tests ===

class TestMomentumAdjustment:
    """Log-odds momentum adjustment with time fade."""

    def test_zero_momentum_returns_zero(self):
        from PolyAnalysis.indicators.ev_kelly import momentum_adjustment
        assert momentum_adjustment(0.0, 300.0, 0.10) == 0.0

    def test_positive_momentum_positive_logit(self):
        from PolyAnalysis.indicators.ev_kelly import momentum_adjustment
        result = momentum_adjustment(0.05, 600.0, 0.10)
        assert result > 0
        assert result <= 0.15

    def test_negative_momentum_negative_logit(self):
        from PolyAnalysis.indicators.ev_kelly import momentum_adjustment
        result = momentum_adjustment(-0.05, 600.0, 0.10)
        assert result < 0
        assert result >= -0.15

    def test_capped_at_max_logit(self):
        from PolyAnalysis.indicators.ev_kelly import momentum_adjustment
        # Momentum way beyond scale — should still cap
        result = momentum_adjustment(1.0, 600.0, 0.10, max_logit=0.15)
        assert result == pytest.approx(0.15)

    def test_fades_near_expiry(self):
        from PolyAnalysis.indicators.ev_kelly import momentum_adjustment
        far = momentum_adjustment(0.10, 600.0, 0.10)   # 10 min left
        near = momentum_adjustment(0.10, 60.0, 0.10)    # 1 min left
        assert far > near
        assert near > 0  # not zero at 60s (60/300 = 0.2 scale)

    def test_zero_at_zero_time(self):
        from PolyAnalysis.indicators.ev_kelly import momentum_adjustment
        result = momentum_adjustment(0.10, 0.0, 0.10)
        assert result == 0.0

    def test_full_weight_above_300s(self):
        from PolyAnalysis.indicators.ev_kelly import momentum_adjustment
        at_300 = momentum_adjustment(0.10, 300.0, 0.10)
        at_600 = momentum_adjustment(0.10, 600.0, 0.10)
        assert at_300 == pytest.approx(at_600)  # both at full weight


# === blend_probability tests ===

class TestBlendProbability:
    """Model-to-market blend near expiry."""

    def test_full_model_above_start(self):
        from PolyAnalysis.indicators.ev_kelly import blend_probability
        result = blend_probability(0.70, 0.50, 300.0)
        assert result == pytest.approx(0.70)  # alpha=1.0

    def test_full_market_below_end(self):
        from PolyAnalysis.indicators.ev_kelly import blend_probability
        result = blend_probability(0.70, 0.50, 30.0)
        assert result == pytest.approx(0.50)  # alpha=0.0

    def test_midpoint_blend(self):
        from PolyAnalysis.indicators.ev_kelly import blend_probability
        # At 120s: alpha = (120-60)/120 = 0.5
        result = blend_probability(0.80, 0.40, 120.0)
        assert result == pytest.approx(0.60)  # 0.5*0.80 + 0.5*0.40

    def test_blend_at_boundary_start(self):
        from PolyAnalysis.indicators.ev_kelly import blend_probability
        result = blend_probability(0.70, 0.50, 180.0)
        assert result == pytest.approx(0.70)  # alpha=1.0 at exactly 180s

    def test_blend_at_boundary_end(self):
        from PolyAnalysis.indicators.ev_kelly import blend_probability
        result = blend_probability(0.70, 0.50, 60.0)
        assert result == pytest.approx(0.50)  # alpha=0.0 at exactly 60s

    def test_custom_blend_window(self):
        from PolyAnalysis.indicators.ev_kelly import blend_probability
        # Custom: start=120, end=30. At 75s: alpha = (75-30)/90 = 0.5
        result = blend_probability(0.80, 0.40, 75.0, blend_start=120.0, blend_end=30.0)
        assert result == pytest.approx(0.60)


# === evaluate_ev_kelly tests ===

class TestEvaluateEVKelly:
    """Full EV-Kelly evaluation: probability → edge → Kelly → action."""

    def test_missing_data_returns_wait(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly, EVKellyResult
        result = evaluate_ev_kelly()
        assert result.action == "WAIT"
        assert result.kelly_yes == 0.0
        assert result.kelly_no == 0.0
        assert result.size_tier == "NONE"

    def test_strong_yes_edge(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        # Model says 0.70 probability, market says 0.50
        result = evaluate_ev_kelly(
            spot=100050, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
        )
        assert result.edge_yes > 0
        assert result.kelly_yes > 0
        assert result.action == "BUY YES"

    def test_strong_no_edge(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        # Model says 0.30 probability (70% NO), market says 0.50
        result = evaluate_ev_kelly(
            spot=99950, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
        )
        assert result.edge_no > 0
        assert result.kelly_no > 0
        assert result.action == "BUY NO"

    def test_no_edge_returns_wait(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        # Model matches market — no edge
        result = evaluate_ev_kelly(
            spot=100000, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
        )
        assert result.action == "WAIT"
        assert result.size_tier == "NONE"

    def test_time_floor_prevents_explosion(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        # Near expiry: without floor, z-score would explode
        result = evaluate_ev_kelly(
            spot=100050, strike=100000, vol=0.60,
            t_remaining_seconds=5.0,  # 5 seconds left
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
        )
        # Should not crash, p_model should be sensible (not exactly 0 or 1)
        assert 0.0 < result.p_model < 1.0

    def test_dead_zone_last_60s(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        # In last 60s, blend=full market, so edge=0 always
        result = evaluate_ev_kelly(
            spot=100100, strike=100000, vol=0.60,
            t_remaining_seconds=30.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
        )
        assert result.action == "WAIT"
        assert result.blend_alpha == 0.0

    def test_kelly_full_tier(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        # Big edge → FULL tier
        result = evaluate_ev_kelly(
            spot=100200, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        if result.kelly_yes >= 0.04 and result.edge_yes >= 0.03:
            assert result.size_tier == "FULL"

    def test_kelly_small_tier(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        # Moderate edge → SMALL tier
        result = evaluate_ev_kelly(
            spot=100020, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.48, no_price=0.52,
            btc_momentum_pct=0.0,
        )
        # With small edge, should be SMALL or NONE (not FULL)
        assert result.size_tier in ("SMALL", "NONE")

    def test_min_edge_gate(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        # Edge below min_edge should not trade even if Kelly > threshold
        result = evaluate_ev_kelly(
            spot=100010, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.49, no_price=0.51,
            btc_momentum_pct=0.0,
            min_edge=0.10,  # Very high min_edge
        )
        assert result.action == "WAIT"

    def test_momentum_shifts_probability(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        base = evaluate_ev_kelly(
            spot=100000, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
        )
        bullish = evaluate_ev_kelly(
            spot=100000, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.10,
        )
        assert bullish.p_adjusted > base.p_adjusted

    def test_ev_kelly_result_fields(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        result = evaluate_ev_kelly(
            spot=100050, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.02,
        )
        # All fields should be populated
        assert isinstance(result.p_model, float)
        assert isinstance(result.p_adjusted, float)
        assert isinstance(result.p_blended, float)
        assert isinstance(result.blend_alpha, float)
        assert isinstance(result.momentum_logit, float)
        assert isinstance(result.t_eff_seconds, float)
        assert isinstance(result.edge_yes, float)
        assert isinstance(result.edge_no, float)
        assert isinstance(result.kelly_yes, float)
        assert isinstance(result.kelly_no, float)
        assert isinstance(result.hypothetical_action, str)
        assert isinstance(result.hypothetical_tier, str)

    def test_hypothetical_fields_before_hysteresis(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        result = evaluate_ev_kelly(
            spot=100200, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        # hypothetical fields capture Stage 2 intent
        assert result.hypothetical_action in ("BUY YES", "BUY NO", "WAIT")
        assert result.hypothetical_tier in ("FULL", "SMALL", "NONE")
        # Before hysteresis, action should equal hypothetical
        assert result.action == result.hypothetical_action

    def test_no_signals_symmetric_treatment(self):
        """NO signals should not be structurally disadvantaged (the core fix)."""
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        # Mirror scenario: spot below strike by same amount as above
        yes_result = evaluate_ev_kelly(
            spot=100100, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
        )
        no_result = evaluate_ev_kelly(
            spot=99900, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
        )
        # Both should be able to produce non-WAIT actions
        # (the old engine could never produce NO — this is the fix)
        assert yes_result.edge_yes > 0
        assert no_result.edge_no > 0
        # Kelly fractions should be roughly symmetric
        assert abs(yes_result.kelly_yes - no_result.kelly_no) < 0.01


class TestVolScaling:
    """Vol scaling factor widens BS distribution."""

    def test_vol_scaling_applied(self):
        """vol_scaling_factor multiplies raw vol before BS model."""
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        unscaled = evaluate_ev_kelly(
            spot=70100, strike=70000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
            vol_scaling_factor=1.0,
        )
        scaled = evaluate_ev_kelly(
            spot=70100, strike=70000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
            vol_scaling_factor=1.8,
        )
        assert scaled.p_model < unscaled.p_model
        assert scaled.vol_raw == pytest.approx(0.60)
        assert scaled.vol_scaled == pytest.approx(0.60 * 1.8)

    def test_vol_scaling_reduces_saturation(self):
        """With scaling, model shouldn't saturate at 0.999 for small gaps."""
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        result = evaluate_ev_kelly(
            spot=70100, strike=70000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
            vol_scaling_factor=1.8,
        )
        assert result.p_model < 0.999

    def test_vol_raw_and_vol_scaled_in_result(self):
        """Both raw and scaled vol are logged in result."""
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        result = evaluate_ev_kelly(
            spot=70050, strike=70000, vol=0.55,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
            vol_scaling_factor=2.0,
        )
        assert result.vol_raw == pytest.approx(0.55)
        assert result.vol_scaled == pytest.approx(1.10)

    def test_default_vol_scaling_factor(self):
        """Default vol_scaling_factor=1.8 when not specified."""
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        result = evaluate_ev_kelly(
            spot=70050, strike=70000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
        )
        assert result.vol_scaled == pytest.approx(0.60 * 1.8)


class TestStartupDelay:
    """Startup delay blocks entries in first N seconds of market."""

    def test_blocks_entry_during_delay(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        result = evaluate_ev_kelly(
            spot=70200, strike=70000, vol=0.60,
            t_remaining_seconds=850.0,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
            market_age_seconds=30.0,
            startup_delay_seconds=60.0,
        )
        assert result.action == "WAIT"
        assert result.size_tier == "NONE"

    def test_hypothetical_preserved_during_delay(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        result = evaluate_ev_kelly(
            spot=70200, strike=70000, vol=0.60,
            t_remaining_seconds=850.0,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
            market_age_seconds=30.0,
            startup_delay_seconds=60.0,
        )
        assert result.hypothetical_action in ("BUY YES", "BUY NO")
        assert result.hypothetical_tier in ("FULL", "SMALL")

    def test_allows_entry_after_delay(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        result = evaluate_ev_kelly(
            spot=70200, strike=70000, vol=0.60,
            t_remaining_seconds=800.0,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
            market_age_seconds=100.0,
            startup_delay_seconds=60.0,
        )
        # Past delay — should allow trading (not forced WAIT)
        # The engine may still output BUY YES or WAIT depending on edge calc,
        # but it should NOT be forced to WAIT by the startup delay
        assert result.action == result.hypothetical_action

    def test_no_delay_when_market_age_not_provided(self):
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        result = evaluate_ev_kelly(
            spot=70200, strike=70000, vol=0.60,
            t_remaining_seconds=850.0,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
            market_age_seconds=None,
            startup_delay_seconds=60.0,
        )
        # No gating when market_age is None
        assert result.action == result.hypothetical_action


class TestTakerFee:
    """Tests for taker_fee_per_share()."""

    def test_fee_at_50_50(self):
        """Fee is highest at p=0.50: 0.25 * (0.5 * 0.5)^2 = 0.015625."""
        from PolyAnalysis.indicators.ev_kelly import taker_fee_per_share
        assert taker_fee_per_share(0.50) == pytest.approx(0.015625)

    def test_fee_at_extreme_price(self):
        """Fee approaches zero at extreme prices."""
        from PolyAnalysis.indicators.ev_kelly import taker_fee_per_share
        assert taker_fee_per_share(0.95) == pytest.approx(0.25 * (0.95 * 0.05) ** 2)
        assert taker_fee_per_share(0.95) < 0.001

    def test_fee_at_zero_and_one(self):
        """Fee is zero at p=0 and p=1."""
        from PolyAnalysis.indicators.ev_kelly import taker_fee_per_share
        assert taker_fee_per_share(0.0) == 0.0
        assert taker_fee_per_share(1.0) == 0.0

    def test_fee_symmetric(self):
        """Fee is symmetric: fee(p) == fee(1-p)."""
        from PolyAnalysis.indicators.ev_kelly import taker_fee_per_share
        assert taker_fee_per_share(0.30) == pytest.approx(taker_fee_per_share(0.70))


class TestFeeLogging:
    """Tests for fee estimate fields in EVKellyResult."""

    def test_fee_fields_populated(self):
        """Fee estimate fields are computed on every tick."""
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly, taker_fee_per_share
        result = evaluate_ev_kelly(
            spot=70000, strike=69900, vol=0.60,
            t_remaining_seconds=450, yes_price=0.55, no_price=0.45,
        )
        assert result.entry_fee_estimate > 0
        assert result.exit_fee_estimate > 0
        assert result.entry_fee_estimate == pytest.approx(taker_fee_per_share(0.55))
        assert result.exit_fee_estimate == pytest.approx(taker_fee_per_share(0.55))

    def test_edge_net_accounts_for_fees(self):
        """edge_net = edge_gross - entry_fee - exit_fee."""
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly, taker_fee_per_share
        result = evaluate_ev_kelly(
            spot=70000, strike=69900, vol=0.60,
            t_remaining_seconds=450, yes_price=0.55, no_price=0.45,
        )
        entry_fee = taker_fee_per_share(0.55)
        exit_fee = taker_fee_per_share(0.55)
        assert result.edge_yes_net == pytest.approx(result.edge_yes - entry_fee - exit_fee)

    def test_fee_pct_of_edge(self):
        """fee_pct_of_edge = round_trip_fee / abs(winning_edge)."""
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        result = evaluate_ev_kelly(
            spot=70000, strike=69900, vol=0.60,
            t_remaining_seconds=450, yes_price=0.55, no_price=0.45,
        )
        winning_edge = max(result.edge_yes, result.edge_no)
        if winning_edge > 0.001:
            expected_pct = (result.entry_fee_estimate + result.exit_fee_estimate) / winning_edge
            assert result.fee_pct_of_edge == pytest.approx(expected_pct)

    def test_fee_fields_zero_on_missing_data(self):
        """Fee fields are zero when inputs are missing."""
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        result = evaluate_ev_kelly()  # all None
        assert result.entry_fee_estimate == 0.0
        assert result.exit_fee_estimate == 0.0
        assert result.edge_yes_net == 0.0
        assert result.edge_no_net == 0.0
        assert result.fee_pct_of_edge == 0.0


class TestPBlendedCap:
    """Tests for p_blended cap that fixes model overconfidence."""

    def test_cap_applied(self):
        """p_blended should be capped at the configured value."""
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        # Big BTC gap → model very confident (p_model >> 0.75)
        result = evaluate_ev_kelly(
            spot=100500, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.05,
            p_blended_cap=0.75,
        )
        assert result.p_blended <= 0.75
        assert result.p_blended_raw > 0.75  # uncapped value should be higher

    def test_cap_none_no_effect(self):
        """When cap is None, p_blended == p_blended_raw."""
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        result = evaluate_ev_kelly(
            spot=100500, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.05,
            p_blended_cap=None,
        )
        assert result.p_blended == pytest.approx(result.p_blended_raw)

    def test_cap_reduces_edge_and_kelly(self):
        """Capped p_blended should produce smaller edge and Kelly than uncapped."""
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        uncapped = evaluate_ev_kelly(
            spot=100500, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.05,
            p_blended_cap=None,
        )
        capped = evaluate_ev_kelly(
            spot=100500, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.05,
            p_blended_cap=0.75,
        )
        assert capped.edge_yes <= uncapped.edge_yes
        assert capped.kelly_yes <= uncapped.kelly_yes

    def test_cap_below_model_still_caps(self):
        """Even with modest model probability, cap constrains if exceeded."""
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        result = evaluate_ev_kelly(
            spot=100100, strike=100000, vol=0.60,
            t_remaining_seconds=600.0,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
            p_blended_cap=0.55,
        )
        assert result.p_blended <= 0.55

    def test_missing_data_has_p_blended_raw(self):
        """Early return (missing data) should also populate p_blended_raw."""
        from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly
        result = evaluate_ev_kelly()
        assert result.p_blended_raw == pytest.approx(0.5)
