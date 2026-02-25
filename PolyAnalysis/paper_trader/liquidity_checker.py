"""Liquidity checker — order book analysis before trade execution.

Fetches CLOB order book data, simulates market order fills, and gates
trades based on minimum liquidity requirements. Falls back to mock
checker when the API is unavailable.
"""

from dataclasses import dataclass
from typing import Optional, List, Protocol, Tuple
from enum import Enum
import asyncio
import logging

logger = logging.getLogger(__name__)


class LiquidityStatus(Enum):
    SUFFICIENT = "SUFFICIENT"
    MARGINAL = "MARGINAL"
    INSUFFICIENT = "INSUFFICIENT"
    UNKNOWN = "UNKNOWN"


@dataclass
class OrderBookLevel:
    price: float
    size: float

    @property
    def value(self) -> float:
        return self.price * self.size


@dataclass
class OrderBook:
    token_id: str
    bids: List[OrderBookLevel]
    asks: List[OrderBookLevel]

    @property
    def best_bid(self) -> Optional[float]:
        return self.bids[0].price if self.bids else None

    @property
    def best_ask(self) -> Optional[float]:
        return self.asks[0].price if self.asks else None

    @property
    def mid_price(self) -> Optional[float]:
        if self.best_bid and self.best_ask:
            return (self.best_bid + self.best_ask) / 2
        return None

    @property
    def spread_pct(self) -> Optional[float]:
        mid = self.mid_price
        if mid and self.best_bid and self.best_ask:
            return ((self.best_ask - self.best_bid) / mid) * 100
        return None

    @property
    def total_bid_liquidity(self) -> float:
        return sum(level.value for level in self.bids)

    @property
    def total_ask_liquidity(self) -> float:
        return sum(level.value for level in self.asks)


@dataclass
class LiquidityResult:
    status: LiquidityStatus
    can_execute: bool
    estimated_fill_price: Optional[float]
    estimated_slippage_pct: Optional[float]
    spread_pct: Optional[float]
    available_liquidity_usdc: float
    levels_needed: int
    warning: Optional[str] = None


class LiquidityCheckerProtocol(Protocol):
    """Protocol for liquidity checkers."""

    async def check_liquidity(
        self,
        token_id: str,
        direction: str,
        size_usdc: float,
    ) -> LiquidityResult: ...

    async def close(self) -> None: ...


def _simulate_market_order(
    levels: List[OrderBookLevel],
    size_usdc: float,
) -> Tuple[float, float, int]:
    """Walk through order book levels to fill an order.

    Returns (avg_fill_price, shares_filled, levels_used).
    """
    if not levels:
        return 0.0, 0.0, 0

    remaining = size_usdc
    total_shares = 0.0
    total_cost = 0.0
    levels_used = 0

    for level in levels:
        if remaining <= 0:
            break
        levels_used += 1
        level_value = level.value
        if level_value >= remaining:
            shares_at = remaining / level.price
            total_shares += shares_at
            total_cost += remaining
            remaining = 0
        else:
            total_shares += level.size
            total_cost += level_value
            remaining -= level_value

    avg_price = total_cost / total_shares if total_shares > 0 else 0.0
    return avg_price, total_shares, levels_used


