"""
NEXUS TRADING TERMINAL - VECTORIZED PYTHON INDICATORS
Ported from JS indicators with exact mathematical parity.
"""

import pandas as pd
import numpy as np
from config import STRATEGY_ARCHETYPES
from typing import Dict, Any, List

def get_source_price(df: pd.DataFrame, source: str = 'close') -> pd.Series:
    """Extract price source matching JS getSourcePrice"""
    if source == 'open':
        return df['open']
    elif source == 'high':
        return df['high']
    elif source == 'low':
        return df['low']
    elif source == 'close':
        return df['close']
    elif source == 'hl2':
        return (df['high'] + df['low']) / 2
    elif source == 'hlc3':
        return (df['high'] + df['low'] + df['close']) / 3
    elif source == 'ohlc4':
        return (df['open'] + df['high'] + df['low'] + df['close']) / 4
    else:
        return df['close']

def calculate_rma(series: pd.Series, period: int) -> pd.Series:
    """
    Wilder's Running Moving Average (RMA). Same as Pine Script rma().
    RMA[i] = (RMA[i-1] * (period - 1) + val[i]) / period
    """
    alpha = 1 / period
    # Pine Script/JS initialization: first non-NaN value starts standard SMA
    # Use pandas ewm with adjust=False and alpha=1/period, but we must manually seed the first SMA value.
    rma = pd.Series(index=series.index, dtype=float)
    if len(series) < period:
        return rma
    
    # Calculate initial SMA
    initial_sma = series.iloc[:period].sum() / period
    rma.iloc[period - 1] = initial_sma
    
    # Calculate remainder using running average formula
    for i in range(period, len(series)):
        rma.iloc[i] = (rma.iloc[i - 1] * (period - 1) + series.iloc[i]) / period
        
    return rma

def calculate_tr(df: pd.DataFrame) -> pd.Series:
    """Calculate True Range"""
    high = df['high']
    low = df['low']
    prev_close = df['close'].shift(1)
    
    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    tr.iloc[0] = high.iloc[0] - low.iloc[0] # First element fallback
    return tr

def calculate_supertrend(df: pd.DataFrame, atr_period: int = 7, multiplier: float = 2.0, source: str = 'close') -> Dict[str, Any]:
    """
    Calculate Supertrend indicator using RMA for ATR.
    Matches JS calculateSupertrend exactly.
    """
    if len(df) < atr_period + 1:
        empty = [0] * len(df)
        return {"trend": empty, "direction": empty, "upperBand": empty, "lowerBand": empty, "supertrend": empty, "atr": empty}

    # True Range & ATR
    tr = calculate_tr(df)
    atr = calculate_rma(tr, atr_period)
    
    src = get_source_price(df, source)
    hl2 = (df['high'] + df['low']) / 2
    
    upper_band = np.zeros(len(df))
    lower_band = np.zeros(len(df))
    supertrend = np.zeros(len(df))
    direction = np.zeros(len(df)) # +1 for uptrend, -1 for downtrend
    
    for i in range(len(df)):
        if pd.isna(atr.iloc[i]):
            upper_band[i] = np.nan
            lower_band[i] = np.nan
            supertrend[i] = np.nan
            direction[i] = 0
            continue
            
        # Basic bands
        basic_upper = hl2.iloc[i] + (multiplier * atr.iloc[i])
        basic_lower = hl2.iloc[i] - (multiplier * atr.iloc[i])
        
        if i == 0 or pd.isna(upper_band[i - 1]):
            upper_band[i] = basic_upper
            lower_band[i] = basic_lower
            direction[i] = 1 if df['close'].iloc[i] > basic_upper else -1
            supertrend[i] = lower_band[i] if direction[i] == 1 else upper_band[i]
        else:
            prev_close = df['close'].iloc[i - 1]
            
            # Upper band trailing
            if basic_upper < upper_band[i - 1] or prev_close > upper_band[i - 1]:
                upper_band[i] = basic_upper
            else:
                upper_band[i] = upper_band[i - 1]
                
            # Lower band trailing
            if basic_lower > lower_band[i - 1] or prev_close < lower_band[i - 1]:
                lower_band[i] = basic_lower
            else:
                lower_band[i] = lower_band[i - 1]
                
            # Direction & Supertrend
            prev_dir = direction[i - 1]
            if prev_dir == 1:
                direction[i] = -1 if df['close'].iloc[i] < lower_band[i] else 1
            else:
                direction[i] = 1 if df['close'].iloc[i] > upper_band[i] else -1
                
            supertrend[i] = lower_band[i] if direction[i] == 1 else upper_band[i]
            
    return {
        "trend": direction.tolist(),
        "direction": direction.tolist(),
        "upperBand": upper_band.tolist(),
        "lowerBand": lower_band.tolist(),
        "supertrend": supertrend.tolist(),
        "atr": atr.tolist()
    }

