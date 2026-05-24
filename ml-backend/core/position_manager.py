"""
NEXUS TRADING TERMINAL - PYTHON CORE POSITION MANAGER
Manages three-tier fragmented DCA deals (Initial, Middle, Final) with virtual triggers.
Synchronizes with real DOM state every 5 seconds to guarantee reality parity.
"""

import uuid
import logging
from datetime import datetime
from typing import Dict, Any, Optional
from config import STRATEGY_ARCHETYPES

logger = logging.getLogger(__name__)

class ActiveDeal:
    def __init__(self, symbol: str, direction: str, archetype_name: str, config: Dict[str, Any], initial_price: float):
        self.deal_id = f"deal_{uuid.uuid4().hex[:8]}"
        self.symbol = symbol
        self.direction = direction # 'long' | 'short'
        self.archetype_name = archetype_name
        self.config = config # Current active archetype DCA config
        
        # Sizing and pricing (DCA ladder)
        self.initial_price = initial_price
        self.avg_price = initial_price
        self.total_size = float(config.get("baseOrderSize", 5.0))
        self.last_order_price = initial_price
        self.safety_orders_filled = 0
        
        # Segment tracking
        self.status = "initial" # 'initial' | 'middle' | 'final' | 'completed' | 'stopped_out'
        
        self.open_time = datetime.now()
        self.recalculate_tp_sl()

    def recalculate_tp_sl(self):
        """Recalculates Take Profit and Stop Loss prices based on average entry and active segment rules"""
        dca_cfg = self.config
        avg_entry = self.avg_price
        
        # Target TP and SL percentages
        tp_pct = float(dca_cfg.get("takeProfitPercent", 1.5))
        sl_pct = float(dca_cfg.get("stopLossPercent", 15.0))
        
        # Dynamic Adjustment: If we are in the "FINAL" segment, we tighten take profit
        # to prioritize exit survival over maximum yield.
        if self.status == "final":
            tp_pct = min(tp_pct, 0.4) # Target tight break-even exit (+ fees)
            logger.info(f"DCA Position [{self.deal_id}] in FINAL segment. Tightened take profit target to {tp_pct}% for defensive escape.")

        if self.direction == "long":
            self.take_profit_price = avg_entry * (1 + tp_pct / 100)
            self.stop_loss_price = avg_entry * (1 - sl_pct / 100)
        else:
            self.take_profit_price = avg_entry * (1 - tp_pct / 100)
            self.stop_loss_price = avg_entry * (1 + sl_pct / 100)

    def calculate_next_so_price(self) -> float:
        """Calculate trigger price for the next safety order in the ladder"""
        dca_cfg = self.config
        price_dev = float(dca_cfg.get("priceDeviation", 1.0))
        step_scale = float(dca_cfg.get("safetyOrderStepScale", 2.0))
        
        # Cumulative deviation based on safety order index and scaling
        cumulative_deviation = 0.0
        current_step = price_dev
        
        for i in range(self.safety_orders_filled + 1):
            cumulative_deviation += current_step
            current_step *= step_scale
            
        if self.direction == "long":
            return self.initial_price * (1 - cumulative_deviation / 100)
        else:
            return self.initial_price * (1 + cumulative_deviation / 100)

    def calculate_next_so_size(self) -> float:
        """Calculate USD size for the next safety order in the ladder"""
        dca_cfg = self.config
        so_size = float(dca_cfg.get("safetyOrderSize", 7.5))
        vol_scale = float(dca_cfg.get("safetyOrderVolumeScale", 1.5))
        
        # Calculate scaled safety order size
        current_size = so_size
        for i in range(self.safety_orders_filled):
            current_size *= vol_scale
            
        return round(current_size, 2)

    def fill_safety_order(self, filled_price: float, filled_size_usd: float):
        """Update weighted average price and total size on a safety order fill"""
        prev_size = self.total_size
        self.safety_orders_filled += 1
        
        # Total position size
        self.total_size += filled_size_usd
        
        # Weighted average entry price
        self.avg_price = ((self.avg_price * prev_size) + (filled_price * filled_size_usd)) / self.total_size
        self.last_order_price = filled_price
        
        # Update Segment State
        max_middle = int(self.config.get("maxSafetyOrders", 3))
        if self.safety_orders_filled >= max_middle:
            self.status = "final"
        else:
            self.status = "middle"
            
        self.recalculate_tp_sl()
        logger.info(f"Deal [{self.deal_id}] safety order #{self.safety_orders_filled} filled. Avg Entry: {self.avg_price:.2f}, Size: ${self.total_size:.2f}, Status: {self.status.upper()}")


