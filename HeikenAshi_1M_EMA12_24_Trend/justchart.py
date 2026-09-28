#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
justchart.py — Strategy Signal Generator + Chart Snapshots

Outputs (in BASE_DIR):
  - {SYMBOL}_signal.json
  - {SYMBOL}_heiken.png   (Close + smoothed Heiken-Ashi CLOSE as color-segmented line on TF_LOGIC_2)
  - {SYMBOL}_emas.png     (Close + EMA(9/18) on TF_LOGIC_1)

Logic:
- Trade:   EMA(9) vs EMA(18) on TF_LOGIC_1
- Filter:  Smoothed Heiken Ashi (10,10) on TF_LOGIC_2 (direction)
- Range:   "HA_BODY" or "EMA_CHANNEL" on TF_LOGIC_2

Stop-Loss methods:
- "ATR_STATIC":    SL = last_close ± ATR(ATR_PERIOD)*ATR_MULTIPLIER at entry (fixed)
- "ATR_TRAILING":  same initial SL, but orchestrator should trail it using the "trail" block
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

# =================
# Config
# =================
SYMBOL = "XAUUSD"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_SIGNAL_JSON = os.path.join(BASE_DIR, f"{SYMBOL}_signal.json")
OUT_HA_PNG      = os.path.join(BASE_DIR, f"{SYMBOL}_heiken.png")
OUT_EMA_PNG     = os.path.join(BASE_DIR, f"{SYMBOL}_emas.png")

# --- Timeframe Config ---
TF_LOGIC_1 = "1m"    # Trading TF
TF_LOGIC_2 = "5m"   # Filter TF
# Supported: "1m","5m","15m","1h","2h","4h","1d"

# --- Logic 1 (Trade TF) Params ---
L1_EMA_FAST = 12
L1_EMA_SLOW = 24

# --- Logic 2 (Filter TF) Params ---
L2_HA_LEN1 = 10
L2_HA_LEN2 = 10

# --- Logic 3 (Range Filter) ---
RANGE_FILTER_METHOD = "EMA_CHANNEL"  # "HA_BODY" or "EMA_CHANNEL"
HA_BODY_THRESHOLD = 0.5
L2_EMA_HIGH_PERIOD = 34
L2_EMA_LOW_PERIOD  = 34
L2_EMA_CLOSE_PERIOD = 200

# --- SL Methods ---
#   "ATR_STATIC"   -> fixed SL at entry (1.5*ATR by default)
#   "ATR_TRAILING" -> start same SL; orchestrator trails later
SL_METHOD = "ATR_TRAILING"   # <--- switch here

# Base ATR inputs (initial SL)
ATR_PERIOD       = 14
ATR_MULTIPLIER   = 1.5

# Trailing config (read by orchestrator; used only when SL_METHOD == "ATR_TRAILING")
TRAIL_TF             = TF_LOGIC_1
TRAIL_ATR_PERIOD     = ATR_PERIOD
TRAIL_ATR_MULTIPLIER = ATR_MULTIPLIER
TRAIL_ONLY_TIGHTEN   = True

# --- Chart saving ---
SAVE_CHARTS   = True
CHART_BARS    = 200      # number of last closed bars to plot
IMAGE_DPI     = 170
LINEWIDTH_PRC = 1.2