def calculate_adx(df: pd.DataFrame, length: int = 14) -> Dict[str, List[Any]]:
    """
    Calculate Average Directional Index (ADX) with exact Wilder's smoothing.
    Matches JS calculateADX exactly.
    """
    if len(df) < length + 1:
        empty = [None] * len(df)
        return {"adx": empty, "plusDI": empty, "minusDI": empty, "dx": empty}
        
    tr_values = []
    plus_dm = []
    minus_dm = []
    
    for i in range(1, len(df)):
        curr = df.iloc[i]
        prev = df.iloc[i - 1]
        
        tr = max(
            curr['high'] - curr['low'],
            abs(curr['high'] - prev['close']),
            abs(curr['low'] - prev['close'])
        )
        tr_values.append(tr)
        
        up_move = curr['high'] - prev['high']
        down_move = prev['low'] - curr['low']
        
        if up_move > down_move and up_move > 0:
            plus_dm.append(up_move)
        else:
            plus_dm.append(0)
            
        if down_move > up_move and down_move > 0:
            minus_dm.append(down_move)
        else:
            minus_dm.append(0)
            
    # Smooth using Wilder's (RMA)
    smoothed_tr = calculate_rma(pd.Series(tr_values), length)
    smoothed_plus_dm = calculate_rma(pd.Series(plus_dm), length)
    smoothed_minus_dm = calculate_rma(pd.Series(minus_dm), length)
    
    plus_di = []
    minus_di = []
    dx = []
    
    for i in range(len(smoothed_tr)):
        tr_val = smoothed_tr.iloc[i]
        if pd.isna(tr_val) or tr_val == 0:
            plus_di.append(None)
            minus_di.append(None)
            dx.append(None)
        else:
            pdi = (smoothed_plus_dm.iloc[i] / tr_val) * 100
            mdi = (smoothed_minus_dm.iloc[i] / tr_val) * 100
            plus_di.append(pdi)
            minus_di.append(mdi)
            
            di_sum = pdi + mdi
            if di_sum == 0:
                dx.append(0.0)
            else:
                dx.append((abs(pdi - mdi) / di_sum) * 100)
                
    # Filter DX to calculate ADX
    valid_dx = [x for x in dx if x is not None]
    smoothed_adx = calculate_rma(pd.Series(valid_dx), length)
    
    padded_adx = []
    adx_idx = 0
    for i in range(len(dx)):
        if dx[i] is None:
            padded_adx.append(None)
        elif adx_idx < len(smoothed_adx):
            padded_adx.append(smoothed_adx.iloc[adx_idx])
            adx_idx += 1
        else:
            padded_adx.append(None)
            
    # Prepend [None] to compensate for the shifted diff loop (index 1 to len)
    return {
        "adx": [None] + padded_adx,
        "plusDI": [None] + plus_di,
        "minusDI": [None] + minus_di,
        "dx": [None] + dx
    }

def calculate_rsi(prices: pd.Series, length: int = 14) -> pd.Series:
    """Calculate Relative Strength Index matching JS calculateRSI"""
    rsi = pd.Series(index=prices.index, dtype=float)
    if len(prices) < length + 1:
        return rsi
        
    diff = prices.diff()
    gains = diff.clip(lower=0)
    losses = (-diff).clip(lower=0)
    
    # Calculate RMA (Wilder's)
    avg_gain = calculate_rma(gains.iloc[1:], length)
    avg_loss = calculate_rma(losses.iloc[1:], length)
    
    # Push initial NaN
    rsi.iloc[0] = np.nan
    
    for i in range(len(avg_gain)):
        idx = i + 1
        gain = avg_gain.iloc[i]
        loss = avg_loss.iloc[i]
        
        if pd.isna(gain) or pd.isna(loss):
            rsi.iloc[idx] = np.nan
        elif loss == 0:
            rsi.iloc[idx] = 100.0
        else:
            rs = gain / loss
            rsi.iloc[idx] = 100 - (100 / (1 + rs))
            
    return rsi

