"""Tests for 3-stage EV-Kelly decision pipeline."""

import pytest
from datetime import datetime, timezone, timedelta

from PolyAnalysis.config import Config, MarketDurationConfig
from PolyAnalysis.dashboard.panels._indicator_extract import IndicatorSnapshot
from PolyAnalysis.paper_trader.decision_pipeline import DecisionPipeline, PipelineOutput
from PolyAnalysis.paper_trader.models import (
    DecisionRecord, FinalAction, HysteresisTransition, VetoReason,
)


MKT = "mkt-001"
COND = "cond-001"


def _snapshot(**overrides) -> IndicatorSnapshot:
    """Build a snapshot with sensible defaults for testing."""
    defaults = dict(
        es_prob=0.60, yes_price=0.50, no_price=0.50,
        spread=0.02, btc_price=100050.0, strike_price=100000.0,
        vol=0.60, vol_adj_dist=0.5, btc_momentum_pct=0.0,
        ema_direction="Flat", volume_ratio=1.0,
        t_norm=0.5, t_years=450.0 / (365.25 * 24 * 3600),
        prob_decay_rate=0.0,
    )
    defaults.update(overrides)
    return IndicatorSnapshot(**defaults)


def _test_duration_config(**overrides) -> MarketDurationConfig:
    """MarketDurationConfig with per-duration fields set to None (use global fallback)."""
    defaults = dict(
        duration_seconds=900,
        p_blended_cap=None,
        min_btc_gap_usd=None,
        gap_confirmation_enabled=None,
    )
    defaults.update(overrides)
    return MarketDurationConfig(**defaults)


def _easy_config(**overrides) -> Config:
    """Config tuned for fast entry in tests."""
    defaults = dict(
        hysteresis_entry_threshold=0.02,
        hysteresis_exit_threshold=0.005,
        hysteresis_cooldown_seconds=0.0,
        hysteresis_cooldown_enter_seconds=0.0,
        hysteresis_smoothing_alpha=1.0,  # no smoothing
        hysteresis_flip_premium=0.01,
        min_edge=0.01,
        kelly_small_threshold=0.005,
        kelly_full_threshold=0.02,
        yes_only_mode=False,  # allow YES+NO for legacy tests
        gap_confirmation_enabled=False,  # basic tests use instant entry
        min_btc_gap_usd=None,  # disable for legacy tests
        p_blended_cap=None,  # disable for legacy tests
        market_15m=_test_duration_config(),  # per-duration fields = None → use global
    )
    defaults.update(overrides)
    return Config(**defaults)


# ── Default / missing data ───────────────────────────────────────────


class TestMissingData:
    def test_none_snapshot_returns_none(self):
        pipe = DecisionPipeline(_easy_config())
        result = pipe.process(IndicatorSnapshot(), MKT, COND)
        assert result.final_action == FinalAction.NONE

    def test_none_snapshot_vetoed_by_hysteresis(self):
        pipe = DecisionPipeline(_easy_config())
        result = pipe.process(IndicatorSnapshot(), MKT, COND)
        assert result.vetoed_by == VetoReason.HYSTERESIS


# ── Strong YES entry ─────────────────────────────────────────────────


class TestStrongYesEntry:
    def test_strong_yes_enters(self):
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_action == FinalAction.ENTER_YES

    def test_strong_yes_direction(self):
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        result = pipe.process(snap, MKT, COND)
        assert result.direction == "YES"

    def test_strong_yes_has_size(self):
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_size in ("SMALL", "FULL")

    def test_strong_yes_not_vetoed(self):
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        result = pipe.process(snap, MKT, COND)
        assert result.vetoed_by is None


# ── Strong NO entry ──────────────────────────────────────────────────


class TestStrongNoEntry:
    def test_strong_no_enters(self):
        """NO signals must not be structurally disadvantaged."""
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(
            btc_price=99800, strike_price=100000,
            yes_price=0.60, no_price=0.40,
            btc_momentum_pct=-0.05,
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_action == FinalAction.ENTER_NO

    def test_strong_no_direction(self):
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(
            btc_price=99800, strike_price=100000,
            yes_price=0.60, no_price=0.40,
            btc_momentum_pct=-0.05,
        )
        result = pipe.process(snap, MKT, COND)
        assert result.direction == "NO"


# ── Market transition resets ─────────────────────────────────────────


class TestMarketTransition:
    def test_new_market_resets(self):
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot()
        pipe.process(snap, "mkt-001", COND)
        pipe.process(snap, "mkt-002", COND)  # should reset
        assert pipe._current_market_id == "mkt-002"

    def test_market_switch_allows_fresh_entry(self):
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        out_a = pipe.process(snap, "mkt-A", COND)
        assert out_a.final_action == FinalAction.ENTER_YES

        # Second call in A is hysteresis-vetoed (YES->YES, no transition)
        out_a2 = pipe.process(snap, "mkt-A", COND)
        assert out_a2.final_action != FinalAction.ENTER_YES

        # Switch to market B — fresh ENTER possible again
        out_b = pipe.process(snap, "mkt-B", COND)
        assert out_b.final_action == FinalAction.ENTER_YES

    def test_market_switch_resets_hysteresis_to_wait(self):
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap, "mkt-A", COND)
        assert pipe._hysteresis.position == "YES"

        out = pipe.process(snap, "mkt-B", COND)
        assert out.decision_record.hysteresis_prior_state == "WAIT"


# ── DecisionRecord population ────────────────────────────────────────


class TestDecisionRecordFields:
    def test_ev_kelly_fields_populated(self):
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(btc_price=100100, strike_price=100000)
        result = pipe.process(snap, MKT, COND)
        rec = result.decision_record
        assert rec.p_model > 0
        assert rec.p_blended > 0
        assert isinstance(rec.kelly_yes, float)
        assert isinstance(rec.kelly_no, float)
        assert rec.hypothetical_action in ("BUY YES", "BUY NO", "WAIT")

    def test_record_has_market_state(self):
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(btc_price=100200, strike_price=100000, yes_price=0.40, no_price=0.60)
        result = pipe.process(snap, MKT, COND)
        rec = result.decision_record
        assert rec.btc_price == pytest.approx(100200)
        assert rec.strike_price == pytest.approx(100000)
        assert rec.yes_price == pytest.approx(0.40)
        assert rec.no_price == pytest.approx(0.60)

    def test_record_has_context(self):
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(btc_momentum_pct=1.5, ema_direction="Up", volume_ratio=1.2, vol_adj_dist=0.3)
        result = pipe.process(snap, MKT, COND)
        rec = result.decision_record
        assert rec.btc_momentum == pytest.approx(1.5)
        assert rec.ema_trend == "Up"
        assert rec.volume_ratio == pytest.approx(1.2)
        assert rec.vol_adjusted_distance == pytest.approx(0.3)

    def test_record_final_fields_match_output(self):
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
        )
        result = pipe.process(snap, MKT, COND)
        rec = result.decision_record
        assert rec.final_action is result.final_action
        assert rec.final_size == result.final_size
        assert rec.vetoed_by == result.vetoed_by

    def test_record_has_hysteresis_fields(self):
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot()
        result = pipe.process(snap, MKT, COND)
        rec = result.decision_record
        assert rec.hysteresis_prior_state in ("YES", "NO", "WAIT")
        assert rec.hysteresis_new_state in ("YES", "NO", "WAIT")
        assert isinstance(rec.hysteresis_transition, HysteresisTransition)
        assert isinstance(rec.hysteresis_in_hold, bool)

    def test_raw_action_format(self):
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(btc_price=100200, strike_price=100000, yes_price=0.40, no_price=0.60)
        result = pipe.process(snap, MKT, COND)
        assert result.decision_record.raw_action in ("BUY YES", "BUY NO", "WAIT")

    def test_missing_data_raw_action_is_wait(self):
        pipe = DecisionPipeline(_easy_config())
        result = pipe.process(IndicatorSnapshot(), MKT, COND)
        assert result.decision_record.raw_action == "WAIT"


