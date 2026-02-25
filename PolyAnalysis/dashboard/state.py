"""Shared dashboard state, updated by background poller."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Hashable, List, Optional, TypeVar


PRESETS = {
    "Market": None,  # Special: derived from current market's event_start_ts
    "1H": timedelta(hours=1),
    "6H": timedelta(hours=6),
    "24H": timedelta(hours=24),
    "7D": timedelta(days=7),
}

_T = TypeVar("_T")


@dataclass
class TimeRange:
    start: datetime
    end: datetime
    preset: str = "Market"

    @classmethod
    def from_preset(cls, preset: str, market_start: Optional[datetime] = None) -> "TimeRange":
        end = datetime.now(timezone.utc)
        if preset == "Market" and market_start is not None:
            start = market_start
        elif preset == "Market":
            # Fallback: use 1H until a market is detected
            start = end - timedelta(hours=1)
        else:
            delta = PRESETS.get(preset, timedelta(hours=1))
            start = end - delta
        return cls(start=start, end=end, preset=preset)


@dataclass
class DashboardState:
    # Time range
    time_range: TimeRange = field(default_factory=lambda: TimeRange.from_preset("Market"))

    # BTC
    btc_price: Optional[float] = None
    btc_source: Optional[str] = None
    btc_timestamp: Optional[datetime] = None
    btc_history: List[dict] = field(default_factory=list)

    # Markets
    active_markets: List[dict] = field(default_factory=list)
    current_market_title: Optional[str] = None
    current_market_id: Optional[str] = None
    selected_duration: int = 900  # 900 = 15m, 300 = 5m

    # Snapshots
    snapshots: List[dict] = field(default_factory=list)

    # Collection runs
    collection_runs: List[dict] = field(default_factory=list)

    # Order book levels (latest market snapshot), keyed by direction token
    order_book_levels: dict[str, List[dict]] = field(
        default_factory=lambda: {"up": [], "down": []}
    )

    # Computed
    avg_spread: Optional[float] = None
    total_volume: Optional[float] = None
    total_liquidity: Optional[float] = None

    # Change detection — incremented only when polled data actually changes
    data_version: int = 0
    _last_snapshot_key: tuple = ()
    _cache: dict[str, tuple[Hashable, Any]] = field(default_factory=dict, repr=False)
    _snapshot_context: tuple[str, Optional[str]] = field(default_factory=tuple, repr=False)
    _snapshot_head_ts: Optional[str] = None
    _snapshot_head_id: Optional[int] = None
    _runs_context: tuple[str] = field(default_factory=tuple, repr=False)
    _runs_head_started_at: Optional[str] = None
    _runs_head_id: Optional[int] = None
    _market_title_cache: dict[str, str] = field(default_factory=dict, repr=False)

    def update_btc(self, price: float, source: str, timestamp: datetime) -> None:
        self.btc_price = price
        self.btc_source = source
        self.btc_timestamp = timestamp

    def set_time_range(self, preset: str) -> None:
        self.time_range = TimeRange.from_preset(preset)

    def cached(self, key: str, builder: Callable[[], _T]) -> _T:
        """Cache computed dashboard values per data_version."""
        return self.cached_on(key, self.data_version, builder)

    def cached_on(self, key: str, cache_key: Hashable, builder: Callable[[], _T]) -> _T:
        """Cache computed values by an explicit key (not always data_version)."""
        entry = self._cache.get(key)
        if entry and entry[0] == cache_key:
            return entry[1]  # type: ignore[return-value]
        value = builder()
        self._cache[key] = (cache_key, value)
        return value

    def snapshot_cache_key(self) -> tuple:
        """Stable cache key for computations derived from snapshot window contents."""
        if not self.snapshots:
            return (
                self.time_range.preset,
                self.current_market_id,
                0,
                None,
                None,
                None,
                None,
            )
        head = self.snapshots[0]
        tail = self.snapshots[-1]
        return (
            self.time_range.preset,
            self.current_market_id,
            len(self.snapshots),
            head.get("id"),
            head.get("timestamp"),
            tail.get("id"),
            tail.get("timestamp"),
        )


import aiosqlite
from pathlib import Path
import logging
from urllib.parse import quote

logger = logging.getLogger(__name__)

# Persistent read-only connections for dashboard polling (one per caller)
_poll_connections: dict[str, aiosqlite.Connection] = {}
_poll_db_path: Optional[Path] = None


SNAPSHOT_COLUMNS = (
    "id, timestamp, collection_run_id, market_id, condition_id, "
    "yes_price, no_price, bid_price, ask_price, spread, "
    "volume, liquidity, strike_price, btc_price, btc_price_source, btc_report_ts, "
    "event_start_ts, end_time, market_duration, yes_token_id, no_token_id, price_source"
)


async def _get_poll_conn(db_path: Path, name: str = "ui") -> aiosqlite.Connection:
    """Get or create a named persistent read-only polling connection.

    Each *name* gets its own aiosqlite connection (and background thread),
    enabling concurrent reads under WAL mode.
    Names: "ui", "engine_900", "engine_300".
    """
    global _poll_db_path
    resolved_path = db_path.resolve()
    conn = _poll_connections.get(name)
    if conn is not None and _poll_db_path == resolved_path:
        try:
            await conn.execute("SELECT 1")
            return conn
        except Exception:
            _poll_connections.pop(name, None)

    db_uri = f"file:{quote(str(resolved_path))}?mode=ro"
    conn = await aiosqlite.connect(db_uri, uri=True)
    await conn.execute("PRAGMA query_only = ON")
    await conn.execute("PRAGMA busy_timeout = 5000")
    conn.row_factory = aiosqlite.Row
    _poll_connections[name] = conn
    _poll_db_path = resolved_path
    return conn


async def poll_db(state: DashboardState, db_path: Path) -> None:
    """Fetch latest data from SQLite and update state."""
    try:
        db = await _get_poll_conn(db_path)

        # Latest BTC price
        cursor = await db.execute(
            "SELECT btc_price, btc_price_source, timestamp FROM market_snapshots "
            "ORDER BY timestamp DESC LIMIT 1"
        )
        row = await cursor.fetchone()
        if row and row["btc_price"]:
            ts = datetime.fromisoformat(row["timestamp"])
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            state.update_btc(
                price=row["btc_price"],
                source=row["btc_price_source"] or "unknown",
                timestamp=ts,
            )

        # Resolve "Market" preset: find the current active market.
        # With both 5m and 15m durations, up to 4 markets may be active
        # (current + next for each duration). The current market is the one
        # whose event_start_ts has passed but window hasn't ended.
        # We use event_start_ts from snapshots since markets.created_at is just
        # DB insertion time (unreliable during app restarts or late discovery).
        market_start = None
        now_ts = int(datetime.now(timezone.utc).timestamp())
        cursor = await db.execute(
            """SELECT mo.market_id, m.title, mo.event_start_ts,
                      m.market_duration
               FROM market_outcomes mo
               INNER JOIN markets m ON mo.market_id = m.market_id
               WHERE m.market_duration = ?
               ORDER BY mo.event_start_ts DESC
               LIMIT 4""",
            (state.selected_duration,),
        )
        market_rows = await cursor.fetchall()
        # Current market: has started (event_start_ts <= now) among recent markets
        # If multiple have started, pick the one with latest event_start_ts
        current_market = None
        for row in market_rows:
            if row["event_start_ts"] and row["event_start_ts"] <= now_ts:
                current_market = row
                break
        # Fallback: if no market has started yet, use the earlier one
        if current_market is None and market_rows:
            current_market = market_rows[-1] if len(market_rows) > 1 else market_rows[0]
        if current_market and current_market["title"]:
            state.current_market_title = current_market["title"]
            state.current_market_id = current_market["market_id"]
        if state.time_range.preset == "Market" and current_market and current_market["event_start_ts"]:
            # Use event_start_ts (Unix timestamp) as the market start time
            market_start = datetime.fromtimestamp(current_market["event_start_ts"], tz=timezone.utc)

        # Refresh the sliding time window so queries use current time
        state.time_range = TimeRange.from_preset(
            state.time_range.preset, market_start=market_start
        )

        # Build naive-UTC ISO string for SQL comparison (DB stores naive UTC)
        since = state.time_range.start.replace(tzinfo=None).isoformat(sep=" ")

        # Snapshots in time range (incremental when context unchanged).
        snapshot_context = (
            state.time_range.preset,
            state.current_market_id if state.time_range.preset == "Market" else None,
        )
        load_full_snapshots = snapshot_context != state._snapshot_context or not state.snapshots

        if load_full_snapshots:
            if state.time_range.preset == "Market" and state.current_market_id:
                cursor = await db.execute(
                    f"SELECT {SNAPSHOT_COLUMNS} FROM market_snapshots "
                    "WHERE timestamp >= ? AND market_id = ? "
                    "ORDER BY timestamp DESC, id DESC",
                    (since, state.current_market_id),
                )
            else:
                cursor = await db.execute(
                    f"SELECT {SNAPSHOT_COLUMNS} FROM market_snapshots "
                    "WHERE timestamp >= ? ORDER BY timestamp DESC, id DESC",
                    (since,),
                )
            state.snapshots = [dict(r) for r in await cursor.fetchall()]
        else:
            if state._snapshot_head_ts is not None and state._snapshot_head_id is not None:
                if state.time_range.preset == "Market" and state.current_market_id:
                    cursor = await db.execute(
                        f"SELECT {SNAPSHOT_COLUMNS} FROM market_snapshots "
                        "WHERE (timestamp > ? OR (timestamp = ? AND id > ?)) "
                        "AND market_id = ? "
                        "ORDER BY timestamp DESC, id DESC",
                        (
                            state._snapshot_head_ts,
                            state._snapshot_head_ts,
                            state._snapshot_head_id,
                            state.current_market_id,
                        ),
                    )
                else:
                    cursor = await db.execute(
                        f"SELECT {SNAPSHOT_COLUMNS} FROM market_snapshots "
                        "WHERE timestamp > ? OR (timestamp = ? AND id > ?) "
                        "ORDER BY timestamp DESC, id DESC",
                        (
                            state._snapshot_head_ts,
                            state._snapshot_head_ts,
                            state._snapshot_head_id,
                        ),
                    )
                new_rows = [dict(r) for r in await cursor.fetchall()]
                if new_rows:
                    state.snapshots = new_rows + state.snapshots

            # Sliding-window prune (string compare is safe for ISO timestamp format).
            if state.time_range.preset == "Market" and state.current_market_id:
                state.snapshots = [
                    s for s in state.snapshots
                    if s.get("timestamp")
                    and s["timestamp"] >= since
                    and s.get("market_id") == state.current_market_id
                ]
            else:
                state.snapshots = [
                    s for s in state.snapshots
                    if s.get("timestamp") and s["timestamp"] >= since
                ]

        state._snapshot_context = snapshot_context
        if state.snapshots:
            state._snapshot_head_ts = state.snapshots[0].get("timestamp")
            state._snapshot_head_id = state.snapshots[0].get("id")
        else:
            state._snapshot_head_ts = None
            state._snapshot_head_id = None

        # Active markets from in-memory snapshots + cached titles.
        active_ids = {s.get("market_id") for s in state.snapshots if s.get("market_id")}
        missing_titles = [mid for mid in active_ids if mid not in state._market_title_cache]
        if missing_titles:
            placeholders = ",".join("?" for _ in missing_titles)
            cursor = await db.execute(
                f"SELECT market_id, title FROM markets WHERE market_id IN ({placeholders})",
                tuple(missing_titles),
            )
            for row in await cursor.fetchall():
                state._market_title_cache[row["market_id"]] = row["title"] or row["market_id"]
        state.active_markets = sorted(
            [
                {"market_id": mid, "title": state._market_title_cache.get(mid, mid)}
                for mid in active_ids
            ],
            key=lambda x: x["title"],
        )

        # Top order book levels for the current market context.
        state.order_book_levels = {"up": [], "down": []}
        target_market_id = state.current_market_id
        if target_market_id is None and state.snapshots:
            target_market_id = state.snapshots[0].get("market_id")
        latest_snapshot = None
        if target_market_id is not None:
            for s in state.snapshots:
                if s.get("market_id") == target_market_id:
                    latest_snapshot = s
                    break
        if latest_snapshot is not None and latest_snapshot.get("id") is not None:
            latest_snapshot_id = latest_snapshot["id"]
            token_map = {
                "up": latest_snapshot.get("yes_token_id"),
                "down": latest_snapshot.get("no_token_id"),
            }
            for direction, token_id in token_map.items():
                if not token_id:
                    continue
                cursor = await db.execute(
                    "SELECT side, price, size FROM order_book_snapshots "
                    "WHERE snapshot_id = ? AND token_id = ? AND side = 'ask' "
                    "ORDER BY price ASC LIMIT 5",
                    (latest_snapshot_id, token_id),
                )
                asks = [dict(r) for r in await cursor.fetchall()]
                asks.reverse()  # Show cheapest 5 asks in descending order (e.g., 0.55 -> 0.51)
                cursor = await db.execute(
                    "SELECT side, price, size FROM order_book_snapshots "
                    "WHERE snapshot_id = ? AND token_id = ? AND side = 'bid' "
                    "ORDER BY price DESC LIMIT 5",
                    (latest_snapshot_id, token_id),
                )
                bids = [dict(r) for r in await cursor.fetchall()]
                combined = asks + bids
                state.order_book_levels[direction] = [
                    {
                        "side": str(r.get("side") or "").lower(),
                        "price": float(r.get("price") or 0.0),
                        "shares": float(r.get("size") or 0.0),
                        "total": float(r.get("price") or 0.0) * float(r.get("size") or 0.0),
                    }
                    for r in combined
                    if r.get("price") is not None and r.get("size") is not None
                ]

        # Collection runs (incremental when preset unchanged).
        runs_context = (state.time_range.preset,)
        load_full_runs = runs_context != state._runs_context or not state.collection_runs
        if load_full_runs:
            cursor = await db.execute(
                "SELECT * FROM collection_runs WHERE started_at >= ? "
                "ORDER BY started_at DESC, id DESC",
                (since,),
            )
            state.collection_runs = [dict(r) for r in await cursor.fetchall()]
        else:
            if state._runs_head_started_at is not None and state._runs_head_id is not None:
                cursor = await db.execute(
                    "SELECT * FROM collection_runs "
                    "WHERE started_at > ? OR (started_at = ? AND id > ?) "
                    "ORDER BY started_at DESC, id DESC",
                    (
                        state._runs_head_started_at,
                        state._runs_head_started_at,
                        state._runs_head_id,
                    ),
                )
                new_runs = [dict(r) for r in await cursor.fetchall()]
                if new_runs:
                    state.collection_runs = new_runs + state.collection_runs
            state.collection_runs = [
                r for r in state.collection_runs
                if r.get("started_at") and r["started_at"] >= since
            ]
        state._runs_context = runs_context
        if state.collection_runs:
            state._runs_head_started_at = state.collection_runs[0].get("started_at")
            state._runs_head_id = state.collection_runs[0].get("id")
        else:
            state._runs_head_started_at = None
            state._runs_head_id = None

        # Computed aggregates from latest snapshot batch
        if state.snapshots:
            latest_ts = state.snapshots[0].get("timestamp")
            latest_batch = [s for s in state.snapshots if s.get("timestamp") == latest_ts]
            spreads = [s["spread"] for s in latest_batch if s.get("spread") is not None]
            state.avg_spread = sum(spreads) / len(spreads) if spreads else None
            state.total_volume = sum(s.get("volume") or 0 for s in latest_batch)
            state.total_liquidity = sum(s.get("liquidity") or 0 for s in latest_batch)
        else:
            state.avg_spread = None
            state.total_volume = None
            state.total_liquidity = None

        # Change detection — only bump version when data actually changed
        new_key = (
            state.time_range.preset,
            state.current_market_id,
            len(state.snapshots),
            state._snapshot_head_ts,
            state._snapshot_head_id,
            len(state.collection_runs),
            state._runs_head_id,
            len(state.active_markets),
            len(state.order_book_levels.get("up", [])),
            state.order_book_levels.get("up", [{}])[0].get("side") if state.order_book_levels.get("up") else None,
            round(state.order_book_levels.get("up", [{}])[0].get("price", 0.0), 6) if state.order_book_levels.get("up") else None,
            round(state.order_book_levels.get("up", [{}])[0].get("shares", 0.0), 3) if state.order_book_levels.get("up") else None,
            len(state.order_book_levels.get("down", [])),
            state.order_book_levels.get("down", [{}])[0].get("side") if state.order_book_levels.get("down") else None,
            round(state.order_book_levels.get("down", [{}])[0].get("price", 0.0), 6) if state.order_book_levels.get("down") else None,
            round(state.order_book_levels.get("down", [{}])[0].get("shares", 0.0), 3) if state.order_book_levels.get("down") else None,
        )
        if new_key != state._last_snapshot_key:
            state._last_snapshot_key = new_key
            state.data_version += 1

    except Exception as e:
        logger.error(f"DB poll error: {e}")


async def poll_db_for_engine(state: DashboardState, db_path: Path, duration: int) -> None:
    """Lightweight DB poll for engine-only state (one per duration).

    Only loads current_market_id, snapshots, and bumps data_version.
    Skips BTC price, active_markets, collection_runs, order book (UI-only).
    """
    try:
        db = await _get_poll_conn(db_path, f"engine_{duration}")

        now_ts = int(datetime.now(timezone.utc).timestamp())

        # Find current market for this duration
        cursor = await db.execute(
            """SELECT mo.market_id, mo.event_start_ts
               FROM market_outcomes mo
               INNER JOIN markets m ON mo.market_id = m.market_id
               WHERE m.market_duration = ?
               ORDER BY mo.event_start_ts DESC
               LIMIT 4""",
            (duration,),
        )
        market_rows = await cursor.fetchall()

        current_market = None
        for row in market_rows:
            if row["event_start_ts"] and row["event_start_ts"] <= now_ts:
                current_market = row
                break
        if current_market is None and market_rows:
            current_market = market_rows[-1] if len(market_rows) > 1 else market_rows[0]

        if current_market:
            state.current_market_id = current_market["market_id"]
        else:
            return

        market_start = None
        if current_market and current_market["event_start_ts"]:
            market_start = datetime.fromtimestamp(current_market["event_start_ts"], tz=timezone.utc)

        since = (market_start or datetime.now(timezone.utc) - timedelta(hours=1)).replace(tzinfo=None).isoformat(sep=" ")

        # Snapshots (incremental when context unchanged)
        snapshot_context = ("Market", state.current_market_id)
        load_full = snapshot_context != state._snapshot_context or not state.snapshots

        if load_full:
            cursor = await db.execute(
                f"SELECT {SNAPSHOT_COLUMNS} FROM market_snapshots "
                "WHERE timestamp >= ? AND market_id = ? "
                "ORDER BY timestamp DESC, id DESC",
                (since, state.current_market_id),
            )
            state.snapshots = [dict(r) for r in await cursor.fetchall()]
        else:
            if state._snapshot_head_ts is not None and state._snapshot_head_id is not None:
                cursor = await db.execute(
                    f"SELECT {SNAPSHOT_COLUMNS} FROM market_snapshots "
                    "WHERE (timestamp > ? OR (timestamp = ? AND id > ?)) "
                    "AND market_id = ? "
                    "ORDER BY timestamp DESC, id DESC",
                    (
                        state._snapshot_head_ts,
                        state._snapshot_head_ts,
                        state._snapshot_head_id,
                        state.current_market_id,
                    ),
                )
                new_rows = [dict(r) for r in await cursor.fetchall()]
                if new_rows:
                    state.snapshots = new_rows + state.snapshots

            # Sliding-window prune
            state.snapshots = [
                s for s in state.snapshots
                if s.get("timestamp")
                and s["timestamp"] >= since
                and s.get("market_id") == state.current_market_id
            ]

        state._snapshot_context = snapshot_context
        if state.snapshots:
            state._snapshot_head_ts = state.snapshots[0].get("timestamp")
            state._snapshot_head_id = state.snapshots[0].get("id")
        else:
            state._snapshot_head_ts = None
            state._snapshot_head_id = None

        # Change detection
        new_key = (
            state.current_market_id,
            len(state.snapshots),
            state._snapshot_head_ts,
            state._snapshot_head_id,
        )
        if new_key != state._last_snapshot_key:
            state._last_snapshot_key = new_key
            state.data_version += 1

    except Exception as e:
        logger.error(f"Engine poll error (duration={duration}): {e}")