def calculate_ema(series: pd.Series, length: int) -> pd.Series:
    """Calculate Exponential Moving Average matching JS calculateEMA"""
    ema = pd.Series(index=series.index, dtype=float)
    if len(series) < length:
        return ema
        
    multiplier = 2 / (length + 1)
    
    # First SMA
    initial_sma = series.iloc[:length].sum() / length
    ema.iloc[length - 1] = initial_sma
    
    for i in range(length, len(series)):
        ema.iloc[i] = (series.iloc[i] - ema.iloc[i - 1]) * multiplier + ema.iloc[i - 1]
        
    return ema

def calculate_vwap(df: pd.DataFrame) -> pd.Series:
    """Calculate Cumulative Volume Weighted Average Price (VWAP)"""
    typical_price = (df['high'] + df['low'] + df['close']) / 3
    tp_vol = typical_price * df['volume']
    
    cumulative_tp_vol = tp_vol.cumsum()
    cumulative_vol = df['volume'].cumsum()
    
    vwap = cumulative_tp_vol / cumulative_vol
    return vwap

def calculate_volume_ma(df: pd.DataFrame, period: int = 20) -> pd.Series:
    """Calculate Simple Moving Average of Volume"""
    return df['volume'].rolling(window=period).mean()

def get_market_signals(df: pd.DataFrame, archetype_config: Dict[str, Any]) -> Dict[str, Any]:
    """
    Evaluates all indicator values and calculates confluence scores.
    Acts as the final strategy parser driven by dynamic parameters (Archetype).
    """
    if df.empty or len(df) < 200:
        return {"signal": "neutral", "confidence": 0.0}
        
    # Extract settings from dynamic archetype config
    ind_cfg = archetype_config.get("indicators", {})
    weights = archetype_config.get("weights", {})
    min_confluence = archetype_config.get("minConfluence", 3)
    
    # 1. Supertrends
    st1 = calculate_supertrend(df, atr_period=ind_cfg.get("st1_atr", 7), multiplier=ind_cfg.get("st1_mult", 2.0))
    st2 = calculate_supertrend(df, atr_period=ind_cfg.get("st2_atr", 10), multiplier=ind_cfg.get("st2_mult", 3.0))
    st3 = calculate_supertrend(df, atr_period=ind_cfg.get("st3_atr", 14), multiplier=ind_cfg.get("st3_mult", 4.0))
    
    # 2. RSI
    rsi_vals = calculate_rsi(df['close'], length=ind_cfg.get("rsi_len", 14))
    
    # 3. ADX
    adx_res = calculate_adx(df, length=ind_cfg.get("adx_len", 14))
    
    # 4. EMA 200
    ema200 = calculate_ema(df['close'], length=200)
    
    # 5. Volume
    vol_ma = calculate_volume_ma(df, period=ind_cfg.get("vol_ma_len", 20))
    
    # 6. VWAP
    vwap = calculate_vwap(df)
    
    # --- Live Ticks Signals Evaluation ---
    curr_idx = len(df) - 1
    close_price = df['close'].iloc[curr_idx]
    
    # Setup Confluence Points
    points_long = 0
    points_short = 0
    total_weight = 0
    
    # Supertrend 1 (Fast)
    if st1['direction'][curr_idx] == 1:
        points_long += weights.get("supertrend1", 3)
    elif st1['direction'][curr_idx] == -1:
        points_short += weights.get("supertrend1", 3)
    total_weight += weights.get("supertrend1", 3)
        
    # Supertrend 2 (Medium)
    if st2['direction'][curr_idx] == 1:
        points_long += weights.get("supertrend2", 3)
    elif st2['direction'][curr_idx] == -1:
        points_short += weights.get("supertrend2", 3)
    total_weight += weights.get("supertrend2", 3)
        
    # Supertrend 3 (Slow)
    if st3['direction'][curr_idx] == 1:
        points_long += weights.get("supertrend3", 3)
    elif st3['direction'][curr_idx] == -1:
        points_short += weights.get("supertrend3", 3)
    total_weight += weights.get("supertrend3", 3)
        
    # RSI pulling back entries
    curr_rsi = rsi_vals.iloc[curr_idx]
    prev_rsi = rsi_vals.iloc[curr_idx - 1] if curr_idx > 0 else np.nan
    
    if not pd.isna(curr_rsi):
        if curr_rsi > 40 and curr_rsi < 50 and prev_rsi > 50: # pullback long
            points_long += weights.get("rsi", 2)
        elif curr_rsi > 50 and curr_rsi < 60 and prev_rsi < 50: # pullback short
            points_short += weights.get("rsi", 2)
        total_weight += weights.get("rsi", 2)
            
    # ADX strong trend filter
    curr_adx = adx_res['adx'][curr_idx]
    curr_pdi = adx_res['plusDI'][curr_idx]
    curr_mdi = adx_res['minusDI'][curr_idx]
    
    if curr_adx is not None and curr_pdi is not None and curr_mdi is not None:
        if curr_adx > ind_cfg.get("adx_threshold", 20):
            if curr_pdi > curr_mdi:
                points_long += weights.get("adx", 2)
            else:
                points_short += weights.get("adx", 2)
        total_weight += weights.get("adx", 2)
                
    # EMA 200 Acceptance
    curr_ema = ema200.iloc[curr_idx]
    prev_ema = ema200.iloc[curr_idx - 1] if curr_idx > 0 else np.nan
    
    if not pd.isna(curr_ema) and not pd.isna(prev_ema):
        slope = curr_ema - prev_ema
        if close_price > curr_ema and slope > 0:
            points_long += weights.get("ema200", 2)
        elif close_price < curr_ema and slope < 0:
            points_short += weights.get("ema200", 2)
        total_weight += weights.get("ema200", 2)
            
    # VWAP
    curr_vwap = vwap.iloc[curr_idx]
    if not pd.isna(curr_vwap):
        if close_price > curr_vwap:
            points_long += weights.get("vwap", 1)
        else:
            points_short += weights.get("vwap", 1)
        total_weight += weights.get("vwap", 1)
            
    # Volume Confirmations
    curr_vol = df['volume'].iloc[curr_idx]
    curr_vol_ma = vol_ma.iloc[curr_idx]
    if not pd.isna(curr_vol_ma):
        if curr_vol > curr_vol_ma * ind_cfg.get("vol_mult", 1.5):
            # Volume boost reinforces the active direction
            if points_long > points_short:
                points_long += weights.get("volume", 1)
            elif points_short > points_long:
                points_short += weights.get("volume", 1)
        total_weight += weights.get("volume", 1)
                
    # Final Decision Confluence Math
    score_long = (points_long / total_weight) * 100 if total_weight > 0 else 0.0
    score_short = (points_short / total_weight) * 100 if total_weight > 0 else 0.0
    
    signal = "neutral"
    confidence = 0.0
    
    min_confidence_pct = (min_confluence / total_weight) * 100 if total_weight > 0 else 50.0
    
    if score_long > score_short and score_long >= min_confidence_pct:
        signal = "long"
        confidence = score_long
    elif score_short > score_long and score_short >= min_confidence_pct:
        signal = "short"
        confidence = score_short
        
    return {
        "signal": signal,
        "confidence": confidence,
        "price": close_price,
        "rsi": curr_rsi,
        "adx": curr_adx,
        "ema200": curr_ema,
        "st1_direction": st1['direction'][curr_idx],
        "st2_direction": st2['direction'][curr_idx],
        "st3_direction": st3['direction'][curr_idx]
    }

