"""
market_data.py
Streams real-time tick data and fetches historical OHLCV bars from IBKR.
"""

import time
import logging
from collections import defaultdict
from ibapi.contract import Contract
from ibapi.common import BarData
from src.ibkr_connection import IBKRConnection

logger = logging.getLogger(__name__)


def make_stock_contract(symbol: str, exchange: str = "SMART", currency: str = "USD") -> Contract:
    c = Contract()
    c.symbol = symbol
    c.secType = "STK"
    c.exchange = exchange
    c.currency = currency
    return c

def make_futures_contract(symbol, exchange, currency="USD", expiry=""):
    c = Contract()
    c.symbol = symbol
    c.secType = "FUT"
    c.exchange = exchange
    c.currency = currency
    c.lastTradeDateOrContractMonth = expiry
    return c

class MarketDataApp(IBKRConnection):
    """
    Extends base connection with market data capabilities:
    - Real-time tick streaming (bid/ask/last)
    - Historical bar requests (1-min, daily, etc.)
    """

    def __init__(self):
        super().__init__()
        self.tick_data: dict[int, dict] = defaultdict(dict)   # reqId -> latest tick
        self.historical_bars: dict[int, list] = defaultdict(list)  # reqId -> list of bars
        self._hist_done: dict[int, bool] = {}

    # ------------------------------------------------------------------
    # Real-time tick data
    # ------------------------------------------------------------------

    def request_market_data(self, req_id: int, contract: Contract):
        """Subscribe to real-time top-of-book data."""
        self.reqMarketDataType(3)
        self.reqMktData(req_id, contract, "", False, False, [])
        logger.info("Requested market data reqId=%d symbol=%s", req_id, contract.symbol)

    def tickPrice(self, reqId, tickType, price, attrib):
        """
        tickType codes (most useful):
          1 = Bid, 2 = Ask, 4 = Last, 6 = High, 7 = Low, 9 = Close
        """
        type_names = {1: "bid", 2: "ask", 4: "last", 6: "high", 7: "low", 9: "close"}
        name = type_names.get(tickType)
        if name and price > 0:
            self.tick_data[reqId][name] = price

    def tickSize(self, reqId, tickType, size):
        if tickType == 8:  # volume
            self.tick_data[reqId]["volume"] = size

    # ------------------------------------------------------------------
    # Historical bar data
    # ------------------------------------------------------------------

    def request_historical_data(
        self,
        req_id: int,
        contract: Contract,
        duration: str = "30 D",
        bar_size: str = "1 min",
        what_to_show: str = "TRADES",
    ):
        """
        duration examples : "30 D", "1 Y", "5 Y"
        bar_size examples : "1 min", "5 mins", "1 hour", "1 day"
        """
        self._hist_done[req_id] = False
        self.historical_bars[req_id] = []
        self.reqHistoricalData(
            req_id, contract, "", duration, bar_size, what_to_show, 1, 1, False, []
        )
        logger.info(
            "Requested historical data reqId=%d symbol=%s duration=%s bar=%s",
            req_id, contract.symbol, duration, bar_size,
        )

    def historicalData(self, reqId: int, bar: BarData):
        self.historical_bars[reqId].append({
            "date": bar.date,
            "open": bar.open,
            "high": bar.high,
            "low": bar.low,
            "close": bar.close,
            "volume": bar.volume,
        })

    def historicalDataEnd(self, reqId: int, start: str, end: str):
        self._hist_done[reqId] = True
        self.data_ready_event.set()
        logger.info("Historical data complete reqId=%d  bars=%d", reqId, len(self.historical_bars[reqId]))

    def wait_for_historical(self, req_id: int, timeout: int = 30) -> list[dict]:
        """Block until historical data for req_id is fully received."""
        deadline = time.time() + timeout
        while not self._hist_done.get(req_id, False):
            if time.time() > deadline:
                raise TimeoutError(f"Historical data reqId={req_id} timed out")
            time.sleep(0.1)
        return self.historical_bars[req_id]
