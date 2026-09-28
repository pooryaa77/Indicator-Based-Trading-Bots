#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
justchart.py — Strategy Signal Generator for MA + Bollinger + ATR strategy (M1)

Adds NEW optional features:
  - BETWEEN mode
  - MARGIN touch mode (with adjustable pips)
  - HIGHRISK trig4

NEW (requested):
  - ADX filter: if ADX < 25 => no entries
  - RSI directional filter:
      * if RSI < 50 => no BUY entries
      * if RSI > 50 => no SELL entries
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

# ---- MA periods ----
MA1_PERIOD = 13      # smoothed on close
MA2_PERIOD = 18      # EMA close
MA3_PERIOD = 50      # EMA close
MA4_PERIOD = 500     # Linear weighted on low
MA5_PERIOD = 1600    # EMA low
MA6_PERIOD = 1600    # EMA high
MA7_PERIOD = 1600    # EMA close

# ---- Bollinger ----
BOLL_PERIOD      = 20
BOLL_STDDEV      = 2.0
RANGE_BB_PIPS    = 500   # if BB width < 500 pips -> range
USE_RANGE_FILTER = False # <— toggle

# ---- Entry distance filters ----
GATE_MA7_MA4_PIPS = 300
GATE_MA7_MA3_PIPS = 200
GATE_MA3_MA4_PIPS = 200

# ---- NEW: BETWEEN mode ----
BETWEEN_ENABLED = True

# ---- NEW: MARGIN touch mode ----
MARGIN_ENABLED  = False
MARGIN_PIPS     = 5

# ---- NEW: HIGHRISK trig4 ----
HIGHRISK_ENABLED = True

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

# ---- NEW: ADX + RSI entry filters ----
ADX_ENABLED   = True
ADX_PERIOD    = 14
ADX_MIN_VALUE = 25.0   # if ADX < 25 => block all entries

RSI_ENABLED  = True
RSI_PERIOD   = 14
RSI_BUY_MIN  = 50.0    # if RSI < 50 => block BUY
RSI_SELL_MAX = 50.0    # if RSI > 50 => block SELL (RSI==50 allows both)

# ---- Charts ----
SAVE_CHARTS = False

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

def calculate_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    s = pd.Series(series, dtype=float)
    delta = s.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)

    avg_gain = gain.ewm(alpha=1.0/period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0/period, adjust=False).mean()

    rs = avg_gain / (avg_loss.replace(0.0, np.nan))
    rsi = 100.0 - (100.0 / (1.0 + rs))

    rsi = rsi.where(~((avg_loss == 0.0) & (avg_gain > 0.0)), 100.0)
    rsi = rsi.where(~((avg_gain == 0.0) & (avg_loss > 0.0)), 0.0)
    rsi = rsi.fillna(50.0)
    return rsi

def calculate_adx(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    h = pd.Series(high, dtype=float)
    l = pd.Series(low, dtype=float)
    c = pd.Series(close, dtype=float)

    up_move = h.diff()
    down_move = -l.diff()

    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    tr1 = h - l
    tr2 = (h - c.shift(1)).abs()
    tr3 = (l - c.shift(1)).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

    atr = tr.ewm(alpha=1.0/period, adjust=False).mean()
    plus_dm_sm = pd.Series(plus_dm, index=h.index).ewm(alpha=1.0/period, adjust=False).mean()
    minus_dm_sm = pd.Series(minus_dm, index=h.index).ewm(alpha=1.0/period, adjust=False).mean()

    plus_di = 100.0 * (plus_dm_sm / atr.replace(0.0, np.nan))
    minus_di = 100.0 * (minus_dm_sm / atr.replace(0.0, np.nan))

    dx = 100.0 * (plus_di - minus_di).abs() / ((plus_di + minus_di).replace(0.0, np.nan))
    adx = dx.ewm(alpha=1.0/period, adjust=False).mean()
    adx = adx.fillna(0.0)
    return adx

# =================
# MT5 Data
# =================

def fetch_mt5_data(symbol: str, interval: str, bars_needed: int) -> pd.DataFrame:
    tf_map = {
        "1m": mt5.TIMEFRAME_M1, "m1": mt5.TIMEFRAME_M1,
        "5m": mt5.TIMEFRAME_M5, "m5": mt5.TIMEFRAME_M5,
        "15m": mt5.TIMEFRAME_M15, "m15": mt5.TIMEFRAME_M15,
        "1h": mt5.TIMEFRAME_H1, "h1": mt5.TIMEFRAME_H1,
        "2h": mt5.TIMEFRAME_H2, "h2": mt5.TIMEFRAME_H2,
        "4h": mt5.TIMEFRAME_H4, "h4": mt5.TIMEFRAME_H4,
        "1d": mt5.TIMEFRAME_D1, "d1": mt5.TIMEFRAME_D1,
    }
    tf_const = tf_map.get(interval.lower())
    if tf_const is None:
        raise ValueError(f"Invalid interval: {interval}")
    rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, bars_needed)
    if rates is None or len(rates) == 0:
        raise RuntimeError(f"No data retrieved from MT5 for {symbol} {interval}.")
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.set_index("time").sort_index()
    df = df.iloc[:-1]  # drop forming bar
    df = df.rename(columns=str.lower)
    return df[["open", "high", "low", "close"]]

