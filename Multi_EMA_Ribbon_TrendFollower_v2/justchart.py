#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
justchart.py — Strategy Signal Generator for MA + Bollinger + ATR strategy (M1)

Outputs (BASE_DIR):

  - {SYMBOL}_signal.json

Strategy:

  - Timeframe: 1m for everything.
  - MAs:
      ma1: smoothed MA(13) on close
      ma2: EMA(18) on close
      ma3: EMA(50) on close
      ma4: Linear Weighted MA(500) on low
      ma5: EMA(1600) on low
      ma6: EMA(1600) on high
      ma7: EMA(1600) on close

  - Trend flags:
      bullish1: ma3 > ma4
      bullish2: ma1 > ma3 and ma2 > ma3
      bullish3: ma3 > ma5

      bearish1: ma3 < ma4
      bearish2: ma1 < ma3 and ma2 < ma3
      bearish3: ma3 < ma6

  - Range:
      Use Bollinger bands on close; if (upper - lower) / point < 500 pips
      then in range. A parameter USE_RANGE_FILTER controls if this blocks entries.

  - Additional entry filters:
      If |ma7 - ma4| < 500 pips → no entry
      If |ma7 - ma3| < 200 pips → no entry

  - Touch definitions for last closed candle:
      For buy cross of level L:
        open > L and low < L and high > L
      For sell cross of level L:
        open < L and high > L and low < L

  - Buy triggers:
      buy_trig1: bullish1 & bullish2 and buy-cross on ma3
      buy_trig2: bullish1            and buy-cross on ma4
      buy_trig3: bullish3            and buy-cross on ma6

  - Sell triggers:
      sell_trig1: bearish1 & bearish2 and sell-cross on ma3
      sell_trig2: bearish1            and sell-cross on ma4
      sell_trig3: bearish3            and sell-cross on ma5

  - SL:
      Base: ATR(14) * SL_ATR_MULTIPLIER (1.2) from last close (entry).
      Min distance: at least 120 pips from entry.
      For trig3:
        * buy_trig3: SL must be 120 pips below ma5
        * sell_trig3: SL must be 120 pips above ma6

  - TP (band-based, dynamic, but initial value computed here):
      Let ATR = ATR(14), BOLLINGER_DIST in ATR units:

      For long:
        base TP = upper_band - BOLLINGER_DIST * ATR
      For short:
        base TP = lower_band + BOLLINGER_DIST * ATR

      If distance (entry to base TP) > 250 pips:
        TP = entry ± TP_ATR_MULTIPLIER * ATR (1.8*ATR)

  - SL_METHOD is "atr_static"; we do NOT enable ATR trailing or RSI exits here.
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
OUT_HA_PNG      = os.path.join(BASE_DIR, f"{SYMBOL}_heiken.png")  # unused but kept
OUT_EMA_PNG     = os.path.join(BASE_DIR, f"{SYMBOL}_emas.png")    # unused but kept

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
BOLL_PERIOD    = 20
BOLL_STDDEV    = 2.0
RANGE_BB_PIPS  = 500   # if BB width < 500 pips -> range
USE_RANGE_FILTER = False  # if False, range is calculated but does not block entries

# ---- Entry distance filters ----
GATE_MA7_MA4_PIPS = 250
GATE_MA7_MA3_PIPS = 200

# ---- SL/Exit method ----
SL_METHOD        = "ATR_STATIC"  # we always use static ATR here
ATR_PERIOD       = 14
SL_ATR_MULTIPLIER = 1.2

# ---- SL extra rules ----
SL_MIN_DIST_PIPS    = 120
TRIG3_EXTRA_SL_PIPS = 120

# ---- TP / Bollinger distance ----
BOLLINGER_DIST       = 0.0   # "bollingerdist": in ATR units
MAX_TP_DISTANCE_PIPS = 250
TP_ATR_MULTIPLIER    = 1.8

# ---- RR flags (for compatibility; not used) ----
MANUAL_RR = False
RR        = 1.0

