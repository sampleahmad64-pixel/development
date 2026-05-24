"""
NEXUS TRADING TERMINAL - DUCKDB DATABASE MANAGER
Handles high-performance local storage of candles and trade logs.
"""

import os
import duckdb
import pandas as pd
from datetime import datetime
import logging

logger = logging.getLogger(__name__)

class DuckDBManager:
    def __init__(self, db_path="nexus_trading.db"):
        self.db_path = db_path
        self._conn = None
        self.init_db()

    def get_connection(self):
        """Get or initialize thread-safe DuckDB connection"""
        if self._conn is None:
            try:
                self._conn = duckdb.connect(self.db_path)
            except Exception as e:
                logger.error(f"Failed to connect to DuckDB at {self.db_path}: {e}")
                raise e
        return self._conn

    def init_db(self):
        """Initialize tables for candles and trade execution logs"""
        conn = self.get_connection()
        try:
            # 1. Candles table for historical/real-time OHLCV
            conn.execute("""
                CREATE TABLE IF NOT EXISTS market_candles (
                    timestamp TIMESTAMP,
                    symbol VARCHAR,
                    open DOUBLE,
                    high DOUBLE,
                    low DOUBLE,
                    close DOUBLE,
                    volume DOUBLE,
                    is_closed BOOLEAN,
                    PRIMARY KEY (timestamp, symbol)
                );
            """)

            # 2. Index on timestamp & symbol for fast querying during indicator calculation
            conn.execute("CREATE INDEX IF NOT EXISTS idx_candles_ts_sym ON market_candles (symbol, timestamp DESC);")

            # 3. Trade logs table for performance feedback loop
            conn.execute("""
                CREATE TABLE IF NOT EXISTS trade_execution_log (
                    trade_id VARCHAR PRIMARY KEY,
                    symbol VARCHAR,
                    direction VARCHAR,
                    status VARCHAR,
                    initial_entry_price DOUBLE,
                    average_entry_price DOUBLE,
                    total_size DOUBLE,
                    pnl DOUBLE,
                    safety_orders_filled INT,
                    open_timestamp TIMESTAMP,
                    close_timestamp TIMESTAMP
                );
            """)
            logger.info("DuckDB database tables initialized successfully.")
        except Exception as e:
            logger.error(f"Failed to initialize database tables: {e}")
            raise e

    def save_candle(self, candle: dict):
        """Save a single candle dict into the database"""
        conn = self.get_connection()
        try:
            # Parse timestamp if it's string/int
            ts = candle['timestamp']
            if isinstance(ts, (int, float)):
                # If millisecond timestamp
                if ts > 1e11:
                    ts = ts / 1000.0
                ts = datetime.fromtimestamp(ts)

            conn.execute("""
                INSERT OR REPLACE INTO market_candles (timestamp, symbol, open, high, low, close, volume, is_closed)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """, (
                ts,
                candle['symbol'],
                float(candle['open']),
                float(candle['high']),
                float(candle['low']),
                float(candle['close']),
                float(candle['volume']),
                bool(candle['is_closed'])
            ))
        except Exception as e:
            logger.error(f"Error saving single candle: {e}")

    def save_candles_df(self, df: pd.DataFrame):
        """High-speed insertion of a pandas DataFrame of candles"""
        conn = self.get_connection()
        if df.empty:
            return
        
        # Ensure correct column types
        df = df.copy()
        if 'timestamp' in df.columns:
            if not pd.api.types.is_datetime64_any_dtype(df['timestamp']):
                # If numeric timestamp (ms)
                if df['timestamp'].iloc[0] > 1e11:
                    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
                else:
                    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='s')
        
        # Map columns
        required_cols = ['timestamp', 'symbol', 'open', 'high', 'low', 'close', 'volume', 'is_closed']
        for col in required_cols:
            if col not in df.columns:
                raise ValueError(f"DataFrame is missing required column: {col}")

        try:
            # Register pandas dataframe as temporary view
            conn.register('temp_df_view', df[required_cols])
            conn.execute("""
                INSERT OR REPLACE INTO market_candles 
                SELECT * FROM temp_df_view;
            """)
            conn.unregister('temp_df_view')
            logger.debug(f"Saved {len(df)} candles to DuckDB.")
        except Exception as e:
            logger.error(f"Error bulk saving candles: {e}")
            raise e

    def get_candles(self, symbol: str, limit: int = 1000) -> pd.DataFrame:
        """Fetch candles for a symbol sorted by timestamp ascending"""
        conn = self.get_connection()
        try:
            rel = conn.execute("""
                SELECT * FROM market_candles 
                WHERE symbol = ? 
                ORDER BY timestamp DESC 
                LIMIT ?;
            """, (symbol, limit))
            
            df = rel.fetchdf()
            if not df.empty:
                # Reverse to get chronological ascending order
                df = df.iloc[::-1].reset_index(drop=True)
            return df
        except Exception as e:
            logger.error(f"Error fetching candles for {symbol}: {e}")
            return pd.DataFrame()

    def log_trade_start(self, trade_id: str, symbol: str, direction: str, initial_entry_price: float, size: float):
        """Create a new trade log entry when a position opens"""
        conn = self.get_connection()
        try:
            conn.execute("""
                INSERT INTO trade_execution_log (
                    trade_id, symbol, direction, status, initial_entry_price, 
                    average_entry_price, total_size, pnl, safety_orders_filled, 
                    open_timestamp, close_timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL);
            """, (
                trade_id,
                symbol,
                direction,
                'initial',
                float(initial_entry_price),
                float(initial_entry_price),
                float(size),
                0.0,
                0,
                datetime.now()
            ))
            logger.info(f"Logged trade start: {trade_id} ({direction} {symbol})")
        except Exception as e:
            logger.error(f"Error logging trade start: {e}")

    def update_trade_dca(self, trade_id: str, average_entry_price: float, size: float, safety_orders_filled: int):
        """Update trade log during DCA safety order fills"""
        conn = self.get_connection()
        try:
            conn.execute("""
                UPDATE trade_execution_log 
                SET average_entry_price = ?, total_size = ?, safety_orders_filled = ?, status = 'middle'
                WHERE trade_id = ?;
            """, (
                float(average_entry_price),
                float(size),
                int(safety_orders_filled),
                trade_id
            ))
            logger.debug(f"Updated trade DCA state: {trade_id}")
        except Exception as e:
            logger.error(f"Error updating trade DCA: {e}")

    def log_trade_close(self, trade_id: str, pnl: float, exit_status: str = 'completed'):
        """Finalize trade log entry on position exit"""
        conn = self.get_connection()
        try:
            conn.execute("""
                UPDATE trade_execution_log 
                SET pnl = ?, status = ?, close_timestamp = ?
                WHERE trade_id = ?;
            """, (
                float(pnl),
                exit_status,
                datetime.now(),
                trade_id
            ))
            logger.info(f"Logged trade close: {trade_id} (PnL: {pnl:.2f}, Status: {exit_status})")
        except Exception as e:
            logger.error(f"Error closing trade log: {e}")

    def get_recent_trades(self, limit: int = 50) -> pd.DataFrame:
        """Retrieve recent trade records"""
        conn = self.get_connection()
        try:
            rel = conn.execute("SELECT * FROM trade_execution_log ORDER BY open_timestamp DESC LIMIT ?;", (limit,))
            return rel.fetchdf()
        except Exception as e:
            logger.error(f"Error querying recent trades: {e}")
            return pd.DataFrame()

    def close(self):
        """Safely close DuckDB connection"""
        if self._conn:
            try:
                self._conn.close()
                self._conn = None
                logger.info("DuckDB connection closed.")
            except Exception as e:
                logger.error(f"Error closing DuckDB: {e}")
