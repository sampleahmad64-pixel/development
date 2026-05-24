"""
NEXUS TRADING TERMINAL - PYTHON CORE SERVER
FastAPI Server orchestrating the high-frequency trading loop,
broadcasting SSE commands, ingesting live feeds, and managing the DOM reality sync.
"""

import json
import asyncio
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, BackgroundTasks, HTTPException
from fastapi.responses import StreamingResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Dict, Any, List, Optional
from datetime import datetime

from config import settings, STRATEGY_ARCHETYPES
from database.db_manager import DuckDBManager
from core.indicators import get_market_signals
from core.position_manager import VirtualPositionManager
from inference.model_manager import MasterBrainModelManager
from core.data_center import BinanceDataCenter

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("NexusCore")

# Global data center instance
data_center = None

async def process_candle_feed(candle_dict: dict, is_live: bool = False):
    """
    Unified Ingestion Core. Receives price ticks/candles (from WebSockets or API feed),
    saves them to DuckDB, and evaluates virtual TP/SL/DCA triggers and strategy confluences.
    """
    system_state["last_feed_time"] = datetime.now().isoformat()
    system_state["total_ticks_processed"] += 1
    
    symbol = candle_dict["symbol"]
    close_price = candle_dict["close"]
    is_closed = candle_dict["is_closed"]
    
    # 1. Update Database
    db.save_candle(candle_dict)
    
    # If it's a warm-up candle, we do not evaluate confluences or run model predictions
    if not is_live:
        return

    
    # 2. Virtual Trigger Processing
    # Check if there is an active deal. If yes, evaluate TP/SL/DCA safety triggers.
    if pos_manager.active_deal:
        command = pos_manager.process_price_tick(symbol, close_price)
        if command:
            await command_queue.put(command)
            
    # 3. Entry Signal Processing (only on closed candles)
    elif is_closed:
        # Load historical candles from DuckDB for signal analysis
        history = db.get_candles(symbol, limit=250)
        
        # Periodically run Master Brain inference to adjust archetype based on hourly context
        if len(history) >= 200:
            # Fetch current archetype prediction
            archetype = model_manager.predict_archetype(history)
            pos_manager.update_archetype(archetype)
            
            # Fetch active archetype config parameters
            archetype_config = STRATEGY_ARCHETYPES[pos_manager.current_archetype_name]
            
            # Calculate dynamic confluence signal
            sig_res = get_market_signals(history, archetype_config)
            signal = sig_res.get("signal", "neutral")
            
            if signal in ["long", "short"]:
                command = pos_manager.trigger_initial_entry(symbol, signal, close_price)
                if command:
                    await command_queue.put(command)

