"""Tests for indicator calculator functions."""

import math
import pytest

from datetime import datetime

from PolyAnalysis.indicators.calculator import (
    es_anchor_probability,
    distance_to_strike_pct,
    volatility_adjusted_distance,
    normalized_time_remaining,
    probability_decay_rate,
    ema,
    ema_trend,
    btc_momentum,
    volume_trend_ratio,
)


# --- es_anchor_probability ---

def test_es_anchor_atm():
    """At-the-money with moderate vol/time => ~0.5."""
    result = es_anchor_probability(spot=100_000, strike=100_000, vol=0.5, time_to_expiry=0.1)
    assert 0.45 < result < 0.55


def test_es_anchor_deep_itm():
    """Spot well above strike => probability near 1."""
    result = es_anchor_probability(spot=120_000, strike=100_000, vol=0.5, time_to_expiry=0.01)
    assert result > 0.99


def test_es_anchor_deep_otm():
    """Spot well below strike => probability near 0."""
    result = es_anchor_probability(spot=80_000, strike=100_000, vol=0.5, time_to_expiry=0.01)
    assert result < 0.01


def test_es_anchor_expired_itm():
    """time <= 0, spot > strike => 1.0."""
    assert es_anchor_probability(spot=101_000, strike=100_000, vol=0.5, time_to_expiry=0.0) == 1.0
    assert es_anchor_probability(spot=101_000, strike=100_000, vol=0.5, time_to_expiry=-1.0) == 1.0


def test_es_anchor_expired_otm():
    """time <= 0, spot < strike => 0.0."""
    assert es_anchor_probability(spot=99_000, strike=100_000, vol=0.5, time_to_expiry=0.0) == 0.0


def test_es_anchor_expired_atm():
    """time <= 0, spot == strike => 0.0 (not strictly greater)."""
    assert es_anchor_probability(spot=100_000, strike=100_000, vol=0.5, time_to_expiry=0.0) == 0.0


# --- distance_to_strike_pct ---

def test_distance_to_strike_positive():
    assert distance_to_strike_pct(btc_price=105_000, strike=100_000) == pytest.approx(5.0)


def test_distance_to_strike_negative():
    assert distance_to_strike_pct(btc_price=95_000, strike=100_000) == pytest.approx(-5.0)


def test_distance_to_strike_zero_strike():
    with pytest.raises(ValueError):
        distance_to_strike_pct(btc_price=100_000, strike=0)


# --- volatility_adjusted_distance ---

def test_vol_adjusted_distance_basic():
    # ln(105000/100000) / (0.5 * sqrt(1.0)) ≈ 0.04879 / 0.5 ≈ 0.09758
    result = volatility_adjusted_distance(btc_price=105_000, strike=100_000, vol=0.5, time_to_expiry=1.0)
    expected = math.log(105_000 / 100_000) / (0.5 * math.sqrt(1.0))
    assert result == pytest.approx(expected)


def test_vol_adjusted_distance_zero_vol():
    with pytest.raises(ValueError):
        volatility_adjusted_distance(btc_price=105_000, strike=100_000, vol=0.0)


def test_vol_adjusted_distance_zero_strike():
    with pytest.raises(ValueError):
        volatility_adjusted_distance(btc_price=105_000, strike=0, vol=0.5)


# --- normalized_time_remaining ---

def test_normalized_time_remaining_midway():
    start = datetime(2026, 1, 1)
    end = datetime(2026, 1, 3)
    now = datetime(2026, 1, 2)
    assert normalized_time_remaining(now, start, end) == pytest.approx(0.5)


def test_normalized_time_remaining_past_end():
    start = datetime(2026, 1, 1)
    end = datetime(2026, 1, 2)
    now = datetime(2026, 1, 5)
    assert normalized_time_remaining(now, start, end) == 0.0


def test_normalized_time_remaining_before_start():
    start = datetime(2026, 1, 2)
    end = datetime(2026, 1, 3)
    now = datetime(2026, 1, 1)
    assert normalized_time_remaining(now, start, end) == 1.0


def test_normalized_time_remaining_zero_duration():
    t = datetime(2026, 1, 1)
    assert normalized_time_remaining(t, t, t) == 0.0


# --- probability_decay_rate ---

def test_probability_decay_rate_atm_moderate_vol():
    # ATM: term1=0 but term2 = -σ/(2√T) is non-zero => negative decay
    rate = probability_decay_rate(100_000, 100_000, 0.6, 0.1)
    assert rate < 0.0


def test_probability_decay_rate_nonzero():
    rate = probability_decay_rate(105_000, 100_000, 0.6, 0.1)
    assert rate != 0.0
    assert isinstance(rate, float)


def test_probability_decay_rate_deep_itm():
    rate = probability_decay_rate(200_000, 100_000, 0.6, 1.0)
    assert isinstance(rate, float)


def test_probability_decay_rate_zero_time():
    assert probability_decay_rate(100_000, 100_000, 0.6, 0.0) == 0.0


def test_probability_decay_rate_same_price():
    # ATM: still non-zero due to term2
    rate = probability_decay_rate(100_000, 100_000, 0.6, 0.5)
    assert rate < 0.0


# --- ema ---

def test_ema_single_value():
    assert ema([42.0]) == pytest.approx(42.0)


def test_ema_constant_series():
    assert ema([100.0] * 50, span=20) == pytest.approx(100.0)


def test_ema_trending_up():
    prices = list(range(1, 52))  # 1..51
    result = ema([float(p) for p in prices], span=20)
    assert result < prices[-1]  # EMA lags behind


def test_ema_empty_raises():
    with pytest.raises(ValueError):
        ema([])


# --- ema_trend ---

def test_ema_trend_up():
    assert ema_trend(1.005, 1.000, threshold=0.001) == "Up"


def test_ema_trend_down():
    assert ema_trend(0.995, 1.000, threshold=0.001) == "Down"


def test_ema_trend_flat():
    assert ema_trend(1.0005, 1.000, threshold=0.001) == "Flat"


# --- btc_momentum ---

def test_btc_momentum_positive():
    prices = [100.0] * 20 + [110.0]
    assert btc_momentum(prices, lookback=20) == pytest.approx(10.0)


def test_btc_momentum_negative():
    prices = [100.0] * 20 + [90.0]
    assert btc_momentum(prices, lookback=20) == pytest.approx(-10.0)


def test_btc_momentum_insufficient_data():
    with pytest.raises(ValueError):
        btc_momentum([100.0] * 20, lookback=20)


# --- volume_trend_ratio ---

def test_volume_trend_ratio_double():
    assert volume_trend_ratio(200.0, 100.0) == pytest.approx(2.0)


def test_volume_trend_ratio_zero_avg():
    assert volume_trend_ratio(100.0, 0.0) == 0.0
