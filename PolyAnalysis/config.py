"""Configuration for PolyAnalysis."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class MarketDurationConfig:
    """Parameters that vary by market duration (5m vs 15m)."""

    duration_seconds: int = 900
    slug_template: str = "btc-updown-15m-{ts}"

    # EV-Kelly tuning
    vol_scaling_factor: float = 1.4
    startup_delay_seconds: float = 60.0
    gap_confirmation_seconds: float = 30.0
    blend_start_seconds: float = 180.0
    blend_end_seconds: float = 60.0
    t_floor_seconds: float = 30.0

    # Price gate (per-duration override; None = use global Config.max_entry_price)
    max_entry_price: float = None

    # Per-duration overrides (None = use global Config fallback)
    p_blended_cap: Optional[float] = None
    min_btc_gap_usd: Optional[float] = None
    gap_confirmation_enabled: Optional[bool] = None

    # Hold-to-resolution
    hold_to_resolution_time_remaining: float = 300.0


@dataclass
class Config:
    """PolyAnalysis configuration."""

    # Database
    db_path: Path = Path("data/polyanalysis.db")

    # Collection
    collection_interval: int = 1  # seconds

    # API endpoints
    gamma_api_url: str = "https://gamma-api.polymarket.com"
    clob_api_url: str = "https://clob.polymarket.com"

    # Market filters — slug template constructs deterministic event URLs:
    # btc-updown-{duration}-{unix_timestamp}
    slug_template_btc_15m: str = "btc-updown-15m-{ts}"

    # Per-duration configs
    market_15m: MarketDurationConfig = field(default_factory=lambda: MarketDurationConfig(
        duration_seconds=900,
        slug_template="btc-updown-15m-{ts}",
        vol_scaling_factor=1.4,
        startup_delay_seconds=60.0,
        gap_confirmation_seconds=30.0,
        blend_start_seconds=180.0,
        blend_end_seconds=60.0,
        t_floor_seconds=30.0,
        p_blended_cap=0.75,
        min_btc_gap_usd=10.0,
        gap_confirmation_enabled=True,
        hold_to_resolution_time_remaining=300.0,
    ))
    market_5m: MarketDurationConfig = field(default_factory=lambda: MarketDurationConfig(
        duration_seconds=300,
        slug_template="btc-updown-5m-{ts}",
        vol_scaling_factor=1.2,             # tighter BS → more selective (test 1.0-1.4 grid)
        startup_delay_seconds=40.0,         # was 25s; 2 early entries at 37s/41s both lost
        gap_confirmation_seconds=20.0,      # was 12s; proportional to 30s/900s for 15m
        max_entry_price=1.00,               # no price gate for now
        blend_start_seconds=90.0,
        blend_end_seconds=30.0,
        t_floor_seconds=15.0,
        p_blended_cap=0.75,                 # best $/trade + PF in backtest combo grid
        min_btc_gap_usd=25.0,              # backtest: +$850 PnL, 73.4% WR, 1.51 PF
        gap_confirmation_enabled=False,     # net negative in 5m (-$126, 54% accuracy)
        hold_to_resolution_time_remaining=120.0,
    ))
    enabled_durations: list = field(default_factory=lambda: ["15m", "5m"])

    # Chainlink Data Streams — authoritative BTC/USD price source
    # Set CHAINLINK_DS_API_KEY and CHAINLINK_DS_API_SECRET in your environment or .env
    chainlink_ds_api_key: str = field(default_factory=lambda: os.environ.get("CHAINLINK_DS_API_KEY", ""))
    chainlink_ds_api_secret: str = field(default_factory=lambda: os.environ.get("CHAINLINK_DS_API_SECRET", ""))
    chainlink_ds_ws_url: str = "wss://ws.dataengine.chain.link"
    chainlink_ds_feed_id: str = "0x00039d9e45394f473ab1f050a1b963e6b05351e52d71e507509ada0c95ed75b8"
    price_stale_seconds: int = 10

    # Indicator parameters
    ema_span: int = 20
    momentum_lookback: int = 20

    # EV-Kelly engine
    kelly_fraction: float = 0.25                                   # fractional Kelly multiplier
    vol_scaling_factor: float = 1.4                                    # V4 optimum (was 1.8); tighter BS → fewer, higher-edge entries
    startup_delay_seconds: float = 60.0                                # no entries in first 60s of market
    hold_to_resolution_price_threshold: float = 0.95                  # market price threshold for hold override
    hold_to_resolution_distance_usd: float = 125.0                    # min BTC-strike gap for hold override
    hold_to_resolution_time_remaining: float = 300.0                  # hold override in last 5 min (was 2 min)
    min_edge: float = 0.03                                         # minimum tradeable edge (must exceed fees)
    kelly_full_threshold: float = 0.04                             # Kelly fraction → FULL position
    kelly_small_threshold: float = 0.01                            # Kelly fraction → SMALL position
    momentum_scale: float = 0.20                                   # wider normalization range (was 0.10)
    momentum_max_logit: float = 0.15                               # max log-odds adjustment from momentum
    t_floor_seconds: float = 30.0                                  # time floor preventing z-score explosion
    blend_start_seconds: float = 180.0                             # start blending model with market (3 min)
    blend_end_seconds: float = 60.0                                # fully trust market (1 min)
    p_blended_cap: Optional[float] = 0.75                           # cap p_blended to fix model overconfidence

    # Hysteresis (adapted for Kelly-fraction scale)
    hysteresis_entry_threshold: float = 0.04                       # matches kelly_full_threshold
    hysteresis_exit_threshold: float = 0.005                       # ~1% raw edge — signal fading
    hysteresis_cooldown_seconds: float = 30.0                      # cooldown after state transitions
    hysteresis_cooldown_enter_seconds: float = 10.0                # shorter cooldown for entry from WAIT
    hysteresis_smoothing_alpha: float = 0.3                        # EMA smoothing for signal noise
    hysteresis_flip_premium: float = 0.03                          # extra threshold to flip YES↔NO

    # Position manager
    min_hold_seconds: float = 60.0                                 # minimum hold before exit allowed
    model_spread: bool = True                                      # model spread in execution pricing

    # Liquidity checker
    clob_api_base_url: str = "https://clob.polymarket.com"
    liquidity_min_usdc: float = 100.0                              # minimum depth required
    liquidity_max_slippage_pct: float = 3.0                        # max acceptable slippage
    liquidity_max_spread_pct: float = 5.0                          # max acceptable spread
    liquidity_use_mock_fallback: bool = True                       # fall back to mock on API failure

    # Paper Trader
    paper_trader_starting_balance: float = 1000.0
    paper_trader_full_position_size: float = 50.0
    paper_trader_small_position_size: float = 25.0
    paper_trader_max_positions_per_market: int = 1
    paper_trader_max_total_entries_per_market: int = 2              # max total entries (allows one flip)
    paper_trader_max_concurrent_positions: int = 5
    paper_trader_enabled_on_start: bool = False
    kelly_sizing_enabled: bool = False                               # False = fixed $50/$25, True = dynamic Kelly
    kelly_max_bet_fraction: float = 0.05                             # cap at 5% of bankroll per trade
    kelly_min_bet_usd: float = 5.0                                   # floor to avoid dust trades

    # YES-only strategy (Feb 2026 — NO side calibration systematically wrong)
    yes_only_mode: bool = True                           # skip all NO entries
    max_entry_price: float = 1.00                        # no price gate; vol 1.4 already selective enough
    min_btc_gap_usd: Optional[float] = 10.0               # min BTC-strike gap for YES entries

    # Gap confirmation window (A2 variant from backtest V2)
    gap_confirmation_seconds: float = 30.0               # confirmation window duration
    gap_confirmation_enabled: bool = True                # opt-in; enable explicitly in production

    # Resolution
    resolution_grace_seconds: float = 60.0              # wait after event_end before first CLOB poll
    resolution_retry_interval: float = 20.0             # seconds between CLOB resolution retries
    resolution_max_retries: int = 20                    # max retries before Chainlink fallback (~10 min)

    def get_duration_config(self, duration_seconds: int) -> MarketDurationConfig:
        """Look up the MarketDurationConfig for a given duration.

        Args:
            duration_seconds: Market duration in seconds (300 or 900).

        Returns:
            The matching MarketDurationConfig.

        Raises:
            ValueError: If no config exists for the given duration.
        """
        if duration_seconds == 900:
            return self.market_15m
        if duration_seconds == 300:
            return self.market_5m
        raise ValueError(f"No duration config for {duration_seconds}s")

    def get_enabled_duration_configs(self) -> list:
        """Return MarketDurationConfig instances for all enabled durations."""
        mapping = {"15m": self.market_15m, "5m": self.market_5m}
        return [mapping[d] for d in self.enabled_durations if d in mapping]
