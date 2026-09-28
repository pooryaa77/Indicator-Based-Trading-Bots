#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
justchart.py — Strategy Signal Generator for Kalman + Hurst + Bollinger + ATR (M1)

Upgrades:
  - Replaced "MA Mess" with a 1D Kalman Filter.
  - Replaced "Distance Gates" with Hurst Exponent (H1).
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
TF_LOGIC_1 = "1m"    # Execution TF (everything on M1)
TF_HURST   = "1h"    # Trend verification TF

# ---- Kalman Filter Params ----
KALMAN_MEASUREMENT_VARIANCE = 1e-3  # R: Market noise (higher = smoother line)
KALMAN_PROCESS_VARIANCE     = 1e-5  # Q: True price flexibility (higher = tracks price faster)

# ---- Hurst Exponent Params ----
HURST_MAX_LAG = 20
HURST_THRESHOLD = 0.5  # Must be > 0.5 to trade (trending)

# ---- Bollinger & Range ----
BOLL_PERIOD      = 20
BOLL_STDDEV      = 2.0
RANGE_BB_PIPS    = 500   
USE_RANGE_FILTER = False 
SL_EXTRA_PIPS    = 22

# ---- MARGIN touch mode ----
MARGIN_ENABLED  = False
MARGIN_PIPS     = 5       

# ---- SL/Exit method ----
SL_METHOD         = "ATR_STATIC"
ATR_PERIOD        = 14
SL_ATR_MULTIPLIER = 1.2
SL_MIN_DIST_PIPS  = 120

# ---- TP / Bollinger distance ----
BOLLINGER_DIST       = 0.0
MAX_TP_DISTANCE_PIPS = 250
TP_ATR_MULTIPLIER    = 1.8

SAVE_CHARTS = False

# =================
# Math & Indicators
# =================

def calculate_atr(df: pd.DataFrame, period: int = 14) -> float:
    if df.empty: return 0.0
    high_low   = df["high"] - df["low"]
    high_close = (df["high"] - df["close"].shift(1)).abs()
    low_close  = (df["low"]  - df["close"].shift(1)).abs()
    tr  = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = tr.ewm(span=period, adjust=False).mean()
    return float(atr.iloc[-1])

def bollinger_bands(series: pd.Series, length: int, stddev: float):
    mid = series.rolling(length).mean()
    std = series.rolling(length).std(ddof=0)
    upper = mid + stddev * std
    lower = mid - stddev * std
    return mid, upper, lower

def get_hurst_exponent(ts, max_lag=20):
    """Calculate Hurst Exponent using variance of differences."""
    ts = np.array(ts)
    if len(ts) < max_lag * 2:
        return 0.5 
    lags = range(2, max_lag)
    tau = [np.std(np.subtract(ts[lag:], ts[:-lag])) for lag in lags]
    
    # Filter zeros to avoid log errors
    valid_lags = [lags[i] for i in range(len(tau)) if tau[i] > 0]
    valid_tau = [t for t in tau if t > 0]
    
    if len(valid_tau) < 2: return 0.5
    reg = np.polyfit(np.log(valid_lags), np.log(valid_tau), 1)
    return reg[0]

def kalman_filter(series: pd.Series, R: float, Q: float) -> pd.Series:
    """1D Kalman Filter to track true price."""
    n = len(series)
    xhat = np.zeros(n)
    p = np.zeros(n)
    xhat[0] = series.iloc[0]
    p[0] = 1.0

    for k in range(1, n):
        xhat_minus = xhat[k-1]
        p_minus = p[k-1] + Q
        K = p_minus / (p_minus + R)
        xhat[k] = xhat_minus + K * (series.iloc[k] - xhat_minus)
        p[k] = (1 - K) * p_minus
        
    return pd.Series(xhat, index=series.index)

# =================
# MT5 Data
# =================

def fetch_mt5_data(symbol: str, interval: str, bars_needed: int) -> pd.DataFrame:
    tf_map = {
        "1m": mt5.TIMEFRAME_M1, "m1": mt5.TIMEFRAME_M1,
        "1h": mt5.TIMEFRAME_H1, "h1": mt5.TIMEFRAME_H1,
    }
    tf_const = tf_map.get(interval.lower())
    rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, bars_needed)
    if rates is None or len(rates) == 0:
        return pd.DataFrame()
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.set_index("time").sort_index()
    df = df.iloc[:-1] # drop forming bar
    return df.rename(columns=str.lower)[["open", "high", "low", "close"]]

