"""Tests for ChainlinkDSClient — auth headers, V3 report decoding, REST API."""

import json
import time
from unittest.mock import patch, MagicMock
import pytest
from PolyAnalysis.collectors.chainlink_ds import (
    generate_auth_headers,
    decode_v3_report,
    fetch_report_at_timestamp,
    ChainlinkDSClient,
)


# --- Auth header tests ---

class TestAuthHeaders:
    def test_generate_auth_headers_returns_three_headers(self):
        headers = generate_auth_headers(
            api_key="test-key",
            api_secret="test-secret",
            feed_id="0xABCD",
            timestamp_ms="1700000000000",
        )
        assert "Authorization" in headers
        assert "X-Authorization-Timestamp" in headers
        assert "X-Authorization-Signature-SHA256" in headers

    def test_auth_key_is_api_key(self):
        headers = generate_auth_headers(
            api_key="my-uuid-key",
            api_secret="my-secret",
            feed_id="0xABCD",
            timestamp_ms="1700000000000",
        )
        assert headers["Authorization"] == "my-uuid-key"

    def test_auth_timestamp_matches_input(self):
        headers = generate_auth_headers(
            api_key="k",
            api_secret="s",
            feed_id="0xABCD",
            timestamp_ms="1234567890000",
        )
        assert headers["X-Authorization-Timestamp"] == "1234567890000"

    def test_auth_signature_is_deterministic(self):
        kwargs = dict(
            api_key="key1",
            api_secret="secret1",
            feed_id="0xFEED",
            timestamp_ms="9999999999999",
        )
        h1 = generate_auth_headers(**kwargs)
        h2 = generate_auth_headers(**kwargs)
        assert h1["X-Authorization-Signature-SHA256"] == h2["X-Authorization-Signature-SHA256"]

    def test_auth_signature_changes_with_secret(self):
        common = dict(api_key="key", feed_id="0xFEED", timestamp_ms="1000")
        h1 = generate_auth_headers(api_secret="secret-a", **common)
        h2 = generate_auth_headers(api_secret="secret-b", **common)
        assert h1["X-Authorization-Signature-SHA256"] != h2["X-Authorization-Signature-SHA256"]

    def test_auth_signature_is_hex(self):
        headers = generate_auth_headers(
            api_key="k", api_secret="s", feed_id="0xAB", timestamp_ms="1000",
        )
        sig = headers["X-Authorization-Signature-SHA256"]
        assert len(sig) == 64  # SHA-256 hex = 64 chars
        int(sig, 16)  # Should not raise

    def test_auth_custom_path_changes_signature(self):
        common = dict(api_key="k", api_secret="s", feed_id="0xAB", timestamp_ms="1000")
        h_ws = generate_auth_headers(**common)  # default WS path
        h_rest = generate_auth_headers(**common, path="/api/v1/reports?feedID=0xAB&timestamp=100")
        assert h_ws["X-Authorization-Signature-SHA256"] != h_rest["X-Authorization-Signature-SHA256"]

    def test_auth_custom_path_is_deterministic(self):
        kwargs = dict(
            api_key="k", api_secret="s", feed_id="0xAB",
            timestamp_ms="1000", path="/api/v1/reports?feedID=0xAB&timestamp=100",
        )
        h1 = generate_auth_headers(**kwargs)
        h2 = generate_auth_headers(**kwargs)
        assert h1["X-Authorization-Signature-SHA256"] == h2["X-Authorization-Signature-SHA256"]


# --- V3 report decoding tests ---