# ── Hysteresis integration ───────────────────────────────────────────


class TestHysteresisIntegration:
    def test_hysteresis_prevents_flipping(self):
        cfg = _easy_config()
        cfg.hysteresis_cooldown_seconds = 60.0  # long cooldown
        cfg.hysteresis_smoothing_alpha = 1.0
        pipe = DecisionPipeline(cfg)

        # Enter YES
        snap_yes = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
        )
        pipe.process(snap_yes, MKT, COND)

        # Try to flip to NO immediately — should be held by cooldown
        snap_no = _snapshot(
            btc_price=99800, strike_price=100000,
            yes_price=0.60, no_price=0.40,
        )
        result = pipe.process(snap_no, MKT, COND)
        # Should not have flipped (cooldown active)
        assert result.final_action != FinalAction.ENTER_NO

    def test_repeated_signal_vetoed(self):
        """After first ENTER, identical signal → HYSTERESIS veto (YES→YES NONE)."""
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
        )
        pipe.process(snap, MKT, COND)
        out = pipe.process(snap, MKT, COND)
        assert out.vetoed_by == VetoReason.HYSTERESIS


# ── _map_transition logic ────────────────────────────────────────────


class TestMapTransition:
    """Direct tests of the static _map_transition method."""

    def test_wait_to_yes_is_enter(self):
        assert DecisionPipeline._map_transition("WAIT", "YES", False) is HysteresisTransition.ENTER

    def test_wait_to_no_is_enter(self):
        assert DecisionPipeline._map_transition("WAIT", "NO", False) is HysteresisTransition.ENTER

    def test_yes_to_wait_is_exit(self):
        assert DecisionPipeline._map_transition("YES", "WAIT", False) is HysteresisTransition.EXIT

    def test_no_to_wait_is_exit(self):
        assert DecisionPipeline._map_transition("NO", "WAIT", False) is HysteresisTransition.EXIT

    def test_yes_to_no_is_flip(self):
        assert DecisionPipeline._map_transition("YES", "NO", False) is HysteresisTransition.FLIP

    def test_no_to_yes_is_flip(self):
        assert DecisionPipeline._map_transition("NO", "YES", False) is HysteresisTransition.FLIP

    def test_yes_to_yes_in_hold_is_hold(self):
        assert DecisionPipeline._map_transition("YES", "YES", True) is HysteresisTransition.HOLD

    def test_no_to_no_in_hold_is_hold(self):
        assert DecisionPipeline._map_transition("NO", "NO", True) is HysteresisTransition.HOLD

    def test_wait_to_wait_not_in_hold_is_none(self):
        assert DecisionPipeline._map_transition("WAIT", "WAIT", False) is HysteresisTransition.NONE

    def test_yes_to_yes_not_in_hold_is_none(self):
        assert DecisionPipeline._map_transition("YES", "YES", False) is HysteresisTransition.NONE

    def test_no_to_no_not_in_hold_is_none(self):
        assert DecisionPipeline._map_transition("NO", "NO", False) is HysteresisTransition.NONE


# ── PipelineOutput ───────────────────────────────────────────────────


class TestPipelineOutputFields:
    def test_output_has_correct_fields(self):
        pipe = DecisionPipeline(_easy_config())
        out = pipe.process(_snapshot(), MKT, COND)
        assert isinstance(out, PipelineOutput)
        assert isinstance(out.final_action, FinalAction)
        assert isinstance(out.confidence, float)
        assert isinstance(out.decision_record, DecisionRecord)
        assert out.vetoed_by is None or isinstance(out.vetoed_by, VetoReason)
        assert out.final_size is None or isinstance(out.final_size, str)
        assert out.direction is None or isinstance(out.direction, str)


# ── EXIT transition ──────────────────────────────────────────────────


class TestExitTransition:
    def test_exit_after_entry(self):
        pipe = DecisionPipeline(_easy_config())
        # Enter YES with big edge
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
        )
        out = pipe.process(snap, MKT, COND)
        assert out.final_action == FinalAction.ENTER_YES

        # Signal collapses — edge disappears
        collapse_snap = _snapshot(
            btc_price=100000, strike_price=100000,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
        )
        out = pipe.process(collapse_snap, MKT, COND)
        # Should exit (Kelly drops below exit threshold)
        assert out.final_action in (FinalAction.EXIT, FinalAction.HOLD, FinalAction.NONE)


# ── HOLD transition ──────────────────────────────────────────────────


class TestHoldTransition:
    def test_hold_after_entry(self):
        cfg = _easy_config()
        cfg.hysteresis_entry_threshold = 0.02
        cfg.hysteresis_exit_threshold = 0.005
        pipe = DecisionPipeline(cfg)

        # Enter YES with big edge
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
        )
        out = pipe.process(snap, MKT, COND)
        assert out.final_action == FinalAction.ENTER_YES

        # Weaken slightly but still above exit — should be in hold zone
        weak_snap = _snapshot(
            btc_price=100050, strike_price=100000,
            yes_price=0.48, no_price=0.52,
        )
        out = pipe.process(weak_snap, MKT, COND)
        # The Kelly will be small (between exit and entry) -> HOLD
        assert out.final_action in (FinalAction.HOLD, FinalAction.NONE)


# ── Hold-to-Resolution ─────────────────────────────────────────────


def _make_snapshot(**overrides) -> IndicatorSnapshot:
    defaults = dict(
        btc_price=70250.0,
        strike_price=70000.0,
        vol=0.60,
        yes_price=0.96,
        no_price=0.04,
        spread=0.01,
        btc_momentum_pct=0.0,
        t_norm=0.05,
        t_years=45.0 / (365.25 * 24 * 3600),
        t_remaining_seconds=45.0,
        ema_direction="Flat",
        volume_ratio=1.0,
        vol_adj_dist=2.0,
    )
    defaults.update(overrides)
    return IndicatorSnapshot(**defaults)


