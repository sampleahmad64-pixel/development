"""
NEXUS TRADING TERMINAL - BINANCE DATA CENTER
Fetches historical klines for indicator warm-up and opens persistent WebSocket
streams for real-time price tick ingestion.
"""

import json
import httpx
import asyncio
import logging
import websockets
import pandas as pd
from datetime import datetime
from typing import List, Dict, Any, Callable

from config import settings

logger = logging.getLogger("NexusDataCenter")

class BinanceDataCenter:
    def __init__(self, save_candle_callback: Callable[[Dict[str, Any]], None]):
        self.callback = save_candle_callback
        self.running = False
        self.active_streams: Dict[str, asyncio.Task] = {}

    async def warm_up_historical_data(self, symbol: str, limit: int = 250):
        """
        Stage 1: Pre-fetches 250 historical 1-minute candles from Binance REST API.
        Ensures all 13 indicators (especially EMA 200) are fully warmed up on server boot.
        """
        url = "https://api.binance.com/api/v3/klines"
        params = {
            "symbol": symbol.upper(),
            "interval": "1m",
            "limit": limit
        }
        
        logger.info(f"Warming up historical data for {symbol} (Fetching last {limit} candles)...")
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(url, params=params)
                if response.status_code != 200:
                    logger.error(f"REST fetch failed for {symbol}: {response.status_code}")
                    return
                
                data = response.json()
                candles_saved = 0
                for item in data:
                    # Item format: [OpenTime, Open, High, Low, Close, Volume, CloseTime, ...]
                    candle = {
                        "symbol": symbol,
                        "timestamp": float(item[0]) / 1000.0, # Convert to seconds
                        "open": float(item[1]),
                        "high": float(item[2]),
                        "low": float(item[3]),
                        "close": float(item[4]),
                        "volume": float(item[5]),
                        "is_closed": True
                    }
                    self.callback(candle, is_live=False)
                    candles_saved += 1
                logger.info(f"Successfully loaded {candles_saved} warm-up candles for {symbol}.")
        except Exception as e:
            logger.error(f"Failed to pre-fetch historical candles for {symbol}: {e}")

    async def connect_kline_stream(self, symbol: str):
        """
        Stage 2: Connects to Binance live 1-minute kline WebSocket stream.
        Handles connection drop-outs and automatic reconnections with backoff.
        """
        ws_url = f"wss://stream.binance.com:9443/ws/{symbol.lower()}@kline_1m"
        reconnect_delay = 1.0
        
        while self.running:
            try:
                logger.info(f"Opening live WebSocket connection to Binance for {symbol}...")
                async with websockets.connect(ws_url) as ws:
                    reconnect_delay = 1.0 # Reset backoff
                    
                    while self.running:
                        msg = await ws.recv()
                        data = json.loads(msg)
                        
                        # Extract kline details
                        kline = data.get("k", {})
                        if not kline:
                            continue
                            
                        candle = {
                            "symbol": symbol,
                            "timestamp": float(kline.get("t")) / 1000.0,
                            "open": float(kline.get("o")),
                            "high": float(kline.get("h")),
                            "low": float(kline.get("l")),
                            "close": float(kline.get("c")),
                            "volume": float(kline.get("v")),
                            "is_closed": bool(kline.get("x")) # True if candle is officially closed
                        }
                        
                        # Feed the live candle internally
                        self.callback(candle, is_live=True)
                        
            except websockets.exceptions.ConnectionClosed as cc:
                logger.warn(f"Binance WebSocket disconnected for {symbol}: {cc}. Reconnecting in {reconnect_delay}s...")
            except Exception as e:
                logger.error(f"WebSocket error for {symbol}: {e}. Reconnecting in {reconnect_delay}s...")
                
            await asyncio.sleep(reconnect_delay)
            reconnect_delay = min(reconnect_delay * 2, 60.0)

    async def register_symbol(self, symbol: str):
        """Dynamically add a new symbol to trade: pre-fetch klines and open live websocket stream"""
        symbol = symbol.upper()
        if symbol in self.active_streams:
            return
            
        logger.info(f"Dynamically registering and warming up new pair: {symbol}")
        # 1. Warm up historical data
        await self.warm_up_historical_data(symbol)
        
        # 2. Spawn live stream task
        if self.running:
            task = asyncio.create_task(self.connect_kline_stream(symbol))
            self.active_streams[symbol] = task
            logger.info(f"Successfully activated live stream for dynamic symbol: {symbol}")

    async def start(self):
        """Boot up the entire Data Center feed layers"""
        self.running = True
        
        # Register and start streams for all initial symbols
        for symbol in settings.symbols:
            await self.register_symbol(symbol)
            
        logger.info("Binance Data Center feeds started successfully.")

    async def stop(self):
        """Gracefully terminate streams"""
        self.running = False
        for symbol, task in list(self.active_streams.items()):
            task.cancel()
        self.active_streams = {}
        logger.info("Binance Data Center feeds stopped.")