class TestDecodeV3Report:
    def test_decode_returns_expected_fields(self):
        """Use a minimal synthetic V3 report blob."""
        # We test the decoding function with a manually-constructed ABI blob
        # that matches the V3 schema: feedId, validFrom, observationsTs,
        # nativeFee, linkFee, expiresAt, price, bid, ask
        from eth_abi import encode

        # Inner V3 report blob
        feed_id = b'\x00' * 32
        valid_from = 1700000000
        obs_ts = 1700000001
        native_fee = 100
        link_fee = 200
        expires_at = 1700003600
        price = 97234_560000000000000000  # $97,234.56 * 10^18
        bid = 97234_550000000000000000
        ask = 97234_570000000000000000

        report_blob = encode(
            ['bytes32', 'uint32', 'uint32', 'uint192', 'uint192', 'uint32', 'int192', 'int192', 'int192'],
            [feed_id, valid_from, obs_ts, native_fee, link_fee, expires_at, price, bid, ask],
        )

        # Outer envelope: reportContext (bytes32[3]) + reportBlob (bytes) + rawRs (bytes32[]) + rawSs (bytes32[]) + rawVs (bytes32)
        report_context = [b'\x00' * 32] * 3
        raw_rs = []
        raw_ss = []
        raw_vs = b'\x00' * 32

        full_report = encode(
            ['bytes32[3]', 'bytes', 'bytes32[]', 'bytes32[]', 'bytes32'],
            [report_context, report_blob, raw_rs, raw_ss, raw_vs],
        )
        full_report_hex = "0x" + full_report.hex()

        result = decode_v3_report(full_report_hex)
        assert result["observations_ts"] == 1700000001
        assert result["price"] == pytest.approx(97234.56, abs=0.01)
        assert result["bid"] == pytest.approx(97234.55, abs=0.01)
        assert result["ask"] == pytest.approx(97234.57, abs=0.01)

    def test_decode_18_decimal_scaling(self):
        """Verify 10^18 scaling: 1 * 10^18 -> 1.0"""
        from eth_abi import encode

        price_raw = 10**18  # Exactly $1.00

        report_blob = encode(
            ['bytes32', 'uint32', 'uint32', 'uint192', 'uint192', 'uint32', 'int192', 'int192', 'int192'],
            [b'\x00' * 32, 0, 0, 0, 0, 0, price_raw, price_raw, price_raw],
        )

        full_report = encode(
            ['bytes32[3]', 'bytes', 'bytes32[]', 'bytes32[]', 'bytes32'],
            [[b'\x00' * 32] * 3, report_blob, [], [], b'\x00' * 32],
        )

        result = decode_v3_report("0x" + full_report.hex())
        assert result["price"] == pytest.approx(1.0)


# --- Client state tests ---

class TestChainlinkDSClientState:
    def test_initial_state_is_none(self):
        client = ChainlinkDSClient(
            api_key="k", api_secret="s",
            feed_id="0xABCD", ws_url="wss://example.com",
        )
        assert client.latest_price is None
        assert client.latest_timestamp is None
        assert client.last_update is None
        assert client._running is False

    def test_is_fresh_false_when_no_update(self):
        client = ChainlinkDSClient(
            api_key="k", api_secret="s",
            feed_id="0xABCD", ws_url="wss://example.com",
        )
        assert client.is_fresh(max_age=10) is False

    def test_is_fresh_true_after_recent_update(self):
        client = ChainlinkDSClient(
            api_key="k", api_secret="s",
            feed_id="0xABCD", ws_url="wss://example.com",
        )
        client.last_update = time.time()
        assert client.is_fresh(max_age=10) is True

    def test_is_fresh_false_after_stale_update(self):
        client = ChainlinkDSClient(
            api_key="k", api_secret="s",
            feed_id="0xABCD", ws_url="wss://example.com",
        )
        client.last_update = time.time() - 30
        assert client.is_fresh(max_age=10) is False


# --- REST API fetch tests ---

