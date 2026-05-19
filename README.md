# IBKR Algorithmic Trading System

A fully automated Python trading system built on the **Interactive Brokers TWS API** (`ibapi`). Streams real-time market data, generates trade signals using VWAP mean-reversion or Moving Average crossover strategies, and places **bracket orders** (entry + stop-loss + take-profit) directly through TWS.

---

## Features

| Feature | Detail |
|---|---|
| **Live data streaming** | Real-time tick data via `reqMktData` (bid/ask/last/volume) |
| **Historical bars** | OHLCV bars via `reqHistoricalData` for strategy warm-up |
| **VWAP strategy** | Mean-reversion with RSI confirmation filter |
| **MA Crossover strategy** | EMA(9) / SMA(21) golden/death cross |
| **Bracket orders** | Entry limit + stop-loss + take-profit via EWrapper/EClient |
| **Trade logging** | Dual-write to CSV and MySQL |
| **Performance metrics** | PnL, Sharpe ratio, max drawdown, win rate |

---

## Setup

### 1. Install TWS or IB Gateway
Download from [Interactive Brokers](https://www.interactivebrokers.com/en/trading/tws.php).  
Enable API access: **File → Global Configuration → API → Settings → Enable ActiveX and Socket Clients**.

### 2. Open a Paper Trading Account
Log in to [IBKR Client Portal](https://www.interactivebrokers.com) → Switch to Paper Trading.  
Default paper trading port: **7497**.

### 3. Install dependencies
```bash
pip install -r requirements.txt
```

> **Note:** `ibapi` must be installed from the TWS API download (not PyPI).  
> Download from IBKR → unzip → `cd IBJts/source/pythonclient && python setup.py install`

---

## Usage

```bash
# VWAP strategy on AAPL, 10 shares, paper trading
python main.py --symbol AAPL --strategy vwap --qty 10

# MA Crossover on MSFT, 5 shares
python main.py --symbol MSFT --strategy ma --qty 5

# Live account (port 7496) — use with caution
python main.py --symbol AAPL --strategy vwap --qty 1 --port 7496
```

---

## Project Structure

```
project1_ibkr_trading/
├── main.py                  # Entry point — wires everything together
├── requirements.txt
├── src/
│   ├── ibkr_connection.py   # Base EWrapper/EClient connection class
│   ├── market_data.py       # Real-time tick & historical bar requests
│   ├── order_manager.py     # Market, limit, and bracket order placement
│   ├── strategy.py          # VWAP and MA Crossover signal generation
│   └── trade_logger.py      # CSV + MySQL logging + performance metrics
└── logs/
    ├── trading.log          # Runtime log
    └── trades.csv           # Trade records
```

---

## Bracket Order Logic

```
BUY entry @ limit_price
  ├── SELL stop-loss  @ entry × (1 - 0.5%)
  └── SELL take-profit @ entry × (1 + 1.0%)
```
All three orders share the same `parentId`. TWS auto-cancels the remaining child when one fills.

---

## Performance Output

```
=============================================
  PERFORMANCE SUMMARY
=============================================
  total_trades         42
  closed_trades        38
  win_rate             57.89
  total_pnl            312.50
  avg_pnl              8.22
  max_drawdown         -145.00
  sharpe_ratio         1.3241
=============================================
```

---

## Disclaimer
This system is for **educational and paper-trading purposes only**. Past performance does not guarantee future results. Always test thoroughly before using real capital.
