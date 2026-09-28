#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
justchart.py — Hybrid System: M1 Execution + H1 Macro Trend Following 

Upgrades:
  - MACRO REGIME (Hurst Exponent) replaces the "MA Distance Gates"
  - NOISE REDUCTION (Kalman Filter) replaces "Bullish 1/2/3" MA structures
"""

import os, json, warnings, numpy as np, pandas as pd
from datetime import datetime, timezone
import MetaTrader5 as mt5
import sys

# ---- plotting (headless) ----
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

# =========================
# User Config (HEAD)
# =========================

SYMBOL = "XAUUSD"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_SIGNAL_JSON = os.path.join(BASE_DIR, f"{SYMBOL}_signal.json")

# ---- Timeframes ----
TF_LOGIC_1 = "1m"    # Execution TF (Touches happen here)
TF_MACRO = "1h"      # Macro TF for Hurst Exponent
HURST_THRESHOLD = 0.55 # Minimum H value to permit trading

# ---- MA periods (Kept purely for 'Touch' Support/Resistance) ----
MA1_PERIOD = 13      # smoothed on close
MA2_PERIOD = 18      # EMA close
MA3_PERIOD = 50      # EMA close
MA4_PERIOD = 500     # Linear weighted on low
MA5_PERIOD = 1600    # EMA low
MA6_PERIOD = 1600    # EMA high
MA7_PERIOD = 1600    # EMA close

# ---- Bollinger & Volatility ----
BOLL_PERIOD      = 20
BOLL_STDDEV      = 2.0
RANGE_BB_PIPS    = 500   
USE_RANGE_FILTER = False 
SL_EXTRA_PIPS = 22

# ---- NEW: BETWEEN mode ----
BETWEEN_ENABLED = True

# ---- NEW: MARGIN touch mode ----
MARGIN_ENABLED  = False
MARGIN_PIPS     = 5       

# ---- NEW: HIGHRISK trig4 ----
HIGHRISK_ENABLED = False

# ---- SL/Exit method ----
SL_METHOD         = "ATR_STATIC"
ATR_PERIOD        = 14
SL_ATR_MULTIPLIER = 1.2

# ---- SL extra rules ----
SL_MIN_DIST_PIPS    = 120
TRIG3_EXTRA_SL_PIPS = 120

# ---- TP / Bollinger distance ----
BOLLINGER_DIST       = 0.0
MAX_TP_DISTANCE_PIPS = 250
TP_ATR_MULTIPLIER    = 1.8

# =================
# Math & Indicators
# =================

def calculate_hurst_exponent(series: pd.Series, max_lag=20) -> float:
    """Calculates the long-term memory of the market (Trending vs Ranging)."""
    time_series = series.to_numpy()
    if len(time_series) < max_lag * 2:
        return 0.5
    lags = range(2, max_lag)
    tau = [np.std(np.subtract(time_series[lag:], time_series[:-lag])) for lag in lags]
    tau = np.maximum(tau, 1e-10) # Prevent log(0)
    poly = np.polyfit(np.log(list(lags)), np.log(tau), 1)
    return float(poly[0])

def kalman_filter(series: pd.Series, Q=1e-5, R=0.01) -> pd.Series:
    """1D Kalman Filter to extract the true price from market noise."""
    sz = len(series)
    xhat = np.zeros(sz)
    P = np.zeros(sz)
    xhat[0] = series.iloc[0]
    P[0] = 1.0
    for k in range(1, sz):
        xhatminus = xhat[k-1]
        Pminus = P[k-1] + Q
        K = Pminus / (Pminus + R)
        xhat[k] = xhatminus + K * (series.iloc[k] - xhatminus)
        P[k] = (1 - K) * Pminus
    return pd.Series(xhat, index=series.index)

def smma(series: pd.Series, length: int) -> pd.Series:
    s = pd.Series(series, dtype=float)
    return s.ewm(alpha=1.0/length, adjust=False).mean()

def ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False).mean()

def wma(series: pd.Series, length: int) -> pd.Series:
    arr = series.to_numpy(dtype=float)
    n = len(arr)
    if length <= 1 or n < length:
        return pd.Series([np.nan]*n, index=series.index)
    weights = np.arange(1, length+1, dtype=float)
    w_sum = weights.sum()
    res = np.full(n, np.nan)
    for i in range(length-1, n):
        window = arr[i-length+1:i+1]
        res[i] = np.dot(window, weights) / w_sum
    return pd.Series(res, index=series.index)

def bollinger_bands(series: pd.Series, length: int, stddev: float):
    mid = series.rolling(length).mean()
    std = series.rolling(length).std(ddof=0)
    upper = mid + stddev * std
    lower = mid - stddev * std
    return mid, upper, lower

def calculate_atr(df: pd.DataFrame, period: int = 14) -> float:
    if df.empty:
        return 0.0
    high_low   = df["high"] - df["low"]
    high_close = (df["high"] - df["close"].shift(1)).abs()
    low_close  = (df["low"]  - df["close"].shift(1)).abs()
    tr  = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = tr.ewm(span=period, adjust=False).mean()
    return float(atr.iloc[-1])

# =================
# MT5 Data Handling
# =================

def fetch_mt5_data(symbol: str, interval: str, bars_needed: int) -> pd.DataFrame:
    tf_map = {
        "1m": mt5.TIMEFRAME_M1, "1h": mt5.TIMEFRAME_H1,
    }
    tf_const = tf_map.get(interval.lower(), mt5.TIMEFRAME_M1)
    rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, bars_needed)
    if rates is None or len(rates) == 0:
        raise RuntimeError(f"No data retrieved from MT5 for {symbol} {interval}.")
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.set_index("time").sort_index()
    df = df.iloc[:-1] # drop forming bar
    df = df.rename(columns=str.lower)
    return df[["open", "high", "low", "close"]]

# =================
# Main Logic
# =================

def main():
    warnings.filterwarnings("ignore")
    now = datetime.now(timezone.utc).isoformat()

    if not mt5.initialize():
        print(f"[{now}] justchart: MT5 initialize() failed")
        sys.exit(1)

    sym_info = mt5.symbol_info(SYMBOL)
    TRADE_SYMBOL = SYMBOL if sym_info else next((s.name for s in (mt5.symbols_get() or []) if s.name.upper().startswith(SYMBOL.upper())), None)
    if not TRADE_SYMBOL or not mt5.symbol_select(TRADE_SYMBOL, True):
        print("Failed to initialize symbol.")
        mt5.shutdown()
        sys.exit(1)

    info = mt5.symbol_info(TRADE_SYMBOL)
    point = info.point if info.point > 0 else 0.01

    try:
        # Pull Execution Data (M1)
        bars_needed = max(220 + 10, 2*max(MA4_PERIOD, MA5_PERIOD, MA6_PERIOD, MA7_PERIOD))
        df = fetch_mt5_data(TRADE_SYMBOL, TF_LOGIC_1, bars_needed=bars_needed)
        
        # Pull Macro Data (H1) for Hurst
        df_macro = fetch_mt5_data(TRADE_SYMBOL, TF_MACRO, bars_needed=500)
    except Exception as e:
        print(f"Data fetch error: {e}")
        mt5.shutdown()
        sys.exit(1)

    close, high, low = df["close"], df["high"], df["low"]

    # Calculate Standard MAs for "Touch" entries
    m1 = float(smma(close, MA1_PERIOD).iloc[-1])
    m2 = float(ema(close, MA2_PERIOD).iloc[-1])
    m3 = float(ema(close, MA3_PERIOD).iloc[-1])
    m4 = float(wma(low, MA4_PERIOD).iloc[-1])
    m5_val = float(ema(low, MA5_PERIOD).iloc[-1])
    m6_val = float(ema(high, MA6_PERIOD).iloc[-1])
    m7_val = float(ema(close, MA7_PERIOD).iloc[-1])

    # HYBRID LAYER 1: Macro Regime (Hurst Exponent)
    hurst_val = calculate_hurst_exponent(df_macro["close"])
    is_macro_trending = hurst_val > HURST_THRESHOLD

    # HYBRID LAYER 2: Noise Reduction (Kalman Filter)
    kf_series = kalman_filter(close)
    kf_current = float(kf_series.iloc[-1])
    kf_prev = float(kf_series.iloc[-2])
    
    kf_slope_bullish = kf_current > kf_prev
    kf_slope_bearish = kf_current < kf_prev

    atr_val = calculate_atr(df, period=ATR_PERIOD)
    mid, bb_upper, bb_lower = bollinger_bands(close, BOLL_PERIOD, BOLL_STDDEV)

    last = df.iloc[-1]
    last_open, last_high, last_low, last_close = float(last["open"]), float(last["high"]), float(last["low"]), float(last["close"])
    bb_u, bb_l, bb_m = float(bb_upper.iloc[-1]), float(bb_lower.iloc[-1]), float(mid.iloc[-1])

    margin_price = (MARGIN_PIPS * point) if (MARGIN_ENABLED and MARGIN_PIPS > 0) else 0.0

    def buy_reach(level: float) -> bool:
        return (last_open > level) and (last_low <= level + margin_price) and (last_high > level)

    def sell_reach(level: float) -> bool:
        return (last_open < level) and (last_high >= level - margin_price) and (last_low < level)

    width_pips = abs(bb_u - bb_l) / point
    is_range_zone = USE_RANGE_FILTER and (width_pips < RANGE_BB_PIPS)

    # THE NEW HYBRID GATEKEEPER
    # We completely replace the MA distance gates with the Macro Hurst Exponent
    entry_blocked = (not is_macro_trending) or is_range_zone
    
    # HYBRID TREND DIRECTION
    # Replaces the 7-layer MA checks (bullish1, bullish2, etc.)
    bullish_trend = kf_slope_bullish and (last_close > kf_current)
    bearish_trend = kf_slope_bearish and (last_close < kf_current)

    signal_side = "neutral"
    entry_trigger = "none"
    trigger_reason = ""

    between_zone = (min(m4, m7_val) <= last_close <= max(m4, m7_val))

    if not entry_blocked:
        if BETWEEN_ENABLED and between_zone:
            if bullish_trend and buy_reach(m3):
                signal_side, entry_trigger = "long", "buy_trig_between"
                trigger_reason = "BETWEEN zone + Kalman Bullish + reach MA3"
            elif bearish_trend and sell_reach(m3):
                signal_side, entry_trigger = "short", "sell_trig_between"
                trigger_reason = "BETWEEN zone + Kalman Bearish + reach MA3"

        if signal_side == "neutral":
            # BUY Triggers using Kalman Trend + MA Touches
            if bullish_trend and buy_reach(m3):
                signal_side, entry_trigger = "long", "buy_trig1"
                trigger_reason = "Kalman Bullish & reach MA3"
            elif bullish_trend and buy_reach(m4):
                signal_side, entry_trigger = "long", "buy_trig2"
                trigger_reason = "Kalman Bullish & reach MA4"
            elif bullish_trend and buy_reach(m6_val):
                signal_side, entry_trigger = "long", "buy_trig3"
                trigger_reason = "Kalman Bullish & reach MA6"
            elif HIGHRISK_ENABLED and bullish_trend and buy_reach(m1):
                signal_side, entry_trigger = "long", "buy_trig4"
                trigger_reason = "HIGHRISK: Kalman Bullish & reach MA1"

        if signal_side == "neutral":
            # SELL Triggers using Kalman Trend + MA Touches
            if bearish_trend and sell_reach(m3):
                signal_side, entry_trigger = "short", "sell_trig1"
                trigger_reason = "Kalman Bearish & reach MA3"
            elif bearish_trend and sell_reach(m4):
                signal_side, entry_trigger = "short", "sell_trig2"
                trigger_reason = "Kalman Bearish & reach MA4"
            elif bearish_trend and sell_reach(m5_val):
                signal_side, entry_trigger = "short", "sell_trig3"
                trigger_reason = "Kalman Bearish & reach MA5"
            elif HIGHRISK_ENABLED and bearish_trend and sell_reach(m1):
                signal_side, entry_trigger = "short", "sell_trig4"
                trigger_reason = "HIGHRISK: Kalman Bearish & reach MA1"
    else:
        trigger_reason = f"Entry blocked: Hurst={hurst_val:.2f} (Needs > {HURST_THRESHOLD})" if not is_macro_trending else "Blocked by BB Range"

    # ---- SL computation (Kept Identical to your excellent ATR logic) ----
    signal_sl = 0.0
    sl_reason = "none"
    if signal_side in {"long", "short"} and atr_val > 0:
        entry_price = last_close
        if signal_side == "long":
            base_sl = entry_price - SL_ATR_MULTIPLIER * atr_val
            if (entry_price - base_sl) / point < SL_MIN_DIST_PIPS:
                base_sl = entry_price - SL_MIN_DIST_PIPS * point
            if entry_trigger == "buy_trig3":
                base_sl = max(base_sl, m5_val - TRIG3_EXTRA_SL_PIPS * point)
            base_sl -= SL_EXTRA_PIPS * point
            signal_sl = float(base_sl)
        else:
            base_sl = entry_price + SL_ATR_MULTIPLIER * atr_val
            if (base_sl - entry_price) / point < SL_MIN_DIST_PIPS:
                base_sl = entry_price + SL_MIN_DIST_PIPS * point
            if entry_trigger == "sell_trig3":
                base_sl = min(base_sl, m6_val + TRIG3_EXTRA_SL_PIPS * point)
            base_sl += SL_EXTRA_PIPS * point
            signal_sl = float(base_sl)

    # ---- TP computation (Virtual) ----
    signal_tp = 0.0
    if signal_side in {"long", "short"} and atr_val > 0:
        entry_price = last_close
        if signal_side == "long":
            base_tp = bb_u - BOLLINGER_DIST * atr_val
            if base_tp <= entry_price or (base_tp - entry_price) / point > MAX_TP_DISTANCE_PIPS:
                signal_tp = entry_price + TP_ATR_MULTIPLIER * atr_val
            else:
                signal_tp = base_tp
        else:
            base_tp = bb_l + BOLLINGER_DIST * atr_val
            if base_tp >= entry_price or (entry_price - base_tp) / point > MAX_TP_DISTANCE_PIPS:
                signal_tp = entry_price - TP_ATR_MULTIPLIER * atr_val
            else:
                signal_tp = base_tp

    payload = {
        "symbol": SYMBOL,
        "interval": TF_LOGIC_1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "side": signal_side,
        "entry_trigger": entry_trigger,
        "sl": round(signal_sl, 3) if signal_sl else 0.0,
        "sl_initial": round(signal_sl, 3) if signal_sl else 0.0,
        "tp": round(signal_tp, 3) if signal_tp else 0.0,
        "tp_method": "bollinger_dynamic" if signal_tp else "none",
        "sl_method": SL_METHOD.lower(),
        "atr_period": ATR_PERIOD,
        "atr_multiplier": SL_ATR_MULTIPLIER,
        "atr": float(atr_val) if not np.isnan(atr_val) else 0.0,
        "is_range_zone": entry_blocked,
        "bollinger": {
            "period": BOLL_PERIOD, "stddev": BOLL_STDDEV,
            "upper": bb_u, "lower": bb_l, "middle": bb_m
        },
        "reason": f"Hybrid Block: {entry_blocked} | Trigger: {trigger_reason}",
        "debug": f"Hurst H1: {hurst_val:.2f} | Kalman Bull: {bullish_trend} | Bear: {bearish_trend}"
    }

    try:
        with open(OUT_SIGNAL_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Signal Generated.")
    except Exception as e:
        print(f"Failed to write JSON: {e}")
        mt5.shutdown()
        sys.exit(1)

    mt5.shutdown()
    sys.exit(0)

if __name__ == "__main__":
    main()