class TestHoldToResolution:

    def _get_pipeline_into_yes(self, pipeline):
        """Feed strong YES signals to get hysteresis into YES state."""
        strong_yes = _make_snapshot(
            btc_price=70300.0, yes_price=0.40, no_price=0.60,
            t_norm=0.90, t_remaining_seconds=810.0,
            t_years=810.0 / (365.25 * 24 * 3600),
        )
        for _ in range(15):
            pipeline.process(strong_yes, "test-mkt", "cond-1")

    def test_suppresses_exit_when_conditions_met(self):
        config = Config()
        pipeline = DecisionPipeline(config)
        pipeline.reset_for_new_market("test-mkt")
        self._get_pipeline_into_yes(pipeline)

        # Now: blend zone (t=45s < 60s) forces edge->0 -> EXIT transition
        # But price=0.96, distance=$250, time=45s -- all conditions met
        hold_scenario = _make_snapshot(
            btc_price=70250.0, yes_price=0.96, no_price=0.04,
            t_norm=0.05, t_remaining_seconds=45.0,
            t_years=45.0 / (365.25 * 24 * 3600),
        )
        output = pipeline.process(hold_scenario, "test-mkt", "cond-1")
        # If hysteresis transitions to EXIT, hold-override should suppress it
        if output.decision_record.hysteresis_transition == HysteresisTransition.EXIT:
            assert output.final_action == FinalAction.HOLD
            assert output.decision_record.hold_override_active is True

    def test_hold_persists_across_multiple_ticks(self):
        """Hold override must persist — not just suppress one EXIT tick."""
        config = Config()
        pipeline = DecisionPipeline(config)
        pipeline.reset_for_new_market("test-mkt")
        self._get_pipeline_into_yes(pipeline)

        hold_scenario = _make_snapshot(
            btc_price=70250.0, yes_price=0.96, no_price=0.04,
            t_norm=0.05, t_remaining_seconds=45.0,
            t_years=45.0 / (365.25 * 24 * 3600),
        )
        # Tick 1: hold fires
        out1 = pipeline.process(hold_scenario, "test-mkt", "cond-1")
        # Tick 2: hold should STILL be active (hysteresis state preserved)
        out2 = pipeline.process(hold_scenario, "test-mkt", "cond-1")

        # If tick 1 was an EXIT that got overridden, tick 2 should NOT be NONE
        if out1.decision_record.hold_override_active:
            assert out2.final_action != FinalAction.NONE, (
                "Hold override fired on tick 1 but position abandoned on tick 2 — "
                "hysteresis state was not preserved"
            )

    def test_no_override_when_price_below_threshold(self):
        config = Config()
        pipeline = DecisionPipeline(config)
        pipeline.reset_for_new_market("test-mkt")
        self._get_pipeline_into_yes(pipeline)

        low_price = _make_snapshot(
            btc_price=70250.0, yes_price=0.80, no_price=0.20,
            t_norm=0.05, t_remaining_seconds=45.0,
            t_years=45.0 / (365.25 * 24 * 3600),
        )
        output = pipeline.process(low_price, "test-mkt", "cond-1")
        assert output.decision_record.hold_override_active is False

    def test_no_override_when_distance_below_threshold(self):
        config = Config()
        pipeline = DecisionPipeline(config)
        pipeline.reset_for_new_market("test-mkt")
        self._get_pipeline_into_yes(pipeline)

        close = _make_snapshot(
            btc_price=70050.0, yes_price=0.96, no_price=0.04,
            t_norm=0.05, t_remaining_seconds=45.0,
            t_years=45.0 / (365.25 * 24 * 3600),
        )
        output = pipeline.process(close, "test-mkt", "cond-1")
        assert output.decision_record.hold_override_active is False


# ── Startup Delay ─────────────────────────────────────────────────


