# config.py
import os

# --- MT5 Connection Settings ---
MT5_PATH = r"C:\MetaTrader 5_E\terminal64.exe"
MT5_LOGIN = int(os.getenv("MT5_LOGIN", "0"))
MT5_PASSWORD = os.getenv("MT5_PASSWORD", "")
MT5_SERVER = "MetaQuotes-Demo"

# --- Trading Parameters ---
SYMBOL = "XAUUSD"
MAGIC_NUMBER = 0
DEVIATION_POINTS = 50

# --- Risk & Position Management ---
# The strategy opens TWO positions simultaneously. 
# Each position risks this percentage of your total balance.
RISK_PERCENT_PER_TICKET = 0.5  # Total risk per signal = 1.0%

# ATR Multipliers
SL_ATR_MULT = 1.2       # Hard SL distance
TP_ATR_MULT = 1.8       # Hard TP distance (Applied to Ticket 1 only)
TRAIL_ATR_MULT = 1.4    # Trailing SL distance (Applied to Ticket 2 only)

# --- Indicator Settings ---
# Adaptive Kalman Filter
KALMAN_ADAPT_LEN = 20
KALMAN_K_R = 1.0        # Smoothing Sensitivity
KALMAN_K_Q = 0.1        # Adaptation Speed

# Moving Average
MA_LENGTH = 50
MA_TYPE = "SMA"         # Options: "SMA" or "WMA"

# --- Timeframe Toggles ---
# Set to True to enable trading on that timeframe, False to disable.
TIMEFRAMES = {
    "1d": True,
    "4h": True,
    "1h": True,
    "15m": True,
    "5m": True,
    "1m": True
}