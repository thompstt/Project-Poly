"""Tests for configuration."""

from pathlib import Path

from PolyAnalysis.config import Config


def test_config_defaults():
    """Test that Config has sensible defaults."""
    config = Config()

    assert config.db_path == Path("data/polyanalysis.db")
    assert config.collection_interval == 1
    assert config.gamma_api_url == "https://gamma-api.polymarket.com"
    assert config.clob_api_url == "https://clob.polymarket.com"


def test_config_custom_values():
    """Test that Config accepts custom values."""
    config = Config(
        db_path=Path("/tmp/test.db"),
        collection_interval=60
    )

    assert config.db_path == Path("/tmp/test.db")
    assert config.collection_interval == 60


def test_config_chainlink_ds_defaults():
    """Test Chainlink Data Streams configuration defaults."""
    config = Config()
    assert isinstance(config.chainlink_ds_api_key, str)
    assert isinstance(config.chainlink_ds_api_secret, str)
    assert config.chainlink_ds_ws_url == "wss://ws.dataengine.chain.link"
    assert config.chainlink_ds_feed_id.startswith("0x")
    assert config.price_stale_seconds == 10


def test_config_has_slug_template():
    config = Config()
    assert config.slug_template_btc_15m == "btc-updown-15m-{ts}"


def test_config_has_gamma_events_url():
    config = Config()
    assert "gamma-api.polymarket.com" in config.gamma_api_url


def test_config_indicator_defaults():
    config = Config()
    assert config.ema_span == 20
    assert config.momentum_lookback == 20


def test_config_hysteresis_defaults():
    config = Config()
    assert config.hysteresis_cooldown_seconds == 30.0
    assert config.hysteresis_cooldown_enter_seconds == 10.0
    assert config.hysteresis_smoothing_alpha == 0.3


def test_ev_kelly_config_defaults():
    """New EV-Kelly parameters have correct defaults."""
    cfg = Config()
    assert cfg.kelly_fraction == 0.25
    assert cfg.min_edge == 0.03
    assert cfg.kelly_full_threshold == 0.04
    assert cfg.kelly_small_threshold == 0.01
    assert cfg.momentum_scale == 0.20
    assert cfg.momentum_max_logit == 0.15
    assert cfg.t_floor_seconds == 30.0
    assert cfg.blend_start_seconds == 180.0
    assert cfg.blend_end_seconds == 60.0
    # Hysteresis adapted for Kelly-fraction scale
    assert cfg.hysteresis_entry_threshold == 0.04
    assert cfg.hysteresis_exit_threshold == 0.005
    assert cfg.hysteresis_flip_premium == 0.03
