"""Tests for Polymarket collector (events API with computed slug)."""

import time
from unittest.mock import patch, MagicMock

import pytest
import requests

from PolyAnalysis.collectors.polymarket import PolymarketCollector
from PolyAnalysis.config import Config


@pytest.fixture
def collector():
    return PolymarketCollector(Config())


def test_compute_current_windows():
    """Window timestamps are aligned to 15-min boundaries."""
    windows = PolymarketCollector._compute_current_windows(900)
    assert len(windows) == 2
    for ts in windows:
        assert ts % 900 == 0


def test_compute_current_windows_aligns_to_quarter():
    """At 12:07, current window is 12:00, next is 12:15."""
    fake_time = 1738065600 + 7 * 60 + 30
    with patch("time.time", return_value=fake_time):
        windows = PolymarketCollector._compute_current_windows(900)
    assert windows[0] == 1738065600
    assert windows[1] == 1738065600 + 900


def test_compute_current_windows_5m():
    """5-minute windows are aligned to 5-min boundaries."""
    fake_time = 1738065600 + 2 * 60 + 30  # 2m30s past boundary
    with patch("time.time", return_value=fake_time):
        windows = PolymarketCollector._compute_current_windows(300)
    assert windows[0] == 1738065600
    assert windows[1] == 1738065600 + 300
    for ts in windows:
        assert ts % 300 == 0


def test_build_slugs(collector):
    """Slugs follow btc-updown-15m-{ts} format."""
    slugs = PolymarketCollector._build_slugs("btc-updown-15m-{ts}", [1738065600, 1738066500])
    assert slugs == ["btc-updown-15m-1738065600", "btc-updown-15m-1738066500"]


def test_build_slugs_5m():
    """5m slugs follow btc-updown-5m-{ts} format."""
    slugs = PolymarketCollector._build_slugs("btc-updown-5m-{ts}", [1738065600, 1738065900])
    assert slugs == ["btc-updown-5m-1738065600", "btc-updown-5m-1738065900"]


@pytest.mark.asyncio
async def test_get_active_btc_15min_markets_success():
    """Fetches events by slug and extracts markets."""
    config = Config()
    collector = PolymarketCollector(config)

    fake_event = {
        "id": "evt-1",
        "slug": "btc-updown-15m-1738065600",
        "markets": [
            {
                "id": "mkt-up",
                "conditionId": "0xabc",
                "question": "BTC 15 Minute Up or Down?",
                "active": True,
                "outcomes": '["Up", "Down"]',
                "outcomePrices": '[0.55, 0.45]',
                "volume": "10000",
                "liquidity": "5000",
                "endDate": "2026-01-28T12:15:00Z",
            }
        ],
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = [fake_event]
    mock_resp.raise_for_status = MagicMock()

    with patch("requests.get", return_value=mock_resp) as mock_get:
        markets = await collector.get_active_btc_15min_markets()

    assert len(markets) >= 1
    assert markets[0]["id"] == "mkt-up"
    call_url = mock_get.call_args_list[0][0][0]
    assert "gamma-api.polymarket.com" in call_url


@pytest.mark.asyncio
async def test_get_active_btc_15min_markets_no_events():
    """Returns empty list when no events found."""
    collector = PolymarketCollector(Config())

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = []
    mock_resp.raise_for_status = MagicMock()

    with patch("requests.get", return_value=mock_resp):
        markets = await collector.get_active_btc_15min_markets()

    assert markets == []


@pytest.mark.asyncio
async def test_get_market_snapshot():
    """Snapshot extracts prices from Up/Down market format."""
    collector = PolymarketCollector(Config())

    market = {
        "id": "mkt-up",
        "conditionId": "0xabc",
        "question": "BTC 15 Minute Up or Down?",
        "outcomePrices": '[0.55, 0.45]',
        "outcomes": '["Up", "Down"]',
        "volume": "10000",
        "liquidity": "5000",
        "endDate": "2026-01-28T12:15:00Z",
        "active": True,
        "bestBid": 0.54,
        "bestAsk": 0.56,
        "slug": "btc-updown-15m-1738065600",
    }
    snapshot = await collector.get_market_snapshot(market)

    assert snapshot["market_id"] == "mkt-up"
    assert snapshot["yes_price"] == 0.55
    assert snapshot["no_price"] == 0.45
    assert snapshot["event_start_ts"] == 1738065600


def test_parse_clob_token_ids():
    """Extracts YES/NO token IDs from clobTokenIds JSON."""
    collector = PolymarketCollector(Config())
    market = {"clobTokenIds": '["token_yes_123", "token_no_456"]'}
    assert collector._parse_clob_token_ids(market) == ("token_yes_123", "token_no_456")


def test_parse_clob_token_ids_missing():
    """Returns (None, None) when clobTokenIds absent."""
    collector = PolymarketCollector(Config())
    assert collector._parse_clob_token_ids({}) == (None, None)


def test_fetch_clob_midpoint_success():
    """Returns float midpoint on success."""
    collector = PolymarketCollector(Config())
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"mid": "0.85"}
    mock_resp.raise_for_status = MagicMock()
    with patch("requests.get", return_value=mock_resp):
        assert collector._fetch_clob_midpoint("token123") == 0.85


