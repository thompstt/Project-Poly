"""Price collector using Chainlink Data Streams WebSocket."""

import logging
import time
from typing import Dict, Optional

from PolyAnalysis.collectors.chainlink_ds import ChainlinkDSClient
from PolyAnalysis.config import Config

logger = logging.getLogger(__name__)


class PriceCollector:
    """Collects BTC price data via Chainlink Data Streams.

    Single authoritative source — the Chainlink oracle price
    that Polymarket uses for BTC Up/Down market resolution.
    """

    def __init__(self, config: Config):
        self.client = ChainlinkDSClient(
            api_key=config.chainlink_ds_api_key,
            api_secret=config.chainlink_ds_api_secret,
            feed_id=config.chainlink_ds_feed_id,
            ws_url=config.chainlink_ds_ws_url,
        )

    async def start(self) -> None:
        """Start the Chainlink Data Streams WebSocket connection."""
        await self.client.start()
        logger.info("PriceCollector started (Chainlink Data Streams)")

    async def stop(self) -> None:
        """Stop the WebSocket connection."""
        await self.client.stop()
        logger.info("PriceCollector stopped")

    def get_btc_data(self) -> Dict:
        """Get current BTC price data for snapshot insertion."""
        if self.client.last_update is not None and not self.client.is_fresh(60):
            logger.warning(
                f"BTC price is stale (last update: {self.client.last_update})"
            )
        return {
            "btc_price": self.client.latest_price,
            "btc_price_source": "chainlink_ds",
            "btc_report_ts": self.client.latest_timestamp,
            "chainlink_received_at": self.client.last_update,
        }

    def is_fresh(self, max_age: float) -> bool:
        """Check if price data is within max_age seconds."""
        return self.client.is_fresh(max_age)

    def get_price_at(self, timestamp: int) -> Optional[float]:
        """Fetch CL oracle price at exact Unix timestamp for strike derivation."""
        return self.client.fetch_price_at(timestamp)

    async def wait_for_price(self, timeout: float = 10.0) -> bool:
        """Wait for first price update."""
        import asyncio
        start = asyncio.get_event_loop().time()
        while self.client.latest_price is None:
            if asyncio.get_event_loop().time() - start > timeout:
                return False
            await asyncio.sleep(0.1)
        return True
