"""
NEXUS TRADING TERMINAL - CONFIGURATION MODULE
Defines system parameters and Strategy Archetypes.
"""

import os
from pydantic_settings import BaseSettings
from pydantic import Field
from typing import Dict, Any

class Settings(BaseSettings):
    # API Settings
    host: str = "localhost"
    port: int = 8000
    debug: bool = True
    
    # DB & Log Path
    db_path: str = "nexus_trading.db"
    
    # Discord Alerts
    discord_webhook_url: str = ""
    discord_alerts_enabled: bool = False
    
    # Symbols to trade
    symbols: list = ["BTCUSDT", "SOLUSDT"]
    
    # System Heartbeat Settings
    extension_timeout_seconds: int = 10
    
    class Config:
        env_prefix = "NEXUS_"
        case_sensitive = False

# Default settings instance
settings = Settings()

# Dynamic Strategy Archetypes Config (The pre-optimized states mapped by the Master Brain)
STRATEGY_ARCHETYPES: Dict[str, Dict[str, Any]] = {
    # Archetype 1: Trend Aggressive (High volume, high trend strength, low-to-medium volatility)
    "trend_aggressive": {
        "name": "Trend Aggressive",
        "description": "High confluence trend tracking. Tight DCA ladders, larger target profit.",
        "indicators": {
            "st1_atr": 7, "st1_mult": 1.5,
            "st2_atr": 10, "st2_mult": 2.5,
            "st3_atr": 14, "st3_mult": 3.5,
            "rsi_len": 14,
            "adx_len": 14, "adx_threshold": 20,
            "vol_ma_len": 20, "vol_mult": 1.2
        },
        "weights": {
            "supertrend1": 5,
            "supertrend2": 4,
            "supertrend3": 3,
            "rsi": 3,
            "adx": 3,
            "ema200": 3,
            "vwap": 2,
            "volume": 2
        },
        "minConfluence": 15, # Out of 25 total weight (60% confluence required)
        "dca": {
            "enabled": True,
            "baseOrderSize": 10.0,
            "safetyOrderSize": 15.0,
            "maxSafetyOrders": 3,
            "priceDeviation": 0.8, # Tight safety steps
            "safetyOrderVolumeScale": 1.5,
            "safetyOrderStepScale": 1.5,
            "takeProfitPercent": 1.8, # Large take profit
            "stopLossPercent": 10.0,
            "enableTrailingTP": True,
            "trailingDeviation": 0.2,
            "cooldownAfterDeal": 30
        }
    },
    
    # Archetype 2: Volatile DCA (High volatility, ranging, choppy market)
    "volatile_dca": {
        "name": "Volatile DCA",
        "description": "Spreads safety orders wider and scales size aggressively to survive volatility sweeps.",
        "indicators": {
            "st1_atr": 10, "st1_mult": 2.5,
            "st2_atr": 14, "st2_mult": 3.5,
            "st3_atr": 20, "st3_mult": 5.0,
            "rsi_len": 21,
            "adx_len": 21, "adx_threshold": 25,
            "vol_ma_len": 30, "vol_mult": 1.8
        },
        "weights": {
            "supertrend1": 3,
            "supertrend2": 3,
            "supertrend3": 3,
            "rsi": 2,
            "adx": 4,
            "ema200": 2,
            "vwap": 1,
            "volume": 3
        },
        "minConfluence": 13, # Out of 21 weight
        "dca": {
            "enabled": True,
            "baseOrderSize": 5.0, # Tiny entry
            "safetyOrderSize": 10.0,
            "maxSafetyOrders": 6, # More safety orders to survive sweeps
            "priceDeviation": 1.8, # Widespread DCA steps
            "safetyOrderVolumeScale": 1.6,
            "safetyOrderStepScale": 2.0,
            "takeProfitPercent": 1.2, # Fast recovery exit
            "stopLossPercent": 20.0,
            "enableTrailingTP": False,
            "trailingDeviation": 0.5,
            "cooldownAfterDeal": 120
        }
    },
    
    # Archetype 3: Tight Ranging (Low volatility, narrow price channels, ranging market)
    "tight_ranging": {
        "name": "Tight Ranging",
        "description": "Quick scalping parameters. Tight take profits and fast DCA turnarounds.",
        "indicators": {
            "st1_atr": 5, "st1_mult": 1.0,
            "st2_atr": 7, "st2_mult": 2.0,
            "st3_atr": 10, "st3_mult": 3.0,
            "rsi_len": 9,
            "adx_len": 10, "adx_threshold": 15,
            "vol_ma_len": 14, "vol_mult": 1.0
        },
        "weights": {
            "supertrend1": 4,
            "supertrend2": 3,
            "supertrend3": 2,
            "rsi": 4,
            "adx": 1,
            "ema200": 1,
            "vwap": 3,
            "volume": 1
        },
        "minConfluence": 10, # Out of 19 weight (52% confluence)
        "dca": {
            "enabled": True,
            "baseOrderSize": 15.0, # Larger entries since risk is lower
            "safetyOrderSize": 20.0,
            "maxSafetyOrders": 3,
            "priceDeviation": 0.5, # Tight safety steps
            "safetyOrderVolumeScale": 1.3,
            "safetyOrderStepScale": 1.3,
            "takeProfitPercent": 0.7, # Micro scalping exit
            "stopLossPercent": 6.0,
            "enableTrailingTP": True,
            "trailingDeviation": 0.1,
            "cooldownAfterDeal": 10
        }
    },
    
    # Archetype 4: Defensive Standby (Extreme market panics, flash crashes, low liquidity cascades)
    "defensive_standby": {
        "name": "Defensive Standby",
        "description": "Protection mode. Direct exits, safety-only recovery rules, high threshold confluence.",
        "indicators": {
            "st1_atr": 14, "st1_mult": 3.5,
            "st2_atr": 20, "st2_mult": 5.0,
            "st3_atr": 30, "st3_mult": 7.0,
            "rsi_len": 28,
            "adx_len": 28, "adx_threshold": 35,
            "vol_ma_len": 40, "vol_mult": 2.5
        },
        "weights": {
            "supertrend1": 2,
            "supertrend2": 2,
            "supertrend3": 2,
            "rsi": 1,
            "adx": 5,
            "ema200": 1,
            "vwap": 1,
            "volume": 5
        },
        "minConfluence": 15, # Out of 19 weight (high barrier)
        "dca": {
            "enabled": False, # Switch off automatic entries entirely!
            "baseOrderSize": 0.0,
            "safetyOrderSize": 0.0,
            "maxSafetyOrders": 0,
            "priceDeviation": 5.0,
            "safetyOrderVolumeScale": 1.0,
            "safetyOrderStepScale": 1.0,
            "takeProfitPercent": 0.3, # Immediate escape at break-even plus fees
            "stopLossPercent": 25.0,
            "enableTrailingTP": False,
            "trailingDeviation": 0.5,
            "cooldownAfterDeal": 300
        }
    }
}