def test_fetch_clob_midpoint_failure():
    """Returns None on request failure."""
    collector = PolymarketCollector(Config())
    with patch("requests.get", side_effect=requests.RequestException("fail")):
        assert collector._fetch_clob_midpoint("token123") is None


@pytest.mark.asyncio
async def test_snapshot_uses_clob_midpoint():
    """Snapshot prefers CLOB midpoint over Gamma outcomePrices."""
    collector = PolymarketCollector(Config())
    market = {
        "id": "mkt-1",
        "conditionId": "0xabc",
        "outcomePrices": '[0.55, 0.45]',
        "clobTokenIds": '["tok_yes", "tok_no"]',
        "volume": "1000",
        "liquidity": "500",
        "endDate": "2026-01-28T12:15:00Z",
        "active": True,
        "slug": "btc-updown-15m-1738065600",
    }

    def mock_get(url, **kwargs):
        token = kwargs.get("params", {}).get("token_id")
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        if token == "tok_yes":
            resp.json.return_value = {"mid": "0.90"}
        else:
            resp.json.return_value = {"mid": "0.10"}
        return resp

    with patch("requests.get", side_effect=mock_get):
        snapshot = await collector.get_market_snapshot(market)

    assert snapshot["yes_price"] == 0.90
    assert snapshot["no_price"] == 0.10


@pytest.mark.asyncio
async def test_snapshot_falls_back_to_gamma():
    """Falls back to Gamma when CLOB midpoint fails."""
    collector = PolymarketCollector(Config())
    market = {
        "id": "mkt-1",
        "conditionId": "0xabc",
        "outcomePrices": '[0.55, 0.45]',
        "clobTokenIds": '["tok_yes", "tok_no"]',
        "volume": "1000",
        "liquidity": "500",
        "endDate": "2026-01-28T12:15:00Z",
        "active": True,
        "slug": "btc-updown-15m-1738065600",
    }

    with patch("requests.get", side_effect=requests.RequestException("fail")):
        snapshot = await collector.get_market_snapshot(market)

    assert snapshot["yes_price"] == 0.55
    assert snapshot["no_price"] == 0.45


def test_parse_event_start_time():
    """Parses Unix timestamp from slug."""
    collector = PolymarketCollector(Config())
    ts = collector._parse_event_start_time("btc-updown-15m-1738065600")
    assert ts == 1738065600


def test_parse_event_start_time_invalid():
    """Returns None for non-matching slugs."""
    collector = PolymarketCollector(Config())
    ts = collector._parse_event_start_time("some-other-slug")
    assert ts is None


@pytest.mark.asyncio
async def test_snapshot_includes_token_ids():
    """Snapshot includes YES and NO CLOB token IDs."""
    collector = PolymarketCollector(Config())
    market = {
        "id": "mkt-1",
        "conditionId": "0xabc",
        "outcomePrices": '[0.55, 0.45]',
        "clobTokenIds": '["tok_yes_123", "tok_no_456"]',
        "volume": "1000",
        "liquidity": "500",
        "endDate": "2026-01-28T12:15:00Z",
        "active": True,
        "slug": "btc-updown-15m-1738065600",
    }
    snapshot = await collector.get_market_snapshot(market)
    assert snapshot["yes_token_id"] == "tok_yes_123"
    assert snapshot["no_token_id"] == "tok_no_456"


