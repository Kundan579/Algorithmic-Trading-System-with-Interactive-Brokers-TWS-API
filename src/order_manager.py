"""
order_manager.py
Handles all order placement via IBKR TWS API.
Supports market orders, limit orders, and full bracket orders
(entry + stop-loss + take-profit) using the EWrapper/EClient pattern.
"""

import threading
import logging
from dataclasses import dataclass, field
from typing import Optional

from ibapi.order import Order
from ibapi.contract import Contract
from ibapi.order_state import OrderState
from src.ibkr_connection import IBKRConnection

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────
# Data classes
# ──────────────────────────────────────────────────────────────────────

@dataclass
class OrderRecord:
    order_id: int
    symbol: str
    action: str          # BUY / SELL
    quantity: int
    order_type: str      # MKT / LMT / STP
    limit_price: float = 0.0
    stop_price: float = 0.0
    status: str = "Submitted"
    filled: int = 0
    avg_fill_price: float = 0.0
    parent_id: int = 0   # 0 means it's a parent order


@dataclass
class BracketGroup:
    parent_id: int
    stop_loss_id: int
    take_profit_id: int
    symbol: str
    quantity: int
    records: dict = field(default_factory=dict)


# ──────────────────────────────────────────────────────────────────────
# Order Manager
# ──────────────────────────────────────────────────────────────────────

class OrderManagerApp(IBKRConnection):
    """
    Manages order lifecycle:
      - Place market / limit orders
      - Place full bracket orders (parent + SL + TP)
      - Track fills via orderStatus / execDetails callbacks
    """

    def __init__(self):
        super().__init__()
        self._order_lock = threading.Lock()
        self.orders: dict[int, OrderRecord] = {}
        self.brackets: dict[int, BracketGroup] = {}  # keyed by parent_id

    # ------------------------------------------------------------------
    # Order ID management
    # ------------------------------------------------------------------

    def _next_id(self) -> int:
        oid = self.next_order_id
        self.next_order_id += 1
        return oid

    # ------------------------------------------------------------------
    # Order builders
    # ------------------------------------------------------------------

    @staticmethod
    def _market_order(action: str, qty: int) -> Order:
        o = Order()
        o.action = action
        o.orderType = "MKT"
        o.totalQuantity = qty
        o.eTradeOnly = False
        o.firmQuoteOnly = False
        return o

    @staticmethod
    def _limit_order(action: str, qty: int, limit_price: float,
                     transmit: bool = True, parent_id: int = 0) -> Order:
        o = Order()
        o.action = action
        o.orderType = "LMT"
        o.totalQuantity = qty
        o.lmtPrice = limit_price
        o.transmit = transmit
        o.parentId = parent_id
        o.eTradeOnly = False
        o.firmQuoteOnly = False
        return o

    @staticmethod
    def _stop_order(action: str, qty: int, stop_price: float,
                    transmit: bool = True, parent_id: int = 0) -> Order:
        o = Order()
        o.action = action
        o.orderType = "STP"
        o.totalQuantity = qty
        o.auxPrice = stop_price
        o.transmit = transmit
        o.parentId = parent_id
        o.eTradeOnly = False
        o.firmQuoteOnly = False
        return o

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def place_market_order(self, contract: Contract, action: str, qty: int) -> int:
        """Place a simple market order. Returns order ID."""
        oid = self._next_id()
        order = self._market_order(action, qty)
        with self._order_lock:
            self.orders[oid] = OrderRecord(oid, contract.symbol, action, qty, "MKT")
        self.placeOrder(oid, contract, order)
        logger.info("Market order placed  id=%d  %s %d %s", oid, action, qty, contract.symbol)
        return oid

    def place_bracket_order(
        self,
        contract: Contract,
        action: str,
        qty: int,
        entry_price: float,
        stop_loss_price: float,
        take_profit_price: float,
    ) -> BracketGroup:
        """
        Place a bracket order:
          1. Limit entry order (transmit=False)
          2. Stop-loss child        (transmit=False)
          3. Take-profit child      (transmit=True  ← triggers all three)
        TWS requires all three to share the same parentId, with only the
        last child having transmit=True.
        """
        exit_action = "SELL" if action == "BUY" else "BUY"

        parent_id = self._next_id()
        sl_id      = self._next_id()
        tp_id      = self._next_id()

        parent_order = self._limit_order(action, qty, entry_price,
                                         transmit=False)
        sl_order     = self._stop_order(exit_action, qty, stop_loss_price,
                                        transmit=False, parent_id=parent_id)
        tp_order     = self._limit_order(exit_action, qty, take_profit_price,
                                         transmit=True, parent_id=parent_id)

        group = BracketGroup(
            parent_id=parent_id, stop_loss_id=sl_id,
            take_profit_id=tp_id, symbol=contract.symbol, quantity=qty,
            records={
                parent_id: OrderRecord(parent_id, contract.symbol, action, qty, "LMT", limit_price=entry_price),
                sl_id:     OrderRecord(sl_id, contract.symbol, exit_action, qty, "STP", stop_price=stop_loss_price, parent_id=parent_id),
                tp_id:     OrderRecord(tp_id, contract.symbol, exit_action, qty, "LMT", limit_price=take_profit_price, parent_id=parent_id),
            }
        )
        with self._order_lock:
            self.brackets[parent_id] = group
            self.orders.update(group.records)

        self.placeOrder(parent_id, contract, parent_order)
        self.placeOrder(sl_id,     contract, sl_order)
        self.placeOrder(tp_id,     contract, tp_order)

        logger.info(
            "Bracket order placed  parent=%d  SL=%d  TP=%d  %s %d %s  entry=%.2f  sl=%.2f  tp=%.2f",
            parent_id, sl_id, tp_id, action, qty, contract.symbol,
            entry_price, stop_loss_price, take_profit_price,
        )
        return group

    def cancel_order(self, order_id: int):
        self.cancelOrder(order_id, "")
        logger.info("Cancel requested for order %d", order_id)

    # ------------------------------------------------------------------
    # EWrapper callbacks — order status tracking
    # ------------------------------------------------------------------

    def orderStatus(self, orderId, status, filled, remaining,
                    avgFillPrice, permId, parentId, lastFillPrice,
                    clientId, whyHeld, mktCapPrice):
        with self._order_lock:
            if orderId in self.orders:
                rec = self.orders[orderId]
                rec.status = status
                rec.filled = filled
                rec.avg_fill_price = avgFillPrice
        logger.info(
            "OrderStatus id=%d  status=%s  filled=%s  avgPrice=%.2f",
            orderId, status, filled, avgFillPrice,
        )

    def openOrder(self, orderId, contract, order, orderState: OrderState):
        logger.debug("OpenOrder id=%d  symbol=%s  status=%s",
                     orderId, contract.symbol, orderState.status)

    def execDetails(self, reqId, contract, execution):
        logger.info(
            "Execution  orderId=%d  symbol=%s  side=%s  shares=%s  price=%.2f",
            execution.orderId, contract.symbol, execution.side,
            execution.shares, execution.price,
        )