# ---- RSI/Trail configs kept only for payload compatibility ----
RSI_EXIT_TF       = TF_LOGIC_1
RSI_PERIOD        = 14
RSI_OVERBOUGHT    = 80.0
RSI_OVERSOLD      = 20.0

TRAIL_TF             = TF_LOGIC_1
TRAIL_ATR_PERIOD     = ATR_PERIOD
TRAIL_ATR_MULTIPLIER = SL_ATR_MULTIPLIER
TRAIL_ONLY_TIGHTEN   = True

# ---- Charts ----
SAVE_CHARTS   = False   # disable to simplify; set True if you want PNGs
CHART_BARS    = 200
IMAGE_DPI     = 170
LINEWIDTH_PRC = 1.2

# =================
# Indicators
# =================

def calculate_smoothed_ha(df, len1=10, len2=10) -> pd.DataFrame:
    data = df.copy()
    o = data['open'].ewm(span=len1, adjust=False).mean()
    c = data['close'].ewm(span=len1, adjust=False).mean()
    h = data['high'].ewm(span=len1, adjust=False).mean()
    l = data['low'].ewm(span=len1, adjust=False).mean()

    haclose = (o + h + l + c) / 4.0
    haopen = pd.Series(index=data.index, dtype='float64')
    for i in range(len(data)):
        if i == 0:
            haopen.iloc[i] = (o.iloc[i] + c.iloc[i]) / 2.0
        else:
            haopen.iloc[i] = (haopen.iloc[i-1] + haclose.iloc[i-1]) / 2.0

    hahigh = pd.concat([h, haopen, haclose], axis=1).max(axis=1)
    halow  = pd.concat([l, haopen, haclose], axis=1).min(axis=1)

    o2 = haopen.ewm(span=len2, adjust=False).mean()
    c2 = haclose.ewm(span=len2, adjust=False).mean()
    h2 = hahigh.ewm(span=len2, adjust=False).mean()
    l2 = halow.ewm(span=len2, adjust=False).mean()

    color = np.where(o2 > c2, 'red', 'lime')  # lime=up, red=down
    body_size = (o2 - c2).abs()
    return pd.DataFrame({
        'ha_open': o2, 'ha_high': h2, 'ha_low': l2, 'ha_close': c2,
        'color': color, 'ha_body_size': body_size
    }, index=data.index)

def smma(series: pd.Series, length: int) -> pd.Series:
    """Smoothed moving average (Wilder's)."""
    s = pd.Series(series, dtype=float)
    return s.ewm(alpha=1.0/length, adjust=False).mean()

def ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False).mean()

def wma(series: pd.Series, length: int) -> pd.Series:
    """Linear weighted MA."""
    arr = series.to_numpy(dtype=float)
    n = len(arr)
    if length <= 1 or n < length:
        return pd.Series([np.nan]*n, index=series.index)
    weights = np.arange(1, length+1, dtype=float)
    w_sum = weights.sum()
    res = np.full(n, np.nan)
    # rolling with explicit dot product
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
    # drop forming bar
    df = df.iloc[:-1]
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

def _format_time_axis(ax, title: str):
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d\n%H:%M", tz=timezone.utc))
    ax.grid(True, linewidth=0.6, alpha=0.25)
    ax.set_title(title, fontsize=11, pad=8)

def save_heiken_line_chart(symbol: str, tf: str, ohlc: pd.DataFrame, ha: pd.DataFrame, out_path: str):
    if ohlc.empty or ha.empty:
        return
    df = ohlc.join(ha, how="inner").tail(CHART_BARS).copy()
    if df.empty:
        return
    fig, ax = plt.subplots(figsize=(12, 6), dpi=IMAGE_DPI)
    ax.plot(df.index, df["close"], linewidth=0.8, alpha=0.6, label="Close", zorder=1)
    seg_colors = np.where(df["color"] == "lime", "green", "red")
    idx = df.index.to_numpy()
    y = df["ha_close"].to_numpy()
    seg_starts = [0]
    for i in range(1, len(seg_colors)):
        if seg_colors[i] != seg_colors[i-1]:
            seg_starts.append(i)
    seg_starts.append(len(seg_colors))
    for s, e in zip(seg_starts[:-1], seg_starts[1:]):
        ax.plot(idx[s:e], y[s:e], linewidth=1.8, color=seg_colors[s], zorder=2)
    ax.set_ylabel("Price")
    _format_time_axis(ax, f"{symbol} — Smoothed Heiken-Ashi (line) [{tf}]")
    ax.legend(loc="upper left", fontsize=9)
    plt.tight_layout()
    plt.savefig(out_path, bbox_inches="tight")
    plt.close(fig)

