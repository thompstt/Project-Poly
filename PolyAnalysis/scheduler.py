"""Data collection scheduler."""

import asyncio
import logging
import time as _time
from datetime import datetime
from typing import Optional

from PolyAnalysis.config import Config

logger = logging.getLogger(__name__)


class DataCollector:
    """Schedules and executes data collection."""

    def __init__(self, config: Config, db, polymarket_collector, price_collector):
        """Initialize collector.

        Args:
            config: Configuration object
            db: Database instance
            polymarket_collector: PolymarketCollector instance
            price_collector: PriceCollector instance
        """
        self.config = config
        self.db = db
        self.polymarket = polymarket_collector
        self.price_collector = price_collector
        self.interval = config.collection_interval
        self._last_source: Optional[str] = None
        self._consecutive_zero_runs = 0
        self._strike_cache: dict[str, float] = {}  # market_id -> locked strike

    async def collect_snapshot(self) -> tuple[int, list[dict]]:
        """Collect one snapshot for all active BTC markets (all enabled durations).

        Returns:
            Tuple of (count_collected, errors) where errors is a list of
            dicts with 'market_id' and 'error' keys.
        """
        run_id = await self.db.start_collection_run()
        loop_start = _time.time()
        timestamp = datetime.utcnow()

        try:
            markets = await self.polymarket.get_all_active_markets()
            btc_data = self.price_collector.get_btc_data()

            # Batch-fetch ALL order books (YES + NO) in a single CLOB call
            all_token_ids = []
            for market in markets:
                yes_token, no_token = self.polymarket._parse_clob_token_ids(market)
                if yes_token:
                    all_token_ids.append(yes_token)
                if no_token:
                    all_token_ids.append(no_token)

            books_by_token: dict = {}
            if all_token_ids:
                try:
                    books_by_token = await asyncio.to_thread(
                        self.polymarket.fetch_order_books_batch, all_token_ids,
                    )
                    logger.debug(f"Batch book fetch: {len(books_by_token)} books for {len(all_token_ids)} tokens")
                except Exception as e:
                    logger.warning(f"Batch book fetch failed, falling back to per-market: {e}")

            # Monitor: zero markets
            if not markets:
                self._consecutive_zero_runs += 1
                if self._consecutive_zero_runs >= 2:
                    logger.warning(
                        f"No active markets for {self._consecutive_zero_runs} "
                        f"consecutive runs — possible API issue"
                    )
                else:
                    logger.warning("No active BTC markets found")
                await self.db.complete_collection_run(run_id, 0)
                return 0, []
            self._consecutive_zero_runs = 0

            # Monitor: price source switch
            current_source = btc_data.get("btc_price_source", "unknown")
            if self._last_source and current_source != self._last_source:
                logger.warning(
                    f"BTC price source changed: {self._last_source} -> {current_source}"
                )
            self._last_source = current_source

            collected = 0
            errors = []

            for market in markets:
                try:
                    # Derive duration from slug or market data
                    slug = market.get("slug", market.get("eventSlug", ""))
                    market_duration = market.get(
                        "market_duration",
                        self.polymarket.parse_duration_from_slug(slug),
                    )

                    # Ensure market exists in database
                    await self.db.ensure_market_exists(
                        market["id"],
                        market.get("conditionId", ""),
                        market.get("question", "Unknown"),
                        market_duration=market_duration,
                    )

                    # Track market for resolution + counterfactual logging
                    event_start_ts_raw = self.polymarket._parse_event_start_time(slug)
                    if event_start_ts_raw:
                        await self.db.insert_market_outcome(
                            market_id=market["id"],
                            condition_id=market.get("conditionId", ""),
                            event_start_ts=event_start_ts_raw,
                            event_end_ts=event_start_ts_raw + market_duration,
                        )

                    snapshot = await self.polymarket.get_market_snapshot(
                        market,
                        prefetched_books=books_by_token or None,
                    )
                    clob_response_at = _time.time()

                    # Add BTC data
                    snapshot.update(btc_data)

                    # Add timestamp
                    snapshot["timestamp"] = timestamp

                    # Derive strike price: memory cache > DB > historical lookup
                    # Strike = BTC price AT event start. We must wait until
                    # event_start_ts has passed so the lookup returns the
                    # actual price at that moment, not a premature value.
                    market_id = snapshot.get("market_id")
                    strike = self._strike_cache.get(market_id) if market_id else None

                    if strike is None and market_id:
                        strike = await self.db.get_strike_for_market(market_id)

                    if strike is None:
                        event_start_ts = snapshot.get("event_start_ts")
                        if event_start_ts and btc_data.get("btc_price"):
                            event_start = datetime.utcfromtimestamp(event_start_ts)
                            now = datetime.utcnow()
                            if now >= event_start:
                                # Use CL REST API for exact strike — same source
                                # Polymarket uses for resolution
                                strike = self.price_collector.get_price_at(event_start_ts)
                                if strike is None:
                                    # Fallback to DB historical lookup
                                    strike = await self.db.get_btc_price_at(event_start)
                                if strike is None:
                                    logger.debug(
                                        f"No BTC price for market {market_id} "
                                        f"event start {event_start} — strike pending"
                                    )
                            else:
                                logger.debug(
                                    f"Market {market_id} event starts at {event_start} "
                                    f"(in {(event_start - now).total_seconds():.0f}s) — "
                                    f"deferring strike"
                                )

                    # Lock strike in memory once resolved
                    if strike is not None and market_id and market_id not in self._strike_cache:
                        self._strike_cache[market_id] = strike
                        # Update market_outcomes with locked strike
                        await self.db.update_market_outcome_strike(market_id, strike)

                    if strike is not None and btc_data.get("btc_price"):
                        snapshot["strike_price"] = strike
                        distance = btc_data["btc_price"] - strike
                        snapshot["distance_to_strike"] = distance
                        snapshot["distance_to_strike_pct"] = (distance / strike) * 100 if strike else 0

                    # Latency timestamps
                    snapshot["collection_loop_start"] = loop_start
                    snapshot["clob_response_at"] = clob_response_at
                    snapshot["collection_duration_ms"] = (_time.time() - loop_start) * 1000

                    # Insert to database
                    await self.db.insert_snapshot(snapshot, run_id)
                    collected += 1

                except Exception as e:
                    market_id = market.get("id", "unknown")
                    logger.error(f"Market {market_id} collection failed: {e}")
                    errors.append({"market_id": market_id, "error": str(e)})
                    continue

            await self.db.complete_collection_run(
                run_id, collected,
                errors="; ".join(e["error"] for e in errors) if errors else None,
            )
            logger.info(f"Collected {collected} markets" + (f" ({len(errors)} errors)" if errors else ""))
            return collected, errors

        except Exception as e:
            logger.error(f"Collection error: {e}")
            await self.db.complete_collection_run(run_id, 0, errors=str(e))
            raise