# =================
# Main
# =================

def main():
    warnings.filterwarnings("ignore")
    now = datetime.now(timezone.utc).isoformat()

    if not mt5.initialize():
        sys.exit(1)

    sym_info = mt5.symbol_info(SYMBOL)
    if sym_info is None:
        all_symbols = mt5.symbols_get()
        broker_symbol = next((s.name for s in (all_symbols or []) if s.name.upper().startswith(SYMBOL.upper())), None)
        if not broker_symbol:
            mt5.shutdown()
            sys.exit(1)
        TRADE_SYMBOL = broker_symbol
    else:
        TRADE_SYMBOL = SYMBOL

    if not mt5.symbol_select(TRADE_SYMBOL, True):
        mt5.shutdown()
        sys.exit(1)

    info = mt5.symbol_info(TRADE_SYMBOL)
    point = info.point if info.point > 0 else 0.01

    # Fetch Data
    df_m1 = fetch_mt5_data(TRADE_SYMBOL, TF_LOGIC_1, bars_needed=300)
    df_h1 = fetch_mt5_data(TRADE_SYMBOL, TF_HURST, bars_needed=100)

    if df_m1.empty or len(df_m1) < max(ATR_PERIOD, BOLL_PERIOD) + 5:
        mt5.shutdown()
        sys.exit(1)

    close = df_m1["close"]
    
    # 1. Calculate Hurst (H1)
    hurst_h1 = 0.5 
    if not df_h1.empty:
        hurst_h1 = get_hurst_exponent(df_h1["close"], max_lag=HURST_MAX_LAG)

    # 2. Calculate Kalman Filter (M1)
    kalman_line = kalman_filter(close, R=KALMAN_MEASUREMENT_VARIANCE, Q=KALMAN_PROCESS_VARIANCE)
    kalman_slope = kalman_line.diff().rolling(3).mean() # Smoothed slope

    df_m1["kalman"] = kalman_line
    df_m1["k_slope"] = kalman_slope

    atr_val = calculate_atr(df_m1, period=ATR_PERIOD)
    mid, bb_upper, bb_lower = bollinger_bands(close, BOLL_PERIOD, BOLL_STDDEV)

    last = df_m1.iloc[-1]
    last_time = df_m1.index[-1]

    last_open  = float(last["open"])
    last_high  = float(last["high"])
    last_low   = float(last["low"])
    last_close = float(last["close"])

    k_val   = float(last["kalman"])
    k_slope = float(last["k_slope"])

    bb_u = float(bb_upper.iloc[-1])
    bb_l = float(bb_lower.iloc[-1])
    bb_m = float(mid.iloc[-1])

    nan_check = any(np.isnan(x) for x in [k_val, k_slope, bb_u, bb_l, bb_m, atr_val])

    margin_price = (MARGIN_PIPS * point) if (MARGIN_ENABLED and MARGIN_PIPS > 0) else 0.0

    def buy_reach(level: float) -> bool:
        return (last_open > level) and (last_low <= level + margin_price) and (last_high > level)

    def sell_reach(level: float) -> bool:
        return (last_open < level) and (last_high >= level - margin_price) and (last_low < level)

    if nan_check:
        signal_side = "neutral"
        entry_trigger = "none"
        signal_sl, signal_tp = 0.0, 0.0
        is_range_zone, entry_blocked = False, True
        trigger_reason, sl_reason, tp_reason = "NaNs", "none", "none"
        width_pips = 0.0
    else:
        width_pips = abs(bb_u - bb_l) / point
        is_range_zone = USE_RANGE_FILTER and (width_pips < RANGE_BB_PIPS)
        
        # TREND LOGIC: Replaces 7 MAs
        bullish = (k_slope > 0) and (last_close > k_val)
        bearish = (k_slope < 0) and (last_close < k_val)

        # HURST FILTER: Replaces Distance Gates
        gate_hurst = (hurst_h1 < HURST_THRESHOLD)
        
        entry_blocked = is_range_zone or gate_hurst

        signal_side = "neutral"
        entry_trigger = "none"
        trigger_reason = ""

        if not entry_blocked:
            # Touch Logic against the Kalman Line
            if bullish and buy_reach(k_val):
                signal_side = "long"
                entry_trigger = "buy_trig_kalman"
                trigger_reason = "Kalman Bullish & Reach Kalman Line"
            elif bearish and sell_reach(k_val):
                signal_side = "short"
                entry_trigger = "sell_trig_kalman"
                trigger_reason = "Kalman Bearish & Reach Kalman Line"
        else:
            trigger_reason = f"Blocked by Range or Hurst ({hurst_h1:.2f} < {HURST_THRESHOLD})"

        # ---- SL computation (ATR Based) ----
        signal_sl, sl_reason = 0.0, "none"
        if signal_side in {"long", "short"} and atr_val > 0:
            entry_price = last_close
            if signal_side == "long":
                base_sl = entry_price - SL_ATR_MULTIPLIER * atr_val
                dist_pips = (entry_price - base_sl) / point
                if dist_pips < SL_MIN_DIST_PIPS:
                    base_sl = entry_price - SL_MIN_DIST_PIPS * point
                base_sl -= SL_EXTRA_PIPS * point
                signal_sl = float(base_sl)
                sl_reason = "Kalman ATR Long Base"
            else:
                base_sl = entry_price + SL_ATR_MULTIPLIER * atr_val
                dist_pips = (base_sl - entry_price) / point
                if dist_pips < SL_MIN_DIST_PIPS:
                    base_sl = entry_price + SL_MIN_DIST_PIPS * point
                base_sl += SL_EXTRA_PIPS * point
                signal_sl = float(base_sl)
                sl_reason = "Kalman ATR Short Base"

        # ---- TP computation ----
        signal_tp, tp_reason = 0.0, "none"
        if signal_side in {"long", "short"} and atr_val > 0:
            entry_price = last_close
            if signal_side == "long":
                base_tp = bb_u - BOLLINGER_DIST * atr_val
                if base_tp <= entry_price: base_tp = entry_price + TP_ATR_MULTIPLIER * atr_val
                dist_pips = (base_tp - entry_price) / point
                signal_tp = (entry_price + TP_ATR_MULTIPLIER * atr_val) if dist_pips > MAX_TP_DISTANCE_PIPS else base_tp
            else:
                base_tp = bb_l + BOLLINGER_DIST * atr_val
                if base_tp >= entry_price: base_tp = entry_price - TP_ATR_MULTIPLIER * atr_val
                dist_pips = (entry_price - base_tp) / point
                signal_tp = (entry_price - TP_ATR_MULTIPLIER * atr_val) if dist_pips > MAX_TP_DISTANCE_PIPS else base_tp

    payload = {
        "symbol": SYMBOL,
        "interval": TF_LOGIC_1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "side": signal_side,
        "entry_trigger": entry_trigger,
        "sl": round(signal_sl, 3) if signal_sl else 0.0,
        "tp": round(signal_tp, 3) if signal_tp else 0.0,
        "kalman": {
            "value": k_val if not np.isnan(k_val) else 0.0,
            "slope": k_slope if not np.isnan(k_slope) else 0.0,
        },
        "hurst": {
            "value": float(hurst_h1) if not np.isnan(hurst_h1) else 0.0,
            "threshold": HURST_THRESHOLD
        },
        "bollinger": {
            "upper": bb_u if not np.isnan(bb_u) else 0.0,
            "lower": bb_l if not np.isnan(bb_l) else 0.0,
            "width_pips": width_pips if not nan_check else 0.0,
        },
        "atr": float(atr_val) if not np.isnan(atr_val) else 0.0,
        "is_range_zone": bool(is_range_zone) if not nan_check else False,
        "reason": (
            f"Hurst={hurst_h1:.2f}; K_Slope={k_slope:.4f}; "
            f"Bull={bullish}, Bear={bearish}; "
            f"EntryBlocked={entry_blocked}; Trigger={trigger_reason}"
            if not nan_check else "NaN indicators"
        )
    }

    try:
        with open(OUT_SIGNAL_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Signal generated.")
    except Exception as e:
        print(e)
        
    mt5.shutdown()
    sys.exit(0)

if __name__ == "__main__":
    main()