"""
main.py
Entry point for the IBKR Algorithmic Trading System.

Usage:
    python main.py --symbol AAPL --strategy vwap --qty 10
    python main.py --symbol MSFT --strategy ma   --qty 5  --port 7496

Connects to TWS paper-trading account (port 7497 by default),
streams live data, generates signals, and places bracket orders.
"""

import argparse
import time
import logging
import pandas as pd
from ibapi.contract import Contract

from src.market_data import MarketDataApp, make_futures_contract, make_stock_contract
from src.order_manager import OrderManagerApp
from src.strategy import VWAPStrategy, MACrossStrategy
from src.trade_logger import TradeLogger

logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────────────────────────────
# Combined app (single connection handles data + orders)
# ──────────────────────────────────────────────────────────────────────

class TradingBot(MarketDataApp, OrderManagerApp):
    """Merges market data and order management into one TWS connection."""
    pass


# ──────────────────────────────────────────────────────────────────────
# Risk parameters (edit here or make CLI args)
# ──────────────────────────────────────────────────────────────────────

STOP_LOSS_PCT   = 0.005   # 0.5% stop loss below entry
TAKE_PROFIT_PCT = 0.010   # 1.0% take profit above entry


# ──────────────────────────────────────────────────────────────────────
# Main loop
# ──────────────────────────────────────────────────────────────────────

def run(symbol: str, strategy_name: str, qty: int, port: int, duration: str, asset_type: str = "stock", exchange: str = "SMART", expiry: str = ""):
    bot = TradingBot()
    trade_log = TradeLogger(csv_path="logs/trades.csv")

    # --- Connect ---
    bot.connect_and_run(port=port)

    if asset_type == "futures":
        contract = make_futures_contract(symbol, exchange, expiry=expiry)
    else:
        contract = make_stock_contract(symbol)

    # --- Pull historical bars 
    # for strategy warm-up ---
    HIST_REQ_ID = 1
    bot.request_historical_data(HIST_REQ_ID, contract, duration=duration, bar_size="1 min")
    bars = bot.wait_for_historical(HIST_REQ_ID, timeout=60)

    if not bars:
        logger.error("No historical data received. Exiting.")
        bot.safe_disconnect()
        return

    df = pd.DataFrame(bars)
    df["close"] = df["close"].astype(float)
    df["high"]  = df["high"].astype(float)
    df["low"]   = df["low"].astype(float)
    df["open"]  = df["open"].astype(float)
    df["volume"] = df["volume"].astype(float)

    # --- Choose strategy ---
    if strategy_name == "vwap":
        strategy = VWAPStrategy()
    else:
        strategy = MACrossStrategy()

    df = strategy.generate_signals(df)

    # ---  live tick data ---
    TICK_REQ_ID = 2
    last_price_holder = {"last": float(df["close"].iloc[-1])}
    bot.tick_data[TICK_REQ_ID] = last_price_holder

    logger.info("Bot running — monitoring %s for signals. Press Ctrl+C to stop.", symbol)

    in_position = False
    last_signal = "HOLD"

    try:
        while True:
            time.sleep(1)
            tick = bot.tick_data.get(TICK_REQ_ID, {})
            last_price = float(df["close"].iloc[-1])

            if last_price <= 0:
                continue

            # Re-run strategy on latest bar snapshot
            # (In production: append new bar each minute)
            latest_signal = df["signal"].iloc[-1]

            if (latest_signal == "BUY") and not in_position and last_signal != "BUY":
                entry = last_price
                sl    = round(entry * (1 - STOP_LOSS_PCT), 2)
                tp    = round(entry * (1 + TAKE_PROFIT_PCT), 2)

                group = bot.place_bracket_order(contract, "BUY", qty, entry, sl, tp)
                trade_log.log_fill(
                    symbol=symbol, action="BUY", quantity=qty,
                    fill_price=entry, order_type="LMT",
                    order_id=group.parent_id, strategy=strategy_name.upper(),
                    expected_price=entry,
                )
                in_position = True
                logger.info(">>> ENTRY  BUY %d %s @ %.2f  SL=%.2f  TP=%.2f",
                            qty, symbol, entry, sl, tp)

            elif latest_signal == "SELL" and in_position and last_signal != "SELL":
                bot.place_market_order(contract, "SELL", qty)
                in_position = False
                logger.info(">>> EXIT  SELL %d %s @ %.2f", qty, symbol, last_price)

            last_signal = latest_signal

    except KeyboardInterrupt:
        logger.info("Shutting down...")
    finally:
        trade_log.print_metrics()
        bot.safe_disconnect()


# ──────────────────────────────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="IBKR Algorithmic Trading Bot")
    parser.add_argument("--symbol",   default="AAPL",  help="Ticker symbol")
    parser.add_argument("--strategy", default="vwap",  choices=["vwap", "ma"],
                        help="Strategy: vwap or ma (moving average crossover)")
    parser.add_argument("--qty",      default=10,  type=int, help="Order quantity")
    parser.add_argument("--port",     default=7497, type=int,
                        help="TWS port (7497=paper, 7496=live)")
    parser.add_argument("--duration", default="5 D",
                        help="Historical data duration e.g. '5 D', '1 M'")
    parser.add_argument("--type", default="stock", choices=["stock", "futures"],
                        help="stock or futures")
    parser.add_argument("--exchange", default="SMART",
                        help="Exchange e.g. SMART, COMEX, NYMEX, CBOT")
    parser.add_argument("--expiry", default="",
                    help="Futures expiry e.g. 202506 for June 2026")
    args = parser.parse_args()

    run(args.symbol, args.strategy, args.qty, args.port, args.duration, args.type, args.exchange, args.expiry)

