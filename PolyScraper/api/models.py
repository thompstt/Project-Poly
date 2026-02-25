"""Pydantic data models for Polymarket API responses."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class LeaderboardEntry(BaseModel):
    """A single entry from the leaderboard API."""

    model_config = ConfigDict(populate_by_name=True)

    rank: str
    proxy_wallet: str = Field(alias="proxyWallet")
    username: str = Field(alias="userName")
    volume: float = Field(alias="vol")
    pnl: float
    profile_image: Optional[str] = Field(default=None, alias="profileImage")
    x_username: Optional[str] = Field(default=None, alias="xUsername")
    verified_badge: bool = Field(default=False, alias="verifiedBadge")

    # Computed fields (populated by compute_user_stats)
    trade_count: Optional[int] = None
    win_ratio: Optional[float] = None
    market_condition_ids: Optional[List[str]] = None
    stats_loaded: bool = False

    @property
    def rank_int(self) -> int:
        """Return rank as integer for sorting."""
        return int(self.rank)


class Position(BaseModel):
    """A user's position from the positions API."""

    model_config = ConfigDict(populate_by_name=True)

    condition_id: str = Field(alias="conditionId")
    market_slug: Optional[str] = Field(default=None, alias="marketSlug")
    title: Optional[str] = None
    outcome: Optional[str] = None
    outcome_index: int = Field(default=0, alias="outcomeIndex")
    size: float = Field(default=0)
    current_value: float = Field(default=0, alias="currentValue")
    initial_value: float = Field(default=0, alias="initialValue")
    cash_pnl: float = Field(default=0, alias="cashPnl")
    percent_pnl: float = Field(default=0, alias="percentPnl")
    avg_price: float = Field(default=0, alias="avgPrice")
    cur_price: float = Field(default=0, alias="curPrice")
    redeemable: bool = Field(default=False)
    mergeable: bool = Field(default=False)
    resolved: bool = Field(default=False)

    @property
    def roi_percentage(self) -> float:
        """Return ROI as percentage."""
        return self.percent_pnl * 100 if self.percent_pnl else 0


class ClosedPosition(BaseModel):
    """A user's closed position from the closed-positions API."""

    model_config = ConfigDict(populate_by_name=True)

    proxy_wallet: str = Field(alias="proxyWallet")
    asset: Optional[str] = None
    condition_id: str = Field(alias="conditionId")
    avg_price: float = Field(default=0, alias="avgPrice")
    total_bought: float = Field(default=0, alias="totalBought")
    realized_pnl: float = Field(default=0, alias="realizedPnl")
    cur_price: float = Field(default=0, alias="curPrice")
    timestamp: Optional[int] = None  # Unix timestamp of closure
    title: Optional[str] = None
    slug: Optional[str] = None
    icon: Optional[str] = None
    event_slug: Optional[str] = Field(default=None, alias="eventSlug")
    outcome: Optional[str] = None
    outcome_index: int = Field(default=0, alias="outcomeIndex")
    opposite_outcome: Optional[str] = Field(default=None, alias="oppositeOutcome")
    opposite_asset: Optional[str] = Field(default=None, alias="oppositeAsset")
    end_date: Optional[str] = Field(default=None, alias="endDate")

    @property
    def timestamp_datetime(self) -> Optional[datetime]:
        """Return timestamp as datetime object."""
        if self.timestamp:
            return datetime.fromtimestamp(self.timestamp)
        return None

    @property
    def percent_pnl(self) -> float:
        """Calculate percent PNL from realized PNL and total bought."""
        if self.total_bought and self.total_bought > 0:
            return self.realized_pnl / self.total_bought
        return 0.0


class Activity(BaseModel):
    """A single trade/activity from the activity API."""

    model_config = ConfigDict(populate_by_name=True)

    proxy_wallet: str = Field(alias="proxyWallet")
    timestamp: int
    condition_id: str = Field(alias="conditionId")
    activity_type: str = Field(alias="type")
    size: float = Field(default=0)
    usdc_size: float = Field(default=0, alias="usdcSize")
    transaction_hash: Optional[str] = Field(default=None, alias="transactionHash")
    price: float = Field(default=0)
    asset: Optional[str] = None
    side: Optional[str] = None
    outcome_index: int = Field(default=0, alias="outcomeIndex")
    title: Optional[str] = None
    slug: Optional[str] = None
    icon: Optional[str] = None
    event_slug: Optional[str] = Field(default=None, alias="eventSlug")
    outcome: Optional[str] = None

    @property
    def timestamp_datetime(self) -> datetime:
        """Return timestamp as datetime object."""
        return datetime.fromtimestamp(self.timestamp)


class Market(BaseModel):
    """A market from the gamma API."""

    model_config = ConfigDict(populate_by_name=True)

    id: int
    question: str
    condition_id: str = Field(alias="conditionId")
    slug: str
    active: bool = Field(default=True)
    closed: bool = Field(default=False)
    liquidity: Optional[float] = None
    volume: Optional[float] = None
    volume_num: Optional[float] = Field(default=None, alias="volumeNum")
    last_trade_price: Optional[float] = Field(default=None, alias="lastTradePrice")
    best_bid: Optional[float] = Field(default=None, alias="bestBid")
    best_ask: Optional[float] = Field(default=None, alias="bestAsk")
    start_date: Optional[str] = Field(default=None, alias="startDate")
    end_date: Optional[str] = Field(default=None, alias="endDate")
    created_at: Optional[str] = Field(default=None, alias="createdAt")
    enable_order_book: bool = Field(default=False, alias="enableOrderBook")
