#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
config.py — All configuration for the Kalman+SMA strategy.

Edit the values in this file to control every aspect of the strategy.
"""

import os

# =============================================================================
# ── MT5 CONNECTION ────────────────────────────────────────────────────────────
# =============================================================================

# Full path to your MetaTrader 5 terminal executable.
# Examples:
#   Windows : r"C:\MetaTrader 5\terminal64.exe"
#   Custom  : r"C:\MetaTrader 5_C\terminal64.exe"
# Leave as empty string "" to skip auto-launch and just attach to a running terminal.
MT5_TERMINAL_PATH: str = r"C:\MetaTrader 5_E\terminal64.exe"

# MT5 account credentials
MT5_LOGIN:    str = "108020441"          # your account number (as string)
MT5_PASSWORD: str = "P@2pJqBo"          # your account password
MT5_SERVER:   str = "MetaQuotes-Demo"   # broker server name

# Trading symbol (e.g. "XAUUSD", "EURUSD", "BTCUSD")
SYMBOL: str = "XAUUSD"

# MT5 magic number (integer identifier for this strategy's orders)
MAGIC: int = 20240001

# Max spread in points — skip entry if spread wider than this
MAX_SPREAD_POINTS: int = 300

# Slippage / deviation in points allowed on order execution
DEVIATION_POINTS: int = 80

# =============================================================================
# ── TIMEFRAME SELECTION ───────────────────────────────────────────────────────
# =============================================================================
# Set each timeframe to True (active) or False (disabled).
# Active timeframes are monitored simultaneously; a signal on ANY enabled TF
# can open a trade (tagged with its originating timeframe).

TIMEFRAME_ENABLED: dict[str, bool] = {
    "1d":  True,
    "4h":  True,
    "1h":  True,
    "15m": True,
    "5m":  True,
    "1m":  True,   # ← flip to True to enable 1-minute trading
}

# =============================================================================
# ── KALMAN FILTER SETTINGS ───────────────────────────────────────────────────
# =============================================================================

# Lookback length for ATR/StdDev used in Kalman adaptation
KALMAN_ADAPT_LEN: int = 20

# Volatility measure: "ATR" or "StdDev"
KALMAN_VOL_TYPE: str = "ATR"

# R Multiplier — scales measurement noise (higher → more smoothing in high vol)
KALMAN_R_MULT: float = 1.0

# Q Multiplier — scales process noise (higher → faster adaptation)
KALMAN_Q_MULT: float = 0.1

# =============================================================================
# ── SMA SETTINGS ─────────────────────────────────────────────────────────────
# =============================================================================

# Period of the Simple Moving Average used for crossover signals
SMA_PERIOD: int = 9

# =============================================================================
# ── ATR SETTINGS (used for SL / TP / trailing) ───────────────────────────────
# =============================================================================

# ATR period used when computing SL, TP, and trailing distances
ATR_PERIOD: int = 14

# =============================================================================
# ── STOP-LOSS ─────────────────────────────────────────────────────────────────
# =============================================================================

# SL distance = SL_ATR_MULT × ATR
# Change this to adjust how wide your stop loss is.
SL_ATR_MULT: float = 1.4

# =============================================================================
# ── POSITION SIZING ──────────────────────────────────────────────────────────
# =============================================================================

# Each signal opens TWO positions; each uses this fraction of the account balance
# as the notional risk (0.005 = 0.5%).
RISK_PER_POSITION_PCT: float = 0.005   # 0.5%

# Fallback lot size used if risk-based sizing fails
FALLBACK_LOT: float = 0.01

# =============================================================================
# ── POSITION 1 (Fixed TP) ────────────────────────────────────────────────────
# =============================================================================

# Position 1: SL = SL_ATR_MULT × ATR,  TP = TP1_ATR_MULT × ATR
TP1_ATR_MULT: float = 1.8

# =============================================================================
# ── POSITION 2 (Trailing SL) ─────────────────────────────────────────────────
# =============================================================================

# Position 2: SL = SL_ATR_MULT × ATR,  no fixed TP — SL trails price.
# The trailing distance is TRAIL_ATR_MULT × ATR (tighten-only, never widens).
TRAIL_ATR_MULT: float = 1.4

# Minimum SL movement (in points) required before we bother sending a modify order.
# Prevents spam-modifying the broker with tiny adjustments.
MIN_SL_BUMP_POINTS: int = 10

# =============================================================================
# ── TRADE REPORT ─────────────────────────────────────────────────────────────
# =============================================================================

REPORT_ENABLED: bool = True

# CSV file where the trade journal is stored (relative to the script directory)
TRADE_REPORT_FILE: str = "trade_report.csv"

# JSON file that tracks currently open positions across restarts
OPEN_TRADES_STATE_FILE: str = "open_trades_state.json"

# How many days back to search MT5 deal history when reconciling closed trades
HISTORY_DAYS_BACK: int = 30

# =============================================================================
# ── CANDLE POLLING ───────────────────────────────────────────────────────────
# =============================================================================

# How often (seconds) the main loop polls for new closed candles
POLL_INTERVAL_SEC: int = 2

# Maximum time (seconds) to wait for a new candle before processing anyway
MAX_CANDLE_WAIT_SEC: int = 900
