#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
justchart.py — Vectorized Signal Generator Module
"""

import numpy as np
import pandas as pd

# =========================
# User Config 
# =========================
SYMBOL = "XAUUSD"

MA1_PERIOD = 13      
MA2_PERIOD = 18      
MA3_PERIOD = 50      
MA4_PERIOD = 500     
MA5_PERIOD = 1600    
MA6_PERIOD = 1600    
MA7_PERIOD = 1600    

BOLL_PERIOD      = 20
BOLL_STDDEV      = 2.0
RANGE_BB_PIPS    = 500   
USE_RANGE_FILTER = False 
SL_EXTRA_PIPS    = 22

GATE_MA7_MA4_PIPS = 300   
GATE_MA7_MA3_PIPS = 200
GATE_MA3_MA4_PIPS = 200

BETWEEN_ENABLED = True
MARGIN_ENABLED  = False
MARGIN_PIPS     = 5       
HIGHRISK_ENABLED = False

SL_METHOD         = "ATR_STATIC"
ATR_PERIOD        = 14
SL_ATR_MULTIPLIER = 1.2

SL_MIN_DIST_PIPS    = 120
TRIG3_EXTRA_SL_PIPS = 120

BOLLINGER_DIST       = 0.0
MAX_TP_DISTANCE_PIPS = 250
TP_ATR_MULTIPLIER    = 1.8

# =================
# Indicators
# =================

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

def calculate_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high_low   = df["high"] - df["low"]
    high_close = (df["high"] - df["close"].shift(1)).abs()
    low_close  = (df["low"]  - df["close"].shift(1)).abs()
    tr  = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    return tr.ewm(span=period, adjust=False).mean()

# =================
# Vectorized Setup
# =================

def prepare_data(df: pd.DataFrame) -> pd.DataFrame:
    """Calculates all indicators on the entire dataframe upfront for speed."""
    print("Calculating indicators for the entire dataset...")
    df = df.copy()
    df.columns = [c.lower() for c in df.columns]
    
    df["ma1"] = smma(df["close"], MA1_PERIOD)
    df["ma2"] = ema(df["close"], MA2_PERIOD)
    df["ma3"] = ema(df["close"], MA3_PERIOD)
    df["ma4"] = wma(df["low"],   MA4_PERIOD)
    df["ma5"] = ema(df["low"],   MA5_PERIOD)
    df["ma6"] = ema(df["high"],  MA6_PERIOD)
    df["ma7"] = ema(df["close"], MA7_PERIOD)
    
    df["atr"] = calculate_atr(df, period=ATR_PERIOD)
    mid, upper, lower = bollinger_bands(df["close"], BOLL_PERIOD, BOLL_STDDEV)
    df["bb_m"] = mid
    df["bb_u"] = upper
    df["bb_l"] = lower
    
    return df

# =================
# Signal Logic
# =================

def evaluate_signal(row: pd.Series, point: float) -> dict:
    """Evaluates the strategy logic for a single historical minute."""
    m1 = float(row["ma1"])
    m2 = float(row["ma2"])
    m3 = float(row["ma3"])
    m4 = float(row["ma4"])
    m5_val = float(row["ma5"])
    m6_val = float(row["ma6"])
    m7_val = float(row["ma7"])

    last_open  = float(row["open"])
    last_high  = float(row["high"])
    last_low   = float(row["low"])
    last_close = float(row["close"])

    bb_u = float(row["bb_u"])
    bb_l = float(row["bb_l"])
    bb_m = float(row["bb_m"])
    atr_val = float(row["atr"])

    nan_check = any(np.isnan(x) for x in [m1, m2, m3, m4, m5_val, m6_val, m7_val, bb_u, bb_l, bb_m, atr_val])

    margin_price = (MARGIN_PIPS * point) if (MARGIN_ENABLED and MARGIN_PIPS > 0) else 0.0

    def buy_reach(level: float) -> bool:
        return (last_open > level) and (last_low <= level + margin_price) and (last_high > level)

    def sell_reach(level: float) -> bool:
        return (last_open < level) and (last_high >= level - margin_price) and (last_low < level)

    if nan_check:
        return {"side": "neutral", "sl": 0.0, "tp": 0.0, "entry_trigger": "none", "atr": 0.0}

    bullish1 = m3 > m4
    bullish2 = (m1 > m3) and (m2 > m3)
    bullish3 = m3 > m5_val

    bearish1 = m3 < m4
    bearish2 = (m1 < m3) and (m2 < m3)
    bearish3 = m3 < m6_val

    width_pips = abs(bb_u - bb_l) / point
    is_range_zone = USE_RANGE_FILTER and (width_pips < RANGE_BB_PIPS)

    dist_ma7_ma4_pips = abs(m7_val - m4) / point
    dist_ma7_ma3_pips = abs(m7_val - m3) / point
    dist_ma3_ma4_pips = abs(m3 - m4) / point
    
    gate_ma7_ma4 = (dist_ma7_ma4_pips < GATE_MA7_MA4_PIPS) and (dist_ma3_ma4_pips < GATE_MA3_MA4_PIPS)
    gate_ma7_ma3 = dist_ma7_ma3_pips < GATE_MA7_MA3_PIPS

    entry_blocked = gate_ma7_ma4 or gate_ma7_ma3 or is_range_zone

    signal_side = "neutral"
    entry_trigger = "none"

    between_zone = (min(m4, m7_val) <= last_close <= max(m4, m7_val))

    if not entry_blocked:
        if BETWEEN_ENABLED and between_zone:
            if bullish2 and buy_reach(m3):
                signal_side = "long"
                entry_trigger = "buy_trig_between"
            elif bearish2 and sell_reach(m3):
                signal_side = "short"
                entry_trigger = "sell_trig_between"

        if signal_side == "neutral":
            if bullish1 and bullish2 and buy_reach(m3):
                signal_side = "long"
                entry_trigger = "buy_trig1"
            elif bullish1 and buy_reach(m4):
                signal_side = "long"
                entry_trigger = "buy_trig2"
            elif bullish3 and buy_reach(m6_val):
                signal_side = "long"
                entry_trigger = "buy_trig3"
            if HIGHRISK_ENABLED and signal_side == "neutral":
                if bullish1 and bullish2 and buy_reach(m1):
                    signal_side = "long"
                    entry_trigger = "buy_trig4"

        if signal_side == "neutral":
            if bearish1 and bearish2 and sell_reach(m3):
                signal_side = "short"
                entry_trigger = "sell_trig1"
            elif bearish1 and sell_reach(m4):
                signal_side = "short"
                entry_trigger = "sell_trig2"
            elif bearish3 and sell_reach(m5_val):
                signal_side = "short"
                entry_trigger = "sell_trig3"
            if HIGHRISK_ENABLED and signal_side == "neutral":
                if bearish1 and bearish2 and sell_reach(m1):
                    signal_side = "short"
                    entry_trigger = "sell_trig4"

    # SL Computation
    signal_sl = 0.0
    if signal_side in {"long", "short"} and atr_val > 0:
        entry_price = last_close
        if signal_side == "long":
            base_sl = entry_price - SL_ATR_MULTIPLIER * atr_val
            if (entry_price - base_sl) / point < SL_MIN_DIST_PIPS:
                base_sl = entry_price - SL_MIN_DIST_PIPS * point
            if entry_trigger == "buy_trig3":
                trig3_sl = m5_val - TRIG3_EXTRA_SL_PIPS * point
                if base_sl > trig3_sl: base_sl = trig3_sl
            signal_sl = float(base_sl - SL_EXTRA_PIPS * point)
        else:
            base_sl = entry_price + SL_ATR_MULTIPLIER * atr_val
            if (base_sl - entry_price) / point < SL_MIN_DIST_PIPS:
                base_sl = entry_price + SL_MIN_DIST_PIPS * point
            if entry_trigger == "sell_trig3":
                trig3_sl = m6_val + TRIG3_EXTRA_SL_PIPS * point
                if base_sl < trig3_sl: base_sl = trig3_sl
            signal_sl = float(base_sl + SL_EXTRA_PIPS * point)

    # TP Computation
    signal_tp = 0.0
    if signal_side in {"long", "short"} and atr_val > 0:
        entry_price = last_close
        if signal_side == "long":
            base_tp = bb_u - BOLLINGER_DIST * atr_val
            if base_tp <= entry_price: base_tp = entry_price + TP_ATR_MULTIPLIER * atr_val
            if (base_tp - entry_price) / point > MAX_TP_DISTANCE_PIPS:
                signal_tp = entry_price + TP_ATR_MULTIPLIER * atr_val
            else:
                signal_tp = base_tp
        else:
            base_tp = bb_l + BOLLINGER_DIST * atr_val
            if base_tp >= entry_price: base_tp = entry_price - TP_ATR_MULTIPLIER * atr_val
            if (entry_price - base_tp) / point > MAX_TP_DISTANCE_PIPS:
                signal_tp = entry_price - TP_ATR_MULTIPLIER * atr_val
            else:
                signal_tp = base_tp

    return {
        "symbol": SYMBOL,
        "side": signal_side,
        "entry_trigger": entry_trigger,
        "sl_initial": round(signal_sl, 3) if signal_sl else 0.0,
        "tp": round(signal_tp, 3) if signal_tp else 0.0,
        "atr": float(atr_val) if not np.isnan(atr_val) else 0.0,
        "is_range_zone": bool(is_range_zone) if not nan_check else False,
        "bollinger_upper": float(bb_u),
        "bollinger_lower": float(bb_l)
    }