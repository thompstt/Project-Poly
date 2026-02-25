"""HTTP client with retry logic and rate limiting."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Union

import requests
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from config import (
    APP_NAME,
    APP_VERSION,
    MAX_RETRIES,
    REQUEST_TIMEOUT,
    RETRY_BACKOFF_FACTOR,
)

logger = logging.getLogger(__name__)


class APIError(Exception):
    """Base exception for API errors."""

    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


class RateLimitError(APIError):
    """Raised when rate limited by the API."""

    pass


class NetworkError(APIError):
    """Raised for network-related errors."""

    pass


class APIClient:
    """HTTP client with automatic retry and error handling."""

    def __init__(self, base_url: str, timeout: int = REQUEST_TIMEOUT):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/json",
            "User-Agent": f"{APP_NAME}/{APP_VERSION}",
        })

    @retry(
        retry=retry_if_exception_type((requests.Timeout, requests.ConnectionError)),
        stop=stop_after_attempt(MAX_RETRIES),
        wait=wait_exponential(multiplier=RETRY_BACKOFF_FACTOR, min=1, max=30),
        reraise=True,
    )
    def _request(
        self,
        method: str,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> Union[Dict[str, Any], List[Any]]:
        """Make an HTTP request with retry logic.

        Args:
            method: HTTP method (GET, POST, etc.)
            endpoint: API endpoint path
            params: Query parameters

        Returns:
            Parsed JSON response

        Raises:
            RateLimitError: When rate limited (429)
            APIError: For other API errors
            NetworkError: For connection issues
        """
        url = f"{self.base_url}{endpoint}"
        logger.debug(f"Request: {method} {url} params={params}")

        try:
            response = self.session.request(
                method=method,
                url=url,
                params=params,
                timeout=self.timeout,
            )

            logger.debug(f"Response: {response.status_code}")

            if response.status_code == 429:
                logger.warning("Rate limited by API")
                raise RateLimitError("Rate limited", status_code=429)

            if response.status_code >= 400:
                error_msg = f"API error: {response.status_code}"
                try:
                    error_data = response.json()
                    error_msg = f"{error_msg} - {error_data}"
                except Exception:
                    error_msg = f"{error_msg} - {response.text[:200]}"
                logger.error(error_msg)
                raise APIError(error_msg, status_code=response.status_code)

            return response.json()

        except requests.Timeout as e:
            logger.error(f"Request timeout: {url}")
            raise NetworkError(f"Request timeout: {url}") from e

        except requests.ConnectionError as e:
            logger.error(f"Connection error: {url}")
            raise NetworkError(f"Connection failed: {url}") from e

    def get(
        self,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> Union[Dict[str, Any], List[Any]]:
        """Make a GET request.

        Args:
            endpoint: API endpoint path
            params: Query parameters

        Returns:
            Parsed JSON response
        """
        return self._request("GET", endpoint, params=params)

    def close(self) -> None:
        """Close the session."""
        self.session.close()

    def __enter__(self) -> "APIClient":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
