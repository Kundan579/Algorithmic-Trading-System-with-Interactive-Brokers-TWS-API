"""
strategy.py
Signal generation: VWAP mean-reversion and Moving Average crossover.
Both strategies return BUY / SELL / HOLD signals given a bar DataFrame.
"""

import pandas as pd
import numpy as np
import logging

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────

def compute_vwap(df: pd.DataFrame) -> pd.Series:
    """
    VWAP = cumulative(typical_price * volume) / cumulative(volume)
    Resets each day (group by date).
    """
    df = df.copy()
    df["typical"] = (df["high"] + df["low"] + df["close"]) / 3
    df["tp_vol"] = df["typical"] * df["volume"]
    df["date_only"] = pd.to_datetime(df["date"]).dt.date
    df["cum_tp_vol"] = df.groupby("date_only")["tp_vol"].cumsum()
    df["cum_vol"] = df.groupby("date_only")["volume"].cumsum()
    return df["cum_tp_vol"] / df["cum_vol"]


def compute_sma(series: pd.Series, window: int) -> pd.Series:
    return series.rolling(window=window).mean()


def compute_ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False).mean()


def compute_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = (-delta.clip(upper=0)).rolling(period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


# ──────────────────────────────────────────────────────────────────────
# Strategy 1: VWAP Mean-Reversion
# ──────────────────────────────────────────────────────────────────────

class VWAPStrategy:
    """
    BUY  when price drops more than `band` % below VWAP  (oversold)
    SELL when price rises more than `band` % above VWAP  (overbought)
    Uses RSI as a confirmation filter.
    """

    def __init__(self, band: float = 0.002, rsi_period: int = 14,
                 rsi_oversold: int = 40, rsi_overbought: int = 55):
        self.band = band
        self.rsi_period = rsi_period
        self.rsi_oversold = rsi_oversold
        self.rsi_overbought = rsi_overbought

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df["vwap"] = compute_vwap(df)
        df["rsi"] = compute_rsi(df["close"], self.rsi_period)
        df["dev"] = (df["close"] - df["vwap"]) / df["vwap"]

        conditions = [
            (df["dev"] < -self.band) & (df["rsi"] < self.rsi_oversold),   # oversold
            (df["dev"] >  self.band) & (df["rsi"] > self.rsi_overbought),  # overbought
        ]
        choices = ["BUY", "SELL"]
        df["signal"] = np.select(conditions, choices, default="HOLD")
        logger.debug("VWAP signals generated  BUY=%d  SELL=%d",
                     (df["signal"] == "BUY").sum(), (df["signal"] == "SELL").sum())
        return df


# ──────────────────────────────────────────────────────────────────────
# Strategy 2: Moving Average Crossover
# ──────────────────────────────────────────────────────────────────────

class MACrossStrategy:
    """
    BUY  when fast EMA crosses above slow SMA  (golden cross)
    SELL when fast EMA crosses below slow SMA  (death cross)
    """

    def __init__(self, fast: int = 9, slow: int = 21):
        self.fast = fast
        self.slow = slow

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df["ema_fast"] = compute_ema(df["close"], self.fast)
        df["sma_slow"] = compute_sma(df["close"], self.slow)
        df["prev_fast"] = df["ema_fast"].shift(1)
        df["prev_slow"] = df["sma_slow"].shift(1)

        buy  = (df["ema_fast"] > df["sma_slow"]) & (df["prev_fast"] <= df["prev_slow"])
        sell = (df["ema_fast"] < df["sma_slow"]) & (df["prev_fast"] >= df["prev_slow"])

        df["signal"] = np.where(buy, "BUY", np.where(sell, "SELL", "HOLD"))
        logger.debug("MA signals generated  BUY=%d  SELL=%d", buy.sum(), sell.sum())
        return df