# =================
# Heiken Ashi
# =================
def calculate_smoothed_ha(df, len1=10, len2=10) -> pd.DataFrame:
    """
    Returns smoothed Heiken-Ashi OHLC + 'color' + 'ha_body_size' on same index as df.
    """
    data = df.copy()
    o = data['open'].ewm(span=len1, adjust=False).mean()
    c = data['close'].ewm(span=len1, adjust=False).mean()
    h = data['high'].ewm(span=len1, adjust=False).mean()
    l = data['low'].ewm(span=len1, adjust=False).mean()

    haclose = (o + h + l + c) / 4
    haopen = pd.Series(index=data.index, dtype='float64')
    for i in range(len(data)):
        if i == 0:
            haopen.iloc[i] = (o.iloc[i] + c.iloc[i]) / 2
        else:
            haopen.iloc[i] = (haopen.iloc[i-1] + haclose.iloc[i-1]) / 2

    hahigh = pd.concat([h, haopen, haclose], axis=1).max(axis=1)
    halow  = pd.concat([l, haopen, haclose], axis=1).min(axis=1)

    o2 = haopen.ewm(span=len2, adjust=False).mean()
    c2 = haclose.ewm(span=len2, adjust=False).mean()
    h2 = hahigh.ewm(span=len2, adjust=False).mean()
    l2 = halow.ewm(span=len2, adjust=False).mean()

    color = np.where(o2 > c2, 'red', 'lime')        # NOTE: we'll render 'lime' as green
    body_size = (o2 - c2).abs()

    return pd.DataFrame({
        'ha_open': o2, 'ha_high': h2, 'ha_low': l2, 'ha_close': c2,
        'color': color, 'ha_body_size': body_size
    }, index=data.index)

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
    tf_const = tf_map.get(interval)
    if not tf_const:
        raise ValueError(f"Invalid interval: {interval}")

    rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, bars_needed)
    if rates is None or len(rates) == 0:
        raise RuntimeError(f"No data retrieved from MT5 for {symbol} {interval}.")

    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.set_index("time").sort_index()
    df = df.iloc[:-1]  # drop forming bar
    df = df.rename(columns=str.lower)
    return df[['open','high','low','close']]

# =================
# ATR
# =================
def calculate_atr(df: pd.DataFrame, period: int = 14) -> float:
    if df.empty:
        return 0.0
    high_low   = df['high'] - df['low']
    high_close = (df['high'] - df['close'].shift(1)).abs()
    low_close  = (df['low']  - df['close'].shift(1)).abs()
    tr  = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = tr.ewm(span=period, adjust=False).mean()
    return float(atr.iloc[-1])

# =================
# Chart helpers
# =================
def _format_time_axis(ax, title: str):
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m-%d\n%H:%M', tz=timezone.utc))
    ax.grid(True, linewidth=0.6, alpha=0.25)
    ax.set_title(title, fontsize=11, pad=8)

def save_heiken_line_chart(symbol: str, tf: str, ohlc: pd.DataFrame, ha: pd.DataFrame, out_path: str):
    """
    Draws regular CLOSE price (thin gray) and overlays Heiken-Ashi CLOSE as a
    color-segmented line:
      - green when 'color' == 'lime' (bullish)
      - red   when 'color' == 'red'  (bearish)
    """
    if ohlc.empty or ha.empty:
        return
    df = ohlc.join(ha, how="inner").tail(CHART_BARS).copy()
    if df.empty:
        return

    fig, ax = plt.subplots(figsize=(12, 6), dpi=IMAGE_DPI)

    # base close price (context)
    ax.plot(df.index, df["close"], linewidth=0.8, alpha=0.6, label="Close", zorder=1)

    # HA close segmented by color; map 'lime' -> green explicitly
    seg_colors = np.where(df["color"] == "lime", "green", "red")
    idx = df.index.to_numpy()
    y   = df["ha_close"].to_numpy()

    # split into segments where color is constant
    seg_starts = [0]
    for i in range(1, len(seg_colors)):
        if seg_colors[i] != seg_colors[i-1]:
            seg_starts.append(i)
    seg_starts.append(len(seg_colors))  # sentinel end

    for s, e in zip(seg_starts[:-1], seg_starts[1:]):
        ax.plot(idx[s:e], y[s:e], linewidth=1.8, color=seg_colors[s], zorder=2)

    ax.set_ylabel("Price")
    _format_time_axis(ax, f"{symbol} — Smoothed Heiken-Ashi (line overlay) [{tf}]")
    ax.legend(loc="upper left", fontsize=9)
    plt.tight_layout()
    plt.savefig(out_path, bbox_inches="tight")
    plt.close(fig)

