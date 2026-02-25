"""Manages the collection pipeline lifecycle for the dashboard."""
import asyncio
import logging
import os
import signal
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from PolyAnalysis.config import Config
from PolyAnalysis.storage.database import Database
from PolyAnalysis.collectors.polymarket import PolymarketCollector
from PolyAnalysis.collectors.price_collector import PriceCollector
from PolyAnalysis.scheduler import DataCollector

logger = logging.getLogger(__name__)


class PipelineManager:
    """Starts, monitors, and stops the data collection pipeline."""

    def __init__(self, config: Optional[Config] = None, lockfile_path: Optional[Path] = None):
        self.config = config or Config()
        self.lockfile_path = lockfile_path or Path("data/pipeline.lock")
        self._db: Optional[Database] = None
        self._price_collector: Optional[PriceCollector] = None
        self._polymarket: Optional[PolymarketCollector] = None
        self._data_collector: Optional[DataCollector] = None
        self._collection_task: Optional[asyncio.Task] = None
        self._is_running = False
        self._mode = "stopped"  # "stopped", "managed", "external"
        self._collector_active = False
        self._snapshot_active = False
        self._last_collection: Optional[datetime] = None
        self._last_error: Optional[str] = None
        self._recent_errors: list[dict] = []
        self._max_error_history: int = 50
        self._consecutive_clean_runs: int = 0
        self._consecutive_error_runs: int = 0

    @property
    def is_running(self) -> bool:
        return self._is_running

    @property
    def collector_active(self) -> bool:
        return self._collector_active

    @property
    def snapshot_active(self) -> bool:
        return self._snapshot_active

    @property
    def pipeline_health(self) -> str:
        """Returns 'healthy', 'degraded', 'error', or 'stopped'."""
        if not self._is_running:
            return "stopped"
        if self._consecutive_error_runs >= 3:
            return "error"
        if self._last_error or self._consecutive_error_runs > 0:
            return "degraded"
        return "healthy"

    def status(self) -> dict:
        return {
            "pipeline_running": self._is_running,
            "mode": self._mode,
            "price_collector": {
                "active": self._collector_active,
                "source": self._get_price_source(),
                "staleness": self._get_staleness(),
            },
            "snapshot": {
                "active": self._snapshot_active,
                "last_collection": self._last_collection,
                "last_error": self._last_error,
            },
        }

    def record_collection_result(self, count: int, errors: list[dict]) -> None:
        """Record outcome of a collection cycle for health tracking."""
        self._last_collection = datetime.now()
        if errors:
            self._consecutive_error_runs += 1
            self._consecutive_clean_runs = 0
            for e in errors:
                e.setdefault("timestamp", datetime.now(timezone.utc))
                self._recent_errors.append(e)
            self._recent_errors = self._recent_errors[-self._max_error_history:]
            self._last_error = errors[-1]["error"]
        else:
            self._consecutive_clean_runs += 1
            self._consecutive_error_runs = 0
            self._last_error = None

    def record_fatal_error(self, error: str) -> None:
        """Record a fatal collection error (entire cycle failed)."""
        self._consecutive_error_runs += 1
        self._consecutive_clean_runs = 0
        self._last_error = error
        self._recent_errors.append({
            "market_id": "ALL",
            "error": error,
            "timestamp": datetime.now(timezone.utc),
        })
        self._recent_errors = self._recent_errors[-self._max_error_history:]

    def _is_lock_stale(self) -> bool:
        """Check if lockfile refers to a dead process."""
        if not self.lockfile_path.exists():
            return False
        try:
            pid = int(self.lockfile_path.read_text().strip())
            os.kill(pid, 0)  # signal 0 = check if alive
            return False
        except (ValueError, ProcessLookupError, PermissionError):
            return True

    async def start(self) -> None:
        if self._is_running:
            return

        # Check for external pipeline
        if self.lockfile_path.exists():
            if self._is_lock_stale():
                logger.warning("Stale lockfile detected (process dead) — removing")
                self.lockfile_path.unlink(missing_ok=True)
            else:
                logger.info("External pipeline detected via lockfile")
                self._mode = "external"
                self._is_running = True
                self._collector_active = True
                self._snapshot_active = True
                return

        # Start managed pipeline
        self._db = Database(self.config.db_path)
        await self._db.__aenter__()

        self._polymarket = PolymarketCollector(self.config)
        self._price_collector = PriceCollector(self.config)
        await self._price_collector.start()
        self._collector_active = True

        self._data_collector = DataCollector(
            self.config, self._db, self._polymarket, self._price_collector
        )

        self._collection_task = asyncio.create_task(self._collection_loop())
        self._snapshot_active = True
        self._is_running = True
        self._mode = "managed"

        # Write lockfile with PID for stale lock detection
        self.lockfile_path.parent.mkdir(parents=True, exist_ok=True)
        self.lockfile_path.write_text(str(os.getpid()))
        logger.info("Pipeline started in managed mode")

    async def stop(self) -> None:
        if not self._is_running:
            return

        if self._mode == "external":
            self._is_running = False
            self._mode = "stopped"
            self._collector_active = False
            self._snapshot_active = False
            return

        # Stop collection loop
        if self._collection_task and not self._collection_task.done():
            self._collection_task.cancel()
            try:
                await asyncio.wait_for(self._collection_task, timeout=3.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
        self._snapshot_active = False

        # Stop price collector
        if self._price_collector:
            try:
                await asyncio.wait_for(self._price_collector.stop(), timeout=3.0)
            except asyncio.TimeoutError:
                logger.warning("Price collector stop timed out")
        self._collector_active = False

        # Close database
        if self._db:
            try:
                await asyncio.wait_for(
                    self._db.__aexit__(None, None, None), timeout=2.0
                )
            except asyncio.TimeoutError:
                logger.warning("Database close timed out")

        # Remove lockfile
        if self.lockfile_path.exists() and self._mode == "managed":
            self.lockfile_path.unlink()

        self._is_running = False
        self._mode = "stopped"
        logger.info("Pipeline stopped")

    async def _collection_loop(self) -> None:
        while True:
            try:
                count, errors = await self._data_collector.collect_snapshot()
                self.record_collection_result(count, errors)
                logger.info(f"Collected {count} market snapshots")
            except Exception as e:
                self.record_fatal_error(str(e))
                logger.error(f"Collection error: {e}")
            await asyncio.sleep(self.config.collection_interval)

    def _get_price_source(self) -> Optional[str]:
        if self._price_collector and self._price_collector.client.latest_price is not None:
            return "chainlink_ds"
        return None

    def _get_staleness(self) -> Optional[float]:
        if self._price_collector and self._price_collector.client.last_update:
            return time.time() - self._price_collector.client.last_update
        return None