class TestStartupDelay:
    """Startup delay must prevent entries in the first 60s of a market.

    Bug: EV-Kelly correctly sets action=WAIT and size_tier=NONE during the
    startup delay, but leaves kelly_yes/kelly_no untouched. Hysteresis sees
    these high Kelly fractions, transitions WAIT→YES/NO, and the pipeline
    executes the ENTER — bypassing the delay entirely.
    """

    def test_no_entry_during_startup_delay(self):
        """Strong signal during startup delay must NOT produce an entry."""
        pipe = DecisionPipeline(_easy_config())
        # t_norm ≈ 1.0 = start of market, market_age ≈ 5s (well within 60s delay)
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
            t_norm=900.0 / 900.0 - 5.0 / 900.0,  # ~0.994 → age ~5s
            t_years=(900.0 - 5.0) / (365.25 * 24 * 3600),
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_action not in (FinalAction.ENTER_YES, FinalAction.ENTER_NO), (
            f"Entry during startup delay: final_action={result.final_action}, "
            f"raw_action={result.decision_record.raw_action}"
        )

    def test_startup_delay_records_hypothetical(self):
        """During startup delay, hypothetical fields should show what would have happened."""
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
            t_norm=895.0 / 900.0,  # age ~5s
            t_years=895.0 / (365.25 * 24 * 3600),
        )
        result = pipe.process(snap, MKT, COND)
        rec = result.decision_record
        # EV-Kelly should say WAIT but preserve the hypothetical
        assert rec.raw_action == "WAIT"
        assert rec.hypothetical_action in ("BUY YES", "BUY NO")

    def test_entry_allowed_after_startup_delay(self):
        """After 60s, the same strong signal should produce an entry."""
        pipe = DecisionPipeline(_easy_config())
        # t_norm = 0.5 → market_age = 450s, well past 60s delay
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
            t_norm=0.5,
            t_years=450.0 / (365.25 * 24 * 3600),
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_action in (FinalAction.ENTER_YES, FinalAction.ENTER_NO)

    def test_startup_delay_vetoed_by_correct_reason(self):
        """Entry blocked by startup delay should be vetoed."""
        pipe = DecisionPipeline(_easy_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
            t_norm=895.0 / 900.0,  # age ~5s
            t_years=895.0 / (365.25 * 24 * 3600),
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_action == FinalAction.NONE


# ── Hold Override Threshold Calibration ───────────────────────────


class TestHoldOverrideThreshold:
    """Hold override should fire for BTC-strike gaps >= $125 (lowered from $200).

    Evidence: markets 1357011 ($195.32 gap) and 1357489 ($193.40 gap) missed
    the override by <$7 with 0.995 price and 60s remaining. Lowering to $125
    catches these cases plus $142 and $138 gap exits.
    """

    def _get_pipeline_into_yes(self, pipeline):
        strong_yes = _make_snapshot(
            btc_price=70300.0, yes_price=0.40, no_price=0.60,
            t_norm=0.90, t_remaining_seconds=810.0,
            t_years=810.0 / (365.25 * 24 * 3600),
        )
        for _ in range(15):
            pipeline.process(strong_yes, "test-mkt", "cond-1")

    def test_override_fires_at_150_gap(self):
        """$150 gap with price 0.96 and 45s remaining should trigger hold override.

        Evidence: markets 1357011 ($195 gap) and 1357489 ($193 gap) missed by <$7.
        """
        config = Config()
        pipeline = DecisionPipeline(config)
        # Test _check_hold_to_resolution directly
        snap = _make_snapshot(
            btc_price=70150.0, strike_price=70000.0,
            yes_price=0.96, no_price=0.04,
        )
        result = pipeline._check_hold_to_resolution(
            prior_state="YES",
            snapshot=snap,
            t_remaining=45.0,
        )
        assert result is True, (
            f"Hold override did not fire: gap=$150, price=0.96, t=45s. "
            f"Current threshold={config.hold_to_resolution_distance_usd}"
        )

    def test_override_fires_at_195_gap(self):
        """$195 gap — real case from market 1357011 that missed override."""
        config = Config()
        pipeline = DecisionPipeline(config)
        snap = _make_snapshot(
            btc_price=70195.0, strike_price=70000.0,
            yes_price=0.995, no_price=0.005,
        )
        result = pipeline._check_hold_to_resolution(
            prior_state="YES",
            snapshot=snap,
            t_remaining=60.0,
        )
        assert result is True

    def test_override_fires_at_250s_remaining(self):
        """Hold override should fire at 250s with strong signals.

        Evidence: market 1363708 exited at 252s remaining with yes_price=0.975
        and BTC $400+ above strike — a near-certain win. The 120s gate blocked
        the hold override. Widening to 300s catches this case.
        """
        config = Config()
        pipeline = DecisionPipeline(config)
        snap = _make_snapshot(
            btc_price=70250.0, strike_price=70000.0,
            yes_price=0.975, no_price=0.025,
        )
        result = pipeline._check_hold_to_resolution(
            prior_state="YES",
            snapshot=snap,
            t_remaining=250.0,
        )
        assert result is True, (
            f"Hold override should fire at 250s remaining with price=0.975, gap=$250. "
            f"Current time gate={config.hold_to_resolution_time_remaining}s"
        )

    def test_hold_override_does_not_fire_at_400s(self):
        """Hold override should NOT fire at 400s — too early, outcome uncertain."""
        config = Config()
        pipeline = DecisionPipeline(config)
        snap = _make_snapshot(
            btc_price=70250.0, strike_price=70000.0,
            yes_price=0.96, no_price=0.04,
        )
        result = pipeline._check_hold_to_resolution(
            prior_state="YES",
            snapshot=snap,
            t_remaining=400.0,
        )
        assert result is False, (
            "Hold override fired at 400s remaining — too early"
        )


# ── Kelly passthrough for in-position WAIT ─────────────────────────


class TestKellyPassthroughInPosition:
    """When already holding a position, ev.action=="WAIT" (edge < min_edge)
    should NOT zero Kelly fractions.

    Bug: Winning positions have naturally thin edge (p_model ≈ yes_price when
    deep in the money). The min_edge gate triggers WAIT, Kelly gets zeroed,
    hysteresis sees no signal and exits the winning position.

    Fix: Only zero Kelly when prior_state=="WAIT" (preventing entry during
    startup delay). When holding YES or NO, pass through actual Kelly values.
    """

    def test_kelly_preserved_when_in_position_and_edge_low(self):
        """Winning YES position with edge < min_edge should HOLD, not EXIT.

        Scenario: BTC $1000 above strike, yes_price=0.98.
        p_model ≈ 0.99, edge ≈ 0.01 (< min_edge 0.03), but Kelly ≈ 0.15.
        Hysteresis should see the Kelly signal and maintain HOLD.
        """
        cfg = _easy_config()
        cfg.min_edge = 0.03  # realistic min_edge
        pipe = DecisionPipeline(cfg)

        # Step 1: Enter YES with strong signal
        entry_snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        out = pipe.process(entry_snap, MKT, COND)
        assert out.final_action == FinalAction.ENTER_YES, (
            f"Expected ENTER_YES, got {out.final_action}"
        )

        # Step 2: Position is winning big — edge fades below min_edge
        # BTC $1000 above strike, yes_price=0.98 → edge ≈ 0.01 < min_edge 0.03
        winning_snap = _snapshot(
            btc_price=101000, strike_price=100000,
            yes_price=0.98, no_price=0.02,
            btc_momentum_pct=0.0,
        )
        out = pipe.process(winning_snap, MKT, COND)

        # Should be HOLD (Kelly still above exit threshold), NOT EXIT
        assert out.final_action != FinalAction.EXIT, (
            f"Winning position exited due to edge fading below min_edge. "
            f"raw_action={out.decision_record.raw_action}, "
            f"edge_yes={out.decision_record.edge_yes:.4f}, "
            f"kelly_yes={out.decision_record.kelly_yes:.4f}"
        )
        assert out.final_action in (FinalAction.HOLD, FinalAction.NONE)

    def test_kelly_still_zeroed_during_startup_delay(self):
        """Startup delay must still block entries — no regression.

        When not in a position (prior_state=="WAIT") and ev.action=="WAIT",
        Kelly should be zeroed to prevent hysteresis from entering.
        """
        cfg = _easy_config()
        cfg.min_edge = 0.03
        pipe = DecisionPipeline(cfg)

        # Strong signal during startup delay (age < 60s)
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
            t_norm=900.0 / 900.0 - 5.0 / 900.0,  # age ~5s
            t_years=(900.0 - 5.0) / (365.25 * 24 * 3600),
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_action not in (FinalAction.ENTER_YES, FinalAction.ENTER_NO), (
            f"Entry during startup delay: {result.final_action}"
        )


# ── First-Position Hold-to-Resolution ─────────────────────────────


class TestFirstPositionHold:
    """First entry in any market is unconditionally held to resolution.

    The engine still computes all EV-Kelly signals but suppresses
    EXIT and FLIP actions, logging them as hypothetical.
    """

    def _get_pipeline_into_yes(self, pipeline):
        """Feed strong YES signals to get hysteresis into YES state."""
        strong_yes = _make_snapshot(
            btc_price=70300.0, yes_price=0.40, no_price=0.60,
            t_norm=0.90, t_remaining_seconds=810.0,
            t_years=810.0 / (365.25 * 24 * 3600),
        )
        for _ in range(15):
            pipeline.process(strong_yes, "test-mkt", "cond-1")

    def _get_pipeline_into_no(self, pipeline):
        """Feed strong NO signals to get hysteresis into NO state."""
        strong_no = _make_snapshot(
            btc_price=69700.0, yes_price=0.60, no_price=0.40,
            strike_price=70000.0,
            t_norm=0.90, t_remaining_seconds=810.0,
            t_years=810.0 / (365.25 * 24 * 3600),
            btc_momentum_pct=-0.05,
        )
        for _ in range(15):
            pipeline.process(strong_no, "test-mkt", "cond-1")

    def test_first_entry_hold_suppresses_exit(self):
        """Pipeline with is_first_entry=True, hysteresis EXIT -> HOLD + override."""
        config = Config()
        pipeline = DecisionPipeline(config)
        pipeline.reset_for_new_market("test-mkt")
        self._get_pipeline_into_yes(pipeline)

        # Signal collapses → edge disappears → EXIT transition
        collapse_snap = _make_snapshot(
            btc_price=70000.0, yes_price=0.50, no_price=0.50,
            strike_price=70000.0,
            t_norm=0.30, t_remaining_seconds=270.0,
            t_years=270.0 / (365.25 * 24 * 3600),
            btc_momentum_pct=0.0,
        )
        output = pipeline.process(collapse_snap, "test-mkt", "cond-1", is_first_entry=True)

        if output.decision_record.hysteresis_transition == HysteresisTransition.EXIT:
            assert output.final_action == FinalAction.HOLD
            assert output.decision_record.hold_override_active is True
            assert output.decision_record.hold_override_suppressed_action == "EXIT"

    def test_first_entry_hold_suppresses_flip(self):
        """Pipeline with is_first_entry=True, hysteresis FLIP -> HOLD + suppressed action logged."""
        cfg = _easy_config()
        cfg.hysteresis_cooldown_seconds = 0.0
        cfg.hysteresis_cooldown_enter_seconds = 0.0
        cfg.hysteresis_flip_premium = 0.0
        pipeline = DecisionPipeline(cfg)
        pipeline.reset_for_new_market("test-mkt")

        # Enter YES
        strong_yes = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        out = pipeline.process(strong_yes, "test-mkt", COND)
        assert out.final_action == FinalAction.ENTER_YES

        # Strong NO signal to flip
        strong_no = _snapshot(
            btc_price=99800, strike_price=100000,
            yes_price=0.60, no_price=0.40,
            btc_momentum_pct=-0.05,
        )
        output = pipeline.process(strong_no, "test-mkt", COND, is_first_entry=True)

        if output.decision_record.hysteresis_transition == HysteresisTransition.FLIP:
            assert output.final_action == FinalAction.HOLD
            assert output.decision_record.hold_override_active is True
            assert output.decision_record.hold_override_suppressed_action is not None

    def test_non_first_entry_allows_exit(self):
        """Pipeline with is_first_entry=False, exit is not suppressed by first-entry hold."""
        config = Config()
        pipeline = DecisionPipeline(config)
        pipeline.reset_for_new_market("test-mkt")
        self._get_pipeline_into_yes(pipeline)

        # Signal collapses → EXIT
        collapse_snap = _make_snapshot(
            btc_price=70000.0, yes_price=0.50, no_price=0.50,
            strike_price=70000.0,
            t_norm=0.30, t_remaining_seconds=270.0,
            t_years=270.0 / (365.25 * 24 * 3600),
            btc_momentum_pct=0.0,
        )
        output = pipeline.process(collapse_snap, "test-mkt", "cond-1", is_first_entry=False)

        if output.decision_record.hysteresis_transition == HysteresisTransition.EXIT:
            # Threshold-based hold should NOT fire (distance too small, time > 300s)
            assert output.final_action == FinalAction.EXIT
            assert output.decision_record.hold_override_active is False

    def test_threshold_hold_still_works_for_non_first(self):
        """Pipeline with is_first_entry=False, threshold conditions met -> HOLD with override."""
        config = Config()
        pipeline = DecisionPipeline(config)
        pipeline.reset_for_new_market("test-mkt")
        self._get_pipeline_into_yes(pipeline)

        # Threshold conditions: price >= 0.95, distance >= $125, time <= 300s
        hold_snap = _make_snapshot(
            btc_price=70250.0, yes_price=0.96, no_price=0.04,
            t_norm=0.05, t_remaining_seconds=45.0,
            t_years=45.0 / (365.25 * 24 * 3600),
        )
        output = pipeline.process(hold_snap, "test-mkt", "cond-1", is_first_entry=False)

        if output.decision_record.hysteresis_transition == HysteresisTransition.EXIT:
            assert output.final_action == FinalAction.HOLD
            assert output.decision_record.hold_override_active is True
            assert output.decision_record.hold_override_suppressed_action == "EXIT"


# ── Hold Override Suppressed Action Logging ───────────────────────


class TestHoldOverrideSuppressedAction:
    """When hold override fires, the suppressed action must be logged."""

    def _get_pipeline_into_yes(self, pipeline):
        strong_yes = _make_snapshot(
            btc_price=70300.0, yes_price=0.40, no_price=0.60,
            t_norm=0.90, t_remaining_seconds=810.0,
            t_years=810.0 / (365.25 * 24 * 3600),
        )
        for _ in range(15):
            pipeline.process(strong_yes, "test-mkt", "cond-1")

    def test_hold_override_logs_suppressed_action(self):
        """Threshold-based hold override sets hold_override_suppressed_action='EXIT'."""
        config = Config()
        pipeline = DecisionPipeline(config)
        pipeline.reset_for_new_market("test-mkt")
        self._get_pipeline_into_yes(pipeline)

        hold_snap = _make_snapshot(
            btc_price=70250.0, yes_price=0.96, no_price=0.04,
            t_norm=0.05, t_remaining_seconds=45.0,
            t_years=45.0 / (365.25 * 24 * 3600),
        )
        output = pipeline.process(hold_snap, "test-mkt", "cond-1")

        if output.decision_record.hysteresis_transition == HysteresisTransition.EXIT:
            assert output.decision_record.hold_override_active is True
            assert output.decision_record.hold_override_suppressed_action == "EXIT"


# ── YES-Only Gate + Price Gate ────────────────────────────────────


class TestYesOnlyGate:
    """YES-only mode: skip all NO entries, gate YES entries above max_entry_price."""

    def test_no_entry_skipped(self):
        """NO signal with yes_only_mode=True → SKIP_NO, no entry."""
        pipe = DecisionPipeline(_easy_config(yes_only_mode=True))
        snap = _snapshot(
            btc_price=99800, strike_price=100000,
            yes_price=0.60, no_price=0.40,
            btc_momentum_pct=-0.05,
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_action == FinalAction.NONE
        assert result.vetoed_by == VetoReason.SKIP_NO

    def test_no_skip_reverts_hysteresis_to_wait(self):
        """After a NO skip, hysteresis should be back in WAIT (not NO)."""
        pipe = DecisionPipeline(_easy_config(yes_only_mode=True))
        snap = _snapshot(
            btc_price=99800, strike_price=100000,
            yes_price=0.60, no_price=0.40,
            btc_momentum_pct=-0.05,
        )
        pipe.process(snap, MKT, COND)
        assert pipe._hysteresis.position == "WAIT"

    def test_yes_entry_above_price_gate_skipped(self):
        """YES signal with yes_price > 0.65 → SKIP_PRICE_GATE.

        Need p_blended >> yes_price for YES edge, so push BTC far above strike.
        """
        pipe = DecisionPipeline(_easy_config(yes_only_mode=True, max_entry_price=0.65))
        snap = _snapshot(
            btc_price=101000, strike_price=100000,
            yes_price=0.66, no_price=0.34,
            btc_momentum_pct=0.05,
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_action == FinalAction.NONE
        assert result.vetoed_by == VetoReason.SKIP_PRICE_GATE

    def test_yes_entry_below_price_gate_enters(self):
        """YES signal with yes_price=0.55 → ENTER_YES as normal."""
        pipe = DecisionPipeline(_easy_config(yes_only_mode=True, max_entry_price=0.65))
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.55, no_price=0.45,
            btc_momentum_pct=0.05,
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_action == FinalAction.ENTER_YES

    def test_no_skip_then_yes_entry_on_later_tick(self):
        """Market first generates NO skip, then YES edge → enters YES normally."""
        pipe = DecisionPipeline(_easy_config(yes_only_mode=True))

        # Tick 1: NO signal → skipped
        snap_no = _snapshot(
            btc_price=99800, strike_price=100000,
            yes_price=0.60, no_price=0.40,
            btc_momentum_pct=-0.05,
        )
        out1 = pipe.process(snap_no, MKT, COND)
        assert out1.vetoed_by == VetoReason.SKIP_NO

        # Tick 2: YES signal → should enter via WAIT->YES (no flip premium)
        snap_yes = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        out2 = pipe.process(snap_yes, MKT, COND)
        assert out2.final_action == FinalAction.ENTER_YES
        # Verify it was a WAIT->YES transition, not a flip
        assert out2.decision_record.hysteresis_prior_state == "WAIT"

    def test_flip_to_no_skipped_by_gate(self):
        """Holding YES, hysteresis wants FLIP to NO → gate catches it, reverts to YES."""
        cfg = _easy_config(
            yes_only_mode=True,
            hysteresis_flip_premium=0.0,
        )
        pipe = DecisionPipeline(cfg)

        # Enter YES
        snap_yes = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        out = pipe.process(snap_yes, MKT, COND)
        assert out.final_action == FinalAction.ENTER_YES

        # Strong NO signal → FLIP attempt
        snap_no = _snapshot(
            btc_price=99800, strike_price=100000,
            yes_price=0.60, no_price=0.40,
            btc_momentum_pct=-0.05,
        )
        out = pipe.process(snap_no, MKT, COND, is_first_entry=False)
        # Gate should catch the flip-to-NO
        assert out.final_action == FinalAction.NONE
        assert out.vetoed_by == VetoReason.SKIP_NO
        # Hysteresis should be reverted to YES
        assert pipe._hysteresis.position == "YES"

    def test_price_gate_independent_of_yes_only_mode(self):
        """Price gate fires even when yes_only_mode=False."""
        pipe = DecisionPipeline(_easy_config(yes_only_mode=False, max_entry_price=0.65))
        snap = _snapshot(
            btc_price=101000, strike_price=100000,
            yes_price=0.66, no_price=0.34,
            btc_momentum_pct=0.05,
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_action == FinalAction.NONE
        assert result.vetoed_by == VetoReason.SKIP_PRICE_GATE

    def test_yes_only_mode_false_allows_no(self):
        """With yes_only_mode=False, NO signals enter normally."""
        pipe = DecisionPipeline(_easy_config(yes_only_mode=False))
        snap = _snapshot(
            btc_price=99800, strike_price=100000,
            yes_price=0.60, no_price=0.40,
            btc_momentum_pct=-0.05,
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_action == FinalAction.ENTER_NO

    def test_skip_preserves_decision_record_fields(self):
        """Skipped entries should still have full EV-Kelly data in the record."""
        pipe = DecisionPipeline(_easy_config(yes_only_mode=True))
        snap = _snapshot(
            btc_price=99800, strike_price=100000,
            yes_price=0.60, no_price=0.40,
            btc_momentum_pct=-0.05,
        )
        result = pipe.process(snap, MKT, COND)
        rec = result.decision_record
        # EV-Kelly fields populated despite skip
        assert rec.p_model > 0
        assert rec.p_blended > 0
        assert isinstance(rec.kelly_yes, float)
        assert isinstance(rec.kelly_no, float)
        # Hysteresis fields show what was attempted
        assert rec.hysteresis_new_state == "NO"

    def test_price_gate_reverts_hysteresis(self):
        """After a price gate skip, hysteresis should be back in WAIT."""
        pipe = DecisionPipeline(_easy_config(yes_only_mode=True, max_entry_price=0.65))
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.70, no_price=0.30,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap, MKT, COND)
        assert pipe._hysteresis.position == "WAIT"


# ── Gap Confirmation Window ──────────────────────────────────────


def _confirm_config(**overrides) -> Config:
    """Config with gap confirmation enabled and fast entry."""
    defaults = dict(
        hysteresis_entry_threshold=0.02,
        hysteresis_exit_threshold=0.005,
        hysteresis_cooldown_seconds=0.0,
        hysteresis_cooldown_enter_seconds=0.0,
        hysteresis_smoothing_alpha=1.0,
        hysteresis_flip_premium=0.01,
        min_edge=0.01,
        kelly_small_threshold=0.005,
        kelly_full_threshold=0.02,
        yes_only_mode=False,
        gap_confirmation_enabled=True,
        gap_confirmation_seconds=30.0,
        min_btc_gap_usd=None,  # disable for confirmation tests
        p_blended_cap=None,  # disable for confirmation tests
        market_15m=_test_duration_config(),  # per-duration fields = None → use global
    )
    defaults.update(overrides)
    return Config(**defaults)


T0 = datetime(2026, 2, 18, 12, 0, 0, tzinfo=timezone.utc)
T15 = T0 + timedelta(seconds=15)
T30 = T0 + timedelta(seconds=30)
T31 = T0 + timedelta(seconds=31)


# ── Min BTC Gap Gate ────────────────────────────────────────────


class TestMinBtcGapGate:
    """Min BTC gap gate: skip YES entries when BTC-strike gap is too thin."""

    def test_thin_gap_vetoed(self):
        """$5 gap (below $10 min) → NONE + SKIP_MIN_GAP."""
        pipe = DecisionPipeline(_easy_config(
            yes_only_mode=False,
            min_btc_gap_usd=10.0,
        ))
        snap = _snapshot(
            btc_price=100005, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_action == FinalAction.NONE
        assert result.vetoed_by == VetoReason.SKIP_MIN_GAP

    def test_sufficient_gap_enters(self):
        """$200 gap (well above $10 min) → ENTER_YES."""
        pipe = DecisionPipeline(_easy_config(
            yes_only_mode=False,
            min_btc_gap_usd=10.0,
        ))
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_action == FinalAction.ENTER_YES

    def test_gate_disabled_when_none(self):
        """Config min_btc_gap_usd=None → no veto even with tiny gap."""
        pipe = DecisionPipeline(_easy_config(
            yes_only_mode=False,
            min_btc_gap_usd=None,
        ))
        snap = _snapshot(
            btc_price=100005, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        result = pipe.process(snap, MKT, COND)
        # With gap disabled, the entry should proceed (or be vetoed by something else)
        assert result.vetoed_by != VetoReason.SKIP_MIN_GAP

    def test_no_entries_not_affected(self):
        """Min gap gate only applies to YES entries, not NO."""
        pipe = DecisionPipeline(_easy_config(
            yes_only_mode=False,
            min_btc_gap_usd=10.0,
        ))
        snap = _snapshot(
            btc_price=99800, strike_price=100000,
            yes_price=0.60, no_price=0.40,
            btc_momentum_pct=-0.05,
        )
        result = pipe.process(snap, MKT, COND)
        assert result.final_action == FinalAction.ENTER_NO

    def test_gap_reverts_hysteresis(self):
        """After min gap veto, hysteresis should be reverted to prior state."""
        pipe = DecisionPipeline(_easy_config(
            yes_only_mode=False,
            min_btc_gap_usd=10.0,
        ))
        snap = _snapshot(
            btc_price=100005, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap, MKT, COND)
        assert pipe._hysteresis.position == "WAIT"


class TestGapConfirmationStarted:
    """ENTER with confirmation enabled starts a 30s timer."""

    def test_enter_starts_confirmation(self):
        pipe = DecisionPipeline(_confirm_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        result = pipe.process(snap, MKT, COND, timestamp=T0)
        assert result.final_action == FinalAction.NONE
        assert result.vetoed_by == VetoReason.GAP_CONFIRMATION
        assert result.decision_record.confirmation_status == "STARTED"

    def test_confirmation_state_set(self):
        pipe = DecisionPipeline(_confirm_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap, MKT, COND, timestamp=T0)
        assert pipe._confirmation_pending is True
        assert pipe._confirmation_direction == "YES"
        assert pipe._confirmation_start == T0

    def test_hysteresis_not_reverted_on_started(self):
        """Hysteresis should stay in YES during confirmation (runs freely)."""
        pipe = DecisionPipeline(_confirm_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap, MKT, COND, timestamp=T0)
        assert pipe._hysteresis.position == "YES"


class TestGapConfirmationPending:
    """Ticks during the 30s wait return PENDING with GAP_CONFIRMATION veto."""

    def test_pending_before_30s(self):
        pipe = DecisionPipeline(_confirm_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap, MKT, COND, timestamp=T0)

        result = pipe.process(snap, MKT, COND, timestamp=T15)
        assert result.final_action == FinalAction.NONE
        assert result.vetoed_by == VetoReason.GAP_CONFIRMATION
        assert result.decision_record.confirmation_status == "PENDING"

    def test_pending_preserves_ev_kelly_fields(self):
        """Decision records during PENDING should have full EV-Kelly data."""
        pipe = DecisionPipeline(_confirm_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap, MKT, COND, timestamp=T0)
        result = pipe.process(snap, MKT, COND, timestamp=T15)
        rec = result.decision_record
        assert rec.p_model > 0
        assert rec.p_blended > 0
        assert isinstance(rec.kelly_yes, float)


class TestGapConfirmationConfirmed:
    """After 30s with BTC on correct side and edge/kelly passing, ENTER fires."""

    def test_confirmed_enters_yes(self):
        pipe = DecisionPipeline(_confirm_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap, MKT, COND, timestamp=T0)
        pipe.process(snap, MKT, COND, timestamp=T15)

        result = pipe.process(snap, MKT, COND, timestamp=T31)
        assert result.final_action == FinalAction.ENTER_YES
        assert result.decision_record.confirmation_status == "CONFIRMED"

    def test_confirmed_clears_state(self):
        pipe = DecisionPipeline(_confirm_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap, MKT, COND, timestamp=T0)
        pipe.process(snap, MKT, COND, timestamp=T31)
        assert pipe._confirmation_pending is False
        assert pipe._confirmation_start is None

    def test_confirmed_uses_current_tick_prices(self):
        """Entry should use the confirmation tick's prices, not the original."""
        pipe = DecisionPipeline(_confirm_config())
        snap_start = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap_start, MKT, COND, timestamp=T0)

        snap_confirm = _snapshot(
            btc_price=100300, strike_price=100000,
            yes_price=0.45, no_price=0.55,
            btc_momentum_pct=0.05,
        )
        result = pipe.process(snap_confirm, MKT, COND, timestamp=T31)
        assert result.final_action == FinalAction.ENTER_YES
        assert result.decision_record.yes_price == pytest.approx(0.45)

    def test_confirmed_no_entry(self):
        """Confirmation also works for NO entries (when yes_only=False)."""
        pipe = DecisionPipeline(_confirm_config())
        snap = _snapshot(
            btc_price=99800, strike_price=100000,
            yes_price=0.60, no_price=0.40,
            btc_momentum_pct=-0.05,
        )
        pipe.process(snap, MKT, COND, timestamp=T0)
        result = pipe.process(snap, MKT, COND, timestamp=T31)
        assert result.final_action == FinalAction.ENTER_NO
        assert result.decision_record.confirmation_status == "CONFIRMED"


class TestGapConfirmationFailed:
    """After 30s with BTC on wrong side, confirmation fails."""

    def test_failed_btc_wrong_side(self):
        pipe = DecisionPipeline(_confirm_config())
        snap_start = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap_start, MKT, COND, timestamp=T0)

        # BTC barely below strike — low yes_price keeps edge positive so
        # hysteresis stays in YES, but raw gap check (btc > strike) fails.
        snap_fail = _snapshot(
            btc_price=99990, strike_price=100000,
            yes_price=0.10, no_price=0.90,
        )
        result = pipe.process(snap_fail, MKT, COND, timestamp=T31)
        assert result.final_action == FinalAction.NONE
        assert result.vetoed_by == VetoReason.GAP_CONFIRMATION
        assert result.decision_record.confirmation_status == "FAILED"

    def test_failed_reverts_hysteresis_to_wait(self):
        pipe = DecisionPipeline(_confirm_config())
        snap_start = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap_start, MKT, COND, timestamp=T0)

        # Hysteresis stays in YES (low yes_price = big edge) but gap fails
        snap_fail = _snapshot(
            btc_price=99990, strike_price=100000,
            yes_price=0.10, no_price=0.90,
        )
        pipe.process(snap_fail, MKT, COND, timestamp=T31)
        assert pipe._hysteresis.position == "WAIT"

    def test_failed_clears_confirmation_state(self):
        pipe = DecisionPipeline(_confirm_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap, MKT, COND, timestamp=T0)

        # Hysteresis stays in YES (low yes_price = big edge) but gap fails
        snap_fail = _snapshot(
            btc_price=99990, strike_price=100000,
            yes_price=0.10, no_price=0.90,
        )
        pipe.process(snap_fail, MKT, COND, timestamp=T31)
        assert pipe._confirmation_pending is False


class TestGapConfirmationFailedEdge:
    """After 30s, BTC correct side but edge/kelly faded below thresholds."""

    def test_failed_edge_when_signal_faded(self):
        pipe = DecisionPipeline(_confirm_config(min_edge=0.03, kelly_small_threshold=0.005))
        # Strong signal starts confirmation
        snap_start = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap_start, MKT, COND, timestamp=T0)

        # BTC still above strike but edge is tiny (yes_price caught up to model)
        # With vol_scaling=1.4, model p≈0.56, so yes_price=0.55 → edge≈0.01 < 0.03
        snap_faded = _snapshot(
            btc_price=100050, strike_price=100000,
            yes_price=0.55, no_price=0.45,
            btc_momentum_pct=0.0,
        )
        result = pipe.process(snap_faded, MKT, COND, timestamp=T31)
        assert result.final_action == FinalAction.NONE
        assert result.vetoed_by == VetoReason.GAP_CONFIRMATION
        assert result.decision_record.confirmation_status == "FAILED_EDGE"

    def test_failed_edge_reverts_hysteresis(self):
        pipe = DecisionPipeline(_confirm_config(min_edge=0.03))
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap, MKT, COND, timestamp=T0)

        snap_faded = _snapshot(
            btc_price=100050, strike_price=100000,
            yes_price=0.55, no_price=0.45,
        )
        pipe.process(snap_faded, MKT, COND, timestamp=T31)
        assert pipe._hysteresis.position == "WAIT"


class TestGapConfirmationCancelled:
    """Hysteresis changes during wait → confirmation cancelled."""

    def test_cancelled_on_exit(self):
        pipe = DecisionPipeline(_confirm_config())
        snap_start = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap_start, MKT, COND, timestamp=T0)
        assert pipe._confirmation_pending is True

        # Signal collapses — hysteresis exits to WAIT
        snap_collapse = _snapshot(
            btc_price=100000, strike_price=100000,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
        )
        result = pipe.process(snap_collapse, MKT, COND, timestamp=T15)
        assert pipe._confirmation_pending is False
        assert result.decision_record.confirmation_status == "CANCELLED"

    def test_cancelled_allows_normal_exit(self):
        """After cancellation, the EXIT transition processes normally."""
        pipe = DecisionPipeline(_confirm_config())
        snap_start = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap_start, MKT, COND, timestamp=T0)

        snap_collapse = _snapshot(
            btc_price=100000, strike_price=100000,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
        )
        result = pipe.process(snap_collapse, MKT, COND, timestamp=T15)
        # Should be EXIT or NONE (depending on hysteresis state),
        # not GAP_CONFIRMATION veto
        assert result.final_action in (FinalAction.EXIT, FinalAction.NONE, FinalAction.HOLD)


