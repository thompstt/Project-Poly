"""In-memory alert engine for dashboard monitoring."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import List, Optional


class Severity(Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass
class Alert:
    alert_type: str
    severity: Severity
    message: str
    timestamp: datetime = field(default_factory=datetime.now)
    resolved: bool = False
    resolved_at: Optional[datetime] = None

    def resolve(self):
        self.resolved = True
        self.resolved_at = datetime.now(timezone.utc)


class AlertEngine:
    """Evaluates conditions and manages alert lifecycle."""

    def __init__(self, stale_threshold: float = 60.0, spread_multiplier: float = 2.0, liquidity_pct: float = 0.5):
        self._active: dict[str, Alert] = {}
        self.history: List[Alert] = []
        self.stale_threshold = stale_threshold
        self.spread_multiplier = spread_multiplier
        self.liquidity_pct = liquidity_pct

    @property
    def active_alerts(self) -> List[Alert]:
        return list(self._active.values())

    def evaluate(
        self,
        btc_timestamp: Optional[datetime] = None,
        collection_runs: Optional[List[dict]] = None,
        active_market_count: int = 0,
        spreads: Optional[List[float]] = None,
        liquidity_values: Optional[List[float]] = None,
        avg_spread_baseline: Optional[float] = None,
        avg_liquidity_baseline: Optional[float] = None,
        collector_active: bool = True,
        collector_snapshot_active: bool = True,
        market_errors: Optional[List[dict]] = None,
        engine_health: Optional[str] = None,
    ) -> None:
        triggered = set()

        # Price stale
        if btc_timestamp and (self._utcnow() - self._ensure_aware(btc_timestamp)).total_seconds() > self.stale_threshold:
            self._trigger("price_stale", Severity.CRITICAL, "No new BTC price in >10s")
            triggered.add("price_stale")

        # Collection failed
        if collection_runs:
            latest = collection_runs[0]
            if latest.get("errors"):
                self._trigger("collection_failed", Severity.CRITICAL, f"Collection error: {latest['errors']}")
                triggered.add("collection_failed")

        # No active markets
        if active_market_count == 0:
            self._trigger("no_active_markets", Severity.CRITICAL, "Zero active markets from API")
            triggered.add("no_active_markets")

        # Spread spike
        if spreads and avg_spread_baseline and avg_spread_baseline > 0:
            max_spread = max(spreads)
            if max_spread > avg_spread_baseline * self.spread_multiplier:
                self._trigger("spread_spike", Severity.WARNING, f"Spread {max_spread:.4f} > {self.spread_multiplier}x avg")
                triggered.add("spread_spike")

        # Liquidity drop
        if liquidity_values and avg_liquidity_baseline and avg_liquidity_baseline > 0:
            min_liq = min(liquidity_values)
            if min_liq < avg_liquidity_baseline * self.liquidity_pct:
                self._trigger("liquidity_drop", Severity.WARNING, f"Liquidity {min_liq:.0f} < 50% of avg")
                triggered.add("liquidity_drop")

        # Collector stopped
        if not collector_active:
            self._trigger("collector_stopped", Severity.CRITICAL, "Price collector stopped")
            triggered.add("collector_stopped")
        if not collector_snapshot_active:
            self._trigger("collector_stopped_snapshot", Severity.CRITICAL, "Snapshot collector stopped")
            triggered.add("collector_stopped_snapshot")

        # Paper trader engine health
        if engine_health in ("stale", "error"):
            self._trigger(
                "engine_stale", Severity.CRITICAL,
                f"Paper trader engine {engine_health} (no tick in >30s)",
            )
            triggered.add("engine_stale")

        # Market collection errors
        if market_errors:
            self._trigger(
                "market_collection_error",
                Severity.WARNING,
                f"{len(market_errors)} market(s) failed: {market_errors[0]['error']}",
            )
            triggered.add("market_collection_error")

        # Auto-resolve anything not triggered this cycle
        for alert_type in list(self._active.keys()):
            if alert_type not in triggered:
                alert = self._active.pop(alert_type)
                alert.resolve()
                self.history.append(alert)

    @staticmethod
    def _utcnow() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _ensure_aware(dt: datetime) -> datetime:
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    def _trigger(self, alert_type: str, severity: Severity, message: str) -> None:
        if alert_type not in self._active:
            self._active[alert_type] = Alert(
                alert_type=alert_type, severity=severity, message=message
            )
