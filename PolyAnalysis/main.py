"""PolyAnalysis main entry point."""

import asyncio
import logging
import sys
from pathlib import Path

# Add parent directory to path
parent_dir = Path(__file__).parent.parent
sys.path.insert(0, str(parent_dir))

from PolyAnalysis.config import Config
from PolyAnalysis.storage.database import Database
from PolyAnalysis.collectors.polymarket import PolymarketCollector
from PolyAnalysis.collectors.price_collector import PriceCollector
from PolyAnalysis.scheduler import DataCollector

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


async def main():
    """Main entry point."""
    logger.info("Starting PolyAnalysis v1")

    # Load config
    config = Config()

    # Initialize database
    async with Database(config.db_path) as db:
        logger.info(f"Database initialized at {config.db_path}")

        # Initialize collectors
        polymarket_collector = PolymarketCollector(config)

        # Initialize price collector (Chainlink Data Streams)
        price_collector = PriceCollector(config)
        await price_collector.start()

        # Wait for initial price
        if not await price_collector.wait_for_price(timeout=10.0):
            logger.warning("No initial BTC price received - continuing with stale data")

        # Initialize scheduler
        collector = DataCollector(
            config, db, polymarket_collector, price_collector
        )

        # Run collection loop
        logger.info(f"Starting collection (interval: {config.collection_interval}s)")

        try:
            while True:
                try:
                    count, _ = await collector.collect_snapshot()
                    logger.info(f"Collected {count} markets")
                except Exception as e:
                    logger.error(f"Collection failed: {e}")

                await asyncio.sleep(config.collection_interval)
        finally:
            await price_collector.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Shutting down")
