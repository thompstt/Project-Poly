"""Configuration constants for PolyScraper."""

from enum import Enum
from pathlib import Path

# Application Info
APP_NAME = "PolyScraper"
APP_VERSION = "1.0.0"

# API Base URLs
DATA_API_BASE_URL = "https://data-api.polymarket.com"
GAMMA_API_BASE_URL = "https://gamma-api.polymarket.com"

# API Endpoints
LEADERBOARD_ENDPOINT = "/v1/leaderboard"
MARKETS_ENDPOINT = "/markets"
POSITIONS_ENDPOINT = "/positions"
CLOSED_POSITIONS_ENDPOINT = "/v1/closed-positions"
ACTIVITY_ENDPOINT = "/activity"

# Request Configuration
REQUEST_TIMEOUT = 30  # seconds
MAX_RETRIES = 3
RETRY_BACKOFF_FACTOR = 2  # exponential backoff multiplier

# Rate Limits (requests per 10 seconds)
RATE_LIMIT_LEADERBOARD = 1000
RATE_LIMIT_MARKETS = 300
RATE_LIMIT_POSITIONS = 150
RATE_LIMIT_ACTIVITY = 200

# API Limits
MAX_LEADERBOARD_PER_REQUEST = 50
MAX_POSITIONS_PER_REQUEST = 500
MAX_CLOSED_POSITIONS_PER_REQUEST = 50
MAX_ACTIVITY_PER_REQUEST = 500
DEFAULT_LEADERBOARD_LIMIT = 100

# Logging
LOG_DIR = Path.home() / ".polyscraper" / "logs"
LOG_FILE = LOG_DIR / "polyscraper.log"
LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"


class Category(str, Enum):
    """Leaderboard categories."""
    OVERALL = "OVERALL"
    POLITICS = "POLITICS"
    SPORTS = "SPORTS"
    CRYPTO = "CRYPTO"
    CULTURE = "CULTURE"
    WEATHER = "WEATHER"
    ECONOMICS = "ECONOMICS"
    TECH = "TECH"
    FINANCE = "FINANCE"


class TimePeriod(str, Enum):
    """Time period filters."""
    DAY = "DAY"
    WEEK = "WEEK"
    MONTH = "MONTH"
    ALL = "ALL"


class OrderBy(str, Enum):
    """Leaderboard sort options."""
    PNL = "PNL"
    VOLUME = "VOL"
