"""Tests for the API client."""

import pytest
from unittest.mock import MagicMock, patch

from api.client import APIClient, APIError, NetworkError, RateLimitError


class TestAPIClient:
    """Tests for APIClient class."""

    def test_init(self):
        """Test client initialization."""
        client = APIClient("https://api.example.com")
        assert client.base_url == "https://api.example.com"
        assert client.timeout == 30

    def test_init_strips_trailing_slash(self):
        """Test that trailing slash is stripped from base URL."""
        client = APIClient("https://api.example.com/")
        assert client.base_url == "https://api.example.com"

    @patch("api.client.requests.Session.request")
    def test_get_success(self, mock_request):
        """Test successful GET request."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"data": "test"}
        mock_request.return_value = mock_response

        client = APIClient("https://api.example.com")
        result = client.get("/endpoint", params={"key": "value"})

        assert result == {"data": "test"}
        mock_request.assert_called_once()
        call_kwargs = mock_request.call_args[1]
        assert call_kwargs["method"] == "GET"
        assert call_kwargs["url"] == "https://api.example.com/endpoint"
        assert call_kwargs["params"] == {"key": "value"}

    @patch("api.client.requests.Session.request")
    def test_get_rate_limit_error(self, mock_request):
        """Test handling of rate limit (429) response."""
        mock_response = MagicMock()
        mock_response.status_code = 429
        mock_request.return_value = mock_response

        client = APIClient("https://api.example.com")

        with pytest.raises(RateLimitError) as exc_info:
            client.get("/endpoint")

        assert exc_info.value.status_code == 429

    @patch("api.client.requests.Session.request")
    def test_get_api_error(self, mock_request):
        """Test handling of API error response."""
        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_response.json.return_value = {"error": "Server error"}
        mock_request.return_value = mock_response

        client = APIClient("https://api.example.com")

        with pytest.raises(APIError) as exc_info:
            client.get("/endpoint")

        assert exc_info.value.status_code == 500

    @patch("api.client.requests.Session.request")
    def test_context_manager(self, mock_request):
        """Test client as context manager."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = []
        mock_request.return_value = mock_response

        with APIClient("https://api.example.com") as client:
            result = client.get("/test")
            assert result == []


class TestAPIErrors:
    """Tests for API error classes."""

    def test_api_error(self):
        """Test APIError initialization."""
        error = APIError("Test error", status_code=400)
        assert str(error) == "Test error"
        assert error.status_code == 400

    def test_rate_limit_error(self):
        """Test RateLimitError."""
        error = RateLimitError("Rate limited", status_code=429)
        assert isinstance(error, APIError)
        assert error.status_code == 429

    def test_network_error(self):
        """Test NetworkError."""
        error = NetworkError("Connection failed")
        assert isinstance(error, APIError)
        assert error.status_code is None