# =================
# Helpers
# =================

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
# Main
# =================

def main():
    warnings.filterwarnings("ignore")
    now = datetime.now(timezone.utc).isoformat()

    if not mt5.initialize():
        print(f"[{now}] justchart: MT5 initialize() failed: {mt5.last_error()}")
        sys.exit(1)

    sym_info = mt5.symbol_info(SYMBOL)
    if sym_info is None:
        all_symbols = mt5.symbols_get()
        broker_symbol = next((s.name for s in (all_symbols or []) if s.name.upper().startswith(SYMBOL.upper())), None)
        if not broker_symbol:
            print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Cannot find symbol {SYMBOL}")
            mt5.shutdown()
            sys.exit(1)
        TRADE_SYMBOL = broker_symbol
    else:
        TRADE_SYMBOL = SYMBOL

    if not mt5.symbol_select(TRADE_SYMBOL, True):
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: symbol_select failed for {TRADE_SYMBOL}")
        mt5.shutdown()
        sys.exit(1)

    info = mt5.symbol_info(TRADE_SYMBOL)
    if info is None:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: symbol_info failed for {TRADE_SYMBOL}")
        mt5.shutdown()
        sys.exit(1)
    point = info.point if info.point > 0 else 0.01

    bars_needed = max(220 + 10, 2*max(MA4_PERIOD, MA5_PERIOD, MA6_PERIOD, MA7_PERIOD))
    try:
        df = fetch_mt5_data(TRADE_SYMBOL, TF_LOGIC_1, bars_needed=bars_needed)
    except Exception as e:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Failed to fetch data. {e}")
        mt5.shutdown()
        sys.exit(1)

    if df.empty or len(df) < max(MA7_PERIOD, ATR_PERIOD, BOLL_PERIOD, ADX_PERIOD, RSI_PERIOD) + 5:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: DataFrame empty or too short (len={len(df)}).")
        mt5.shutdown()
        sys.exit(1)

    close = df["close"]
    high  = df["high"]
    low   = df["low"]

    ma1 = smma(close, MA1_PERIOD)
    ma2 = ema(close, MA2_PERIOD)
    ma3 = ema(close, MA3_PERIOD)
    ma4 = wma(low,   MA4_PERIOD)
    ma5 = ema(low,   MA5_PERIOD)
    ma6 = ema(high,  MA6_PERIOD)
    ma7 = ema(close, MA7_PERIOD)

    df["ma1"] = ma1
    df["ma2"] = ma2
    df["ma3"] = ma3
    df["ma4"] = ma4
    df["ma5"] = ma5
    df["ma6"] = ma6
    df["ma7"] = ma7

    atr_val = calculate_atr(df, period=ATR_PERIOD)
    mid, bb_upper, bb_lower = bollinger_bands(close, BOLL_PERIOD, BOLL_STDDEV)

    rsi_series = calculate_rsi(close, period=RSI_PERIOD)
    adx_series = calculate_adx(high, low, close, period=ADX_PERIOD)
    rsi_val = float(rsi_series.iloc[-1])
    adx_val = float(adx_series.iloc[-1])

    last = df.iloc[-1]
    last_time = df.index[-1]

    m1 = float(last["ma1"])
    m2 = float(last["ma2"])
    m3 = float(last["ma3"])
    m4 = float(last["ma4"])
    m5_val = float(last["ma5"])
    m6_val = float(last["ma6"])
    m7_val = float(last["ma7"])

    last_open  = float(last["open"])
    last_high  = float(last["high"])
    last_low   = float(last["low"])
    last_close = float(last["close"])

    bb_u = float(bb_upper.iloc[-1])
    bb_l = float(bb_lower.iloc[-1])
    bb_m = float(mid.iloc[-1])

    nan_check = any(np.isnan(x) for x in [m1, m2, m3, m4, m5_val, m6_val, m7_val, bb_u, bb_l, bb_m, atr_val, rsi_val, adx_val])

    margin_price = (MARGIN_PIPS * point) if (MARGIN_ENABLED and MARGIN_PIPS > 0) else 0.0

    def buy_reach(level: float) -> bool:
        return (last_open > level) and (last_low <= level + margin_price) and (last_high > level)

    def sell_reach(level: float) -> bool:
        return (last_open < level) and (last_high >= level - margin_price) and (last_low < level)

    if nan_check:
        signal_side = "neutral"
        entry_trigger = "none"
        signal_sl = 0.0
        signal_tp = 0.0
        is_range_zone = False
        range_reason = "NaN indicators"
        width_pips = 0.0
        dist_ma7_ma4_pips = 0.0
        dist_ma7_ma3_pips = 0.0
        bullish1 = bullish2 = bullish3 = False
        bearish1 = bearish2 = bearish3 = False
        entry_blocked = True
        entry_allowed = False
        trigger_reason = "NaNs"
        sl_reason = "none"
        tp_reason = "none"
        adx_block = False
        rsi_block = False
    else:
        bullish1 = m3 > m4
        bullish2 = (m1 > m3) and (m2 > m3)
        bullish3 = m3 > m5_val

        bearish1 = m3 < m4
        bearish2 = (m1 < m3) and (m2 < m3)
        bearish3 = m3 < m6_val

        width_pips = abs(bb_u - bb_l) / point
        is_range_zone = USE_RANGE_FILTER and (width_pips < RANGE_BB_PIPS)
        range_reason = f"BB width={width_pips:.1f} pips (th={RANGE_BB_PIPS}), USE_RANGE_FILTER={USE_RANGE_FILTER}"

        dist_ma7_ma4_pips = abs(m7_val - m4) / point
        dist_ma7_ma3_pips = abs(m7_val - m3) / point
        dist_ma3_ma4_pips = abs(m3 - m4) / point

        gate_ma7_ma4 = (dist_ma7_ma4_pips < GATE_MA7_MA4_PIPS) and (dist_ma3_ma4_pips < GATE_MA3_MA4_PIPS)
        gate_ma7_ma3 = dist_ma7_ma3_pips < GATE_MA7_MA3_PIPS

        adx_block = bool(ADX_ENABLED and (adx_val < ADX_MIN_VALUE))

        entry_blocked = gate_ma7_ma4 or gate_ma7_ma3 or is_range_zone or adx_block

        signal_side = "neutral"
        entry_trigger = "none"
        trigger_reason = ""

        between_zone = (min(m4, m7_val) <= last_close <= max(m4, m7_val))

        if not entry_blocked:
            if BETWEEN_ENABLED and between_zone:
                if bullish2 and buy_reach(m3):
                    signal_side = "long"
                    entry_trigger = "buy_trig_between"
                    trigger_reason = "BETWEEN: price between MA4 & MA7 + (MA1,MA2 > MA3) + reach MA3"
                elif bearish2 and sell_reach(m3):
                    signal_side = "short"
                    entry_trigger = "sell_trig_between"
                    trigger_reason = "BETWEEN: price between MA4 & MA7 + (MA1,MA2 < MA3) + reach MA3"

            if signal_side == "neutral":
                if bullish1 and bullish2 and buy_reach(m3):
                    signal_side = "long"
                    entry_trigger = "buy_trig1"
                    trigger_reason = "bullish1 & bullish2 & reach MA3"
                elif bullish1 and buy_reach(m4):
                    signal_side = "long"
                    entry_trigger = "buy_trig2"
                    trigger_reason = "bullish1 & reach MA4"
                elif bullish3 and buy_reach(m6_val):
                    signal_side = "long"
                    entry_trigger = "buy_trig3"
                    trigger_reason = "bullish3 & reach MA6"

                if HIGHRISK_ENABLED and (not between_zone) and signal_side == "neutral":
                    if bullish1 and bullish2 and buy_reach(m1):
                        signal_side = "long"
                        entry_trigger = "buy_trig4"
                        trigger_reason = "HIGHRISK: bullish1 & bullish2 & reach MA1"

            if signal_side == "neutral":
                if bearish1 and bearish2 and sell_reach(m3):
                    signal_side = "short"
                    entry_trigger = "sell_trig1"
                    trigger_reason = "bearish1 & bearish2 & reach MA3"
                elif bearish1 and sell_reach(m4):
                    signal_side = "short"
                    entry_trigger = "sell_trig2"
                    trigger_reason = "bearish1 & reach MA4"
                elif bearish3 and sell_reach(m5_val):
                    signal_side = "short"
                    entry_trigger = "sell_trig3"
                    trigger_reason = "bearish3 & reach MA5"

                if HIGHRISK_ENABLED and (not between_zone) and signal_side == "neutral":
                    if bearish1 and bearish2 and sell_reach(m1):
                        signal_side = "short"
                        entry_trigger = "sell_trig4"
                        trigger_reason = "HIGHRISK: bearish1 & bearish2 & reach MA1"
        else:
            if adx_block:
                trigger_reason = f"Entry blocked: ADX {adx_val:.2f} < {ADX_MIN_VALUE}"
            else:
                trigger_reason = "Entry blocked by range or MA7 distance gates"

        rsi_block = False
        if RSI_ENABLED and signal_side == "long" and (rsi_val < RSI_BUY_MIN):
            rsi_block = True
            trigger_reason = f"BUY blocked: RSI {rsi_val:.2f} < {RSI_BUY_MIN}"
            signal_side = "neutral"
            entry_trigger = "none"
        elif RSI_ENABLED and signal_side == "short" and (rsi_val > RSI_SELL_MAX):
            rsi_block = True
            trigger_reason = f"SELL blocked: RSI {rsi_val:.2f} > {RSI_SELL_MAX}"
            signal_side = "neutral"
            entry_trigger = "none"

        entry_allowed = (not entry_blocked) and (not rsi_block)

        signal_sl = 0.0
        sl_reason = "none"
        if signal_side in {"long", "short"} and atr_val > 0:
            entry_price = last_close

            if signal_side == "long":
                base_sl = entry_price - SL_ATR_MULTIPLIER * atr_val
                sl_reason = f"ATR*{SL_ATR_MULTIPLIER}"

                dist_pips = (entry_price - base_sl) / point
                if dist_pips < SL_MIN_DIST_PIPS:
                    base_sl = entry_price - SL_MIN_DIST_PIPS * point
                    sl_reason += f" + min_dist {SL_MIN_DIST_PIPS}p"

                if entry_trigger == "buy_trig3":
                    trig3_sl = m5_val - TRIG3_EXTRA_SL_PIPS * point
                    if base_sl > trig3_sl:
                        base_sl = trig3_sl
                        sl_reason += f" + trig3 below MA5-{TRIG3_EXTRA_SL_PIPS}p"

                signal_sl = float(base_sl)

            else:
                base_sl = entry_price + SL_ATR_MULTIPLIER * atr_val
                sl_reason = f"ATR*{SL_ATR_MULTIPLIER}"

                dist_pips = (base_sl - entry_price) / point
                if dist_pips < SL_MIN_DIST_PIPS:
                    base_sl = entry_price + SL_MIN_DIST_PIPS * point
                    sl_reason += f" + min_dist {SL_MIN_DIST_PIPS}p"

                if entry_trigger == "sell_trig3":
                    trig3_sl = m6_val + TRIG3_EXTRA_SL_PIPS * point
                    if base_sl < trig3_sl:
                        base_sl = trig3_sl
                        sl_reason += f" + trig3 above MA6+{TRIG3_EXTRA_SL_PIPS}p"

                signal_sl = float(base_sl)

        signal_tp = 0.0
        tp_reason = "none"
        if signal_side in {"long", "short"} and atr_val > 0:
            entry_price = last_close
            if signal_side == "long":
                base_tp = bb_u - BOLLINGER_DIST * atr_val
                if base_tp <= entry_price:
                    base_tp = entry_price + TP_ATR_MULTIPLIER * atr_val
                dist_pips = (base_tp - entry_price) / point
                if dist_pips > MAX_TP_DISTANCE_PIPS:
                    signal_tp = entry_price + TP_ATR_MULTIPLIER * atr_val
                    tp_reason = f"ATR TP: entry + {TP_ATR_MULTIPLIER}*ATR (band>{MAX_TP_DISTANCE_PIPS}p)"
                else:
                    signal_tp = base_tp
                    tp_reason = f"BB upper - BOLLINGER_DIST*ATR; dist={dist_pips:.1f}p"
            else:
                base_tp = bb_l + BOLLINGER_DIST * atr_val
                if base_tp >= entry_price:
                    base_tp = entry_price - TP_ATR_MULTIPLIER * atr_val
                dist_pips = (entry_price - base_tp) / point
                if dist_pips > MAX_TP_DISTANCE_PIPS:
                    signal_tp = entry_price - TP_ATR_MULTIPLIER * atr_val
                    tp_reason = f"ATR TP: entry - {TP_ATR_MULTIPLIER}*ATR (band>{MAX_TP_DISTANCE_PIPS}p)"
                else:
                    signal_tp = base_tp
                    tp_reason = f"BB lower + BOLLINGER_DIST*ATR; dist={dist_pips:.1f}p"

    payload = {
        "symbol": SYMBOL,
        "interval": TF_LOGIC_1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "side": signal_side,
        "entry_trigger": entry_trigger,

        "adx": float(adx_val) if not np.isnan(adx_val) else 0.0,
        "rsi": float(rsi_val) if not np.isnan(rsi_val) else 0.0,
        "entry_allowed": bool(entry_allowed) if not nan_check else False,

        "sl": round(signal_sl, 3) if signal_sl else 0.0,
        "sl_initial": round(signal_sl, 3) if signal_sl else 0.0,
        "tp": round(signal_tp, 3) if signal_tp else 0.0,
        "tp_method": "bollinger_dynamic" if signal_tp else "none",
        "sl_method": SL_METHOD.lower(),
        "atr_period": ATR_PERIOD,
        "atr_multiplier": SL_ATR_MULTIPLIER,
        "trail": {"enabled": False},
        "exit": {"rsi": {"enabled": False}},
        "ma": {
            "ma1": m1 if not np.isnan(m1) else 0.0,
            "ma2": m2 if not np.isnan(m2) else 0.0,
            "ma3": m3 if not np.isnan(m3) else 0.0,
            "ma4": m4 if not np.isnan(m4) else 0.0,
            "ma5": m5_val if not np.isnan(m5_val) else 0.0,
            "ma6": m6_val if not np.isnan(m6_val) else 0.0,
            "ma7": m7_val if not np.isnan(m7_val) else 0.0,
        },
        "bollinger": {
            "period": BOLL_PERIOD,
            "stddev": BOLL_STDDEV,
            "upper": bb_u if not np.isnan(bb_u) else 0.0,
            "lower": bb_l if not np.isnan(bb_l) else 0.0,
            "middle": bb_m if not np.isnan(bb_m) else 0.0,
            "width_pips": width_pips if not nan_check else 0.0,
        },
        "atr": float(atr_val) if not np.isnan(atr_val) else 0.0,
        "is_range_zone": bool(is_range_zone) if not nan_check else False,
        "range_just_ended": False,
        "reason": (
            f"BETWEEN_ENABLED={BETWEEN_ENABLED}; "
            f"MARGIN_ENABLED={MARGIN_ENABLED} margin_pips={MARGIN_PIPS}; "
            f"HIGHRISK_ENABLED={HIGHRISK_ENABLED}; "
            f"ADX_ENABLED={ADX_ENABLED} ADX={adx_val:.2f} (min={ADX_MIN_VALUE}); "
            f"RSI_ENABLED={RSI_ENABLED} RSI={rsi_val:.2f} (buy_min={RSI_BUY_MIN}, sell_max={RSI_SELL_MAX}); "
            f"Trend: bull1={bullish1}, bull2={bullish2}, bull3={bullish3}, "
            f"bear1={bearish1}, bear2={bearish2}, bear3={bearish3}; "
            f"Range={range_reason}; "
            f"EntryBlocked={entry_blocked}; EntryAllowed={entry_allowed}; "
            f"Trigger={trigger_reason}; "
            f"SL_reason={sl_reason}; TP_reason={tp_reason}"
            if not nan_check else "NaN indicators"
        ),
        "debug": (
            f"ADX={adx_val:.2f} (min={ADX_MIN_VALUE}), RSI={rsi_val:.2f}; "
            f"ATR={atr_val:.2f}, BB_width_pips={width_pips:.1f} (th={RANGE_BB_PIPS}), "
            f"dist_ma7_ma4={dist_ma7_ma4_pips:.1f} (th={GATE_MA7_MA4_PIPS}), "
            f"dist_ma7_ma3={dist_ma7_ma3_pips:.1f} (th={GATE_MA7_MA3_PIPS})"
            if not nan_check else "NaN indicators"
        ),
    }

    try:
        with open(OUT_SIGNAL_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Signal generated at {last_time}.")
        print(json.dumps(payload, indent=2))
    except Exception as e:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Failed to write JSON. {e}")
        mt5.shutdown()
        sys.exit(1)

    mt5.shutdown()
    sys.exit(0)

if __name__ == "__main__":
    main()
