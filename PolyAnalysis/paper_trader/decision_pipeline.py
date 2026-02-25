"""6-stage EV-Kelly decision pipeline for paper trading.

Stages:
  1. EV-Kelly Engine → probability estimation + edge + Kelly gate
  2. Hysteresis State Machine → state transitions (smoothing + cooldown)
  3. Gap Confirmation Window → 30s sustained-gap check before entry
  4. First Entry Hold + Hold-to-Resolution → suppress exits on first position
  5. YES-Only Gate + Price Gate → skip NO entries / overpriced YES entries
  6. Liquidity Check → order book validation (handled in engine layer)
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from PolyAnalysis.config import Config, MarketDurationConfig
from PolyAnalysis.indicators.ev_kelly import evaluate_ev_kelly, EVKellyResult
from PolyAnalysis.indicators.readiness import HysteresisTracker
from PolyAnalysis.dashboard.panels._indicator_extract import IndicatorSnapshot

from .models import (
    DecisionRecord,
    FinalAction,
    HysteresisTransition,
    VetoReason,
)

SECS_PER_YEAR = 365.25 * 24 * 3600


@dataclass
class PipelineOutput:
    """Output from the 6-stage EV-Kelly decision pipeline."""

    final_action: FinalAction
    final_size: Optional[str]      # "FULL", "SMALL", or None
    direction: Optional[str]       # "YES", "NO", or None
    confidence: float              # winning Kelly fraction
    vetoed_by: Optional[VetoReason]
    decision_record: DecisionRecord
    kelly_bet_amount: Optional[float] = None  # dynamic Kelly bet amount (when enabled)


class DecisionPipeline:
    """6-stage EV-Kelly decision pipeline."""

    def __init__(self, config: Config, duration_config: MarketDurationConfig = None):
        self.config = config
        self._duration = duration_config or config.market_15m
        self._hysteresis = HysteresisTracker(
            entry_threshold=config.hysteresis_entry_threshold,
            exit_threshold=config.hysteresis_exit_threshold,
            cooldown_seconds=config.hysteresis_cooldown_seconds,
            cooldown_enter_seconds=config.hysteresis_cooldown_enter_seconds,
            smoothing_alpha=config.hysteresis_smoothing_alpha,
            flip_premium=config.hysteresis_flip_premium,
        )
        self._current_market_id: Optional[str] = None

        # Stage 3: Gap confirmation window state
        self._confirmation_pending: bool = False
        self._confirmation_start: Optional[datetime] = None
        self._confirmation_direction: Optional[str] = None  # "YES" or "NO"

    def reset_for_new_market(self, market_id: str) -> None:
        """Reset stateful components when market changes."""
        self._current_market_id = market_id
        self._hysteresis.reset()
        self._clear_confirmation()

    def _clear_confirmation(self) -> None:
        """Clear gap confirmation state."""
        self._confirmation_pending = False
        self._confirmation_start = None
        self._confirmation_direction = None

    def process(
        self,
        snapshot: IndicatorSnapshot,
        market_id: str,
        condition_id: str,
        timestamp: datetime = None,
        is_first_entry: bool = False,
        has_position: bool = False,
    ) -> PipelineOutput:
        """Run the 6-stage pipeline and return the decision."""
        now = timestamp or datetime.now(timezone.utc)

        if market_id != self._current_market_id:
            self.reset_for_new_market(market_id)

        # Compute t_remaining_seconds from snapshot
        t_remaining = self._compute_t_remaining(snapshot)

        # Compute market age for startup delay
        # t_norm = 1.0 at market start, 0.0 at end.
        market_age_seconds = None
        if snapshot.t_norm is not None:
            market_age_seconds = (1.0 - snapshot.t_norm) * self._duration.duration_seconds

        # ═══════════════════════════════════════════════════════════
        # STAGE 1: EV-Kelly Engine
        # ═══════════════════════════════════════════════════════════
        ev = evaluate_ev_kelly(
            spot=snapshot.btc_price,
            strike=snapshot.strike_price,
            vol=snapshot.vol,
            t_remaining_seconds=t_remaining,
            yes_price=snapshot.yes_price,
            no_price=snapshot.no_price,
            btc_momentum_pct=snapshot.btc_momentum_pct,
            kelly_fraction=self.config.kelly_fraction,
            min_edge=self.config.min_edge,
            kelly_full_threshold=self.config.kelly_full_threshold,
            kelly_small_threshold=self.config.kelly_small_threshold,
            momentum_scale=self.config.momentum_scale,
            momentum_max_logit=self.config.momentum_max_logit,
            vol_scaling_factor=self._duration.vol_scaling_factor,
            market_age_seconds=market_age_seconds,
            startup_delay_seconds=self._duration.startup_delay_seconds,
            t_floor_seconds=self._duration.t_floor_seconds,
            blend_start_seconds=self._duration.blend_start_seconds,
            blend_end_seconds=self._duration.blend_end_seconds,
            p_blended_cap=self._duration.p_blended_cap if self._duration.p_blended_cap is not None else self.config.p_blended_cap,
        )

        # ═══════════════════════════════════════════════════════════
        # STAGE 2: Hysteresis State Machine
        # ═══════════════════════════════════════════════════════════
        prior_state = self._hysteresis.position

        # When EV-Kelly says WAIT and we're NOT in a position, zero Kelly to
        # prevent hysteresis from entering (startup delay bypass fix).
        # When already holding YES/NO, pass through actual Kelly so hysteresis
        # can maintain HOLD — winning positions have thin edge (< min_edge)
        # but still-positive Kelly that should keep the position open.
        in_position = prior_state in ("YES", "NO")
        if ev.action == "WAIT" and not in_position:
            hyst_kelly_yes = 0.0
            hyst_kelly_no = 0.0
        else:
            hyst_kelly_yes = ev.kelly_yes
            hyst_kelly_no = ev.kelly_no

        hyst_result = self._hysteresis.update(
            hyst_kelly_yes, hyst_kelly_no, 0.0,
            timestamp=now,
        )
        new_state = hyst_result.position
        transition = self._map_transition(
            prior_state, new_state, hyst_result.in_hold_zone,
        )

        # Determine winning Kelly fraction for confidence
        best_kelly = max(ev.kelly_yes, ev.kelly_no)

        # ═══════════════════════════════════════════════════════════
        # STAGE 3: Gap Confirmation Window
        # ═══════════════════════════════════════════════════════════
        confirmation_status = None

        if self._confirmation_pending:
            elapsed = (now - self._confirmation_start).total_seconds()

            if new_state != self._confirmation_direction:
                # Hysteresis exited or flipped — cancel confirmation
                # Let the actual transition (EXIT/FLIP) process normally
                confirmation_status = "CANCELLED"
                self._clear_confirmation()

            elif elapsed >= self._duration.gap_confirmation_seconds:
                btc = snapshot.btc_price or 0.0
                strike = snapshot.strike_price or 0.0
                gap_ok = (
                    (btc > strike)
                    if self._confirmation_direction == "YES"
                    else (btc < strike)
                )

                if not gap_ok:
                    # FAILED — BTC not on correct side after confirmation window
                    confirmation_status = "FAILED"
                    self._hysteresis._position = "WAIT"
                    self._clear_confirmation()
                    return self._build_output(
                        snapshot=snapshot, market_id=market_id, ev=ev,
                        hyst_prior=prior_state, hyst_new=new_state,
                        hyst_transition=transition, in_hold=False,
                        final_action=FinalAction.NONE, final_size=None,
                        vetoed_by=VetoReason.GAP_CONFIRMATION,
                        confidence=best_kelly,
                        confirmation_status="FAILED",
                    )

                # Gap OK — re-evaluate edge/kelly at current tick's values
                current_edge = (
                    ev.edge_yes if self._confirmation_direction == "YES"
                    else ev.edge_no
                )
                current_kelly = (
                    ev.kelly_yes if self._confirmation_direction == "YES"
                    else ev.kelly_no
                )

                if (current_edge < self.config.min_edge
                        or current_kelly < self.config.kelly_small_threshold):
                    # Signal faded during confirmation
                    confirmation_status = "FAILED_EDGE"
                    self._hysteresis._position = "WAIT"
                    self._clear_confirmation()
                    return self._build_output(
                        snapshot=snapshot, market_id=market_id, ev=ev,
                        hyst_prior=prior_state, hyst_new=new_state,
                        hyst_transition=transition, in_hold=False,
                        final_action=FinalAction.NONE, final_size=None,
                        vetoed_by=VetoReason.GAP_CONFIRMATION,
                        confidence=best_kelly,
                        confirmation_status="FAILED_EDGE",
                    )

                # Genuine confirmation — proceed with current tick's values
                confirmation_status = "CONFIRMED"
                self._clear_confirmation()
                transition = HysteresisTransition.ENTER  # synthesize ENTER

            else:
                # Still waiting — return directly with GAP_CONFIRMATION veto
                return self._build_output(
                    snapshot=snapshot, market_id=market_id, ev=ev,
                    hyst_prior=prior_state, hyst_new=new_state,
                    hyst_transition=transition, in_hold=False,
                    final_action=FinalAction.NONE, final_size=None,
                    vetoed_by=VetoReason.GAP_CONFIRMATION,
                    confidence=best_kelly,
                    confirmation_status="PENDING",
                )

        elif transition in (HysteresisTransition.ENTER, HysteresisTransition.FLIP):
            gap_confirm_enabled = self._duration.gap_confirmation_enabled if self._duration.gap_confirmation_enabled is not None else self.config.gap_confirmation_enabled
            if gap_confirm_enabled:
                # Already holding a position in this direction — don't re-confirm.
                # Bug fix: without this guard, hysteresis re-entering YES while
                # already holding YES triggers a second confirmation → engine
                # interprets the confirmed ENTER as a flip (close + re-enter at
                # worse price). See market 1391356.
                if has_position and new_state == prior_state:
                    return self._build_output(
                        snapshot=snapshot, market_id=market_id, ev=ev,
                        hyst_prior=prior_state, hyst_new=new_state,
                        hyst_transition=HysteresisTransition.HOLD, in_hold=True,
                        final_action=FinalAction.HOLD, final_size=None,
                        vetoed_by=None,
                        confidence=best_kelly,
                    )

                # YES-only optimization: veto NO entries directly
                if self.config.yes_only_mode and new_state == "NO":
                    self._hysteresis._position = prior_state
                    return self._build_output(
                        snapshot=snapshot, market_id=market_id, ev=ev,
                        hyst_prior=prior_state, hyst_new=new_state,
                        hyst_transition=transition, in_hold=False,
                        final_action=FinalAction.NONE, final_size=None,
                        vetoed_by=VetoReason.SKIP_NO,
                        confidence=best_kelly,
                    )

                # Start confirmation timer
                self._confirmation_pending = True
                self._confirmation_start = now
                self._confirmation_direction = new_state
                return self._build_output(
                    snapshot=snapshot, market_id=market_id, ev=ev,
                    hyst_prior=prior_state, hyst_new=new_state,
                    hyst_transition=transition, in_hold=False,
                    final_action=FinalAction.NONE, final_size=None,
                    vetoed_by=VetoReason.GAP_CONFIRMATION,
                    confidence=best_kelly,
                    confirmation_status="STARTED",
                )

        if transition == HysteresisTransition.NONE:
            return self._build_output(
                snapshot=snapshot,
                market_id=market_id,
                ev=ev,
                hyst_prior=prior_state,
                hyst_new=new_state,
                hyst_transition=transition,
                in_hold=False,
                final_action=FinalAction.NONE,
                final_size=None,
                vetoed_by=VetoReason.HYSTERESIS,
                confidence=best_kelly,
                confirmation_status=confirmation_status,
            )

        if transition == HysteresisTransition.HOLD:
            return self._build_output(
                snapshot=snapshot,
                market_id=market_id,
                ev=ev,
                hyst_prior=prior_state,
                hyst_new=new_state,
                hyst_transition=transition,
                in_hold=True,
                final_action=FinalAction.HOLD,
                final_size=None,
                vetoed_by=None,
                confidence=best_kelly,
                confirmation_status=confirmation_status,
            )

        if transition == HysteresisTransition.EXIT:
            # First position always holds to resolution
            if is_first_entry:
                self._hysteresis._position = prior_state
                return self._build_output(
                    snapshot=snapshot,
                    market_id=market_id,
                    ev=ev,
                    hyst_prior=prior_state,
                    hyst_new=new_state,
                    hyst_transition=transition,
                    in_hold=True,
                    final_action=FinalAction.HOLD,
                    final_size=None,
                    vetoed_by=None,
                    confidence=best_kelly,
                    hold_override=True,
                    hold_override_suppressed_action=FinalAction.EXIT,
                    confirmation_status=confirmation_status,
                )
            # Existing threshold-based check for non-first positions
            hold_override = self._check_hold_to_resolution(
                prior_state=prior_state,
                snapshot=snapshot,
                t_remaining=t_remaining,
            )
            if hold_override:
                self._hysteresis._position = prior_state
                return self._build_output(
                    snapshot=snapshot,
                    market_id=market_id,
                    ev=ev,
                    hyst_prior=prior_state,
                    hyst_new=new_state,
                    hyst_transition=transition,
                    in_hold=True,
                    final_action=FinalAction.HOLD,
                    final_size=None,
                    vetoed_by=None,
                    confidence=best_kelly,
                    hold_override=True,
                    hold_override_suppressed_action=FinalAction.EXIT,
                    confirmation_status=confirmation_status,
                )
            return self._build_output(
                snapshot=snapshot,
                market_id=market_id,
                ev=ev,
                hyst_prior=prior_state,
                hyst_new=new_state,
                hyst_transition=transition,
                in_hold=False,
                final_action=FinalAction.EXIT,
                final_size=None,
                vetoed_by=None,
                confidence=best_kelly,
                confirmation_status=confirmation_status,
            )

        # ═══════════════════════════════════════════════════════════
        # SUCCESS: ENTER or FLIP — all gates passed
        # ═══════════════════════════════════════════════════════════

        # First position: suppress FLIP (hold existing position)
        if transition == HysteresisTransition.FLIP and is_first_entry:
            self._hysteresis._position = prior_state
            would_be_action = FinalAction.ENTER_YES if new_state == "YES" else FinalAction.ENTER_NO
            return self._build_output(
                snapshot=snapshot,
                market_id=market_id,
                ev=ev,
                hyst_prior=prior_state,
                hyst_new=new_state,
                hyst_transition=transition,
                in_hold=True,
                final_action=FinalAction.HOLD,
                final_size=None,
                vetoed_by=None,
                confidence=best_kelly,
                hold_override=True,
                hold_override_suppressed_action=would_be_action,
                confirmation_status=confirmation_status,
            )

        # ═══════════════════════════════════════════════════════
        # STAGE 5: YES-ONLY GATE + PRICE GATE
        # ═══════════════════════════════════════════════════════

        # Gate 1: Skip NO entries entirely
        if self.config.yes_only_mode and new_state == "NO":
            self._hysteresis._position = prior_state
            return self._build_output(
                snapshot=snapshot,
                market_id=market_id,
                ev=ev,
                hyst_prior=prior_state,
                hyst_new=new_state,
                hyst_transition=transition,
                in_hold=False,
                final_action=FinalAction.NONE,
                final_size=None,
                vetoed_by=VetoReason.SKIP_NO,
                confidence=best_kelly,
                confirmation_status=confirmation_status,
            )

        # Gate 2: Skip YES entries when BTC gap is too thin
        min_gap = self._duration.min_btc_gap_usd if self._duration.min_btc_gap_usd is not None else self.config.min_btc_gap_usd
        if min_gap is not None and new_state == "YES":
            btc = snapshot.btc_price or 0.0
            strike = snapshot.strike_price or 0.0
            if (btc - strike) < min_gap:
                self._hysteresis._position = prior_state
                return self._build_output(
                    snapshot=snapshot,
                    market_id=market_id,
                    ev=ev,
                    hyst_prior=prior_state,
                    hyst_new=new_state,
                    hyst_transition=transition,
                    in_hold=False,
                    final_action=FinalAction.NONE,
                    final_size=None,
                    vetoed_by=VetoReason.SKIP_MIN_GAP,
                    confidence=best_kelly,
                    confirmation_status=confirmation_status,
                )

        # Gate 3: Skip YES entries above price ceiling
        # Uses CLOB midpoint (snapshot.yes_price), not spread-adjusted execution
        # price. Fallback to 0 on None lets the entry proceed — don't block
        # trades due to a missing snapshot field.
        price_gate = self._duration.max_entry_price if self._duration.max_entry_price is not None else self.config.max_entry_price
        if new_state == "YES" and (snapshot.yes_price or 0) > price_gate:
            self._hysteresis._position = prior_state
            return self._build_output(
                snapshot=snapshot,
                market_id=market_id,
                ev=ev,
                hyst_prior=prior_state,
                hyst_new=new_state,
                hyst_transition=transition,
                in_hold=False,
                final_action=FinalAction.NONE,
                final_size=None,
                vetoed_by=VetoReason.SKIP_PRICE_GATE,
                confidence=best_kelly,
                confirmation_status=confirmation_status,
            )

        final_action = FinalAction.ENTER_YES if new_state == "YES" else FinalAction.ENTER_NO
        final_size = ev.size_tier if ev.size_tier != "NONE" else "SMALL"

        return self._build_output(
            snapshot=snapshot,
            market_id=market_id,
            ev=ev,
            hyst_prior=prior_state,
            hyst_new=new_state,
            hyst_transition=transition,
            in_hold=False,
            final_action=final_action,
            final_size=final_size,
            vetoed_by=None,
            confidence=best_kelly,
            confirmation_status=confirmation_status,
        )

    # ── Helpers ────────────────────────────────────────────────────

    def _check_hold_to_resolution(
        self,
        prior_state: str,
        snapshot: IndicatorSnapshot,
        t_remaining: Optional[float],
    ) -> bool:
        """Check if hold-to-resolution conditions are met.

        Suppresses blend-driven exits when outcome is near-certain:
        - Market price >= threshold (e.g., 0.95)
        - BTC-strike distance >= threshold (e.g., $200)
        - Time remaining <= threshold (e.g., 120s)
        """
        if t_remaining is None or t_remaining > self._duration.hold_to_resolution_time_remaining:
            return False

        price_threshold = self.config.hold_to_resolution_price_threshold
        distance_threshold = self.config.hold_to_resolution_distance_usd

        btc = snapshot.btc_price or 0.0
        strike = snapshot.strike_price or 0.0
        yes_price = snapshot.yes_price or 0.0
        no_price = snapshot.no_price or 0.0

        if prior_state == "YES":
            return yes_price >= price_threshold and (btc - strike) >= distance_threshold
        elif prior_state == "NO":
            return no_price >= price_threshold and (strike - btc) >= distance_threshold
        return False

    def _compute_t_remaining(self, snapshot: IndicatorSnapshot) -> Optional[float]:
        """Compute seconds remaining from snapshot fields."""
        # Prefer t_remaining_seconds (direct), then t_years, then t_norm
        if snapshot.t_remaining_seconds is not None and snapshot.t_remaining_seconds > 0:
            return snapshot.t_remaining_seconds
        if snapshot.t_years is not None and snapshot.t_years > 0:
            return snapshot.t_years * SECS_PER_YEAR
        if snapshot.t_norm is not None:
            return snapshot.t_norm * self._duration.duration_seconds
        return None

    @staticmethod
    def _map_transition(
        prior: str, new: str, in_hold: bool,
    ) -> HysteresisTransition:
        if prior == new:
            if in_hold:
                return HysteresisTransition.HOLD
            return HysteresisTransition.NONE

        if prior == "WAIT" and new in ("YES", "NO"):
            return HysteresisTransition.ENTER

        if prior in ("YES", "NO") and new == "WAIT":
            return HysteresisTransition.EXIT

        if prior in ("YES", "NO") and new in ("YES", "NO") and prior != new:
            return HysteresisTransition.FLIP

        return HysteresisTransition.NONE

    def _build_output(
        self,
        snapshot: IndicatorSnapshot,
        market_id: str,
        ev: EVKellyResult,
        hyst_prior: str,
        hyst_new: str,
        hyst_transition: HysteresisTransition,
        in_hold: bool,
        final_action: FinalAction,
        final_size: Optional[str],
        vetoed_by: Optional[VetoReason],
        confidence: float,
        hold_override: bool = False,
        hold_override_suppressed_action: Optional[FinalAction] = None,
        confirmation_status: Optional[str] = None,
    ) -> PipelineOutput:
        direction = None
        if final_action in (FinalAction.ENTER_YES, FinalAction.ENTER_NO):
            direction = hyst_new
        elif final_action == FinalAction.HOLD:
            direction = hyst_new

        record = DecisionRecord(
            timestamp=datetime.utcnow(),
            market_id=market_id,
            time_remaining_pct=snapshot.t_norm or 0.0,

            btc_price=snapshot.btc_price or 0.0,
            strike_price=snapshot.strike_price or 0.0,
            yes_price=snapshot.yes_price or 0.0,
            no_price=snapshot.no_price or 0.0,
            spread=snapshot.spread or 0.0,

            p_model=ev.p_model,
            p_adjusted=ev.p_adjusted,
            p_blended=ev.p_blended,
            p_blended_raw=ev.p_blended_raw,
            blend_alpha=ev.blend_alpha,
            momentum_logit=ev.momentum_logit,
            t_eff_seconds=ev.t_eff_seconds,
            vol_raw=ev.vol_raw,
            vol_scaled=ev.vol_scaled,
            raw_action=ev.action,

            edge_yes=ev.edge_yes,
            edge_no=ev.edge_no,
            kelly_yes=ev.kelly_yes,
            kelly_no=ev.kelly_no,
            size_tier=ev.size_tier,

            hypothetical_action=ev.hypothetical_action,
            hypothetical_tier=ev.hypothetical_tier,

            hysteresis_prior_state=hyst_prior,
            hysteresis_new_state=hyst_new,
            hysteresis_transition=hyst_transition,
            hysteresis_in_hold=in_hold,

            btc_momentum=snapshot.btc_momentum_pct or 0.0,
            ema_trend=snapshot.ema_direction or "Flat",
            volume_ratio=snapshot.volume_ratio or 1.0,
            vol_adjusted_distance=snapshot.vol_adj_dist or 0.0,

            entry_fee_estimate=ev.entry_fee_estimate,
            exit_fee_estimate=ev.exit_fee_estimate,
            edge_yes_net=ev.edge_yes_net,
            edge_no_net=ev.edge_no_net,
            fee_pct_of_edge=ev.fee_pct_of_edge,

            final_action=final_action,
            final_size=final_size,
            vetoed_by=vetoed_by,
        )
        record.hold_override_active = hold_override
        record.hold_override_suppressed_action = (
            hold_override_suppressed_action.value if hold_override_suppressed_action else None
        )
        record.confirmation_status = confirmation_status

        return PipelineOutput(
            final_action=final_action,
            final_size=final_size,
            direction=direction,
            confidence=confidence,
            vetoed_by=vetoed_by,
            decision_record=record,
        )