@pytest.mark.asyncio
async def test_snapshot_price_source_clob():
    """Price source is 'clob' when CLOB midpoint succeeds."""
    collector = PolymarketCollector(Config())
    market = {
        "id": "mkt-1",
        "conditionId": "0xabc",
        "outcomePrices": '[0.55, 0.45]',
        "clobTokenIds": '["tok_yes", "tok_no"]',
        "volume": "1000",
        "liquidity": "500",
        "endDate": "2026-01-28T12:15:00Z",
        "active": True,
        "slug": "btc-updown-15m-1738065600",
    }

    def mock_get(url, **kwargs):
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.json.return_value = {"mid": "0.60"}
        return resp

    with patch("requests.get", side_effect=mock_get):
        snapshot = await collector.get_market_snapshot(market)
    assert snapshot["price_source"] == "clob"


@pytest.mark.asyncio
async def test_snapshot_price_source_gamma():
    """Price source is 'gamma' when CLOB midpoint fails."""
    collector = PolymarketCollector(Config())
    market = {
        "id": "mkt-1",
        "conditionId": "0xabc",
        "outcomePrices": '[0.55, 0.45]',
        "clobTokenIds": '["tok_yes", "tok_no"]',
        "volume": "1000",
        "liquidity": "500",
        "endDate": "2026-01-28T12:15:00Z",
        "active": True,
        "slug": "btc-updown-15m-1738065600",
    }

    with patch("requests.get", side_effect=requests.RequestException("fail")):
        snapshot = await collector.get_market_snapshot(market)
    assert snapshot["price_source"] == "gamma"


@pytest.mark.asyncio
async def test_snapshot_token_ids_none_when_missing():
    """Token IDs are None when clobTokenIds not in market data."""
    collector = PolymarketCollector(Config())
    market = {
        "id": "mkt-1",
        "conditionId": "0xabc",
        "outcomePrices": '[0.55, 0.45]',
        "volume": "1000",
        "liquidity": "500",
        "endDate": "2026-01-28T12:15:00Z",
        "active": True,
        "slug": "btc-updown-15m-1738065600",
    }
    snapshot = await collector.get_market_snapshot(market)
    assert snapshot["yes_token_id"] is None
    assert snapshot["no_token_id"] is None
    assert snapshot["price_source"] == "gamma"


def test_fetch_order_book_success():
    """Parses top 5 bid/ask levels from /book response."""
    collector = PolymarketCollector(Config())
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.return_value = {
        "asset_id": "tok_123",
        "hash": "abc123hash",
        "timestamp": "1770415214000",
        "bids": [
            {"price": "0.50", "size": "100"},
            {"price": "0.49", "size": "200"},
            {"price": "0.48", "size": "150"},
            {"price": "0.47", "size": "50"},
            {"price": "0.46", "size": "75"},
            {"price": "0.45", "size": "300"},  # 6th — should be excluded
        ],
        "asks": [
            {"price": "0.51", "size": "120"},
            {"price": "0.52", "size": "80"},
            {"price": "0.53", "size": "90"},
            {"price": "0.54", "size": "60"},
            {"price": "0.55", "size": "110"},
            {"price": "0.56", "size": "200"},  # 6th — should be excluded
        ],
    }
    with patch("requests.get", return_value=mock_resp):
        result = collector.fetch_order_book("tok_123")

    assert result is not None
    assert result["hash"] == "abc123hash"
    assert result["timestamp"] == 1770415214000
    assert result["token_id"] == "tok_123"
    assert len(result["levels"]) == 10  # 5 bids + 5 asks
    # Check first bid
    assert result["levels"][0] == {"side": "bid", "level": 0, "price": 0.50, "size": 100.0}
    # Check first ask
    assert result["levels"][5] == {"side": "ask", "level": 0, "price": 0.51, "size": 120.0}


def test_fetch_order_book_failure():
    """Returns None on request failure."""
    collector = PolymarketCollector(Config())
    with patch("requests.get", side_effect=requests.RequestException("fail")):
        assert collector.fetch_order_book("tok_123") is None