class TestFetchReportAtTimestamp:
    def test_fetch_decodes_rest_response(self):
        """Mock the HTTP call and verify decode pipeline."""
        from eth_abi import encode

        # Build a synthetic full report
        price_raw = 71293_100000000000000000  # $71,293.10
        report_blob = encode(
            ['bytes32', 'uint32', 'uint32', 'uint192', 'uint192', 'uint32', 'int192', 'int192', 'int192'],
            [b'\x00' * 32, 1770418800, 1770418800, 0, 0, 1770422400, price_raw, price_raw, price_raw],
        )
        full_report = encode(
            ['bytes32[3]', 'bytes', 'bytes32[]', 'bytes32[]', 'bytes32'],
            [[b'\x00' * 32] * 3, report_blob, [], [], b'\x00' * 32],
        )
        fake_json = json.dumps({"report": {"fullReport": "0x" + full_report.hex()}}).encode()

        mock_resp = MagicMock()
        mock_resp.read.return_value = fake_json
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)

        with patch("PolyAnalysis.collectors.chainlink_ds.urllib.request.urlopen", return_value=mock_resp):
            result = fetch_report_at_timestamp(
                api_key="k", api_secret="s",
                feed_id="0xABCD", timestamp=1770418800,
            )

        assert result["price"] == pytest.approx(71293.10, abs=0.01)
        assert result["observations_ts"] == 1770418800

    def test_fetch_uses_correct_path_in_auth(self):
        """Verify the REST path is passed to generate_auth_headers."""
        from eth_abi import encode

        report_blob = encode(
            ['bytes32', 'uint32', 'uint32', 'uint192', 'uint192', 'uint32', 'int192', 'int192', 'int192'],
            [b'\x00' * 32, 0, 0, 0, 0, 0, 10**18, 10**18, 10**18],
        )
        full_report = encode(
            ['bytes32[3]', 'bytes', 'bytes32[]', 'bytes32[]', 'bytes32'],
            [[b'\x00' * 32] * 3, report_blob, [], [], b'\x00' * 32],
        )
        fake_json = json.dumps({"report": {"fullReport": "0x" + full_report.hex()}}).encode()

        mock_resp = MagicMock()
        mock_resp.read.return_value = fake_json
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)

        with patch("PolyAnalysis.collectors.chainlink_ds.urllib.request.urlopen", return_value=mock_resp), \
             patch("PolyAnalysis.collectors.chainlink_ds.generate_auth_headers", wraps=generate_auth_headers) as mock_auth:
            fetch_report_at_timestamp(
                api_key="k", api_secret="s",
                feed_id="0xFEED", timestamp=1700000000,
            )
            mock_auth.assert_called_once()
            call_kwargs = mock_auth.call_args
            assert "/api/v1/reports?feedID=0xFEED&timestamp=1700000000" in str(call_kwargs)


class TestClientFetchPriceAt:
    def test_fetch_price_at_returns_price(self):
        """Client.fetch_price_at delegates to fetch_report_at_timestamp."""
        client = ChainlinkDSClient(
            api_key="k", api_secret="s",
            feed_id="0xABCD", ws_url="wss://example.com",
        )
        fake_report = {"price": 71293.10, "observations_ts": 1770418800}
        with patch("PolyAnalysis.collectors.chainlink_ds.fetch_report_at_timestamp", return_value=fake_report):
            result = client.fetch_price_at(1770418800)
        assert result == pytest.approx(71293.10)

    def test_fetch_price_at_returns_none_on_error(self):
        """Client.fetch_price_at returns None when REST API fails."""
        client = ChainlinkDSClient(
            api_key="k", api_secret="s",
            feed_id="0xABCD", ws_url="wss://example.com",
        )
        with patch("PolyAnalysis.collectors.chainlink_ds.fetch_report_at_timestamp", side_effect=Exception("timeout")):
            result = client.fetch_price_at(1770418800)
        assert result is None

    def test_fetch_price_at_rejects_timestamp_mismatch(self):
        """Returns None when REST API returns a report from a different second."""
        client = ChainlinkDSClient(
            api_key="k", api_secret="s",
            feed_id="0xABCD", ws_url="wss://example.com",
        )
        # API returns report from 2 seconds earlier (not yet published for requested ts)
        fake_report = {"price": 71059.48, "observations_ts": 1770419698}
        with patch("PolyAnalysis.collectors.chainlink_ds.fetch_report_at_timestamp", return_value=fake_report):
            result = client.fetch_price_at(1770419700)
        assert result is None
