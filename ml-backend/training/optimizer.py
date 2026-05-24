"""
NEXUS TRADING TERMINAL - GENETIC OPTIMIZER ENGINE
Runs high-speed vector backtests over DuckDB history to evolve optimal Strategy Archetypes.
"""

import numpy as np
import pandas as pd
import random
import logging
from typing import Dict, Any, List, Tuple
try:
    from core.indicators import get_market_signals
except ModuleNotFoundError:
    from ml_backend.core.indicators import get_market_signals


logger = logging.getLogger(__name__)

class GeneticBacktestOptimizer:
    def __init__(self, candles_df: pd.DataFrame, initial_balance: float = 1000.0):
        self.df = candles_df.sort_values('timestamp').reset_index(drop=True)
        self.initial_balance = initial_balance

    def run_backtest(self, archetype_config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Simulates strategy trading over historical candles DataFrame.
        Evaluates signals, safety orders, average entries, and exits.
        """
        df = self.df
        if len(df) < 200:
            return {"sharpe": 0.0, "pnl": 0.0, "trades": 0}

        balance = self.initial_balance
        pnl_accumulated = 0.0
        
        # Position states
        in_position = False
        position_dir = None # 'long' | 'short'
        avg_entry = 0.0
        total_size_usd = 0.0
        safety_orders_filled = 0
        initial_price = 0.0
        
        # DCA Config
        dca = archetype_config.get("dca", {})
        base_size = float(dca.get("baseOrderSize", 10.0))
        so_size = float(dca.get("safetyOrderSize", 15.0))
        max_so = int(dca.get("maxSafetyOrders", 3))
        price_dev = float(dca.get("priceDeviation", 1.0))
        vol_scale = float(dca.get("safetyOrderVolumeScale", 1.5))
        step_scale = float(dca.get("safetyOrderStepScale", 2.0))
        tp_pct = float(dca.get("takeProfitPercent", 1.5))
        sl_pct = float(dca.get("stopLossPercent", 15.0))
        
        trades_count = 0
        winning_trades = 0
        trade_returns = []
        
        # Pre-calculate vectorized signals for the entire dataset once (eliminates O(N^2) indicator calls)
        try:
            from core.indicators import get_all_market_signals
        except ModuleNotFoundError:
            from ml_backend.core.indicators import get_all_market_signals
            
        signals = get_all_market_signals(df, archetype_config)

        
        # High-speed sliding step backtest
        # We step candle-by-candle (starting after indicator warm up of 200 candles)
        for i in range(200, len(df)):
            curr_price = df['close'].iloc[i]
            
            if not in_position:
                sig = signals[i]
                
                if sig in ["long", "short"]:
                    in_position = True
                    position_dir = sig
                    initial_price = curr_price
                    avg_entry = curr_price
                    total_size_usd = base_size
                    safety_orders_filled = 0

            else:
                # 1. Check Take Profit
                if position_dir == "long":
                    tp_price = avg_entry * (1 + tp_pct / 100)
                    sl_price = avg_entry * (1 - sl_pct / 100)
                    is_tp = curr_price >= tp_price
                    is_sl = curr_price <= sl_price
                else:
                    tp_price = avg_entry * (1 - tp_pct / 100)
                    sl_price = avg_entry * (1 + sl_pct / 100)
                    is_tp = curr_price <= tp_price
                    is_sl = curr_price >= sl_price

                if is_tp:
                    # Profit exit
                    trade_pnl = total_size_usd * (tp_pct / 100)
                    pnl_accumulated += trade_pnl
                    trade_returns.append(tp_pct / 100)
                    winning_trades += 1
                    trades_count += 1
                    in_position = False
                    continue
                    
                if is_sl:
                    # Loss exit
                    trade_pnl = -total_size_usd * (sl_pct / 100)
                    pnl_accumulated += trade_pnl
                    trade_returns.append(-sl_pct / 100)
                    trades_count += 1
                    in_position = False
                    continue

                # 2. Check DCA Safety Orders
                # Cumulative deviation
                cumulative_deviation = 0.0
                curr_step = price_dev
                for s in range(safety_orders_filled + 1):
                    cumulative_deviation += curr_step
                    curr_step *= step_scale
                    
                next_so_price = initial_price * (1 - cumulative_deviation / 100) if position_dir == "long" else initial_price * (1 + cumulative_deviation / 100)
                
                if safety_orders_filled < max_so:
                    triggered = False
                    if position_dir == "long" and curr_price <= next_so_price:
                        triggered = True
                    elif position_dir == "short" and curr_price >= next_so_price:
                        triggered = True
                        
                    if triggered:
                        # Scale safety order size
                        filled_size = so_size * (vol_scale ** safety_orders_filled)
                        prev_size = total_size_usd
                        
                        total_size_usd += filled_size
                        avg_entry = ((avg_entry * prev_size) + (curr_price * filled_size)) / total_size_usd
                        safety_orders_filled += 1

        # Calculate metrics
        net_return = pnl_accumulated
        win_rate = (winning_trades / trades_count) * 100 if trades_count > 0 else 0.0
        
        # Calculate Sharpe Ratio
        if len(trade_returns) > 3:
            std = np.std(trade_returns)
            mean = np.mean(trade_returns)
            sharpe = (mean / std) * np.sqrt(252) if std > 0 else 0.0
        else:
            sharpe = 0.0

        return {
            "sharpe": sharpe,
            "pnl": net_return,
            "win_rate": win_rate,
            "trades": trades_count
        }

    def generate_random_archetype(self) -> Dict[str, Any]:
        """Generates a random archetype configuration chromosome"""
        return {
            "indicators": {
                "st1_atr": random.randint(3, 10), "st1_mult": round(random.uniform(1.0, 2.5), 1),
                "st2_atr": random.randint(7, 14), "st2_mult": round(random.uniform(2.0, 4.0), 1),
                "st3_atr": random.randint(10, 21), "st3_mult": round(random.uniform(3.5, 6.0), 1),
                "rsi_len": random.randint(7, 21),
                "adx_len": random.randint(7, 21), "adx_threshold": random.randint(15, 30),
                "vol_ma_len": random.randint(10, 30), "vol_mult": round(random.uniform(1.0, 2.0), 1)
            },
            "weights": {
                "supertrend1": random.randint(1, 5),
                "supertrend2": random.randint(1, 5),
                "supertrend3": random.randint(1, 5),
                "rsi": random.randint(1, 5),
                "adx": random.randint(1, 5),
                "ema200": random.randint(1, 5),
                "vwap": random.randint(1, 5),
                "volume": random.randint(1, 5)
            },
            "minConfluence": random.randint(8, 16),
            "dca": {
                "enabled": True,
                "baseOrderSize": 10.0,
                "safetyOrderSize": 15.0,
                "maxSafetyOrders": random.randint(2, 5),
                "priceDeviation": round(random.uniform(0.5, 2.0), 1),
                "safetyOrderVolumeScale": round(random.uniform(1.2, 1.8), 1),
                "safetyOrderStepScale": round(random.uniform(1.2, 2.2), 1),
                "takeProfitPercent": round(random.uniform(0.6, 2.2), 1),
                "stopLossPercent": round(random.uniform(6.0, 20.0), 1),
                "enableTrailingTP": random.choice([True, False]),
                "trailingDeviation": 0.2,
                "cooldownAfterDeal": random.randint(10, 120)
            }
        }

    def mutate_chromosome(self, chrom: Dict[str, Any], mutation_rate: float = 0.2) -> Dict[str, Any]:
        """Mutate parameters of an archetype chromosome"""
        c = chrom.copy()
        if random.random() < mutation_rate:
            c["indicators"]["st1_mult"] = max(1.0, round(c["indicators"]["st1_mult"] + random.choice([-0.2, 0.2]), 1))
            c["indicators"]["st2_mult"] = max(1.5, round(c["indicators"]["st2_mult"] + random.choice([-0.2, 0.2]), 1))
            c["dca"]["priceDeviation"] = max(0.3, round(c["dca"]["priceDeviation"] + random.choice([-0.1, 0.1]), 1))
            c["dca"]["takeProfitPercent"] = max(0.4, round(c["dca"]["takeProfitPercent"] + random.choice([-0.1, 0.1]), 1))
            c["minConfluence"] = max(5, c["minConfluence"] + random.choice([-1, 1]))
            
        return c

    def evolve_optimal_archetype(self, generations: int = 5, pop_size: int = 10) -> Dict[str, Any]:
        """
        Runs simple, fast Genetic Algorithm to optimize strategy parameter chromosome.
        Returns the top-performing Archetype config.
        """
        logger.info(f"Initiating Genetic Parameter Evolution: PopSize={pop_size}, Gen={generations}")
        
        # Initialize population
        population = [self.generate_random_archetype() for _ in range(pop_size)]
        
        best_fit = -999.0
        best_chrom = None
        
        for g in range(generations):
            fitness_scores = []
            
            # Evaluate fitness of each chromosome (using parallel or fast series backtest)
            for i, chrom in enumerate(population):
                res = self.run_backtest(chrom)
                # Fitness score is a combined index of Sharpe and Net PnL
                fitness = res["sharpe"] * 10 + res["pnl"]
                fitness_scores.append((fitness, chrom))
                
                if fitness > best_fit:
                    best_fit = fitness
                    best_chrom = chrom
                    
            # Sort population by fitness
            fitness_scores.sort(key=lambda x: x[0], reverse=True)
            logger.info(f"Generation {g+1}/{generations}: Best Fitness={best_fit:.2f} (Sharpe: {best_chrom['dca']['takeProfitPercent']}% TP, {best_chrom['dca']['priceDeviation']}% Dev)")
            
            # Selection (keep top 40% of population)
            parents = [item[1] for item in fitness_scores[:int(pop_size * 0.4)]]
            
            # Repopulate using mutations
            new_pop = []
            new_pop.extend(parents) # Keep elitism
            
            while len(new_pop) < pop_size:
                parent = random.choice(parents)
                child = self.mutate_chromosome(parent)
                new_pop.append(child)
                
            population = new_pop
            
        return best_chrom