class ClobLiquidityChecker:
    """Real liquidity checker using Polymarket CLOB API."""

    def __init__(
        self,
        clob_api_url: str = "https://clob.polymarket.com",
        min_liquidity_usdc: float = 100.0,
        max_slippage_pct: float = 3.0,
        max_spread_pct: float = 5.0,
        request_timeout: float = 5.0,
    ):
        self._api_url = clob_api_url
        self._min_liquidity = min_liquidity_usdc
        self._max_slippage = max_slippage_pct
        self._max_spread = max_spread_pct
        self._timeout = request_timeout
        self._session = None

    async def _get_session(self):
        import aiohttp
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self._timeout)
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def _fetch_book(self, token_id: str) -> Optional[OrderBook]:
        try:
            session = await self._get_session()
            url = f"{self._api_url}/book"
            async with session.get(url, params={"token_id": token_id}) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
                bids = sorted(
                    [OrderBookLevel(float(l["price"]), float(l["size"])) for l in data.get("bids", [])],
                    key=lambda x: x.price, reverse=True,
                )
                asks = sorted(
                    [OrderBookLevel(float(l["price"]), float(l["size"])) for l in data.get("asks", [])],
                    key=lambda x: x.price,
                )
                return OrderBook(token_id=token_id, bids=bids, asks=asks)
        except Exception as e:
            logger.warning(f"Order book fetch error for {token_id}: {e}")
            return None

    async def check_liquidity(
        self,
        token_id: str,
        direction: str,
        size_usdc: float,
    ) -> LiquidityResult:
        book = await self._fetch_book(token_id)
        if book is None:
            return LiquidityResult(
                status=LiquidityStatus.UNKNOWN, can_execute=False,
                estimated_fill_price=None, estimated_slippage_pct=None,
                spread_pct=None, available_liquidity_usdc=0.0,
                levels_needed=0, warning="Could not fetch order book",
            )

        is_buy = direction.upper() == "BUY"
        levels = book.asks if is_buy else book.bids
        available = book.total_ask_liquidity if is_buy else book.total_bid_liquidity

        fill_price, _, levels_used = _simulate_market_order(levels, size_usdc)

        slippage = None
        if book.mid_price and fill_price > 0:
            slippage = abs(fill_price - book.mid_price) / book.mid_price * 100

        status = LiquidityStatus.SUFFICIENT
        can_execute = True
        warning = None

        if available < size_usdc or available < self._min_liquidity:
            status, can_execute = LiquidityStatus.INSUFFICIENT, False
            warning = f"Insufficient liquidity: ${available:.2f}"
        elif slippage and slippage > self._max_slippage:
            status, can_execute = LiquidityStatus.INSUFFICIENT, False
            warning = f"Slippage too high: {slippage:.2f}%"
        elif book.spread_pct and book.spread_pct > self._max_spread:
            status, can_execute = LiquidityStatus.INSUFFICIENT, False
            warning = f"Spread too wide: {book.spread_pct:.2f}%"
        elif available < self._min_liquidity * 5:
            status = LiquidityStatus.MARGINAL
            warning = f"Low liquidity: ${available:.2f}"

        return LiquidityResult(
            status=status, can_execute=can_execute,
            estimated_fill_price=fill_price,
            estimated_slippage_pct=slippage,
            spread_pct=book.spread_pct,
            available_liquidity_usdc=available,
            levels_needed=levels_used, warning=warning,
        )


class MockLiquidityChecker:
    """Mock checker for paper trading without API calls."""

    def __init__(
        self,
        default_spread_pct: float = 2.0,
        default_liquidity: float = 5000.0,
    ):
        self._spread = default_spread_pct
        self._liquidity = default_liquidity

    async def close(self) -> None:
        pass

    async def check_liquidity(
        self,
        token_id: str,
        direction: str,
        size_usdc: float,
    ) -> LiquidityResult:
        slippage = (size_usdc / 100) * 0.1  # 0.1% per $100
        can_execute = size_usdc <= self._liquidity
        status = LiquidityStatus.SUFFICIENT if can_execute else LiquidityStatus.INSUFFICIENT
        return LiquidityResult(
            status=status, can_execute=can_execute,
            estimated_fill_price=0.50,
            estimated_slippage_pct=slippage,
            spread_pct=self._spread,
            available_liquidity_usdc=self._liquidity,
            levels_needed=1,
            warning=None if can_execute else "Insufficient mock liquidity",
        )


class FallbackLiquidityChecker:
    """Tries real CLOB checker, falls back to mock on failure."""

    def __init__(
        self,
        real: ClobLiquidityChecker,
        mock: MockLiquidityChecker,
    ):
        self._real = real
        self._mock = mock

    async def close(self) -> None:
        await self._real.close()

    async def check_liquidity(
        self,
        token_id: str,
        direction: str,
        size_usdc: float,
    ) -> LiquidityResult:
        result = await self._real.check_liquidity(token_id, direction, size_usdc)
        if result.status == LiquidityStatus.UNKNOWN:
            logger.info("CLOB API unavailable, falling back to mock liquidity checker")
            return await self._mock.check_liquidity(token_id, direction, size_usdc)
        return result
