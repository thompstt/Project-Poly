"""Tests for paper trader liquidity checker — order book parsing and slippage estimation."""

import pytest

from PolyAnalysis.paper_trader.liquidity_checker import (
    FallbackLiquidityChecker,
    LiquidityResult,
    LiquidityStatus,
    MockLiquidityChecker,
    OrderBook,
    OrderBookLevel,
    _simulate_market_order,
)


# ── OrderBook tests ────────────────────────────────────────────────────


class TestOrderBook:
    def test_empty_book(self):
        book = OrderBook(token_id="test", bids=[], asks=[])
        assert book.best_bid is None
        assert book.best_ask is None
        assert book.mid_price is None
        assert book.spread_pct is None

    def test_single_bid_ask(self):
        book = OrderBook(
            token_id="test",
            bids=[OrderBookLevel(price=0.48, size=100.0)],
            asks=[OrderBookLevel(price=0.52, size=100.0)],
        )
        assert book.best_bid == pytest.approx(0.48)
        assert book.best_ask == pytest.approx(0.52)
        assert book.mid_price == pytest.approx(0.50)
        assert book.spread_pct == pytest.approx(8.0)  # (0.52-0.48)/0.50 * 100

    def test_multiple_levels(self):
        book = OrderBook(
            token_id="test",
            bids=[
                OrderBookLevel(price=0.49, size=50.0),
                OrderBookLevel(price=0.48, size=100.0),
            ],
            asks=[
                OrderBookLevel(price=0.51, size=50.0),
                OrderBookLevel(price=0.52, size=100.0),
            ],
        )
        assert book.best_bid == pytest.approx(0.49)
        assert book.best_ask == pytest.approx(0.51)

    def test_total_liquidity(self):
        book = OrderBook(
            token_id="test",
            bids=[
                OrderBookLevel(price=0.49, size=100.0),  # 49 USDC value
                OrderBookLevel(price=0.48, size=100.0),  # 48 USDC value
            ],
            asks=[
                OrderBookLevel(price=0.51, size=100.0),  # 51 USDC value
                OrderBookLevel(price=0.52, size=100.0),  # 52 USDC value
            ],
        )
        # total_bid_liquidity = sum(price * size)
        assert book.total_bid_liquidity == pytest.approx(97.0)
        assert book.total_ask_liquidity == pytest.approx(103.0)


# ── _simulate_market_order tests ───────────────────────────────────────


class TestSimulateMarketOrder:
    def test_small_order_fills_at_best(self):
        levels = [
            OrderBookLevel(price=0.52, size=200.0),  # 104 USDC available
            OrderBookLevel(price=0.53, size=200.0),
        ]
        avg_price, shares, levels_used = _simulate_market_order(levels, 50.0)
        # $50 order at $0.52 = 96.15 shares
        assert avg_price == pytest.approx(0.52)
        assert shares == pytest.approx(50.0 / 0.52, rel=0.01)
        assert levels_used == 1

    def test_order_walks_multiple_levels(self):
        levels = [
            OrderBookLevel(price=0.52, size=100.0),  # 52 USDC value
            OrderBookLevel(price=0.54, size=200.0),  # 108 USDC value
        ]
        # $80 order: $52 at first level (100 shares), $28 at second level (51.85 shares)
        avg_price, shares, levels_used = _simulate_market_order(levels, 80.0)
        assert levels_used == 2
        assert shares == pytest.approx(100.0 + (28.0 / 0.54), rel=0.01)

    def test_order_exhausts_liquidity(self):
        levels = [
            OrderBookLevel(price=0.52, size=100.0),  # 52 USDC
            OrderBookLevel(price=0.54, size=50.0),   # 27 USDC
        ]
        # $100 order but only $79 liquidity
        avg_price, shares, levels_used = _simulate_market_order(levels, 100.0)
        assert levels_used == 2
        # All shares consumed: 100 + 50 = 150 shares
        assert shares == pytest.approx(150.0)

    def test_empty_levels(self):
        avg_price, shares, levels_used = _simulate_market_order([], 100.0)
        assert avg_price == pytest.approx(0.0)
        assert shares == pytest.approx(0.0)
        assert levels_used == 0


# ── MockLiquidityChecker tests ─────────────────────────────────────────


class TestMockLiquidityChecker:
    async def test_returns_sufficient_by_default(self):
        checker = MockLiquidityChecker()
        result = await checker.check_liquidity(
            token_id="test-token",
            direction="BUY",
            size_usdc=50.0,
        )
        assert result.status is LiquidityStatus.SUFFICIENT
        assert result.can_execute is True

    async def test_uses_provided_spread(self):
        checker = MockLiquidityChecker(default_spread_pct=4.0)
        result = await checker.check_liquidity(
            token_id="test-token",
            direction="BUY",
            size_usdc=50.0,
        )
        assert result.spread_pct == pytest.approx(4.0)


# ── FallbackLiquidityChecker tests ─────────────────────────────────────


class TestFallbackLiquidityChecker:
    async def test_uses_mock_when_real_fails(self):
        """The fallback checker should use mock when the real check returns UNKNOWN."""

        class FailingChecker:
            async def check_liquidity(self, token_id, direction, size_usdc):
                return LiquidityResult(
                    status=LiquidityStatus.UNKNOWN,
                    can_execute=True,
                    estimated_fill_price=0.0,
                    estimated_slippage_pct=0.0,
                    spread_pct=0.0,
                    available_liquidity_usdc=0.0,
                    levels_needed=0,
                    warning="API failed",
                )

            async def close(self):
                pass

        mock = MockLiquidityChecker()
        fallback = FallbackLiquidityChecker(FailingChecker(), mock)

        result = await fallback.check_liquidity("test", "BUY", 50.0)
        # Should get mock's SUFFICIENT result instead of UNKNOWN
        assert result.status is LiquidityStatus.SUFFICIENT


# ── LiquidityResult tests ──────────────────────────────────────────────


class TestLiquidityResult:
    def test_sufficient_allows_execution(self):
        result = LiquidityResult(
            status=LiquidityStatus.SUFFICIENT,
            can_execute=True,
            estimated_fill_price=0.52,
            estimated_slippage_pct=0.5,
            spread_pct=2.0,
            available_liquidity_usdc=5000.0,
            levels_needed=1,
        )
        assert result.can_execute is True
        assert result.status is LiquidityStatus.SUFFICIENT

    def test_insufficient_blocks_execution(self):
        result = LiquidityResult(
            status=LiquidityStatus.INSUFFICIENT,
            can_execute=False,
            estimated_fill_price=0.0,
            estimated_slippage_pct=0.0,
            spread_pct=15.0,
            available_liquidity_usdc=10.0,
            levels_needed=0,
            warning="Spread too wide",
        )
        assert result.can_execute is False
        assert result.status is LiquidityStatus.INSUFFICIENT
