"""Detect market resolution and determine outcomes.

Primary: Query CLOB API for ground truth (tokens[].winner).
Fallback: Compute from Chainlink BTC price vs strike.
"""

import asyncio
from datetime import datetime, timezone
from typing import Optional, Tuple
import logging

from PolyAnalysis.storage.database import Database

logger = logging.getLogger(__name__)


class MarketResolver:
    """Detects when markets resolve and determines the outcome.

    Primary resolution: CLOB API GET /markets/{condition_id} -> tokens[].winner
    Fallback resolution: BTC price vs strike price from market snapshots
    """

    def __init__(
        self,
        db: Database,
        grace_seconds: float = 60.0,
        retry_interval: float = 30.0,
        max_retries: int = 20,
    ):
        self._db = db
        self._resolved_markets: set[str] = set()
        self._clob_collector = None
        self._grace_seconds = grace_seconds
        self._retry_interval = retry_interval
        self._max_retries = max_retries
        self._clob_attempts: dict[str, int] = {}        # market_id → attempt count
        self._last_clob_attempt: dict[str, float] = {}  # market_id → timestamp

    def set_clob_collector(self, collector) -> None:
        """Set the CLOB collector for ground truth resolution queries."""
        self._clob_collector = collector

    async def check_resolution(
        self,
        market_id: str,
        condition_id: str,
        event_end_ts: int,
        strike_price: float = None,
    ) -> Tuple[bool, Optional[str], Optional[str]]:
        """Check if a market has resolved.

        Returns:
            (is_resolved, outcome, source) where:
            - outcome is "YES", "NO", or None
            - source is "clob_ground_truth", "chainlink_fallback", or None
        """
        if market_id in self._resolved_markets:
            return True, None, None  # Already processed

        now = datetime.now(timezone.utc).timestamp()

        # Market hasn't ended yet
        if now < event_end_ts:
            return False, None, None

        # Grace period: wait after end for resolution to settle
        if now < event_end_ts + self._grace_seconds:
            return False, None, None

        # Primary: CLOB API ground truth with retry tracking
        outcome = None
        source = None

        if self._clob_collector is not None:
            now = datetime.now(timezone.utc).timestamp()
            attempts = self._clob_attempts.get(market_id, 0)
            last_attempt = self._last_clob_attempt.get(market_id, 0)

            # Rate-limit CLOB queries
            if now - last_attempt >= self._retry_interval or attempts == 0:
                outcome = await asyncio.to_thread(
                    self._clob_collector.query_market_resolution, condition_id
                )
                self._clob_attempts[market_id] = attempts + 1
                self._last_clob_attempt[market_id] = now

                if outcome is not None:
                    source = "clob_ground_truth"
                    logger.info(
                        f"Market {market_id} resolved via CLOB: {outcome} "
                        f"(attempt {attempts + 1})"
                    )
                elif attempts + 1 >= self._max_retries:
                    logger.warning(
                        f"CLOB exhausted {self._max_retries} retries for "
                        f"{market_id}, falling back to Chainlink"
                    )
                    # Fall through to Chainlink below
                else:
                    # Still retrying — don't fall back yet
                    return False, None, None
            else:
                # Not enough time since last attempt
                return False, None, None

        # Fallback: Chainlink BTC price vs strike
        if outcome is None and strike_price is not None:
            final_price = await self._get_final_btc_price(market_id, event_end_ts)
            if final_price is not None:
                outcome = "YES" if final_price > strike_price else "NO"
                source = "chainlink_fallback"
                logger.info(
                    f"Market {market_id} resolved via Chainlink fallback: {outcome} "
                    f"(BTC ${final_price:.2f} vs strike ${strike_price:.2f})"
                )

        if outcome is None:
            return False, None, None

        self._resolved_markets.add(market_id)

        logger.info(
            f"Market {market_id} resolved: {outcome} (source={source})"
        )

        return True, outcome, source

    async def get_chainlink_resolution(
        self,
        market_id: str,
        event_end_ts: int,
        strike_price: float,
    ) -> Tuple[Optional[float], Optional[str]]:
        """Get what the Chainlink fallback would resolve to (for mismatch tracking).

        Returns:
            (final_price, would_resolve) -- the BTC price and computed outcome
        """
        final_price = await self._get_final_btc_price(market_id, event_end_ts)
        if final_price is None:
            return None, None
        would_resolve = "YES" if final_price > strike_price else "NO"
        return final_price, would_resolve

    async def _get_final_btc_price(
        self,
        market_id: str,
        event_end_ts: int,
    ) -> Optional[float]:
        """Get the BTC price at market resolution."""
        cursor = await self._db.db.execute(
            """SELECT btc_price
               FROM market_snapshots
               WHERE market_id = ?
                 AND timestamp <= datetime(?, 'unixepoch', '+30 seconds')
                 AND btc_price IS NOT NULL
               ORDER BY timestamp DESC
               LIMIT 1""",
            (market_id, event_end_ts),
        )
        row = await cursor.fetchone()
        if row:
            return row[0]
        return None