@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI Lifespan handler - auto-starts/stops Binance Data Center Streams"""
    global data_center
    logger.info("Initializing DuckDB tables and warm-up data layers...")
    
    # Define routing callback
    def handle_incoming_candle(candle: dict, is_live: bool = False):
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(process_candle_feed(candle, is_live))
        except RuntimeError:
            asyncio.run(process_candle_feed(candle, is_live))


    # Initialize and boot Data Center
    data_center = BinanceDataCenter(save_candle_callback=handle_incoming_candle)
    await data_center.start()
    
    yield
    # Shutdown
    logger.info("Stopping Binance streams and closing DB handlers...")
    if data_center:
        await data_center.stop()
    db.close()

# App initialization with lifespan hooks
app = FastAPI(title="Nexus Python-Core Trading Engine", version="2.0.0", lifespan=lifespan)

# Enable CORS for browser extension communication
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize Core Services (Connections lazy-opened on boot)
db = DuckDBManager(db_path=settings.db_path)
pos_manager = VirtualPositionManager(db_manager=db)
model_manager = MasterBrainModelManager()

# Queue for dispatching commands to the Chrome Extension via SSE
command_queue = asyncio.Queue()

# Track system state metrics
system_state = {
    "is_running": True,
    "last_feed_time": None,
    "last_heartbeat_time": None,
    "total_ticks_processed": 0,
    "total_commands_dispatched": 0,
    "extension_connected": False
}

# --- Pydantic Request Models ---
class CandleFeed(BaseModel):
    symbol: str
    timestamp: float
    open: float
    high: float
    low: float
    close: float
    volume: float
    is_closed: bool

class ExecutionResult(BaseModel):
    commandId: str
    success: bool
    actionExecuted: str
    verifiedInDOM: bool
    filledPrice: Optional[float] = None
    filledSize: Optional[float] = None
    pnl: Optional[float] = None
    exitStatus: Optional[str] = None
    positionDetails: Optional[Dict[str, Any]] = None

class HeartbeatPayload(BaseModel):
    timestamp: float
    url: str
    hasPosition: bool
    positionDetails: Optional[Dict[str, Any]] = None


# --- Server Sent Events Command Stream ---
async def command_event_generator():
    """Generates continuous SSE event stream pushing commands to the Chrome Extension"""
    system_state["extension_connected"] = True
    logger.info("Chrome Extension successfully established SSE command channel.")
    
    # Send an initial welcome/ping event
    yield f"event: ping\ndata: {json.dumps({'status': 'connected', 'time': datetime.now().isoformat()})}\n\n"
    
    try:
        while True:
            # Wait for a command to enter the queue
            command = await command_queue.get()
            system_state["total_commands_dispatched"] += 1
            logger.info(f"SSE Pushing command: {command['action']} ({command['commandId']})")
            
            yield f"event: command\ndata: {json.dumps(command)}\n\n"
            command_queue.task_done()
    except asyncio.CancelledError:
        system_state["extension_connected"] = False
        logger.warn("Chrome Extension command stream cancelled or disconnected.")


@app.get("/api/commands")
async def get_commands_stream(request: Request):
    """Broadcasting endpoint for Server-Sent Events"""
    return StreamingResponse(
        command_event_generator(),
        media_type="text/event-stream"
    )


# --- API Endpoint Handlers ---
@app.get("/")
def get_dashboard():
    """Serves the Nexus Trading Terminal Dashboard UI"""
    import os
    dashboard_path = os.path.join(os.path.dirname(__file__), "dashboard.html")
    if os.path.exists(dashboard_path):
        return FileResponse(dashboard_path)
    raise HTTPException(status_code=404, detail="Dashboard UI (dashboard.html) not found in backend directory")


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "timestamp": datetime.now().isoformat(),
        "db_connected": db.get_connection() is not None,
        "extension_connected": system_state["extension_connected"],
        "active_deal": pos_manager.active_deal.deal_id if pos_manager.active_deal else None,
        "active_archetype": pos_manager.current_archetype_name
    }


@app.post("/api/feed")
async def ingest_live_feed(candle: CandleFeed, background_tasks: BackgroundTasks):
    """
    Ingests live candles from external feeds.
    Delegates to unified process_candle_feed helper.
    """
    candle_dict = {
        "symbol": candle.symbol,
        "timestamp": candle.timestamp,
        "open": candle.open,
        "high": candle.high,
        "low": candle.low,
        "close": candle.close,
        "volume": candle.volume,
        "is_closed": candle.is_closed
    }
    await process_candle_feed(candle_dict, is_live=True)

    return {"status": "processed"}


@app.post("/api/execution-result")
async def register_execution_result(result: ExecutionResult):
    """
    Callback endpoint where the extension reports verified DOM order fill results.
    Synchronizes local position records.
    """
    logger.info(f"Received execution callback from Extension: {result.model_dump_json(indent=2)}")
    
    if not result.success:
        logger.error(f"Extension reported command failure: {result.commandId}")
        if "cmd_entry_" in result.commandId:
            pos_manager.handle_initial_entry_failure()
        return {"status": "logged_error"}
        
    # Safety Order Callback
    if "cmd_so_" in result.commandId:
        price = result.filledPrice if result.filledPrice else 0.0
        size = result.filledSize if result.filledSize else 0.0
        pos_manager.handle_safety_order_execution_success(price, size)
        
    # Close Position Callback
    elif "cmd_close_" in result.commandId:
        pnl = result.pnl if result.pnl is not None else 0.0
        status = result.exitStatus if result.exitStatus else "completed"
        pos_manager.handle_deal_closed(pnl, status)
        
    # Initial Entry Callback
    elif "cmd_entry_" in result.commandId:
        logger.info("Extension verified initial entry position execution successfully.")
        
    return {"status": "updated"}


@app.post("/api/heartbeat")
async def extension_heartbeat(payload: HeartbeatPayload):
    """
    Continuous 5-second heartbeat from extension.
    Runs absolute DOM reality synchronization checks to override local memory drifts.
    Detects the active trading pair from the page URL and dynamically registers it.
    """
    system_state["last_heartbeat_time"] = datetime.now().isoformat()
    
    # 1. Dynamic Active Pair Detection
    import re
    match = re.search(r'futures/([A-Z0-9]+)_([A-Z0-9]+)', payload.url, re.IGNORECASE)
    if not match:
        match = re.search(r'([A-Z0-9]+)_([A-Z0-9]+)', payload.url)
        
    if match:
        base_asset = match.group(1).upper()
        quote_asset = match.group(2).upper()
        symbol = f"{base_asset}{quote_asset}"
        
        # If the symbol is not in our settings, register it dynamically!
        if symbol not in settings.symbols:
            logger.info(f"Auto-Discovered new active trading pair from browser tab: {symbol}")
            settings.symbols.append(symbol)
            
        # Dynamically activate live WebSockets and REST warmups
        if data_center and symbol not in data_center.active_streams:
            asyncio.create_task(data_center.register_symbol(symbol))
            
    # 2. Sync Python memory to actual browser DOM reality
    pos_info = {
        "hasPosition": payload.hasPosition,
        "positionDetails": payload.positionDetails
    }
    pos_manager.synchronize_with_dom(pos_info)
    
    return {
        "status": "synchronized",
        "active_deal": pos_manager.active_deal.deal_id if pos_manager.active_deal else None,
        "active_archetype": pos_manager.current_archetype_name
    }


@app.get("/api/dashboard")
def get_dashboard_status():
    """Retrieve detailed state variables to render dashboard UI"""
    deal = pos_manager.active_deal
    
    deal_info = None
    if deal:
        deal_info = {
            "deal_id": deal.deal_id,
            "direction": deal.direction,
            "status": deal.status,
            "avg_price": deal.avg_price,
            "total_size": deal.total_size,
            "safety_orders_filled": deal.safety_orders_filled,
            "take_profit_price": deal.take_profit_price,
            "stop_loss_price": deal.stop_loss_price,
            "next_so_price": deal.calculate_next_so_price(),
            "next_so_size": deal.calculate_next_so_size()
        }
        
    recent_trades = []
    try:
        trades_df = db.get_recent_trades(limit=20)
        if not trades_df.empty:
            for _, row in trades_df.iterrows():
                open_ts = row["open_timestamp"]
                close_ts = row["close_timestamp"]
                recent_trades.append({
                    "trade_id": str(row["trade_id"]),
                    "symbol": str(row["symbol"]),
                    "direction": str(row["direction"]),
                    "status": str(row["status"]),
                    "initial_entry_price": float(row["initial_entry_price"]),
                    "average_entry_price": float(row["average_entry_price"]),
                    "total_size": float(row["total_size"]),
                    "pnl": float(row["pnl"]) if row["pnl"] is not None else 0.0,
                    "safety_orders_filled": int(row["safety_orders_filled"]),
                    "open_timestamp": open_ts.isoformat() if hasattr(open_ts, "isoformat") else str(open_ts),
                    "close_timestamp": close_ts.isoformat() if hasattr(close_ts, "isoformat") else str(close_ts) if close_ts else None
                })
    except Exception as e:
        logger.error(f"Failed to query recent trades for dashboard API: {e}")
        
    return {
        "system": system_state,
        "archetype": {
            "name": pos_manager.current_archetype_name,
            "details": STRATEGY_ARCHETYPES[pos_manager.current_archetype_name]
        },
        "active_deal": deal_info,
        "recent_trades": recent_trades
    }


@app.post("/api/train")
def trigger_historical_training(background_tasks: BackgroundTasks):
    """Endpoint to trigger historical Stage 1 training asynchronously"""
    # Background training to prevent endpoint blocking
    background_tasks.add_task(run_training_pipeline)
    return {"status": "training_initiated"}


@app.post("/api/optimize")
def trigger_realtime_optimization(background_tasks: BackgroundTasks):
    """
    Endpoint to trigger Stage 2 Dynamic Parameter Optimization on real-time data.
    Evolves active Strategy Archetype parameters based on recent DuckDB historical candles.
    """
    background_tasks.add_task(run_realtime_optimization_pipeline)
    return {"status": "optimization_initiated"}


def run_training_pipeline():
    """Stage 1: Generates training samples and fits the LightGBM models"""
    logger.info("Stage 1 Offline Training started...")
    
    # 1. Ensure we have sufficient historical data in DuckDB
    # Fetch 1000 candles for each symbol if not already present
    import numpy as np
    import httpx
    import pandas as pd
    
    for symbol in settings.symbols:
        # Check current count in DB
        conn = db.get_connection()
        count_res = conn.execute("SELECT COUNT(*) FROM market_candles WHERE symbol = ?;", (symbol,)).fetchone()
        count = count_res[0] if count_res else 0
        
        if count < 1000:
            logger.info(f"DB only contains {count} candles for {symbol}. Fetching 1000 historical candles for training...")
            url = "https://api.binance.com/api/v3/klines"
            params = {
                "symbol": symbol.upper(),
                "interval": "1m",
                "limit": 1000
            }
            try:
                response = httpx.get(url, params=params, timeout=15.0)
                if response.status_code == 200:
                    data = response.json()
                    candles_saved = 0
                    for item in data:
                        candle = {
                            "symbol": symbol,
                            "timestamp": float(item[0]) / 1000.0,
                            "open": float(item[1]),
                            "high": float(item[2]),
                            "low": float(item[3]),
                            "close": float(item[4]),
                            "volume": float(item[5]),
                            "is_closed": True
                        }
                        db.save_candle(candle)
                        candles_saved += 1
                    logger.info(f"Loaded {candles_saved} candles for {symbol} into DuckDB.")
                else:
                    logger.error(f"Binance API fetch failed for {symbol}: status {response.status_code}")
            except Exception as e:
                logger.error(f"Failed to fetch training data for {symbol}: {e}")
                
    # 2. Extract context features and run future-window backtests to create training dataset
    X_list = []
    y_list = []
    
    for symbol in settings.symbols:
        df_symbol = db.get_candles(symbol, limit=2000) # Fetch up to 2000 candles from DB
        if len(df_symbol) < 350:
            logger.warning(f"Insufficient candles ({len(df_symbol)}) for symbol {symbol} to run training.")
            continue
            
        logger.info(f"Extracting training samples from {len(df_symbol)} candles for {symbol}...")
        
        # Step through candles. We need 200 candles of history for indicator warmup,
        # and 150 candles of future window to evaluate strategy performance.
        # We step by 15 candles to avoid highly overlapping samples.
        for i in range(200, len(df_symbol) - 150, 15):
            try:
                # Historical slice up to decision point i
                history_slice = df_symbol.iloc[:i+1]
                
                # Context features at i
                features = model_manager.extract_context_features(history_slice)
                
                # Future lookahead window of 150 candles
                future_window = df_symbol.iloc[i : i+150]
                future_close = future_window['close']
                start_price = df_symbol['close'].iloc[i]
                
                # Calculate future market metrics
                future_max = future_close.max()
                future_min = future_close.min()
                future_range_pct = ((future_max - future_min) / start_price) * 100.0
                future_pchange = abs((future_close.iloc[-1] - start_price) / start_price) * 100.0
                
                # Estimate future ATR %
                highs = future_window['high']
                lows = future_window['low']
                closes = future_window['close']
                prev_closes = closes.shift(1)
                tr = pd.concat([highs - lows, (highs - prev_closes).abs(), (lows - prev_closes).abs()], axis=1).max(axis=1)
                tr.iloc[0] = highs.iloc[0] - lows.iloc[0]
                future_atr_pct = (tr.mean() / start_price) * 100.0
                
                # Label mapping based on future market regime
                if future_atr_pct > 3.0 or future_range_pct > 6.0:
                    # Extreme volatility or crash -> Defensive Standby
                    best_label = 3
                elif future_range_pct > 1.8 and future_pchange < 1.0:
                    # High volatility, wide range, but weak final trend -> Volatile DCA
                    best_label = 1
                elif future_range_pct < 0.8:
                    # Narrow ranging market -> Tight Ranging
                    best_label = 2
                else:
                    # Normal trending/healthy market -> Trend Aggressive
                    best_label = 0
                
                X_list.append(features.values)
                y_list.append(best_label)
                
            except Exception as ex:
                logger.error(f"Error processing training sample at index {i}: {ex}")
                continue
                
    if len(X_list) < 10:
        logger.error(f"Failed to generate enough training samples (only {len(X_list)} created). Need at least 10.")
        return
        
    X_train = np.array(X_list)
    y_train = np.array(y_list)
    
    logger.info(f"Generated {len(X_train)} training samples. Fitting Master Brain LightGBM classifier...")
    try:
        model_manager.train_master_brain(X_train, y_train)
        logger.info("Stage 1 Offline Training complete. Master Brain model successfully updated.")
    except Exception as e:
        logger.error(f"Failed to fit LightGBM classifier: {e}")


def run_realtime_optimization_pipeline():
    """
    Stage 2: Proper optimization with real-time data.
    Runs the Genetic Optimizer over recent DuckDB historical candles to tune parameters.
    """
    logger.info("Stage 2 Dynamic Parameter Optimization started...")
    from training.optimizer import GeneticBacktestOptimizer
    import httpx
    
    # 1. Determine active symbol (default to SOLUSDT)
    symbol = "SOLUSDT"
    if pos_manager.active_deal:
        symbol = pos_manager.active_deal.symbol
    elif len(settings.symbols) > 0:
        symbol = settings.symbols[0]
        
    # 2. Check DB candle counts for this symbol and bootstrap if needed
    conn = db.get_connection()
    count_res = conn.execute("SELECT COUNT(*) FROM market_candles WHERE symbol = ?;", (symbol,)).fetchone()
    count = count_res[0] if count_res else 0
    
    if count < 1000:
        logger.info(f"DB contains {count} candles for {symbol}. Fetching 1000 candles from Binance to run optimization...")
        url = "https://api.binance.com/api/v3/klines"
        params = {
            "symbol": symbol.upper(),
            "interval": "1m",
            "limit": 1000
        }
        try:
            response = httpx.get(url, params=params, timeout=15.0)
            if response.status_code == 200:
                data = response.json()
                for item in data:
                    candle = {
                        "symbol": symbol,
                        "timestamp": float(item[0]) / 1000.0,
                        "open": float(item[1]),
                        "high": float(item[2]),
                        "low": float(item[3]),
                        "close": float(item[4]),
                        "volume": float(item[5]),
                        "is_closed": True
                    }
                    db.save_candle(candle)
                logger.info(f"Loaded 1000 bootstrapping candles for optimization.")
            else:
                logger.error(f"Binance fetch failed: {response.status_code}")
        except Exception as e:
            logger.error(f"Failed to bootstrap for optimization: {e}")
            
    # 3. Retrieve candles from DuckDB
    df = db.get_candles(symbol, limit=1000)
    if len(df) < 300:
        logger.warning(f"Insufficient candles ({len(df)}) for real-time optimization. Skipping.")
        return
        
    try:
        # 4. Initialize Genetic Optimizer over recent data
        logger.info(f"Running Genetic Parameter Evolving for active archetype over recent {len(df)} candles...")
        optimizer = GeneticBacktestOptimizer(df)
        
        # Evolve optimized parameters (4 generations, population size of 8)
        best_chrom = optimizer.evolve_optimal_archetype(generations=4, pop_size=8)
        
        # 5. Dynamically merge optimized parameters into our in-memory active Strategy Archetype!
        current_name = pos_manager.current_archetype_name
        active_archetype = STRATEGY_ARCHETYPES[current_name]
        
        # Merge indicators
        for key, val in best_chrom["indicators"].items():
            active_archetype["indicators"][key] = val
            
        # Merge weights
        for key, val in best_chrom["weights"].items():
            active_archetype["weights"][key] = val
            
        # Merge minConfluence
        active_archetype["minConfluence"] = best_chrom["minConfluence"]
        
        # Merge DCA thresholds (protect base order size & safety order size budget constraints)
        for key, val in best_chrom["dca"].items():
            if key not in ["baseOrderSize", "safetyOrderSize", "maxSafetyOrders"]:
                active_archetype["dca"][key] = val
                
        # Force update inside Position Manager
        pos_manager.update_archetype(current_name)
        
        logger.info(f"Stage 2 Optimization complete. Dynamic parameters for active archetype [{current_name}] updated successfully in-memory!")
        
    except Exception as e:
        logger.error(f"Error in dynamic optimization loop: {e}")


