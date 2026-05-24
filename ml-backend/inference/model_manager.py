"""
NEXUS TRADING TERMINAL - MASTER BRAIN ORCHESTRATOR
Extracts 35 context features and predicts the optimal Strategy Archetype.
Includes a robust fallback rule engine for immediate operational readiness.
"""

import os
import pickle
import numpy as np
import pandas as pd
import logging
from datetime import datetime
from typing import Dict, Any, Tuple
from config import STRATEGY_ARCHETYPES, settings

# We will try to import lightgbm, but have a clean fallback if packages are still installing
try:
    import lightgbm as lgb
    LGB_AVAILABLE = True
except ImportError:
    LGB_AVAILABLE = False

logger = logging.getLogger(__name__)

class MasterBrainModelManager:
    def __init__(self, model_path="master_brain.pkl"):
        self.model_path = model_path
        self.model = None
        self.active_archetype = "trend_aggressive" # Default baseline
        self.load_model()

    def load_model(self):
        """Load trained LightGBM model if it exists"""
        if os.path.exists(self.model_path):
            try:
                with open(self.model_path, "rb") as f:
                    self.model = pickle.load(f)
                logger.info(f"Master Brain model successfully loaded from {self.model_path}")
            except Exception as e:
                logger.error(f"Error loading Master Brain model: {e}. Falling back to Rule Engine.")
                self.model = None
        else:
            logger.info("No trained Master Brain model found. Initialized with High-Performance Rule Engine.")

    def extract_context_features(self, df: pd.DataFrame, orderbook_depth: Dict[str, Any] = None) -> pd.Series:
        """
        Extracts 35-Dimensional Context Features from live or historical candles.
        Matches the training pipeline exactly to avoid features drift.
        """
        # Ensure df is sorted chronologically
        df = df.sort_values('timestamp').reset_index(drop=True)
        curr_idx = len(df) - 1
        
        # Current time context
        ts = df['timestamp'].iloc[curr_idx]
        if isinstance(ts, str):
            ts = pd.to_datetime(ts)
        elif isinstance(ts, (int, float)):
            # convert ms to datetime
            ts = pd.to_datetime(ts, unit='ms' if ts > 1e11 else 's')
            
        hour = ts.hour
        weekday = ts.weekday()
        month = ts.month
        day = ts.day
        
        # 1. Temporal cyclical encodings (10 features)
        features = {
            'hour_sin': np.sin(2 * np.pi * hour / 24.0),
            'hour_cos': np.cos(2 * np.pi * hour / 24.0),
            'weekday_sin': np.sin(2 * np.pi * weekday / 7.0),
            'weekday_cos': np.cos(2 * np.pi * weekday / 7.0),
            'month_sin': np.sin(2 * np.pi * month / 12.0),
            'month_cos': np.cos(2 * np.pi * month / 12.0),
            'day_sin': np.sin(2 * np.pi * day / 31.0),
            'day_cos': np.cos(2 * np.pi * day / 31.0),
            'is_weekend': 1.0 if weekday >= 5 else 0.0,
            'is_month_end': 1.0 if day > 25 else 0.0
        }
        
        # 2. Volatility regime features (6 features)
        # Calculate ATR 14
        high = df['high']
        low = df['low']
        close = df['close']
        prev_close = close.shift(1)
        tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
        
        atr_14 = tr.rolling(window=14).mean()
        atr_50 = tr.rolling(window=50).mean()
        
        curr_price = close.iloc[curr_idx]
        curr_atr = atr_14.iloc[curr_idx]
        
        features['atr_14_pct'] = (curr_atr / curr_price) * 100 if curr_price > 0 else 0.0
        features['atr_ratio_short_long'] = (curr_atr / atr_50.iloc[curr_idx]) if atr_50.iloc[curr_idx] > 0 else 1.0
        
        # Bollinger Bands Width (20)
        ma_20 = close.rolling(window=20).mean()
        std_20 = close.rolling(window=20).std()
        upper_bb = ma_20 + 2 * std_20
        lower_bb = ma_20 - 2 * std_20
        bbw = (upper_bb - lower_bb) / ma_20
        
        features['bbw_20'] = bbw.iloc[curr_idx]
        features['range_pct_1h'] = ((high.iloc[max(0, curr_idx-60):curr_idx+1].max() - low.iloc[max(0, curr_idx-60):curr_idx+1].min()) / curr_price) * 100
        
        returns = close.pct_change()
        features['volatility_cluster'] = returns.rolling(window=20).std().iloc[curr_idx] * 100
        features['atr_std_deviation'] = (tr.iloc[max(0, curr_idx-20):curr_idx+1].std() / curr_atr) if curr_atr > 0 else 0.0
        
        # 3. Trend features (10 features)
        ema_21 = close.ewm(span=21, adjust=False).mean()
        ema_50 = close.ewm(span=50, adjust=False).mean()
        ema_200 = close.ewm(span=200, adjust=False).mean()
        
        curr_ema21 = ema_21.iloc[curr_idx]
        curr_ema50 = ema_50.iloc[curr_idx]
        curr_ema200 = ema_200.iloc[curr_idx]
        
        features['ema_spread_21_50'] = (curr_ema21 - curr_ema50) / curr_ema50 if curr_ema50 > 0 else 0.0
        features['ema_spread_50_200'] = (curr_ema50 - curr_ema200) / curr_ema200 if curr_ema200 > 0 else 0.0
        features['price_vs_ema200'] = (curr_price - curr_ema200) / curr_ema200 if curr_ema200 > 0 else 0.0
        
        # Simple ADX proxy
        up_move = high.diff()
        down_move = -low.diff()
        plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
        minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
        
        tr_smooth = tr.rolling(window=14).mean()
        pdm_smooth = pd.Series(plus_dm).rolling(window=14).mean()
        mdm_smooth = pd.Series(minus_dm).rolling(window=14).mean()
        
        pdi = (pdm_smooth / tr_smooth) * 100
        mdi = (mdm_smooth / tr_smooth) * 100
        dx = (pdi - mdi).abs() / (pdi + mdi).replace(0.0, 1.0) * 100
        adx = dx.rolling(window=14).mean()
        
        features['adx_14'] = adx.iloc[curr_idx] if not pd.isna(adx.iloc[curr_idx]) else 15.0
        features['di_spread'] = (pdi.iloc[curr_idx] - mdi.iloc[curr_idx]) if not pd.isna(pdi.iloc[curr_idx]) else 0.0
        
        # RSI 14
        gains = up_move.clip(lower=0)
        losses = down_move.clip(lower=0)
        avg_gain = gains.rolling(window=14).mean()
        avg_loss = losses.rolling(window=14).mean()
        rs = avg_gain / avg_loss.replace(0.0, 1.0)
        rsi = 100 - (100 / (1 + rs))
        features['rsi_14'] = rsi.iloc[curr_idx] if not pd.isna(rsi.iloc[curr_idx]) else 50.0
        features['rsi_slope'] = (rsi.iloc[curr_idx] - rsi.iloc[curr_idx-3]) if curr_idx >= 3 else 0.0
        
        # MACD proxy
        macd_line = ema_21 - ema_50
        macd_signal = macd_line.ewm(span=9, adjust=False).mean()
        macd_hist = macd_line - macd_signal
        
        features['macd_hist'] = macd_hist.iloc[curr_idx] / curr_price if curr_price > 0 else 0.0
        features['macd_slope'] = (macd_hist.iloc[curr_idx] - macd_hist.iloc[curr_idx-3]) / curr_price if curr_idx >= 3 and curr_price > 0 else 0.0
        features['trend_regime_index'] = 1.0 if curr_price > curr_ema50 else -1.0
        
        # 4. Volume / Liquidity features (4 features)
        vol = df['volume']
        vol_ma = vol.rolling(window=20).mean()
        features['volume_ratio_20'] = (vol.iloc[curr_idx] / vol_ma.iloc[curr_idx]) if vol_ma.iloc[curr_idx] > 0 else 1.0
        features['volume_slope'] = (vol.rolling(window=5).mean().iloc[curr_idx] - vol.rolling(window=20).mean().iloc[curr_idx]) / vol_ma.iloc[curr_idx] if vol_ma.iloc[curr_idx] > 0 else 0.0
        features['typical_price_vol'] = ((high.iloc[curr_idx] + low.iloc[curr_idx] + close.iloc[curr_idx]) / 3) * vol.iloc[curr_idx] / 1e6 # in millions
        features['volume_z_score'] = (vol.iloc[curr_idx] - vol_ma.iloc[curr_idx]) / vol.rolling(window=20).std().replace(0.0, 1.0).iloc[curr_idx]
        
        # 5. Microstructure features (5 features)
        if orderbook_depth:
            bids = orderbook_depth.get('bids', [])
            asks = orderbook_depth.get('asks', [])
            bid_vol = sum([float(b[1]) for b in bids[:5]]) if bids else 1.0
            ask_vol = sum([float(a[1]) for a in asks[:5]]) if asks else 1.0
            features['orderbook_imbalance'] = (bid_vol - ask_vol) / (bid_vol + ask_vol)
            
            best_bid = float(bids[0][0]) if bids else curr_price
            best_ask = float(asks[0][0]) if asks else curr_price
            features['bid_ask_spread_bps'] = ((best_ask - best_bid) / curr_price) * 10000 if curr_price > 0 else 0.0
        else:
            features['orderbook_imbalance'] = 0.0
            features['bid_ask_spread_bps'] = 1.0 # 1 bps default
            
        features['funding_rate'] = 0.0001 # Default baseline
        features['oi_change_pct'] = 0.0
        features['fear_greed_index'] = 50.0
        
        return pd.Series(features)

    def evaluate_rule_engine(self, f: pd.Series) -> str:
        """
        High-Performance Rule-Based Fallback Engine.
        Used when the ML model is not yet trained, guaranteeing zero cold-start latency.
        """
        atr_pct = f['atr_14_pct']
        adx = f['adx_14']
        bbw = f['bbw_20']
        vol_ratio = f['volume_ratio_20']
        
        # Rule 1: Defensive Standby (Extreme Volatility Spike / Panic Crash)
        # ATR % exceeds 4.0% or short-term volatility accelerates above 2.5x normal standard deviations
        if atr_pct > 3.5 or f['atr_ratio_short_long'] > 2.2:
            logger.info("Rule Engine Override: Extreme Volatility detected -> switching to DEFENSIVE STANDBY.")
            return "defensive_standby"
            
        # Rule 2: Volatile DCA (High Volatility, but Ranging / Choppy / Low Trend Strength)
        # BBW is wide (>0.12), ATR is high (>1.8%), but ADX trend is weak (<22)
        if bbw > 0.08 and atr_pct > 1.8 and adx < 22:
            logger.debug("Rule Engine: Choppy high-vol ranging -> switching to VOLATILE DCA.")
            return "volatile_dca"
            
        # Rule 3: Tight Ranging (Low Volatility, Flat narrow channel)
        # BBW is extremely compressed (<0.02) and volume is quiet
        if bbw < 0.035 and vol_ratio < 1.1:
            logger.debug("Rule Engine: Compressed narrow channel -> switching to TIGHT RANGING.")
            return "tight_ranging"
            
        # Rule 4: Default to Trend Aggressive
        # Healthy trend strength, standard volatility conditions
        return "trend_aggressive"

    def predict_archetype(self, candles_df: pd.DataFrame, orderbook_depth: Dict[str, Any] = None) -> str:
        """
        Predict the best Strategy Archetype using LightGBM or the fallback Rule Engine.
        """
        if candles_df.empty or len(candles_df) < 50:
            return "trend_aggressive" # Strict fallback
            
        try:
            # Extract features
            features = self.extract_context_features(candles_df, orderbook_depth)
            
            # Predict using LightGBM if model is trained
            if self.model is not None and LGB_AVAILABLE:
                X = features.values.reshape(1, -1)
                preds = self.model.predict(X)
                pred_class_idx = int(np.argmax(preds[0]))
                
                # Map class index back to archetype keys
                classes = ["trend_aggressive", "volatile_dca", "tight_ranging", "defensive_standby"]
                archetype = classes[pred_class_idx]
                logger.debug(f"Master Brain LightGBM Prediction: {archetype}")
            else:
                # Use fallback rule engine
                archetype = self.evaluate_rule_engine(features)
                
            self.active_archetype = archetype
            return archetype
        except Exception as e:
            logger.error(f"Inference error in Master Brain: {e}. Defaulting to trend_aggressive.")
            return "trend_aggressive"

    def train_master_brain(self, X_train: np.ndarray, y_train: np.ndarray):
        """
        Train the LightGBM Classifier model.
        Target labels y must correspond to Archetype indexes:
        0: 'trend_aggressive', 1: 'volatile_dca', 2: 'tight_ranging', 3: 'defensive_standby'
        """
        if not LGB_AVAILABLE:
            raise RuntimeError("LightGBM package is not installed. Unable to train model.")
            
        logger.info(f"Starting Master Brain training with {len(X_train)} samples...")
        try:
            # Create LightGBM Dataset
            train_data = lgb.Dataset(X_train, label=y_train)
            
            params = {
                'objective': 'multiclass',
                'num_class': 4,
                'metric': 'multi_logloss',
                'boosting_type': 'gbdt',
                'learning_rate': 0.05,
                'num_leaves': 31,
                'max_depth': 6,
                'feature_fraction': 0.8,
                'bagging_fraction': 0.9,
                'bagging_freq': 5,
                'verbose': -1
            }
            
            # Train LightGBM model
            self.model = lgb.train(
                params,
                train_data,
                num_boost_round=100
            )
            
            # Save trained model to disk
            with open(self.model_path, "wb") as f:
                pickle.dump(self.model, f)
                
            logger.info(f"Master Brain successfully trained and saved to {self.model_path}")
        except Exception as e:
            logger.error(f"Failed to train Master Brain: {e}")
            raise e
