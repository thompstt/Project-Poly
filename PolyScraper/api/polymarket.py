"""Polymarket API client."""

from __future__ import annotations

import logging
from typing import Callable, Dict, List, Optional

from .client import APIClient
from .models import Activity, ClosedPosition, LeaderboardEntry, Market, Position
from config import (
    ACTIVITY_ENDPOINT,
    CLOSED_POSITIONS_ENDPOINT,
    DATA_API_BASE_URL,
    GAMMA_API_BASE_URL,
    LEADERBOARD_ENDPOINT,
    MARKETS_ENDPOINT,
    MAX_ACTIVITY_PER_REQUEST,
    MAX_CLOSED_POSITIONS_PER_REQUEST,
    MAX_LEADERBOARD_PER_REQUEST,
    MAX_POSITIONS_PER_REQUEST,
    POSITIONS_ENDPOINT,
    Category,
    OrderBy,
    TimePeriod,
)

logger = logging.getLogger(__name__)


class PolymarketAPI:
    """High-level client for Polymarket API endpoints."""

    def __init__(self):
        self.data_client = APIClient(DATA_API_BASE_URL)
        self.gamma_client = APIClient(GAMMA_API_BASE_URL)

    def get_leaderboard(
        self,
        category: Category = Category.OVERALL,
        time_period: TimePeriod = TimePeriod.WEEK,
        order_by: OrderBy = OrderBy.PNL,
        limit: int = MAX_LEADERBOARD_PER_REQUEST,
        offset: int = 0,
    ) -> list[LeaderboardEntry]:
        """Fetch leaderboard data.

        Args:
            category: Market category filter
            time_period: Time period filter
            order_by: Sort by PNL or Volume
            limit: Number of results (max 50)
            offset: Pagination offset

        Returns:
            List of LeaderboardEntry objects
        """
        limit = min(limit, MAX_LEADERBOARD_PER_REQUEST)

        params = {
            "category": category.value,
            "timePeriod": time_period.value,
            "orderBy": order_by.value,
            "limit": limit,
            "offset": offset,
        }

        logger.info(f"Fetching leaderboard: {params}")
        data = self.data_client.get(LEADERBOARD_ENDPOINT, params=params)

        if not isinstance(data, list):
            logger.warning(f"Unexpected leaderboard response type: {type(data)}")
            return []

        entries = []
        for item in data:
            try:
                entry = LeaderboardEntry.model_validate(item)
                entries.append(entry)
            except Exception as e:
                logger.warning(f"Failed to parse leaderboard entry: {e}")
                continue

        logger.info(f"Fetched {len(entries)} leaderboard entries")
        return entries

    def get_leaderboard_paginated(
        self,
        category: Category = Category.OVERALL,
        time_period: TimePeriod = TimePeriod.WEEK,
        order_by: OrderBy = OrderBy.PNL,
        total_limit: int = 100,
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> List[LeaderboardEntry]:
        """Fetch leaderboard with pagination to get more than 50 results.

        Args:
            category: Market category filter
            time_period: Time period filter
            order_by: Sort by PNL or Volume
            total_limit: Total number of results desired
            progress_callback: Optional callback(fetched, total) for progress updates

        Returns:
            List of LeaderboardEntry objects
        """
        all_entries: List[LeaderboardEntry] = []
        offset = 0

        while len(all_entries) < total_limit:
            remaining = total_limit - len(all_entries)
            limit = min(remaining, MAX_LEADERBOARD_PER_REQUEST)

            entries = self.get_leaderboard(
                category=category,
                time_period=time_period,
                order_by=order_by,
                limit=limit,
                offset=offset,
            )

            if not entries:
                break

            all_entries.extend(entries)
            offset += len(entries)

            # Report progress
            if progress_callback:
                progress_callback(len(all_entries), total_limit)

            if len(entries) < limit:
                break

        return all_entries[:total_limit]

    def get_markets(
        self,
        limit: int = 100,
        offset: int = 0,
        closed: Optional[bool] = None,
        active: Optional[bool] = None,
    ) -> list[Market]:
        """Fetch available markets.

        Args:
            limit: Number of results
            offset: Pagination offset
            closed: Filter by closed status
            active: Filter by active status

        Returns:
            List of Market objects
        """
        params: dict = {
            "limit": limit,
            "offset": offset,
        }

        if closed is not None:
            params["closed"] = closed
        if active is not None:
            params["active"] = active

        logger.info(f"Fetching markets: {params}")
        data = self.gamma_client.get(MARKETS_ENDPOINT, params=params)

        if not isinstance(data, list):
            logger.warning(f"Unexpected markets response type: {type(data)}")
            return []

        markets = []
        for item in data:
            try:
                market = Market.model_validate(item)
                markets.append(market)
            except Exception as e:
                logger.warning(f"Failed to parse market: {e}")
                continue

        logger.info(f"Fetched {len(markets)} markets")
        return markets

    def get_user_positions(
        self,
        user_address: str,
        limit: int = MAX_POSITIONS_PER_REQUEST,
        offset: int = 0,
        sort_by: str = "CASHPNL",
        sort_direction: str = "DESC",
    ) -> list[Position]:
        """Fetch user's positions.

        Args:
            user_address: User's proxy wallet address (0x-prefixed)
            limit: Number of results
            offset: Pagination offset
            sort_by: Sort field (CURRENT, INITIAL, TOKENS, CASHPNL, etc.)
            sort_direction: ASC or DESC

        Returns:
            List of Position objects
        """
        params = {
            "user": user_address,
            "limit": min(limit, MAX_POSITIONS_PER_REQUEST),
            "offset": offset,
            "sortBy": sort_by,
            "sortDirection": sort_direction,
            "sizeThreshold": 0,  # Include all positions
        }

        logger.info(f"Fetching positions for {user_address[:10]}...")
        data = self.data_client.get(POSITIONS_ENDPOINT, params=params)

        if not isinstance(data, list):
            logger.warning(f"Unexpected positions response type: {type(data)}")
            return []

        positions = []
        for item in data:
            try:
                position = Position.model_validate(item)
                positions.append(position)
            except Exception as e:
                logger.warning(f"Failed to parse position: {e}")
                continue

        logger.info(f"Fetched {len(positions)} positions")
        return positions

    def get_user_positions_paginated(
        self,
        user_address: str,
        total_limit: int = 5000,
        sort_by: str = "CASHPNL",
        sort_direction: str = "DESC",
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> List[Position]:
        """Fetch ALL user positions with pagination.

        Args:
            user_address: User's proxy wallet address (0x-prefixed)
            total_limit: Maximum total positions to fetch (default 5000)
            sort_by: Sort field (CURRENT, INITIAL, TOKENS, CASHPNL, etc.)
            sort_direction: ASC or DESC
            progress_callback: Optional callback(fetched, total_estimate) for progress

        Returns:
            List of Position objects
        """
        all_positions: List[Position] = []
        offset = 0

        logger.info(f"Fetching all positions for {user_address[:10]}... (up to {total_limit})")

        while len(all_positions) < total_limit:
            positions = self.get_user_positions(
                user_address=user_address,
                limit=MAX_POSITIONS_PER_REQUEST,
                offset=offset,
                sort_by=sort_by,
                sort_direction=sort_direction,
            )

            if not positions:
                break

            all_positions.extend(positions)
            offset += len(positions)

            # Report progress
            if progress_callback:
                progress_callback(len(all_positions), total_limit)

            # If we got fewer than requested, we've reached the end
            if len(positions) < MAX_POSITIONS_PER_REQUEST:
                break

        logger.info(f"Fetched total of {len(all_positions)} positions")
        return all_positions[:total_limit]

    def get_closed_positions(
        self,
        user_address: str,
        limit: int = MAX_CLOSED_POSITIONS_PER_REQUEST,
        offset: int = 0,
        sort_by: str = "REALIZEDPNL",
        sort_direction: str = "DESC",
    ) -> list[ClosedPosition]:
        """Fetch user's closed positions.

        Args:
            user_address: User's proxy wallet address (0x-prefixed)
            limit: Number of results (max 50)
            offset: Pagination offset
            sort_by: Sort field (REALIZEDPNL, TITLE, PRICE, AVGPRICE, TIMESTAMP)
            sort_direction: ASC or DESC

        Returns:
            List of ClosedPosition objects
        """
        params = {
            "user": user_address,
            "limit": min(limit, MAX_CLOSED_POSITIONS_PER_REQUEST),
            "offset": offset,
            "sortBy": sort_by,
            "sortDirection": sort_direction,
        }

        logger.info(f"Fetching closed positions for {user_address[:10]}...")
        data = self.data_client.get(CLOSED_POSITIONS_ENDPOINT, params=params)

        if not isinstance(data, list):
            logger.warning(f"Unexpected closed positions response type: {type(data)}")
            return []

        positions = []
        for item in data:
            try:
                position = ClosedPosition.model_validate(item)
                positions.append(position)
            except Exception as e:
                logger.warning(f"Failed to parse closed position: {e}")
                continue

        logger.info(f"Fetched {len(positions)} closed positions")
        return positions

    def get_closed_positions_paginated(
        self,
        user_address: str,
        total_limit: int = 5000,
        sort_by: str = "REALIZEDPNL",
        sort_direction: str = "DESC",
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> List[ClosedPosition]:
        """Fetch ALL user closed positions with pagination.

        Args:
            user_address: User's proxy wallet address (0x-prefixed)
            total_limit: Maximum total positions to fetch (default 5000)
            sort_by: Sort field (REALIZEDPNL, TITLE, PRICE, AVGPRICE, TIMESTAMP)
            sort_direction: ASC or DESC
            progress_callback: Optional callback(fetched, total_estimate) for progress

        Returns:
            List of ClosedPosition objects
        """
        all_positions: List[ClosedPosition] = []
        offset = 0

        logger.info(f"Fetching all closed positions for {user_address[:10]}... (up to {total_limit})")

        while len(all_positions) < total_limit:
            positions = self.get_closed_positions(
                user_address=user_address,
                limit=MAX_CLOSED_POSITIONS_PER_REQUEST,
                offset=offset,
                sort_by=sort_by,
                sort_direction=sort_direction,
            )

            if not positions:
                break

            all_positions.extend(positions)
            offset += len(positions)

            # Report progress
            if progress_callback:
                progress_callback(len(all_positions), total_limit)

            # If we got fewer than requested, we've reached the end
            if len(positions) < MAX_CLOSED_POSITIONS_PER_REQUEST:
                break

        logger.info(f"Fetched total of {len(all_positions)} closed positions")
        return all_positions[:total_limit]

    def get_user_activity(
        self,
        user_address: str,
        limit: int = MAX_ACTIVITY_PER_REQUEST,
        offset: int = 0,
        activity_type: Optional[str] = None,
    ) -> list[Activity]:
        """Fetch user's trading activity.

        Args:
            user_address: User's proxy wallet address (0x-prefixed)
            limit: Number of results
            offset: Pagination offset
            activity_type: Filter by type (TRADE, SPLIT, MERGE, etc.)

        Returns:
            List of Activity objects
        """
        params: dict = {
            "user": user_address,
            "limit": min(limit, MAX_ACTIVITY_PER_REQUEST),
            "offset": offset,
            "sortBy": "TIMESTAMP",
            "sortDirection": "DESC",
        }

        if activity_type:
            params["type"] = activity_type

        logger.info(f"Fetching activity for {user_address[:10]}...")
        data = self.data_client.get(ACTIVITY_ENDPOINT, params=params)

        if not isinstance(data, list):
            logger.warning(f"Unexpected activity response type: {type(data)}")
            return []

        activities = []
        for item in data:
            try:
                activity = Activity.model_validate(item)
                activities.append(activity)
            except Exception as e:
                logger.warning(f"Failed to parse activity: {e}")
                continue

        logger.info(f"Fetched {len(activities)} activities")
        return activities

    def compute_user_stats(self, user_address: str) -> Dict:
        """Compute user statistics from their positions.

        Fetches user positions and calculates:
        - trade_count: Number of positions
        - win_ratio: Percentage of profitable positions (cash_pnl >= 0)
        - market_condition_ids: List of markets user has positions in

        Args:
            user_address: User's proxy wallet address

        Returns:
            Dictionary with trade_count, win_ratio, and market_condition_ids
        """
        positions = self.get_user_positions(user_address, limit=500)

        trade_count = len(positions)

        if trade_count > 0:
            # Count positions with non-negative PnL as wins (including break-even)
            profitable = sum(1 for p in positions if p.cash_pnl >= 0)
            win_ratio = (profitable / trade_count) * 100
            market_condition_ids = list(set(p.condition_id for p in positions))
        else:
            win_ratio = 0.0
            market_condition_ids = []

        logger.info(
            f"Computed stats for {user_address[:10]}...: "
            f"trades={trade_count}, win_ratio={win_ratio:.1f}%, markets={len(market_condition_ids)}"
        )

        return {
            "trade_count": trade_count,
            "win_ratio": win_ratio,
            "market_condition_ids": market_condition_ids,
        }

    def close(self) -> None:
        """Close all client connections."""
        self.data_client.close()
        self.gamma_client.close()

    def __enter__(self) -> "PolymarketAPI":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