def save_ema_chart(symbol: str, tf: str, df: pd.DataFrame, ema_fast: pd.Series, ema_slow: pd.Series, out_path: str):
    if df.empty or ema_fast.empty or ema_slow.empty:
        return
    tail_n = min(CHART_BARS, len(df))
    dfx = df.tail(tail_n).copy()
    ef = ema_fast.tail(tail_n)
    es = ema_slow.tail(tail_n)
    fig, ax = plt.subplots(figsize=(12, 6), dpi=IMAGE_DPI)
    ax.plot(dfx.index, dfx["close"], linewidth=LINEWIDTH_PRC, label="Close")
    ax.plot(ef.index,  ef,           linewidth=LINEWIDTH_PRC, label="MA1")
    ax.plot(es.index,  es,           linewidth=LINEWIDTH_PRC, label="MA3")
    ax.legend(loc="upper left", fontsize=9)
    ax.set_ylabel("Price")
    _format_time_axis(ax, f"{symbol} — Close + MA1/MA3 [{tf}]")
    plt.tight_layout()
    plt.savefig(out_path, bbox_inches="tight")
    plt.close(fig)

# =================
# Main
# =================

def main():
    warnings.filterwarnings("ignore")
    now = datetime.now(timezone.utc).isoformat()

    if not mt5.initialize():
        print(f"[{now}] justchart: MT5 initialize() failed: {mt5.last_error()}")
        sys.exit(1)

    # Resolve symbol (handle broker suffix)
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

    # Fetch enough bars for long MAs
    bars_needed = max(CHART_BARS + 10, 2*max(MA4_PERIOD, MA5_PERIOD, MA6_PERIOD, MA7_PERIOD))
    try:
        df = fetch_mt5_data(TRADE_SYMBOL, TF_LOGIC_1, bars_needed=bars_needed)
    except Exception as e:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Failed to fetch data. {e}")
        mt5.shutdown()
        sys.exit(1)

    if df.empty or len(df) < max(MA7_PERIOD, ATR_PERIOD, BOLL_PERIOD) + 5:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: DataFrame empty or too short (len={len(df)}).")
        mt5.shutdown()
        sys.exit(1)

    # --- Indicators on M1 ---
    close = df["close"]
    high  = df["high"]
    low   = df["low"]
    opn   = df["open"]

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

    last = df.iloc[-1]
    last_time = df.index[-1]

    m1 = float(last["ma1"])
    m2 = float(last["ma2"])
    m3 = float(last["ma3"])
    m4 = float(last["ma4"])
    m5_val = float(last["ma5"])
    m6_val = float(last["ma6"])
    m7_val = float(last["ma7"])

    last_open = float(last["open"])
    last_high = float(last["high"])
    last_low  = float(last["low"])
    last_close = float(last["close"])

    bb_u = float(bb_upper.iloc[-1])
    bb_l = float(bb_lower.iloc[-1])
    bb_m = float(mid.iloc[-1])

    # If any key MA or BB is NaN, no signal
    nan_check = any(np.isnan(x) for x in [m1, m2, m3, m4, m5_val, m6_val, m7_val, bb_u, bb_l, bb_m, atr_val])
    if nan_check:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: NaNs in indicators, neutral signal.")
        signal_side = "neutral"
        entry_trigger = "none"
        signal_sl = 0.0
        signal_tp = 0.0
        is_range_zone = False
        range_reason = "NaN indicators"
    else:
        # ---- Trend flags ----
        bullish1 = m3 > m4
        bullish2 = (m1 > m3) and (m2 > m3)
        bullish3 = m3 > m5_val

        bearish1 = m3 < m4
        bearish2 = (m1 < m3) and (m2 < m3)
        bearish3 = m3 < m6_val

        # ---- Range ----
        width_pips = abs(bb_u - bb_l) / point
        is_range_zone = USE_RANGE_FILTER and (width_pips < RANGE_BB_PIPS)
        range_reason = f"BB width={width_pips:.1f} pips (th={RANGE_BB_PIPS}), USE_RANGE_FILTER={USE_RANGE_FILTER}"

        # ---- Distance gates ----
        dist_ma7_ma4_pips = abs(m7_val - m4) / point
        dist_ma7_ma3_pips = abs(m7_val - m3) / point

        gate_ma7_ma4 = dist_ma7_ma4_pips < GATE_MA7_MA4_PIPS
        gate_ma7_ma3 = dist_ma7_ma3_pips < GATE_MA7_MA3_PIPS

        entry_blocked = gate_ma7_ma4 or gate_ma7_ma3 or is_range_zone

        # ---- Candle cross helpers ----
        def buy_cross(level: float) -> bool:
            return (last_open > level) and (last_low < level) and (last_high > level)

        def sell_cross(level: float) -> bool:
            return (last_open < level) and (last_high > level) and (last_low < level)

        signal_side = "neutral"
        entry_trigger = "none"
        trigger_reason = ""

        if not entry_blocked:
            # BUY side
            if bullish1 and bullish2 and buy_cross(m3):
                signal_side = "long"
                entry_trigger = "buy_trig1"
                trigger_reason = "bullish1 & bullish2 & buy-cross MA3"
            elif bullish1 and buy_cross(m4):
                signal_side = "long"
                entry_trigger = "buy_trig2"
                trigger_reason = "bullish1 & buy-cross MA4"
            elif bullish3 and buy_cross(m6_val):
                signal_side = "long"
                entry_trigger = "buy_trig3"
                trigger_reason = "bullish3 & buy-cross MA6"

            # SELL side (only if no buy chosen)
            if signal_side == "neutral":
                if bearish1 and bearish2 and sell_cross(m3):
                    signal_side = "short"
                    entry_trigger = "sell_trig1"
                    trigger_reason = "bearish1 & bearish2 & sell-cross MA3"
                elif bearish1 and sell_cross(m4):
                    signal_side = "short"
                    entry_trigger = "sell_trig2"
                    trigger_reason = "bearish1 & sell-cross MA4"
                elif bearish3 and sell_cross(m5_val):
                    signal_side = "short"
                    entry_trigger = "sell_trig3"
                    trigger_reason = "bearish3 & sell-cross MA5"

        else:
            trigger_reason = "Entry blocked by range or MA7 distances"

        # ---- SL computation ----
        signal_sl = 0.0
        sl_reason = "none"
        if signal_side in {"long", "short"} and atr_val > 0:
            entry_price = last_close
            base_sl = None

            if signal_side == "long":
                base_sl = entry_price - ATR_PERIOD * 0.0  # dummy to keep shape
                base_sl = entry_price - SL_ATR_MULTIPLIER * atr_val
                sl_reason = f"ATR*{SL_ATR_MULTIPLIER}"

                # minimum distance
                dist_pips = (entry_price - base_sl) / point
                if dist_pips < SL_MIN_DIST_PIPS:
                    base_sl = entry_price - SL_MIN_DIST_PIPS * point
                    sl_reason += f" + min_dist {SL_MIN_DIST_PIPS}p"

                # trig3 rule
                if entry_trigger == "buy_trig3":
                    trig3_sl = m5_val - TRIG3_EXTRA_SL_PIPS * point
                    if base_sl > trig3_sl:
                        base_sl = trig3_sl
                        sl_reason += f" + trig3 below MA5-{TRIG3_EXTRA_SL_PIPS}p"

            else:  # short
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

        # ---- TP computation ----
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
                    tp_reason = f"ATR-based TP: entry + {TP_ATR_MULTIPLIER}*ATR (band> {MAX_TP_DISTANCE_PIPS}p)"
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
                    tp_reason = f"ATR-based TP: entry - {TP_ATR_MULTIPLIER}*ATR (band> {MAX_TP_DISTANCE_PIPS}p)"
                else:
                    signal_tp = base_tp
                    tp_reason = f"BB lower + BOLLINGER_DIST*ATR; dist={dist_pips:.1f}p"

    # -------- Charts (optional) --------
    if SAVE_CHARTS:
        try:
            l2_ha = calculate_smoothed_ha(df)
            save_heiken_line_chart(TRADE_SYMBOL, TF_LOGIC_1, df, l2_ha, OUT_HA_PNG)
        except Exception as e:
            print(f"[{datetime.now(timezone.utc).isoformat()}] WARN: Failed to save HA chart: {e}")
        try:
            save_ema_chart(TRADE_SYMBOL, TF_LOGIC_1, df, df["ma1"], df["ma3"], OUT_EMA_PNG)
        except Exception as e:
            print(f"[{datetime.now(timezone.utc).isoformat()}] WARN: Failed to save EMA chart: {e}")

    # -------- Payload --------
    payload = {
        "symbol": SYMBOL,
        "interval": TF_LOGIC_1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "side": signal_side,          # neutral/long/short
        "entry_trigger": entry_trigger,
        "sl": round(signal_sl, 3) if signal_sl else 0.0,
        "sl_initial": round(signal_sl, 3) if signal_sl else 0.0,
        "tp": round(signal_tp, 3) if signal_tp else 0.0,
        "tp_method": "bollinger_dynamic" if signal_tp else "none",
        "sl_method": SL_METHOD.lower(),  # "atr_static"
        "atr_period": ATR_PERIOD,
        "atr_multiplier": SL_ATR_MULTIPLIER,
        "manual_rr": bool(MANUAL_RR),
        "rr_value": float(RR),
        "trail": {
            "enabled": False,   # no ATR trailing in this strategy
            "tf": TRAIL_TF,
            "atr_period": TRAIL_ATR_PERIOD,
            "atr_multiplier": TRAIL_ATR_MULTIPLIER,
            "only_tighten": TRAIL_ONLY_TIGHTEN,
        },
        "exit": {
            "rsi": {
                "enabled": False,  # no RSI exit in this strategy
                "tf": RSI_EXIT_TF,
                "period": RSI_PERIOD,
                "overbought": RSI_OVERBOUGHT,
                "oversold": RSI_OVERSOLD,
            }
        },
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
        "range_just_ended": False,  # not used in this strategy
        "reason": (
            f"Trend: bull1={bullish1 if not nan_check else None}, "
            f"bull2={bullish2 if not nan_check else None}, "
            f"bull3={bullish3 if not nan_check else None}, "
            f"bear1={bearish1 if not nan_check else None}, "
            f"bear2={bearish2 if not nan_check else None}, "
            f"bear3={bearish3 if not nan_check else None}; "
            f"Range={range_reason}; "
            f"EntryBlocked={entry_blocked if not nan_check else None}; "
            f"Trigger={trigger_reason}; "
            f"SL_reason={sl_reason}; TP_reason={tp_reason}"
            if not nan_check else range_reason
        ),
        "debug": (
            f"ATR={atr_val:.2f}, "
            f"BB_width_pips={width_pips:.1f} (th={RANGE_BB_PIPS}), "
            f"dist_ma7_ma4={dist_ma7_ma4_pips:.1f} (th={GATE_MA7_MA4_PIPS}), "
            f"dist_ma7_ma3={dist_ma7_ma3_pips:.1f} (th={GATE_MA7_MA3_PIPS})"
            if not nan_check else "NaN indicators"
        ),
        "artifacts": {"heiken_png": OUT_HA_PNG, "ema_png": OUT_EMA_PNG},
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
