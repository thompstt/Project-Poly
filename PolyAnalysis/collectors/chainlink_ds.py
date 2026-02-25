"""Chainlink Data Streams WebSocket client for BTC/USD price streaming."""

import asyncio
import hashlib
import hmac
import json
import logging
import time
import urllib.request
import ssl
from typing import Optional

import websockets
from eth_abi import decode as abi_decode
from websockets.exceptions import ConnectionClosed

logger = logging.getLogger(__name__)

DECIMALS = 10**18
REST_API_HOST = "api.dataengine.chain.link"


def generate_auth_headers(
    api_key: str, api_secret: str, feed_id: str,
    timestamp_ms: Optional[str] = None, path: Optional[str] = None,
) -> dict:
    """Generate HMAC-SHA256 auth headers for CL Data Streams API.

    Args:
        api_key: Chainlink Data Streams API key (UUID)
        api_secret: Chainlink Data Streams API secret
        feed_id: Feed ID (hex string, e.g. 0x0003...)
        timestamp_ms: Milliseconds since epoch (auto-generated if None)
        path: Request path (default: WebSocket path)
    """
    if timestamp_ms is None:
        timestamp_ms = str(int(time.time() * 1000))
    if path is None:
        path = f"/api/v1/ws?feedIDs={feed_id}"
    body_hash = hashlib.sha256(b"").hexdigest()
    server_body = f"GET {path} {body_hash} {api_key} {timestamp_ms}"
    signature = hmac.new(
        api_secret.encode(), server_body.encode(), hashlib.sha256,
    ).hexdigest()
    return {
        "Authorization": api_key,
        "X-Authorization-Timestamp": timestamp_ms,
        "X-Authorization-Signature-SHA256": signature,
    }


def decode_v3_report(full_report_hex: str) -> dict:
    """Decode a V3 crypto report from hex-encoded ABI data.

    Args:
        full_report_hex: Hex string (0x-prefixed) of the full report envelope.

    Returns:
        Dict with keys: feed_id, valid_from, observations_ts, price, bid, ask, expires_at
    """
    data = bytes.fromhex(full_report_hex[2:])
    # Outer envelope: reportContext(bytes32[3]), reportBlob(bytes),
    # rawRs(bytes32[]), rawSs(bytes32[]), rawVs(bytes32)
    decoded = abi_decode(
        ['bytes32[3]', 'bytes', 'bytes32[]', 'bytes32[]', 'bytes32'],
        data,
    )
    report_blob = decoded[1]
    # Inner V3: feedId, validFrom, observationsTs, nativeFee, linkFee,
    # expiresAt, price, bid, ask
    report = abi_decode(
        ['bytes32', 'uint32', 'uint32', 'uint192', 'uint192', 'uint32', 'int192', 'int192', 'int192'],
        report_blob,
    )
    return {
        "feed_id": report[0].hex(),
        "valid_from": report[1],
        "observations_ts": report[2],
        "expires_at": report[5],
        "price": report[6] / DECIMALS,
        "bid": report[7] / DECIMALS,
        "ask": report[8] / DECIMALS,
    }


def fetch_report_at_timestamp(
    api_key: str, api_secret: str, feed_id: str, timestamp: int,
) -> dict:
    """Fetch a CL Data Streams report at a specific Unix timestamp via REST API.

    Args:
        api_key: API key
        api_secret: API secret
        feed_id: Feed ID (hex string)
        timestamp: Unix timestamp (seconds)

    Returns:
        Decoded report dict with price, bid, ask, observations_ts.

    Raises:
        Exception on network/decode errors.
    """
    path = f"/api/v1/reports?feedID={feed_id}&timestamp={timestamp}"
    headers = generate_auth_headers(api_key, api_secret, feed_id, path=path)
    headers["User-Agent"] = "PolyAnalysis/1.0"
    headers["Accept"] = "application/json"

    url = f"https://{REST_API_HOST}{path}"
    req = urllib.request.Request(url, headers=headers)
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, context=ctx, timeout=10) as resp:
        data = json.loads(resp.read())

    full_report_hex = data["report"]["fullReport"]
    return decode_v3_report(full_report_hex)


class ChainlinkDSClient:
    """Persistent WebSocket client for Chainlink Data Streams."""

    def __init__(self, api_key: str, api_secret: str, feed_id: str, ws_url: str):
        self.api_key = api_key
        self.api_secret = api_secret
        self.feed_id = feed_id
        self.ws_url = ws_url

        self.latest_price: Optional[float] = None
        self.latest_timestamp: Optional[float] = None  # observationsTimestamp (Unix s)
        self.last_update: Optional[float] = None        # time.time()
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._reconnect_delay = 1

    def is_fresh(self, max_age: float) -> bool:
        """Check if latest price is within max_age seconds."""
        if self.last_update is None:
            return False
        return (time.time() - self.last_update) < max_age

    def fetch_price_at(self, timestamp: int) -> Optional[float]:
        """Fetch the CL oracle price at an exact Unix timestamp via REST API.

        Used for strike price derivation — returns the same price Polymarket
        uses for market resolution.  Only accepts the report if its
        observations_ts matches the requested timestamp exactly; otherwise
        the report for that second hasn't been published yet.
        """
        try:
            report = fetch_report_at_timestamp(
                self.api_key, self.api_secret, self.feed_id, timestamp,
            )
            if report["observations_ts"] != timestamp:
                logger.debug(
                    f"CL REST returned ts={report['observations_ts']} "
                    f"for requested ts={timestamp} — not yet available"
                )
                return None
            return report["price"]
        except Exception as e:
            logger.warning(f"CL REST API fetch failed for ts={timestamp}: {e}")
            return None

    async def start(self) -> None:
        """Launch the WebSocket run loop as a background task."""
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run_loop())
            logger.info("ChainlinkDSClient started")

    async def stop(self) -> None:
        """Cancel the background task."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("ChainlinkDSClient stopped")

    async def _run_loop(self) -> None:
        """Connect, authenticate, read reports forever, reconnect on failure."""
        self._running = True
        while self._running:
            try:
                headers = generate_auth_headers(
                    self.api_key, self.api_secret, self.feed_id,
                )
                url = f"{self.ws_url}/api/v1/ws?feedIDs={self.feed_id}"
                async with websockets.connect(
                    url, additional_headers=headers, ping_interval=5, ping_timeout=10,
                ) as ws:
                    self._reconnect_delay = 1
                    logger.info("Chainlink DS WebSocket connected")
                    while self._running:
                        raw = await asyncio.wait_for(ws.recv(), timeout=15.0)
                        self._handle_message(raw)
            except asyncio.CancelledError:
                break
            except (ConnectionClosed, Exception) as e:
                if self._running:
                    logger.warning(
                        f"Chainlink DS WS error: {e}, reconnecting in {self._reconnect_delay}s"
                    )
                    await asyncio.sleep(self._reconnect_delay)
                    self._reconnect_delay = min(self._reconnect_delay * 2, 60)

    def _handle_message(self, raw: str) -> None:
        """Parse a Data Streams WebSocket message and update state."""
        try:
            msg = json.loads(raw)
            report_data = msg.get("report", {})
            full_report_hex = report_data.get("fullReport")
            if not full_report_hex:
                return
            decoded = decode_v3_report(full_report_hex)
            self.latest_price = decoded["price"]
            self.latest_timestamp = float(decoded["observations_ts"])
            self.last_update = time.time()
        except (KeyError, ValueError, TypeError, Exception) as e:
            logger.debug(f"Chainlink DS: bad message: {e}")