def save_ema_chart(symbol: str, tf: str, df: pd.DataFrame, ema_fast: pd.Series, ema_slow: pd.Series, out_path: str):
    if df.empty or ema_fast.empty or ema_slow.empty:
        return
    tail_n = min(CHART_BARS, len(df))
    dfx = df.tail(tail_n).copy()
    ef  = ema_fast.tail(tail_n)
    es  = ema_slow.tail(tail_n)

    fig, ax = plt.subplots(figsize=(12, 6), dpi=IMAGE_DPI)
    ax.plot(dfx.index, dfx['close'], linewidth=LINEWIDTH_PRC, label="Close")
    ax.plot(ef.index,  ef,            linewidth=LINEWIDTH_PRC, label=f"EMA{L1_EMA_FAST}")
    ax.plot(es.index,  es,            linewidth=LINEWIDTH_PRC, label=f"EMA{L1_EMA_SLOW}")
    ax.legend(loc="upper left", fontsize=9)
    ax.set_ylabel("Price")
    _format_time_axis(ax, f"{symbol} — Close + EMA({L1_EMA_FAST}/{L1_EMA_SLOW}) [{tf}]")
    plt.tight_layout()
    plt.savefig(out_path, bbox_inches="tight")
    plt.close(fig)

# =================
# Main
# =================
def main():
    warnings.filterwarnings("ignore")

    if not mt5.initialize():
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: MT5 initialize() failed: {mt5.last_error()}")
        sys.exit(1)

    # Resolve symbol (handle broker suffix)
    sym_info = mt5.symbol_info(SYMBOL)
    if sym_info is None:
        all_symbols = mt5.symbols_get()
        broker_symbol = next((s.name for s in (all_symbols or []) if s.name.upper().startswith(SYMBOL.upper())), None)
        if not broker_symbol:
            print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Cannot find symbol {SYMBOL}")
            mt5.shutdown(); sys.exit(1)
        TRADE_SYMBOL = broker_symbol
    else:
        TRADE_SYMBOL = SYMBOL

    if not mt5.symbol_select(TRADE_SYMBOL, True):
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: mt5.symbol_select failed for {TRADE_SYMBOL}")
        mt5.shutdown(); sys.exit(1)

    # Fetch data
    try:
        df_logic_2 = fetch_mt5_data(TRADE_SYMBOL, TF_LOGIC_2, bars_needed=max(CHART_BARS+10, 200))
        df_logic_1 = fetch_mt5_data(TRADE_SYMBOL, TF_LOGIC_1, bars_needed=max(CHART_BARS+10, 200))
    except Exception as e:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Failed to fetch data. {e}")
        mt5.shutdown(); sys.exit(1)

    if df_logic_2.empty or df_logic_1.empty or len(df_logic_1) < ATR_PERIOD:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: DataFrames empty or too short.")
        mt5.shutdown(); sys.exit(1)

    # Logic 2: HA direction (+ chart later)
    l2_ha = calculate_smoothed_ha(df_logic_2, len1=L2_HA_LEN1, len2=L2_HA_LEN2)
    l2_last_bar = l2_ha.iloc[-1]
    l2_filter_side = "long" if l2_last_bar['color'] == 'lime' else "short"

    # Range filter
    is_range_zone = False
    debug_range_reason = ""
    if RANGE_FILTER_METHOD == "HA_BODY":
        l2_last_body_size = l2_last_bar['ha_body_size']
        is_range_zone = bool(l2_last_body_size < HA_BODY_THRESHOLD)
        debug_range_reason = f"{TF_LOGIC_2}_HA_Body={l2_last_body_size:.2f} (Threshold={HA_BODY_THRESHOLD})"
    elif RANGE_FILTER_METHOD == "EMA_CHANNEL":
        ema1_high = df_logic_2['high'].ewm(span=L2_EMA_HIGH_PERIOD, adjust=False).mean()
        ema2_low  = df_logic_2['low'].ewm(span=L2_EMA_LOW_PERIOD,  adjust=False).mean()
        ema3_close= df_logic_2['close'].ewm(span=L2_EMA_CLOSE_PERIOD,adjust=False).mean()
        last_ema1, last_ema2, last_ema3 = ema1_high.iloc[-1], ema2_low.iloc[-1], ema3_close.iloc[-1]
        is_range_zone = bool(last_ema3 < last_ema1 and last_ema3 > last_ema2)
        debug_range_reason = f"{TF_LOGIC_2}_EMA_Channel(H:{last_ema1:.2f} > C:{last_ema3:.2f} > L:{last_ema2:.2f})"
    else:
        debug_range_reason = f"Invalid Range Method: {RANGE_FILTER_METHOD}"

    # Logic 1: EMA state (+ chart later)
    df_logic_1['ema_fast'] = df_logic_1['close'].ewm(span=L1_EMA_FAST, adjust=False).mean()
    df_logic_1['ema_slow'] = df_logic_1['close'].ewm(span=L1_EMA_SLOW, adjust=False).mean()
    l1_last_ema_fast = df_logic_1.iloc[-1]['ema_fast']
    l1_last_ema_slow = df_logic_1.iloc[-1]['ema_slow']
    l1_state = "long" if l1_last_ema_fast > l1_last_ema_slow else "short"

    # Side + initial SL
    signal_side = "neutral"
    signal_sl = 0.0
    l1_atr = calculate_atr(df_logic_1, period=ATR_PERIOD)
    l1_last_close = df_logic_1.iloc[-1]['close']
    atr_offset = l1_atr * ATR_MULTIPLIER

    if l1_state == "long" and l2_filter_side == "long":
        signal_side = "long"
        signal_sl = l1_last_close - atr_offset
    elif l1_state == "short" and l2_filter_side == "short":
        signal_side = "short"
        signal_sl = l1_last_close + atr_offset

    # Save charts
    if SAVE_CHARTS:
        try:
            save_heiken_line_chart(TRADE_SYMBOL, TF_LOGIC_2, df_logic_2, l2_ha, OUT_HA_PNG)
        except Exception as e:
            print(f"[{datetime.now(timezone.utc).isoformat()}] WARN: Failed to save HA chart: {e}")
        try:
            save_ema_chart(TRADE_SYMBOL, TF_LOGIC_1, df_logic_1, df_logic_1['ema_fast'], df_logic_1['ema_slow'], OUT_EMA_PNG)
        except Exception as e:
            print(f"[{datetime.now(timezone.utc).isoformat()}] WARN: Failed to save EMA chart: {e}")

    # Payload
    payload = {
        "symbol": SYMBOL,
        "interval": TF_LOGIC_1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "side": signal_side,
        "sl": round(signal_sl, 3),
        "sl_initial": round(signal_sl, 3),
        "sl_method": SL_METHOD.lower(),         # "atr_static" | "atr_trailing"
        "atr_period": ATR_PERIOD,
        "atr_multiplier": ATR_MULTIPLIER,
        "trail": {
            "enabled": (SL_METHOD.upper() == "ATR_TRAILING"),
            "tf": TRAIL_TF,
            "atr_period": TRAIL_ATR_PERIOD,
            "atr_multiplier": TRAIL_ATR_MULTIPLIER,
            "only_tighten": TRAIL_ONLY_TIGHTEN
        },
        "tp": 0.0,
        "reason": f"{TF_LOGIC_2}_Filter={l2_filter_side}, {TF_LOGIC_1}_State={l1_state}",
        "is_range_zone": is_range_zone,
        "debug": f"RangeCheck: {debug_range_reason}, {TF_LOGIC_1}_SL_Offset={atr_offset:.2f}",
        "artifacts": {
            "heiken_png": OUT_HA_PNG,
            "ema_png": OUT_EMA_PNG
        }
    }

    try:
        with open(OUT_SIGNAL_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Signal + charts generated.")
        print(json.dumps(payload, indent=2))
    except Exception as e:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Failed to write JSON. {e}")
        mt5.shutdown(); sys.exit(1)

    mt5.shutdown(); sys.exit(0)

if __name__ == "__main__":
    main()