def test_fetch_order_book_sorts_best_first():
    """Levels are sorted best-first regardless of API sort order.

    The CLOB API returns bids ascending (worst first) and asks descending
    (worst first). The collector must sort so level 0 = best bid/ask.
    """
    collector = PolymarketCollector(Config())
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    # Mimic real API: bids ascending (worst first), asks descending (worst first)
    mock_resp.json.return_value = {
        "hash": "h1",
        "timestamp": "1000",
        "bids": [
            {"price": "0.01", "size": "500"},
            {"price": "0.02", "size": "400"},
            {"price": "0.03", "size": "300"},
            {"price": "0.04", "size": "200"},
            {"price": "0.05", "size": "100"},
            {"price": "0.48", "size": "80"},
            {"price": "0.49", "size": "60"},
            {"price": "0.50", "size": "50"},
        ],
        "asks": [
            {"price": "0.99", "size": "500"},
            {"price": "0.98", "size": "400"},
            {"price": "0.97", "size": "300"},
            {"price": "0.96", "size": "200"},
            {"price": "0.95", "size": "100"},
            {"price": "0.53", "size": "80"},
            {"price": "0.52", "size": "60"},
            {"price": "0.51", "size": "50"},
        ],
    }
    with patch("requests.get", return_value=mock_resp):
        result = collector.fetch_order_book("tok_123", depth=5)

    bids = [l for l in result["levels"] if l["side"] == "bid"]
    asks = [l for l in result["levels"] if l["side"] == "ask"]

    # Level 0 must be best bid (highest price)
    assert bids[0]["price"] == 0.50
    assert bids[1]["price"] == 0.49
    assert bids[2]["price"] == 0.48
    # Bids sorted descending: 0.50, 0.49, 0.48, 0.05, 0.04
    assert bids[0]["price"] > bids[4]["price"]

    # Level 0 must be best ask (lowest price)
    assert asks[0]["price"] == 0.51
    assert asks[1]["price"] == 0.52
    assert asks[2]["price"] == 0.53
    # Asks sorted ascending: 0.51, 0.52, 0.53, 0.95, 0.96
    assert asks[0]["price"] < asks[4]["price"]

    # Best bid < best ask (no crossed book)
    assert bids[0]["price"] < asks[0]["price"]


def test_fetch_order_book_empty():
    """Returns result with empty levels when book has no orders."""
    collector = PolymarketCollector(Config())
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.return_value = {
        "asset_id": "tok_123",
        "hash": "empty_hash",
        "timestamp": "1770415214000",
        "bids": [],
        "asks": [],
    }
    with patch("requests.get", return_value=mock_resp):
        result = collector.fetch_order_book("tok_123")
    assert result is not None
    assert result["levels"] == []


@pytest.mark.asyncio
async def test_snapshot_includes_order_books():
    """Snapshot includes order book data for both tokens."""
    collector = PolymarketCollector(Config())
    market = {
        "id": "mkt-1",
        "conditionId": "0xabc",
        "outcomePrices": '[0.55, 0.45]',
        "clobTokenIds": '["tok_yes", "tok_no"]',
        "volume": "1000",
        "liquidity": "500",
        "endDate": "2026-01-28T12:15:00Z",
        "active": True,
        "slug": "btc-updown-15m-1738065600",
    }

    def mock_get(url, **kwargs):
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        if "/midpoint" in url:
            resp.json.return_value = {"mid": "0.60"}
        elif "/book" in url:
            resp.json.return_value = {
                "asset_id": kwargs.get("params", {}).get("token_id", ""),
                "hash": "bookhash",
                "timestamp": "1770415214000",
                "bids": [{"price": "0.50", "size": "100"}],
                "asks": [{"price": "0.51", "size": "120"}],
            }
        return resp

    with patch("requests.get", side_effect=mock_get):
        snapshot = await collector.get_market_snapshot(market)

    assert "order_books" in snapshot
    assert len(snapshot["order_books"]) == 2
    assert snapshot["order_books"][0]["token_id"] == "tok_yes"
    assert snapshot["order_books"][1]["token_id"] == "tok_no"


