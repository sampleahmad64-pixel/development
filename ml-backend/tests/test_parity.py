"""
NEXUS TRADING TERMINAL - MATH PARITY & INDICATORS UNIT TESTS
Verifies indicator calculation shapes, bounds, and signal confluences.
"""

import pytest
import numpy as np
import pandas as pd
from core.indicators import (
    calculate_tr,
    calculate_rma,
    calculate_supertrend,
    calculate_adx,
    calculate_rsi,
    calculate_ema,
    get_market_signals
)
from config import STRATEGY_ARCHETYPES

def generate_mock_candles(length: int = 300) -> pd.DataFrame:
    """Helper to generate consistent trending/ranging mock candle data"""
    np.random.seed(42)
    timestamps = pd.date_range(start="2026-05-24T00:00:00Z", periods=length, freq="1min")
    
    # Generate prices using a random walk with upward trend
    steps = np.random.normal(loc=0.05, scale=0.5, size=length)
    prices = 100.0 + np.cumsum(steps)
    
    opens = prices - np.random.uniform(0.1, 0.3, size=length)
    closes = prices + np.random.uniform(0.1, 0.3, size=length)
    highs = np.maximum(opens, closes) + np.random.uniform(0.2, 0.5, size=length)
    lows = np.minimum(opens, closes) - np.random.uniform(0.2, 0.5, size=length)
    volumes = np.random.uniform(10.0, 100.0, size=length)
    
    return pd.DataFrame({
        "timestamp": timestamps,
        "symbol": ["BTCUSDT"] * length,
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": volumes,
        "is_closed": [True] * length
    })

def test_true_range():
    df = generate_mock_candles(5)
    tr = calculate_tr(df)
    assert len(tr) == len(df)
    assert not tr.isna().any()
    assert (tr > 0).all()

def test_rma():
    series = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])
    rma = calculate_rma(series, 3)
    assert len(rma) == 6
    assert pd.isna(rma.iloc[0])
    assert pd.isna(rma.iloc[1])
    # SMA for index 2: (1 + 2 + 3) / 3 = 2.0
    assert rma.iloc[2] == 2.0
    # Wilder's RMA for index 3: (2.0 * 2 + 4) / 3 = 8 / 3 = 2.6666...
    assert pytest.approx(rma.iloc[3], 0.001) == 2.6666

def test_supertrend():
    df = generate_mock_candles(50)
    st = calculate_supertrend(df, atr_period=7, multiplier=2.0)
    assert len(st["supertrend"]) == len(df)
    assert len(st["direction"]) == len(df)
    
    # Check that direction contains valid outputs (+1, -1, 0)
    directions = set(st["direction"])
    assert directions.issubset({1.0, -1.0, 0.0})

def test_adx():
    df = generate_mock_candles(50)
    adx_res = calculate_adx(df, length=14)
    assert len(adx_res["adx"]) == len(df)
    assert len(adx_res["plusDI"]) == len(df)
    
    # Values should be within 0 to 100 boundary bounds, ignoring NaNs
    valid_adx = [x for x in adx_res["adx"] if x is not None and not pd.isna(x)]
    assert all(0.0 <= x <= 100.0 for x in valid_adx)

def test_rsi():
    prices = pd.Series([10.0, 10.5, 11.0, 10.8, 11.2, 11.5, 11.0, 10.5, 10.0])
    rsi = calculate_rsi(prices, length=3)
    assert len(rsi) == len(prices)
    valid_rsi = rsi.dropna()
    assert all(0.0 <= x <= 100.0 for x in valid_rsi)

def test_ema():
    prices = pd.Series([10.0, 10.2, 10.4, 10.6, 10.8])
    ema = calculate_ema(prices, length=3)
    assert len(ema) == len(prices)
    assert pd.isna(ema.iloc[0])
    assert pd.isna(ema.iloc[1])
    # SMA for first 3 items: (10.0+10.2+10.4)/3 = 10.2
    assert pytest.approx(ema.iloc[2], 0.001) == 10.2

def test_confluence_signals():
    df = generate_mock_candles(250)
    config = STRATEGY_ARCHETYPES["trend_aggressive"]
    res = get_market_signals(df, config)
    assert "signal" in res
    assert res["signal"] in ["long", "short", "neutral"]
    assert "confidence" in res
    assert 0.0 <= res["confidence"] <= 100.0

def test_master_brain_inference():
    from inference.model_manager import MasterBrainModelManager
    df = generate_mock_candles(250)
    model_manager = MasterBrainModelManager()
    predicted_archetype = model_manager.predict_archetype(df)
    assert predicted_archetype in ["trend_aggressive", "volatile_dca", "tight_ranging", "defensive_standby"]

