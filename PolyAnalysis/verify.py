"""Live verification script for PolyAnalysis data accuracy.

Run while the collector is active to spot-check stored data
against independent Polymarket API calls.

Usage:
    python -m PolyAnalysis.verify --db data/polyanalysis.db
"""

import argparse
import asyncio
import logging
import re
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

parent_dir = Path(__file__).parent.parent
sys.path.insert(0, str(parent_dir))

from PolyAnalysis.config import Config
from PolyAnalysis.collectors.polymarket import PolymarketCollector


class VerificationResult:
    """Tracks pass/fail for a verification run."""

    def __init__(self):
        self.checks = []

    def record(self, name: str, passed: bool, detail: str = ""):
        self.checks.append({"name": name, "passed": passed, "detail": detail})
        status = "PASS" if passed else "FAIL"
        msg = f"  [{status}] {name}"
        if detail:
            msg += f" — {detail}"
        if passed:
            logger.info(msg)
        else:
            logger.error(msg)

    def summary(self):
        total = len(self.checks)
        passed = sum(1 for c in self.checks if c["passed"])
        failed = total - passed
        logger.info(f"\n{'='*50}")
        logger.info(f"Verification: {passed}/{total} passed, {failed} failed")
        if failed:
            logger.error("FAILED checks:")
            for c in self.checks:
                if not c["passed"]:
                    logger.error(f"  - {c['name']}: {c['detail']}")
        return failed == 0


def get_latest_run(db_path: Path) -> dict:
    """Get most recent collection run from DB."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.execute(
        """SELECT id, started_at, completed_at, markets_collected, errors
           FROM collection_runs ORDER BY id DESC LIMIT 1"""
    )
    row = cursor.fetchone()
    conn.close()
    if row:
        return dict(row)
    return None


def get_run_snapshots(db_path: Path, run_id: int) -> list:
    """Get all snapshots for a collection run."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.execute(
        """SELECT market_id, yes_price, no_price, btc_price,
                  btc_price_source, strike_price, volume, liquidity
           FROM market_snapshots WHERE collection_run_id = ?""",
        (run_id,)
    )
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows


async def verify_snapshot_completeness(
    db_path: Path, run_id: int, result: VerificationResult
):
    """Check that we stored one snapshot per active market."""
    config = Config()
    collector = PolymarketCollector(config)

    live_markets = await collector.get_active_btc_15min_markets()
    snapshots = get_run_snapshots(db_path, run_id)

    live_ids = {m["id"] for m in live_markets}
    stored_ids = {s["market_id"] for s in snapshots}

    missing = live_ids - stored_ids
    extra = stored_ids - live_ids

    result.record(
        "Snapshot completeness",
        len(missing) == 0,
        f"{len(snapshots)} stored, {len(live_markets)} live"
        + (f", missing: {missing}" if missing else "")
        + (f", extra (expired?): {extra}" if extra else "")
    )


async def verify_market_prices(
    db_path: Path, run_id: int, result: VerificationResult
):
    """Spot-check market prices against live API."""
    config = Config()
    collector = PolymarketCollector(config)

    live_markets = await collector.get_active_btc_15min_markets()
    snapshots = get_run_snapshots(db_path, run_id)

    snapshot_map = {s["market_id"]: s for s in snapshots}

    for market in live_markets[:5]:  # Check up to 5
        market_id = market["id"]
        if market_id not in snapshot_map:
            continue

        stored = snapshot_map[market_id]
        live_snapshot = await collector.get_market_snapshot(market)

        # Yes price comparison (allow 0.10 tolerance — price can move)
        stored_yes = stored.get("yes_price") or 0
        live_yes = live_snapshot.get("yes_price") or 0
        delta = abs(stored_yes - live_yes)

        result.record(
            f"Price check {market_id[:8]}",
            delta <= 0.10,
            f"stored={stored_yes:.2f}, live={live_yes:.2f}, delta={delta:.3f}"
        )


def verify_event_start_times(db_path: Path, run_id: int, result: VerificationResult):
    """Verify event start timestamps are correctly parsed."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.execute(
        """SELECT s.market_id, s.strike_price, s.timestamp
           FROM market_snapshots s
           WHERE s.collection_run_id = ?""",
        (run_id,)
    )

    for row in cursor.fetchall():
        result.record(
            f"Strike derived {row['market_id'][:8]}",
            row["strike_price"] is not None,
            f"strike={row['strike_price']}"
        )

    conn.close()


def verify_collection_run(run: dict, result: VerificationResult):
    """Verify collection run metadata."""
    result.record(
        "Run completed",
        run["completed_at"] is not None,
        f"run_id={run['id']}"
    )
    result.record(
        "No errors",
        run["errors"] is None,
        f"errors={run['errors']}" if run["errors"] else ""
    )
    result.record(
        "Markets collected > 0",
        (run["markets_collected"] or 0) > 0,
        f"count={run['markets_collected']}"
    )


async def main():
    parser = argparse.ArgumentParser(description="Verify PolyAnalysis data accuracy")
    parser.add_argument("--db", default="data/polyanalysis.db", help="Database path")
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        logger.error(f"Database not found: {db_path}")
        return

    result = VerificationResult()
    logger.info(f"Verifying database: {db_path}")

    run = get_latest_run(db_path)
    if not run:
        logger.error("No collection runs found")
        return

    logger.info(f"Latest run: id={run['id']}, markets={run['markets_collected']}")

    # Run checks
    verify_collection_run(run, result)
    verify_event_start_times(db_path, run["id"], result)
    await verify_snapshot_completeness(db_path, run["id"], result)
    await verify_market_prices(db_path, run["id"], result)

    all_passed = result.summary()
    sys.exit(0 if all_passed else 1)


if __name__ == "__main__":
    asyncio.run(main())