@pytest.mark.asyncio
async def test_snapshot_without_book_on_failure():
    """Snapshot still works when book fetch fails (best-effort)."""
    collector = PolymarketCollector(Config())
    market = {
        "id": "mkt-1",
        "conditionId": "0xabc",
        "outcomePrices": '[0.55, 0.45]',
        "clobTokenIds": '["tok_yes", "tok_no"]',
        "volume": "1000",
        "liquidity": "500",
        "endDate": "2026-01-28T12:15:00Z",
        "active": True,
        "slug": "btc-updown-15m-1738065600",
    }

    def mock_get(url, **kwargs):
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        if "/midpoint" in url:
            resp.json.return_value = {"mid": "0.60"}
        elif "/book" in url:
            raise requests.RequestException("book timeout")
        return resp

    with patch("requests.get", side_effect=mock_get):
        snapshot = await collector.get_market_snapshot(market)

    assert snapshot["yes_price"] == 0.60  # midpoint still works
    assert snapshot["price_source"] == "clob"
    assert snapshot["order_books"] == []  # books failed gracefully


def test_parse_book_response():
    """_parse_book_response sorts and slices levels correctly."""
    raw = {
        "hash": "h1",
        "timestamp": "5000",
        "bids": [
            {"price": "0.48", "size": "100"},
            {"price": "0.50", "size": "200"},
        ],
        "asks": [
            {"price": "0.53", "size": "80"},
            {"price": "0.51", "size": "120"},
        ],
    }
    result = PolymarketCollector._parse_book_response(raw, "tok_1", depth=5)
    assert result is not None
    assert result["token_id"] == "tok_1"
    assert result["hash"] == "h1"
    assert result["timestamp"] == 5000
    bids = [l for l in result["levels"] if l["side"] == "bid"]
    asks = [l for l in result["levels"] if l["side"] == "ask"]
    assert bids[0]["price"] == 0.50  # best bid first
    assert asks[0]["price"] == 0.51  # best ask first


def test_parse_book_response_none():
    """_parse_book_response returns None for empty data."""
    assert PolymarketCollector._parse_book_response({}, "tok_1") is None
    assert PolymarketCollector._parse_book_response(None, "tok_1") is None


def test_midpoint_from_book():
    """_midpoint_from_book derives midpoint from best bid/ask."""
    book = {
        "levels": [
            {"side": "bid", "level": 0, "price": 0.50, "size": 100},
            {"side": "ask", "level": 0, "price": 0.52, "size": 120},
        ],
    }
    assert PolymarketCollector._midpoint_from_book(book) == pytest.approx(0.51)


def test_midpoint_from_book_none_cases():
    """_midpoint_from_book returns None for missing data."""
    assert PolymarketCollector._midpoint_from_book(None) is None
    assert PolymarketCollector._midpoint_from_book({}) is None
    # Only bid, no ask
    assert PolymarketCollector._midpoint_from_book({
        "levels": [{"side": "bid", "level": 0, "price": 0.50, "size": 100}],
    }) is None


def test_fetch_order_books_batch_success():
    """Batch fetch parses multiple books keyed by asset_id."""
    collector = PolymarketCollector(Config())
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.return_value = [
        {
            "asset_id": "tok_yes",
            "hash": "h1",
            "timestamp": "1000",
            "bids": [{"price": "0.50", "size": "100"}],
            "asks": [{"price": "0.52", "size": "80"}],
        },
        {
            "asset_id": "tok_no",
            "hash": "h2",
            "timestamp": "1000",
            "bids": [{"price": "0.48", "size": "90"}],
            "asks": [{"price": "0.50", "size": "70"}],
        },
    ]
    with patch("requests.post", return_value=mock_resp) as mock_post:
        result = collector.fetch_order_books_batch(["tok_yes", "tok_no"])

    assert "tok_yes" in result
    assert "tok_no" in result
    assert result["tok_yes"]["token_id"] == "tok_yes"
    assert result["tok_no"]["token_id"] == "tok_no"
    # Verify POST was called with correct body
    call_body = mock_post.call_args[1]["json"]
    assert call_body == [{"token_id": "tok_yes"}, {"token_id": "tok_no"}]


def test_fetch_order_books_batch_empty():
    """Batch fetch returns empty dict for empty input."""
    collector = PolymarketCollector(Config())
    assert collector.fetch_order_books_batch([]) == {}