class TestGapConfirmationDisabled:
    """With gap_confirmation_enabled=False, entries fire immediately."""

    def test_immediate_entry_when_disabled(self):
        pipe = DecisionPipeline(_confirm_config(gap_confirmation_enabled=False))
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        result = pipe.process(snap, MKT, COND, timestamp=T0)
        assert result.final_action == FinalAction.ENTER_YES
        assert result.decision_record.confirmation_status is None

    def test_no_confirmation_state_when_disabled(self):
        pipe = DecisionPipeline(_confirm_config(gap_confirmation_enabled=False))
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap, MKT, COND, timestamp=T0)
        assert pipe._confirmation_pending is False


class TestGapConfirmationYesOnlyEarlyVeto:
    """NO entries with confirmation enabled + yes_only_mode get vetoed in Stage 3."""

    def test_no_entry_vetoed_immediately(self):
        pipe = DecisionPipeline(_confirm_config(yes_only_mode=True))
        snap = _snapshot(
            btc_price=99800, strike_price=100000,
            yes_price=0.60, no_price=0.40,
            btc_momentum_pct=-0.05,
        )
        result = pipe.process(snap, MKT, COND, timestamp=T0)
        assert result.final_action == FinalAction.NONE
        assert result.vetoed_by == VetoReason.SKIP_NO
        # No confirmation started
        assert pipe._confirmation_pending is False

    def test_no_veto_reverts_hysteresis(self):
        pipe = DecisionPipeline(_confirm_config(yes_only_mode=True))
        snap = _snapshot(
            btc_price=99800, strike_price=100000,
            yes_price=0.60, no_price=0.40,
            btc_momentum_pct=-0.05,
        )
        pipe.process(snap, MKT, COND, timestamp=T0)
        assert pipe._hysteresis.position == "WAIT"


