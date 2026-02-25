"""Hysteresis tracker — asymmetric-threshold state machine for trade signals."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional


@dataclass
class HysteresisState:
    """Output of HysteresisTracker."""
    position: str           # "YES", "NO", "WAIT"
    stable_action: str      # "BUY YES", "BUY NO", "WAIT"
    in_hold_zone: bool      # True if action held due to hysteresis
    entry_distance: float   # how far from entry threshold (negative = below)
    exit_distance: float    # how far from exit threshold (positive = above)
    cooldown_active: bool = False     # True if in post-transition cooldown
    smoothed_yes: float = 0.0        # EMA-smoothed p_yes
    smoothed_no: float = 0.0         # EMA-smoothed p_no


class HysteresisTracker:
    """Asymmetric-threshold state machine preventing signal flipping.

    v2 enhancements:
    - Signal smoothing (EMA) to filter noise before threshold comparison
    - Cooldown period after state transitions to prevent rapid re-entry
    - Flip premium requiring stronger signal to flip YES↔NO directly
    - Wider bands (0.65/0.40 = 0.25 width vs 0.60/0.45 = 0.15 width)
    """

    def __init__(
        self,
        entry_threshold: float = 0.65,
        exit_threshold: float = 0.40,
        cooldown_seconds: float = 30.0,
        cooldown_enter_seconds: float = None,
        smoothing_alpha: float = 0.3,
        flip_premium: float = 0.10,
    ):
        self._entry = entry_threshold
        self._exit = exit_threshold
        self._cooldown_seconds = cooldown_seconds
        self._cooldown_enter = cooldown_enter_seconds if cooldown_enter_seconds is not None else cooldown_seconds
        self._smoothing_alpha = smoothing_alpha
        self._flip_premium = flip_premium
        self._position: str = "WAIT"
        self._smoothed_yes: float = 0.0
        self._smoothed_no: float = 0.0
        self._smoothed_wait: float = 1.0
        self._last_transition_time: Optional[datetime] = None
        self._initialized: bool = False

    @property
    def position(self) -> str:
        return self._position

    def reset(self) -> None:
        """Reset to WAIT. Call on market transitions."""
        self._position = "WAIT"
        self._smoothed_yes = 0.0
        self._smoothed_no = 0.0
        self._smoothed_wait = 1.0
        self._last_transition_time = None
        self._initialized = False

    def _smooth(self, raw: float, prev: float) -> float:
        """Apply EMA smoothing."""
        if not self._initialized:
            return raw
        alpha = self._smoothing_alpha
        return alpha * raw + (1.0 - alpha) * prev

    def _in_cooldown(self, now: datetime, cooldown: float = None) -> bool:
        """Check if we're in post-transition cooldown."""
        cd = cooldown if cooldown is not None else self._cooldown_seconds
        if self._last_transition_time is None or cd <= 0:
            return False
        elapsed = (now - self._last_transition_time).total_seconds()
        return elapsed < cd

    def update(self, buy_yes: float, buy_no: float, wait: float, timestamp: datetime = None) -> HysteresisState:
        """Process new probabilities and return stable action."""
        now = timestamp or datetime.now(timezone.utc)

        # Apply EMA smoothing
        self._smoothed_yes = self._smooth(buy_yes, self._smoothed_yes)
        self._smoothed_no = self._smooth(buy_no, self._smoothed_no)
        self._smoothed_wait = self._smooth(wait, self._smoothed_wait)
        self._initialized = True

        s_yes = self._smoothed_yes
        s_no = self._smoothed_no

        best_side = "YES" if s_yes >= s_no else "NO"
        best_prob = s_yes if best_side == "YES" else s_no

        in_hold_zone = False
        # Use shorter cooldown when in WAIT (trying to enter)
        active_cooldown = self._cooldown_enter if self._position == "WAIT" else self._cooldown_seconds
        cooldown_active = self._in_cooldown(now, active_cooldown)
        prior_position = self._position

        if self._position == "WAIT":
            if not cooldown_active and best_prob >= self._entry:
                self._position = best_side
                self._last_transition_time = now
        elif self._position == "YES":
            if s_yes < self._exit:
                # Signal dropped below exit — check cooldown, then flip or exit
                if cooldown_active:
                    in_hold_zone = True  # held by cooldown
                elif s_no >= self._entry + self._flip_premium:
                    self._position = "NO"
                    self._last_transition_time = now
                else:
                    self._position = "WAIT"
                    self._last_transition_time = now
            elif (
                not cooldown_active
                and s_no >= self._entry + self._flip_premium
                and s_no > s_yes
            ):
                self._position = "NO"
                self._last_transition_time = now
            else:
                if s_yes < self._entry:
                    in_hold_zone = True
        elif self._position == "NO":
            if s_no < self._exit:
                # Signal dropped below exit — check cooldown, then flip or exit
                if cooldown_active:
                    in_hold_zone = True  # held by cooldown
                elif s_yes >= self._entry + self._flip_premium:
                    self._position = "YES"
                    self._last_transition_time = now
                else:
                    self._position = "WAIT"
                    self._last_transition_time = now
            elif (
                not cooldown_active
                and s_yes >= self._entry + self._flip_premium
                and s_yes > s_no
            ):
                self._position = "YES"
                self._last_transition_time = now
            else:
                if s_no < self._entry:
                    in_hold_zone = True

        stable_action_map = {"YES": "BUY YES", "NO": "BUY NO", "WAIT": "WAIT"}
        current_prob = (
            s_yes if self._position == "YES"
            else s_no if self._position == "NO"
            else best_prob
        )

        return HysteresisState(
            position=self._position,
            stable_action=stable_action_map[self._position],
            in_hold_zone=in_hold_zone,
            entry_distance=current_prob - self._entry,
            exit_distance=current_prob - self._exit,
            cooldown_active=cooldown_active,
            smoothed_yes=s_yes,
            smoothed_no=s_no,
        )