def test_fetch_order_books_batch_failure():
    """Batch fetch raises on network error (caller handles)."""
    collector = PolymarketCollector(Config())
    with patch("requests.post", side_effect=requests.RequestException("timeout")):
        with pytest.raises(requests.RequestException):
            collector.fetch_order_books_batch(["tok_1"])


@pytest.mark.asyncio
async def test_snapshot_with_prefetched_books():
    """Snapshot uses prefetched books — no CLOB calls made."""
    collector = PolymarketCollector(Config())
    market = {
        "id": "mkt-1",
        "conditionId": "0xabc",
        "outcomePrices": '[0.55, 0.45]',
        "clobTokenIds": '["tok_yes", "tok_no"]',
        "volume": "1000",
        "liquidity": "500",
        "endDate": "2026-01-28T12:15:00Z",
        "active": True,
        "slug": "btc-updown-15m-1738065600",
    }
    prefetched = {
        "tok_yes": {
            "hash": "h1", "timestamp": 1000, "token_id": "tok_yes",
            "levels": [
                {"side": "bid", "level": 0, "price": 0.58, "size": 100},
                {"side": "ask", "level": 0, "price": 0.62, "size": 80},
            ],
        },
        "tok_no": {
            "hash": "h2", "timestamp": 1000, "token_id": "tok_no",
            "levels": [
                {"side": "bid", "level": 0, "price": 0.38, "size": 90},
                {"side": "ask", "level": 0, "price": 0.42, "size": 70},
            ],
        },
    }

    with patch("requests.get") as mock_get:
        snapshot = await collector.get_market_snapshot(market, prefetched_books=prefetched)
        # No CLOB calls should have been made
        mock_get.assert_not_called()

    assert snapshot["yes_price"] == pytest.approx(0.60)  # (0.58+0.62)/2
    assert snapshot["no_price"] == pytest.approx(0.40)   # (0.38+0.42)/2
    assert snapshot["price_source"] == "clob"
    assert len(snapshot["order_books"]) == 2


@pytest.mark.asyncio
async def test_snapshot_prefetched_yes_only_falls_back_no():
    """When only YES book is prefetched, NO price falls back to Gamma."""
    collector = PolymarketCollector(Config())
    market = {
        "id": "mkt-1",
        "conditionId": "0xabc",
        "outcomePrices": '[0.55, 0.45]',
        "clobTokenIds": '["tok_yes", "tok_no"]',
        "volume": "1000",
        "liquidity": "500",
        "endDate": "2026-01-28T12:15:00Z",
        "active": True,
        "slug": "btc-updown-15m-1738065600",
    }
    prefetched = {
        "tok_yes": {
            "hash": "h1", "timestamp": 1000, "token_id": "tok_yes",
            "levels": [
                {"side": "bid", "level": 0, "price": 0.58, "size": 100},
                {"side": "ask", "level": 0, "price": 0.62, "size": 80},
            ],
        },
        # tok_no not in batch response
    }

    snapshot = await collector.get_market_snapshot(market, prefetched_books=prefetched)
    assert snapshot["yes_price"] == pytest.approx(0.60)  # from book
    assert snapshot["no_price"] == 0.45  # from Gamma
    assert snapshot["price_source"] == "clob"
    assert len(snapshot["order_books"]) == 1


@pytest.mark.asyncio
async def test_snapshot_prefetched_empty_falls_back_to_gamma():
    """When prefetched_books has no matching tokens, falls back to Gamma."""
    collector = PolymarketCollector(Config())
    market = {
        "id": "mkt-1",
        "conditionId": "0xabc",
        "outcomePrices": '[0.55, 0.45]',
        "clobTokenIds": '["tok_yes", "tok_no"]',
        "volume": "1000",
        "liquidity": "500",
        "endDate": "2026-01-28T12:15:00Z",
        "active": True,
        "slug": "btc-updown-15m-1738065600",
    }

    snapshot = await collector.get_market_snapshot(market, prefetched_books={})
    assert snapshot["yes_price"] == 0.55
    assert snapshot["no_price"] == 0.45
    assert snapshot["price_source"] == "gamma"