class TestGapConfirmationMarketChange:
    """Market change clears confirmation state."""

    def test_market_switch_clears_confirmation(self):
        pipe = DecisionPipeline(_confirm_config())
        snap = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        pipe.process(snap, MKT, COND, timestamp=T0)
        assert pipe._confirmation_pending is True

        # Switch to new market with neutral snapshot (no edge → no ENTER)
        snap_neutral = _snapshot(
            btc_price=100000, strike_price=100000,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
        )
        pipe.process(snap_neutral, "mkt-002", COND, timestamp=T15)
        assert pipe._confirmation_pending is False


class TestGapConfirmationBriefDipRestart:
    """Brief kelly dip during confirmation restarts the 30s clock."""

    def test_dip_cancels_then_re_entry_starts_fresh(self):
        pipe = DecisionPipeline(_confirm_config())
        snap_strong = _snapshot(
            btc_price=100200, strike_price=100000,
            yes_price=0.40, no_price=0.60,
            btc_momentum_pct=0.05,
        )
        # Tick 1: ENTER → STARTED
        pipe.process(snap_strong, MKT, COND, timestamp=T0)
        assert pipe._confirmation_pending is True

        # Tick 2: Signal collapses → CANCELLED
        snap_collapse = _snapshot(
            btc_price=100000, strike_price=100000,
            yes_price=0.50, no_price=0.50,
            btc_momentum_pct=0.0,
        )
        pipe.process(snap_collapse, MKT, COND, timestamp=T15)
        assert pipe._confirmation_pending is False

        # Tick 3: Signal re-enters → new STARTED with fresh timer
        t_restart = T0 + timedelta(seconds=20)
        result = pipe.process(snap_strong, MKT, COND, timestamp=t_restart)
        assert result.decision_record.confirmation_status == "STARTED"
        assert pipe._confirmation_pending is True
        assert pipe._confirmation_start == t_restart

        # Tick 4: 25s after restart (still pending — 30s not reached from restart)
        t_still_pending = t_restart + timedelta(seconds=25)
        result = pipe.process(snap_strong, MKT, COND, timestamp=t_still_pending)
        assert result.decision_record.confirmation_status == "PENDING"

        # Tick 5: 31s after restart → CONFIRMED
        t_confirmed = t_restart + timedelta(seconds=31)
        result = pipe.process(snap_strong, MKT, COND, timestamp=t_confirmed)
        assert result.final_action == FinalAction.ENTER_YES
        assert result.decision_record.confirmation_status == "CONFIRMED"