class VirtualPositionManager:
    def __init__(self, db_manager):
        self.db = db_manager
        self.active_deal: Optional[ActiveDeal] = None
        self.last_deal_close_time = 0.0
        self.current_archetype_name = "trend_aggressive"
        self.current_dca_config = STRATEGY_ARCHETYPES["trend_aggressive"]["dca"]

    def update_archetype(self, archetype_name: str):
        """Update active archetype configuration mapping"""
        if archetype_name in STRATEGY_ARCHETYPES:
            self.current_archetype_name = archetype_name
            self.current_dca_config = STRATEGY_ARCHETYPES[archetype_name]["dca"]
            
            # If there's an active deal, we dynamically update its config (regime awareness!)
            if self.active_deal:
                self.active_deal.config = self.current_dca_config
                self.active_deal.recalculate_tp_sl()
                logger.info(f"Dynamically updated active deal DCA config to: {archetype_name}")

    def can_open_deal(self) -> bool:
        """Verify deal eligibility (cooldown + active toggle)"""
        if self.active_deal is not None:
            return False
            
        if not self.current_dca_config.get("enabled", True):
            return False
            
        # Cooldown check
        cooldown_sec = self.current_dca_config.get("cooldownAfterDeal", 60)
        time_elapsed = datetime.now().timestamp() - self.last_deal_close_time
        if time_elapsed < cooldown_sec:
            return False
            
        return True

    def process_price_tick(self, symbol: str, price: float) -> Optional[Dict[str, Any]]:
        """
        Process a high-frequency mark price tick.
        Checks virtual triggers and yields execution commands to send to the extension.
        """
        if self.active_deal is None:
            return None
            
        deal = self.active_deal
        if deal.symbol != symbol:
            return None
            
        # 1. Check Take Profit trigger
        if deal.direction == "long" and price >= deal.take_profit_price:
            logger.info(f"Virtual Take Profit triggered for {symbol} at {price:.2f} (Target: {deal.take_profit_price:.2f})")
            return self._create_close_command("completed")
            
        if deal.direction == "short" and price <= deal.take_profit_price:
            logger.info(f"Virtual Take Profit triggered for {symbol} at {price:.2f} (Target: {deal.take_profit_price:.2f})")
            return self._create_close_command("completed")
            
        # 2. Check Stop Loss trigger
        if deal.direction == "long" and price <= deal.stop_loss_price:
            logger.warn(f"Virtual Stop Loss triggered for {symbol} at {price:.2f} (Stop: {deal.stop_loss_price:.2f})")
            return self._create_close_command("stopped_out")
            
        if deal.direction == "short" and price >= deal.stop_loss_price:
            logger.warn(f"Virtual Stop Loss triggered for {symbol} at {price:.2f} (Stop: {deal.stop_loss_price:.2f})")
            return self._create_close_command("stopped_out")

        # 3. Check DCA Safety Orders triggers
        next_so_price = deal.calculate_next_so_price()
        max_allowed_so = int(deal.config.get("maxSafetyOrders", 3))
        
        # Add 2 defensive safety orders in the "FINAL" segment beyond standard max
        absolute_max_so = max_allowed_so + 2 
        
        if deal.safety_orders_filled < absolute_max_so:
            # Check price threshold crossed
            is_triggered = False
            if deal.direction == "long" and price <= next_so_price:
                is_triggered = True
            elif deal.direction == "short" and price >= next_so_price:
                is_triggered = True
                
            if is_triggered:
                so_size = deal.calculate_next_so_size()
                logger.info(f"Virtual Safety Order #{deal.safety_orders_filled + 1} triggered for {symbol} at {price:.2f} (Trigger price: {next_so_price:.2f})")
                
                segment = "final" if deal.safety_orders_filled >= max_allowed_so else "middle"
                
                return {
                    "commandId": f"cmd_so_{deal.deal_id}_{deal.safety_orders_filled + 1}_{int(datetime.now().timestamp())}",
                    "action": "executeLong" if deal.direction == "long" else "executeShort",
                    "symbol": symbol,
                    "amount": so_size,
                    "segment": segment,
                    "triggerPrice": price,
                    "timestamp": int(datetime.now().timestamp() * 1000)
                }
                
        return None

    def trigger_initial_entry(self, symbol: str, direction: str, current_price: float) -> Optional[Dict[str, Any]]:
        """Trigger an initial base order deal"""
        if not self.can_open_deal():
            return None
            
        # Open virtual active deal record
        self.active_deal = ActiveDeal(
            symbol=symbol,
            direction=direction,
            archetype_name=self.current_archetype_name,
            config=self.current_dca_config,
            initial_price=current_price
        )
        
        # Log to DuckDB database
        self.db.log_trade_start(
            trade_id=self.active_deal.deal_id,
            symbol=symbol,
            direction=direction,
            initial_entry_price=current_price,
            size=self.active_deal.total_size
        )
        
        logger.info(f"DCA Position initiated: {self.active_deal.deal_id} ({direction.upper()} {symbol} at {current_price})")
        
        return {
            "commandId": f"cmd_entry_{self.active_deal.deal_id}_{int(datetime.now().timestamp())}",
            "action": "executeLong" if direction == "long" else "executeShort",
            "symbol": symbol,
            "amount": self.active_deal.total_size,
            "segment": "initial",
            "triggerPrice": current_price,
            "timestamp": int(datetime.now().timestamp() * 1000)
        }

    def handle_safety_order_execution_success(self, filled_price: float, filled_size: float):
        """Update active deal parameters on verified safety order fill"""
        if self.active_deal:
            self.active_deal.fill_safety_order(filled_price, filled_size)
            
            # Log updates to DuckDB
            self.db.update_trade_dca(
                trade_id=self.active_deal.deal_id,
                average_entry_price=self.active_deal.avg_price,
                size=self.active_deal.total_size,
                safety_orders_filled=self.active_deal.safety_orders_filled
            )

    def handle_deal_closed(self, pnl: float, status: str):
        """Finalize and close active deal record"""
        if self.active_deal:
            deal_id = self.active_deal.deal_id
            self.db.log_trade_close(trade_id=deal_id, pnl=pnl, exit_status=status)
            
            self.active_deal = None
            self.last_deal_close_time = datetime.now().timestamp()
            logger.info(f"DCA Position closed: {deal_id} (PnL: {pnl:.2f}, Status: {status.upper()})")

    def handle_initial_entry_failure(self):
        """Cancel and void active virtual deal if the initial order failed in Chrome DOM"""
        if self.active_deal:
            deal_id = self.active_deal.deal_id
            self.db.log_trade_close(trade_id=deal_id, pnl=0.0, exit_status="failed")
            self.active_deal = None
            # Set cooldown so we don't instantly try to re-enter a broken page loop
            self.last_deal_close_time = datetime.now().timestamp()
            logger.warn(f"DCA Position [{deal_id}] cancelled because execution reported failure in extension DOM.")

    def synchronize_with_dom(self, dom_position_info: Dict[str, Any]):
        """
        CRITICAL HEARTBEAT PARITY SYNC.
        Compares virtual position parameters with the real exchange DOM position list.
        Synchronizes instantly on mismatch.
        """
        has_pos = dom_position_info.get('hasPosition', False)
        
        # Case 1: Python thinks we have an active deal, but MEXC has no position.
        # (Exit trigger occurred on phone, liquidation, or user closed it manually)
        if self.active_deal and not has_pos:
            logger.warn(f"REALITY MISMATCH: Python active deal [{self.active_deal.deal_id}] running, but DOM position is empty! Force-closing deal record.")
            self.handle_deal_closed(pnl=0.0, status="completed")
            
        # Case 2: Python thinks there is no active position, but DOM has one.
        # (We are out of sync, or the user manually entered a position)
        elif self.active_deal is None and has_pos:
            logger.warn("REALITY MISMATCH: Python has no active deal records, but DOM has an active position! Manual sync required.")
            # For safety, we keep position tracking disabled until the position closes.

    def _create_close_command(self, status: str) -> Dict[str, Any]:
        """Generate a close position command payload"""
        return {
            "commandId": f"cmd_close_{self.active_deal.deal_id}_{int(datetime.now().timestamp())}",
            "action": "closePosition",
            "symbol": self.active_deal.symbol,
            "status": status, # completed | stopped_out
            "timestamp": int(datetime.now().timestamp() * 1000)
        }
