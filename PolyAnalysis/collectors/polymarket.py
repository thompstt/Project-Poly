"""Polymarket data collector using Gamma API events endpoint."""

import asyncio
import json
import logging
import re
import time
from typing import Dict, List, Optional

import requests

from PolyAnalysis.config import Config, MarketDurationConfig

logger = logging.getLogger(__name__)


class PolymarketCollector:
    """Collects BTC market data via computed slug fetch."""

    def __init__(self, config: Config):
        self.config = config
        self._base_url = config.gamma_api_url

    @staticmethod
    def _compute_current_windows(duration_seconds: int = 900) -> List[int]:
        """Return Unix timestamps for current and next windows of given duration."""
        now = int(time.time())
        current = now - (now % duration_seconds)
        return [current, current + duration_seconds]

    @staticmethod
    def _build_slugs(template: str, timestamps: List[int]) -> List[str]:
        """Build event slugs from timestamps using given template."""
        return [template.format(ts=ts) for ts in timestamps]

    async def get_active_btc_markets(
        self, duration_config: MarketDurationConfig,
    ) -> List[Dict]:
        """Fetch active BTC markets for a specific duration.

        Args:
            duration_config: MarketDurationConfig with duration_seconds and slug_template.

        Returns:
            List of active market dicts, each tagged with market_duration.
        """
        windows = self._compute_current_windows(duration_config.duration_seconds)
        slugs = self._build_slugs(duration_config.slug_template, windows)
        label = f"{duration_config.duration_seconds // 60}m"

        all_markets = []
        for slug in slugs:
            url = f"{self._base_url}/events"
            try:
                resp = requests.get(url, params={"slug": slug}, timeout=10)
                resp.raise_for_status()
                events = resp.json()
            except requests.RequestException as e:
                logger.warning(f"Failed to fetch event {slug}: {e}")
                continue

            for event in events:
                for market in event.get("markets", []):
                    if market.get("active"):
                        market["slug"] = event.get("slug", slug)
                        market["market_duration"] = duration_config.duration_seconds
                        all_markets.append(market)

        logger.info(f"Found {len(all_markets)} active BTC {label} markets")
        return all_markets

    async def get_active_btc_15min_markets(self) -> List[Dict]:
        """Fetch active BTC 15-min markets (backward-compatible wrapper)."""
        return await self.get_active_btc_markets(self.config.market_15m)

    async def get_all_active_markets(self) -> List[Dict]:
        """Fetch active BTC markets for all enabled durations.

        Single Gamma API call with repeated slug params returns exactly
        the events we need (current + next window per duration).
        """
        duration_configs = self.config.get_enabled_duration_configs()
        slug_to_dc: dict[str, MarketDurationConfig] = {}
        for dc in duration_configs:
            windows = self._compute_current_windows(dc.duration_seconds)
            for slug in self._build_slugs(dc.slug_template, windows):
                slug_to_dc[slug] = dc

        all_markets = []
        try:
            resp = requests.get(
                f"{self._base_url}/events",
                params=[("slug", s) for s in slug_to_dc],
                timeout=10,
            )
            resp.raise_for_status()
            events = resp.json()

            for event in events:
                event_slug = event.get("slug", "")
                dc = slug_to_dc.get(event_slug)
                if dc is None:
                    continue
                for market in event.get("markets", []):
                    if market.get("active"):
                        market["slug"] = event_slug
                        market["market_duration"] = dc.duration_seconds
                        all_markets.append(market)

        except requests.RequestException as e:
            logger.warning(f"Slug-based market fetch failed: {e}")

        counts = {}
        for m in all_markets:
            dur = m.get("market_duration", 900)
            label = f"{dur // 60}m"
            counts[label] = counts.get(label, 0) + 1
        parts = [f"{c} {d}" for d, c in sorted(counts.items())]
        logger.info(f"Found {len(all_markets)} active BTC markets ({', '.join(parts)})")
        return all_markets

    async def get_market_snapshot(
        self, market: Dict, prefetched_books: Optional[dict] = None,
    ) -> Dict:
        """Build snapshot dict from an Up/Down market.

        Args:
            market: Market dict from Gamma API.
            prefetched_books: Optional dict mapping token_id -> parsed book.
                If provided, derives midpoint from books (no CLOB calls).
                If None, falls back to individual CLOB calls.

        Note: event_start_ts is parsed from the slug. The scheduler uses this
        to derive strike price from the BTC price at event start. If the app
        was not running at event start, it falls back to current BTC price.
        """
        market_id = market["id"]

        # Try CLOB midpoint first (real-time), fall back to Gamma
        yes_price = no_price = None
        price_source = "gamma"
        yes_token, no_token = self._parse_clob_token_ids(market)

        order_books = []
        if prefetched_books is not None and yes_token:
            # Use pre-fetched batch books — derive midpoint from book
            yes_book = prefetched_books.get(yes_token)
            no_book = prefetched_books.get(no_token) if no_token else None
            yes_mid = self._midpoint_from_book(yes_book)
            no_mid = self._midpoint_from_book(no_book)
            if yes_mid is not None and no_mid is not None:
                yes_price, no_price = yes_mid, no_mid
                price_source = "clob"
            elif yes_mid is not None:
                _, gamma_no = self._parse_outcome_prices(market)
                yes_price, no_price = yes_mid, gamma_no
                price_source = "clob"
            if yes_book is not None:
                order_books.append(yes_book)
            if no_book is not None:
                order_books.append(no_book)
        elif yes_token and no_token:
            # Fallback: individual CLOB calls (batch failed or not available)
            yes_mid, no_mid, yes_book, no_book = await asyncio.gather(
                asyncio.to_thread(self._fetch_clob_midpoint, yes_token),
                asyncio.to_thread(self._fetch_clob_midpoint, no_token),
                asyncio.to_thread(self.fetch_order_book, yes_token),
                asyncio.to_thread(self.fetch_order_book, no_token),
            )
            if yes_mid is not None and no_mid is not None:
                yes_price, no_price = yes_mid, no_mid
                price_source = "clob"
            # Collect successful book fetches
            if yes_book is not None:
                order_books.append(yes_book)
            if no_book is not None:
                order_books.append(no_book)

        if yes_price is None:
            yes_price, no_price = self._parse_outcome_prices(market)

        bid_price = market.get("bestBid")
        ask_price = market.get("bestAsk")
        spread = None
        if bid_price is not None and ask_price is not None:
            midpoint = (bid_price + ask_price) / 2
            if midpoint > 0:
                spread = ((ask_price - bid_price) / midpoint) * 100

        slug = market.get("slug", "")
        event_start_ts = self._parse_event_start_time(slug)

        volume = market.get("volume")
        liquidity = market.get("liquidity")
        if isinstance(volume, str):
            volume = float(volume) if volume else None
        if isinstance(liquidity, str):
            liquidity = float(liquidity) if liquidity else None

        return {
            "market_id": market_id,
            "condition_id": market.get("conditionId"),
            "yes_price": yes_price,
            "no_price": no_price,
            "bid_price": bid_price,
            "ask_price": ask_price,
            "spread": spread,
            "volume": volume,
            "liquidity": liquidity,
            "end_time": market.get("endDate"),
            "strike_price": None,
            "event_start_ts": event_start_ts,
            "market_duration": market.get("market_duration", 900),
            "status": "active" if market.get("active") else "closed",
            "yes_token_id": yes_token,
            "no_token_id": no_token,
            "price_source": price_source,
            "order_books": order_books,
        }

    def _parse_clob_token_ids(self, market: Dict) -> tuple:
        """Parse YES/NO CLOB token IDs from clobTokenIds JSON string."""
        try:
            raw = market.get("clobTokenIds", "[]")
            ids = json.loads(raw) if isinstance(raw, str) else raw
            if len(ids) >= 2:
                return str(ids[0]), str(ids[1])
        except (json.JSONDecodeError, ValueError, IndexError):
            pass
        return None, None

    def _fetch_clob_midpoint(self, token_id: str) -> Optional[float]:
        """Fetch midpoint price from CLOB API for a token."""
        try:
            resp = requests.get(
                f"{self.config.clob_api_url}/midpoint",
                params={"token_id": token_id},
                timeout=5,
            )
            resp.raise_for_status()
            data = resp.json()
            mid = data.get("mid")
            if mid is not None:
                return float(mid)
        except (requests.RequestException, ValueError, KeyError):
            pass
        return None

    @staticmethod
    def _parse_book_response(data: Dict, token_id: str, depth: int = 5) -> Optional[Dict]:
        """Parse a raw CLOB book response into sorted levels.

        Reusable by both single fetch_order_book() and batch fetch.

        Args:
            data: Raw JSON dict from CLOB /book or /books endpoint.
            token_id: Token ID to tag the result with.
            depth: Number of levels per side (default 5).

        Returns:
            Dict with hash, timestamp, token_id, and levels list, or None if data is empty.
        """
        if not data:
            return None

        # CLOB API returns bids ascending (worst first) and asks
        # descending (worst first).  Sort best-first before slicing
        # so level 0 = best bid (highest) / best ask (lowest).
        raw_bids = sorted(data.get("bids", []),
                          key=lambda b: float(b["price"]), reverse=True)
        raw_asks = sorted(data.get("asks", []),
                          key=lambda a: float(a["price"]))

        levels = []
        for i, bid in enumerate(raw_bids[:depth]):
            levels.append({
                "side": "bid",
                "level": i,
                "price": float(bid["price"]),
                "size": float(bid["size"]),
            })
        for i, ask in enumerate(raw_asks[:depth]):
            levels.append({
                "side": "ask",
                "level": i,
                "price": float(ask["price"]),
                "size": float(ask["size"]),
            })

        return {
            "hash": data.get("hash"),
            "timestamp": int(data.get("timestamp", 0)),
            "token_id": token_id,
            "levels": levels,
        }

    def fetch_order_book(self, token_id: str, depth: int = 5) -> Optional[Dict]:
        """Fetch top N levels of the order book from CLOB API.

        Args:
            token_id: CLOB token ID
            depth: Number of levels per side (default 5)

        Returns:
            Dict with hash, timestamp, token_id, and levels list, or None on failure.
        """
        try:
            resp = requests.get(
                f"{self.config.clob_api_url}/book",
                params={"token_id": token_id},
                timeout=5,
            )
            resp.raise_for_status()
            return self._parse_book_response(resp.json(), token_id, depth)
        except (requests.RequestException, ValueError, KeyError) as e:
            logger.debug(f"Order book fetch failed for {token_id}: {e}")
            return None

    def fetch_order_books_batch(self, token_ids: List[str]) -> dict:
        """Batch-fetch order books via POST /books.

        Args:
            token_ids: List of CLOB token IDs.

        Returns:
            Dict mapping token_id -> parsed book dict.
        """
        if not token_ids:
            return {}
        body = [{"token_id": tid} for tid in token_ids]
        resp = requests.post(
            f"{self.config.clob_api_url}/books",
            json=body,
            timeout=10,
        )
        resp.raise_for_status()
        result = {}
        for raw_book in resp.json():
            asset_id = raw_book.get("asset_id", "")
            parsed = self._parse_book_response(raw_book, asset_id)
            if parsed:
                result[asset_id] = parsed
        return result

    @staticmethod
    def _midpoint_from_book(book: Optional[Dict]) -> Optional[float]:
        """Derive midpoint from order book best bid/ask.

        Args:
            book: Parsed book dict with 'levels' list, or None.

        Returns:
            Midpoint float, or None if best bid/ask not available.
        """
        if not book:
            return None
        levels = book.get("levels", [])
        best_bid = next(
            (lvl["price"] for lvl in levels if lvl["side"] == "bid" and lvl["level"] == 0),
            None,
        )
        best_ask = next(
            (lvl["price"] for lvl in levels if lvl["side"] == "ask" and lvl["level"] == 0),
            None,
        )
        if best_bid is not None and best_ask is not None:
            return (best_bid + best_ask) / 2.0
        return None

    def _parse_outcome_prices(self, market: Dict) -> tuple:
        """Parse yes/no prices from outcomePrices JSON string."""
        try:
            prices_str = market.get("outcomePrices", "[]")
            if isinstance(prices_str, str):
                prices = json.loads(prices_str)
            else:
                prices = prices_str
            if len(prices) >= 2:
                return float(prices[0]), float(prices[1])
        except (json.JSONDecodeError, ValueError, IndexError):
            pass
        last = market.get("lastTradePrice")
        if last is not None:
            return float(last), 1.0 - float(last)
        return 0.5, 0.5

    def _parse_event_start_time(self, slug: str) -> Optional[int]:
        """Extract Unix timestamp from slug like btc-updown-15m-1738065600."""
        match = re.search(r'(\d+)$', slug)
        if match:
            return int(match.group(1))
        return None

    @staticmethod
    def parse_duration_from_slug(slug: str) -> int:
        """Derive market duration in seconds from slug pattern.

        'btc-updown-5m-...'  -> 300
        'btc-updown-15m-...' -> 900
        Defaults to 900 if pattern not recognized.
        """
        if "-5m-" in slug:
            return 300
        if "-15m-" in slug:
            return 900
        return 900

    def query_market_resolution(self, condition_id: str) -> Optional[str]:
        """Query CLOB API for market resolution outcome.

        Returns "YES", "NO", or None if not yet resolved or on error.
        Maps Polymarket's "Up"->"YES", "Down"->"NO".
        """
        _OUTCOME_MAP = {"Up": "YES", "Down": "NO"}
        try:
            resp = requests.get(
                f"{self.config.clob_api_url}/markets/{condition_id}",
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            tokens = data.get("tokens", [])
            for token in tokens:
                if token.get("winner"):
                    outcome = token.get("outcome", "")
                    return _OUTCOME_MAP.get(outcome, outcome)
            return None  # No winner yet
        except Exception as e:
            logger.warning(f"CLOB resolution query failed for {condition_id}: {e}")
            return None
