"""
trade_logger.py
Logs all trades to both CSV and MySQL.
Computes running PnL, Sharpe ratio, max drawdown, and win rate.
"""

import csv
import os
import logging
from datetime import datetime
from dataclasses import dataclass, asdict
from typing import Optional
import numpy as np

logger = logging.getLogger(__name__)

# MySQL is optional — falls back to CSV-only if not installed
try:
    import mysql.connector
    MYSQL_AVAILABLE = True
except ImportError:
    MYSQL_AVAILABLE = False
    logger.warning("mysql-connector-python not installed — logging to CSV only")


# ──────────────────────────────────────────────────────────────────────
# Data class
# ──────────────────────────────────────────────────────────────────────

@dataclass
class Trade:
    timestamp: str
    symbol: str
    action: str          # BUY / SELL
    quantity: int
    fill_price: float
    order_type: str      # MKT / LMT / STP
    order_id: int
    strategy: str        # e.g. "VWAP" or "MA_CROSS"
    pnl: float = 0.0     # filled in when position closes
    slippage: float = 0.0


# ──────────────────────────────────────────────────────────────────────
# Logger
# ──────────────────────────────────────────────────────────────────────

class TradeLogger:
    """
    Dual-write trade records to CSV and optionally MySQL.
    Provides real-time performance metrics.
    """

    CSV_FIELDS = [
        "timestamp", "symbol", "action", "quantity", "fill_price",
        "order_type", "order_id", "strategy", "pnl", "slippage",
    ]

    def __init__(
        self,
        csv_path: str = "logs/trades.csv",
        mysql_config: Optional[dict] = None,
    ):
        self.csv_path = csv_path
        self.mysql_config = mysql_config
        self.trades: list[Trade] = []
        self._conn = None

        self._init_csv()
        if mysql_config and MYSQL_AVAILABLE:
            self._init_mysql()

    # ------------------------------------------------------------------
    # CSV
    # ------------------------------------------------------------------

    def _init_csv(self):
        os.makedirs(os.path.dirname(self.csv_path), exist_ok=True)
        exists = os.path.isfile(self.csv_path)
        with open(self.csv_path, "a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=self.CSV_FIELDS)
            if not exists:
                writer.writeheader()

    def _write_csv(self, trade: Trade):
        with open(self.csv_path, "a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=self.CSV_FIELDS)
            writer.writerow(asdict(trade))

    # ------------------------------------------------------------------
    # MySQL
    # ------------------------------------------------------------------

    def _init_mysql(self):
        try:
            self._conn = mysql.connector.connect(**self.mysql_config)
            cursor = self._conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS trades (
                    id          INT AUTO_INCREMENT PRIMARY KEY,
                    timestamp   DATETIME,
                    symbol      VARCHAR(20),
                    action      VARCHAR(4),
                    quantity    INT,
                    fill_price  DECIMAL(12,4),
                    order_type  VARCHAR(10),
                    order_id    INT,
                    strategy    VARCHAR(30),
                    pnl         DECIMAL(12,4),
                    slippage    DECIMAL(12,4)
                )
            """)
            self._conn.commit()
            logger.info("MySQL trade table ready")
        except Exception as e:
            logger.error("MySQL init failed: %s — falling back to CSV only", e)
            self._conn = None

    def _write_mysql(self, trade: Trade):
        if not self._conn:
            return
        try:
            cursor = self._conn.cursor()
            cursor.execute("""
                INSERT INTO trades
                (timestamp, symbol, action, quantity, fill_price,
                 order_type, order_id, strategy, pnl, slippage)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (
                trade.timestamp, trade.symbol, trade.action, trade.quantity,
                trade.fill_price, trade.order_type, trade.order_id,
                trade.strategy, trade.pnl, trade.slippage,
            ))
            self._conn.commit()
        except Exception as e:
            logger.error("MySQL write failed: %s", e)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def log(self, trade: Trade):
        self.trades.append(trade)
        self._write_csv(trade)
        self._write_mysql(trade)
        logger.info(
            "Trade logged  %s %s %d @ %.2f  PnL=%.2f  slip=%.4f",
            trade.action, trade.symbol, trade.quantity,
            trade.fill_price, trade.pnl, trade.slippage,
        )

    def log_fill(
        self,
        symbol: str,
        action: str,
        quantity: int,
        fill_price: float,
        order_type: str,
        order_id: int,
        strategy: str,
        expected_price: float = 0.0,
        pnl: float = 0.0,
    ):
        slippage = abs(fill_price - expected_price) if expected_price else 0.0
        t = Trade(
            timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            symbol=symbol, action=action, quantity=quantity,
            fill_price=fill_price, order_type=order_type,
            order_id=order_id, strategy=strategy,
            pnl=pnl, slippage=slippage,
        )
        self.log(t)

    # ------------------------------------------------------------------
    # Performance metrics
    # ------------------------------------------------------------------

    def metrics(self) -> dict:
        if not self.trades:
            return {}

        pnls = [t.pnl for t in self.trades if t.pnl != 0]
        if not pnls:
            return {"total_trades": len(self.trades), "message": "No closed trades yet"}

        pnls_arr = np.array(pnls)
        wins = (pnls_arr > 0).sum()
        total_pnl = pnls_arr.sum()
        cumulative = np.cumsum(pnls_arr)
        peak = np.maximum.accumulate(cumulative)
        drawdowns = cumulative - peak
        max_dd = drawdowns.min()

        # Sharpe (annualised, assumes daily returns, 252 trading days)
        if pnls_arr.std() > 0:
            sharpe = (pnls_arr.mean() / pnls_arr.std()) * np.sqrt(252)
        else:
            sharpe = 0.0

        m = {
            "total_trades":  len(self.trades),
            "closed_trades": len(pnls),
            "win_rate":      round(wins / len(pnls) * 100, 2),
            "total_pnl":     round(float(total_pnl), 2),
            "avg_pnl":       round(float(pnls_arr.mean()), 2),
            "max_drawdown":  round(float(max_dd), 2),
            "sharpe_ratio":  round(float(sharpe), 4),
        }
        logger.info("Performance metrics: %s", m)
        return m

    def print_metrics(self):
        m = self.metrics()
        print("\n" + "=" * 45)
        print("  PERFORMANCE SUMMARY")
        print("=" * 45)
        for k, v in m.items():
            print(f"  {k:<20} {v}")
        print("=" * 45 + "\n")