def get_all_market_signals(df: pd.DataFrame, archetype_config: Dict[str, Any]) -> List[str]:
    """
    Vectorized indicator and confluence calculation for the ENTIRE candles DataFrame.
    Returns a list of signals ('long' | 'short' | 'neutral') for each candle index.
    """
    length = len(df)
    signals = ["neutral"] * length
    if length < 200:
        return signals
        
    ind_cfg = archetype_config.get("indicators", {})
    weights = archetype_config.get("weights", {})
    min_confluence = archetype_config.get("minConfluence", 3)
    
    # Pre-calculate indicators vectorized
    st1 = calculate_supertrend(df, atr_period=ind_cfg.get("st1_atr", 7), multiplier=ind_cfg.get("st1_mult", 2.0))
    st2 = calculate_supertrend(df, atr_period=ind_cfg.get("st2_atr", 10), multiplier=ind_cfg.get("st2_mult", 3.0))
    st3 = calculate_supertrend(df, atr_period=ind_cfg.get("st3_atr", 14), multiplier=ind_cfg.get("st3_mult", 4.0))
    rsi_vals = calculate_rsi(df['close'], length=ind_cfg.get("rsi_len", 14))
    rsi_arr = rsi_vals.values
    adx_res = calculate_adx(df, length=ind_cfg.get("adx_len", 14))
    ema200 = calculate_ema(df['close'], length=200)
    vwap = calculate_vwap(df)
    vol_ma = calculate_volume_ma(df, period=ind_cfg.get("vol_ma_len", 20))
    
    close_prices = df['close'].values
    volumes = df['volume'].values
    st1_dirs = st1['direction']
    st2_dirs = st2['direction']
    st3_dirs = st3['direction']
    adx_vals = adx_res['adx']
    pdi_vals = adx_res['plusDI']
    mdi_vals = adx_res['minusDI']
    ema200_vals = ema200.values
    vwap_vals = vwap.values
    vol_ma_vals = vol_ma.values
    
    # Pre-calculate confluence signals for each index i
    for i in range(200, length):
        points_long = 0
        points_short = 0
        total_weight = 0
        
        # Supertrend 1
        if st1_dirs[i] == 1:
            points_long += weights.get("supertrend1", 3)
        elif st1_dirs[i] == -1:
            points_short += weights.get("supertrend1", 3)
        total_weight += weights.get("supertrend1", 3)
            
        # Supertrend 2
        if st2_dirs[i] == 1:
            points_long += weights.get("supertrend2", 3)
        elif st2_dirs[i] == -1:
            points_short += weights.get("supertrend2", 3)
        total_weight += weights.get("supertrend2", 3)
            
        # Supertrend 3
        if st3_dirs[i] == 1:
            points_long += weights.get("supertrend3", 3)
        elif st3_dirs[i] == -1:
            points_short += weights.get("supertrend3", 3)
        total_weight += weights.get("supertrend3", 3)
            
        # RSI
        curr_rsi = rsi_arr[i]
        prev_rsi = rsi_arr[i - 1]
        if not pd.isna(curr_rsi) and not pd.isna(prev_rsi):
            if curr_rsi > 40 and curr_rsi < 50 and prev_rsi > 50:
                points_long += weights.get("rsi", 2)
            elif curr_rsi > 50 and curr_rsi < 60 and prev_rsi < 50:
                points_short += weights.get("rsi", 2)
            total_weight += weights.get("rsi", 2)
                
        # ADX
        curr_adx = adx_vals[i]
        curr_pdi = pdi_vals[i]
        curr_mdi = mdi_vals[i]
        if curr_adx is not None and curr_pdi is not None and curr_mdi is not None:
            if curr_adx > ind_cfg.get("adx_threshold", 20):
                if curr_pdi > curr_mdi:
                    points_long += weights.get("adx", 2)
                else:
                    points_short += weights.get("adx", 2)
            total_weight += weights.get("adx", 2)
                    
        # EMA 200
        curr_ema = ema200_vals[i]
        prev_ema = ema200_vals[i - 1]
        if not pd.isna(curr_ema) and not pd.isna(prev_ema):
            slope = curr_ema - prev_ema
            if close_prices[i] > curr_ema and slope > 0:
                points_long += weights.get("ema200", 2)
            elif close_prices[i] < curr_ema and slope < 0:
                points_short += weights.get("ema200", 2)
            total_weight += weights.get("ema200", 2)
                
        # VWAP
        curr_vwap = vwap_vals[i]
        if not pd.isna(curr_vwap):
            if close_prices[i] > curr_vwap:
                points_long += weights.get("vwap", 1)
            else:
                points_short += weights.get("vwap", 1)
            total_weight += weights.get("vwap", 1)
                
        # Volume
        curr_vol = volumes[i]
        curr_vol_ma = vol_ma_vals[i]
        if not pd.isna(curr_vol_ma):
            if curr_vol > curr_vol_ma * ind_cfg.get("vol_mult", 1.5):
                if points_long > points_short:
                    points_long += weights.get("volume", 1)
                elif points_short > points_long:
                    points_short += weights.get("volume", 1)
            total_weight += weights.get("volume", 1)
                    
        # Decision
        score_long = (points_long / total_weight) * 100 if total_weight > 0 else 0.0
        score_short = (points_short / total_weight) * 100 if total_weight > 0 else 0.0
        min_conf = (min_confluence / total_weight) * 100 if total_weight > 0 else 50.0
        
        if score_long > score_short and score_long >= min_conf:
            signals[i] = "long"
        elif score_short > score_long and score_short >= min_conf:
            signals[i] = "short"
            
    return signals

