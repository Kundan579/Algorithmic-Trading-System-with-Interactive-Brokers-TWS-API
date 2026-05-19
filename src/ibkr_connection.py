"""
ibkr_connection.py
Base connection class for Interactive Brokers TWS API.
Handles connect/disconnect, error callbacks, and next valid order ID.
"""

import threading
import time
import logging
from ibapi.client import EClient
from ibapi.wrapper import EWrapper

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("logs/trading.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


class IBKRConnection(EWrapper, EClient):
    """
    Base class that merges EWrapper (callbacks) and EClient (requests).
    Maintains connection state and next valid order ID.
    """

    def __init__(self):
        EClient.__init__(self, self)
        self.next_order_id = None
        self.connected_event = threading.Event()
        self.data_ready_event = threading.Event()

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------

    def connect_and_run(self, host="127.0.0.1", port=7497, client_id=1):
        """Connect to TWS and start the message loop in a background thread."""
        self.connect(host, port, client_id)
        thread = threading.Thread(target=self.run, daemon=True)
        thread.start()
        # Wait up to 10 s for nextValidId to confirm connection
        if not self.connected_event.wait(timeout=10):
            raise ConnectionError("Timed out waiting for TWS connection. Is TWS/IB Gateway running?")
        logger.info("Connected to IBKR TWS (client_id=%d)", client_id)

    def safe_disconnect(self):
        self.disconnect()
        logger.info("Disconnected from IBKR TWS")

    # ------------------------------------------------------------------
    # EWrapper callbacks
    # ------------------------------------------------------------------

    def nextValidId(self, orderId: int):
        self.next_order_id = orderId
        self.connected_event.set()
        logger.info("Next valid order ID: %d", orderId)

    def error(self, reqId, errorCode, errorString, advancedOrderRejectJson=""):
        # 2104/2106/2158 are informational, not errors
        if errorCode in (2104, 2106, 2158):
            logger.debug("Info [%d] %s", errorCode, errorString)
        else:
            logger.error("Error reqId=%d code=%d: %s", reqId, errorCode, errorString)

    def connectionClosed(self):
        logger.warning("Connection to TWS closed")
