#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
justchart.py — Strategy Signal Generator + Chart Snapshots (EXTENDED, HYSTERESIS + MACD + RANGE-BREAKOUT)

Usage:
  python justchart.py                -> uses DEFAULT_SYMBOL ("XAUUSD")
  python justchart.py EURUSD         -> runs for EURUSD
  python justchart.py AUDJPY         -> runs for AUDJPY
etc.

Outputs (BASE_DIR):
  - {SYMBOL}_signal.json
  - {SYMBOL}_heiken.png     (Close + smoothed Heiken-Ashi CLOSE, TF_LOGIC_2)
  - {SYMBOL}_emas.png       (Close + EMA(FAST/SLOW), TF_LOGIC_1)

Architecture (selectable at the top):
  Logic 1 (Trigger, on TF_LOGIC_1):
    - EMA_CROSS          : enter only on fast/slow cross in trend direction
    - PSAR_CROSS         : enter when PSAR crosses through price in trend direction
    - STOCH_MID_CROSS    : enter when %K crosses the 50 midline in trend direction
    - MACD_HIST          : enter when MACD histogram crosses zero (red→green or green→red)

  Logic 2 (Trend Filter, on TF_LOGIC_2):
    - HEIKEN             : smoothed Heiken color (lime=up, red=down)
    - PSAR_TREND         : psar < close → bullish, psar > close → bearish

  Logic 3 (Range Filter, on TF_LOGIC_3, NOTE: its own timeframe):
    - HA_BODY            : HA body size < threshold → range
    - EMA_CHANNEL        : EMA(close) inside [EMA(high), EMA(low)] channel → range
    - ADX                : ADX-based hysteresis range logic (entry < 25, exit via 20/25 hysteresis)

Stop/Exit methods returned to orchestrator:
  - ATR_STATIC          : fixed SL at entry = last_close ± ATR*MULT
  - ATR_TRAILING        : same initial SL, orchestrator trails via ATR each loop
  - RSI_EXIT            : orchestrator closes on RSI threshold hit (no trailing)
  - HYBRID_ATR_RSI      : orchestrator trails ATR AND also closes on RSI thresholds
                          (RSI exits use hysteresis-style crossings; implemented in autotrade.py)

New (this version):

  - If SL_METHOD == "ATR_STATIC" and MANUAL_RR == True:
      Take-profit is computed as RR times the SL distance from entry (last_close on TF_LOGIC_1).

  - ADX range filter uses hysteresis:
      * Enter range when ADX crosses down below 25.
      * If, while in range, ADX ever dips below 20, then exit range on a cross back up through 20.
      * If it never dips below 20, exit range on a cross back up through 25.
    This lets us recognise range endings earlier.

  - Range-end breakout trigger:
      * When a range ends (per ADX hysteresis), optionally generate a breakout signal:
          - If the last close on TF_LOGIC_1 is higher than the close of the 5th candle before → breakout LONG.
          - If the last close is lower than the close of the 5th candle before → breakout SHORT.
    This breakout is still aligned with the trend filter and only used when no primary trigger is firing.

Never enter against trend; never enter in range (enforced in orchestrator; signal respects trend-only).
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
DEFAULT_SYMBOL = "EURUSD"  # fallback if no CLI arg
# You can use any MT5 symbol; typical set:
SUPPORTED_SYMBOLS = [
    "XAUUSD",
    "EURUSD",
    "USDJPY",
    "EURJPY",
    "USDCHF",
    "AUDJPY",
]

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ---- Timeframes per logic ----
TF_LOGIC_1 = "1m"    # Trigger TF (execution)
TF_LOGIC_2 = "5m"    # Trend filter TF
TF_LOGIC_3 = "5m"    # Range filter TF (NEW)

# ---- Logic choices ----
# TRIGGER_METHOD can be: "EMA_CROSS" | "PSAR_CROSS" | "STOCH_MID_CROSS" | "MACD_HIST"
TRIGGER_METHOD = "EMA_CROSS"
# TREND_METHOD can be: "HEIKEN" | "PSAR_TREND"
TREND_METHOD   = "HEIKEN"
# RANGE_METHOD can be: "HA_BODY" | "EMA_CHANNEL" | "ADX"
RANGE_METHOD   = "ADX"

# ---- Logic 1 (Trigger) params ----
# EMA
L1_EMA_FAST = 9
L1_EMA_SLOW = 18
# PSAR (TradingView-like)
PSAR_START      = 0.02
PSAR_INCREMENT  = 0.02
PSAR_MAX        = 0.2
# Stochastic
STOCH_K_PERIOD  = 14
STOCH_D_PERIOD  = 3
STOCH_SMOOTH_K  = 1
STOCH_MIDLINE   = 50.0
# MACD (TradingView-style)
MACD_FAST       = 12
MACD_SLOW       = 26
MACD_SIGNAL     = 9

# ---- Logic 2 (Trend) params ----
# Heiken smoothing
L2_HA_LEN1 = 10
L2_HA_LEN2 = 10
# PSAR trend uses the same PSAR_* params

# ---- Logic 3 (Range) params ----
# HA Body
HA_BODY_THRESHOLD = 0.5
# EMA Channel
L3_EMA_HIGH_PERIOD  = 34
L3_EMA_LOW_PERIOD   = 34
L3_EMA_CLOSE_PERIOD = 200
# ADX
ADX_PERIOD        = 14
ADX_THRESHOLD     = 25.0   # entry/exit threshold for scenario-2
ADX_HYST_LOW      = 20.0   # deep-range threshold for scenario-1 hysteresis

# ---- SL/Exit method ----
#   "ATR_STATIC" | "ATR_TRAILING" | "RSI_EXIT" | "HYBRID_ATR_RSI"
SL_METHOD = "HYBRID_ATR_RSI"

# ATR base (for initial SL and/or trailing)
ATR_PERIOD       = 14
ATR_MULTIPLIER   = 1.2

# --- Manual RR TP config for ATR_STATIC ---
# If enabled and SL_METHOD == "ATR_STATIC", TP is set using RR * SL-distance.
MANUAL_RR = True          # <— set this to True to enable manual RR TP
RR        = 1.0           # <— changeable: e.g., 1.4 means TP distance = 1.4 * SL distance

# RSI exit config (used by RSI_EXIT and HYBRID_ATR_RSI; read by orchestrator)
# NOTE: thresholds are used as hysteresis lines (see autotrade.py).
RSI_EXIT_TF       = "5m"
RSI_PERIOD        = 14
RSI_OVERBOUGHT    = 80.0   # "80 line" for longs
RSI_OVERSOLD      = 20.0   # "20 line" for shorts

# Trailing hints to orchestrator (only used when ATR trailing is active)
TRAIL_TF             = TF_LOGIC_1
TRAIL_ATR_PERIOD     = ATR_PERIOD
TRAIL_ATR_MULTIPLIER = ATR_MULTIPLIER
TRAIL_ONLY_TIGHTEN   = True

# ---- Charts ----
SAVE_CHARTS   = True
CHART_BARS    = 200
IMAGE_DPI     = 170
LINEWIDTH_PRC = 1.2

# ---- Range breakout after hysteresis-end ----
ENTRY_ON_RANGE_BREAKOUT = True   # if True, use breakout when ADX-range ends
RANGE_BREAKOUT_LOOKBACK = 5      # "5th candle before" on TF_LOGIC_1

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

def psar_only(df: pd.DataFrame, start: float = 0.02, increment: float = 0.02, maximum: float = 0.2) -> pd.Series:
    h = df["high"].to_numpy(dtype=float)
    l = df["low"].to_numpy(dtype=float)
    c = df["close"].to_numpy(dtype=float)
    n = len(df)
    if n == 0:
        return pd.Series(dtype=float, name="psar")
    if n == 1:
        return pd.Series([np.nan], index=df.index, name="psar")

    psar = np.full(n, np.nan, dtype=float)
    if c[1] > c[0]:
        uptrend = True
        ep = h[1]
        sar = l[0]
    else:
        uptrend = False
        ep = l[1]
        sar = h[0]
    af = start

    def clamp_up(i, v):
        return min(v, l[i-1], l[i-2]) if i >= 2 else min(v, l[i-1])

    def clamp_down(i, v):
        return max(v, h[i-1], h[i-2]) if i >= 2 else max(v, h[i-1])

    for i in range(1, n):
        sar_next = sar + af * (ep - sar)
        if uptrend:
            sar_next = clamp_up(i, sar_next)
            if l[i] > sar_next:
                if h[i] > ep:
                    ep = h[i]
                    af = min(af + increment, maximum)
            else:
                uptrend = False
                sar_next = ep
                ep = l[i]
                af = start
        else:
            sar_next = clamp_down(i, sar_next)
            if h[i] < sar_next:
                if l[i] < ep:
                    ep = l[i]
                    af = min(af + increment, maximum)
            else:
                uptrend = True
                sar_next = ep
                ep = h[i]
                af = start
        sar = sar_next
        psar[i] = sar
    return pd.Series(psar, index=df.index, name="psar")

def adx_series(high, low, close, period: int = 14) -> pd.Series:
    h = pd.Series(high, dtype=float)
    l = pd.Series(low, dtype=float)
    c = pd.Series(close, dtype=float)
    prev_close = c.shift(1)

    tr = (h - l).to_numpy()
    tr = np.maximum(tr, np.abs(h - prev_close).to_numpy())
    tr = np.maximum(tr, np.abs(l - prev_close).to_numpy())

    up_move = h.diff().to_numpy()
    down_move = (-l.diff()).to_numpy()
    plus_dm  = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    def wilder_smooth(x: np.ndarray, length: int) -> np.ndarray:
        out = np.full_like(x, np.nan, dtype=float)
        if len(x) <= length:
            return out
        seed = np.nansum(x[1:length+1])
        out[length] = seed
        for i in range(length + 1, len(x)):
            out[i] = out[i-1] - (out[i-1] / length) + x[i]
        return out

    tr_s = wilder_smooth(tr, period)
    plus_dm_s = wilder_smooth(plus_dm, period)
    minus_dm_s = wilder_smooth(minus_dm, period)

    plus_di  = np.where(tr_s != 0, 100.0 * (plus_dm_s / tr_s), np.nan)
    minus_di = np.where(tr_s != 0, 100.0 * (minus_dm_s / tr_s), np.nan)
    dx = 100.0 * np.abs(plus_di - minus_di) / (plus_di + minus_di)

    adx_vals = np.full_like(dx, np.nan, dtype=float)
    if len(dx) > 2 * period:
        seed = np.nanmean(dx[period+1:2*period+1])
        adx_vals[2*period] = seed
        for i in range(2*period + 1, len(dx)):
            adx_vals[i] = ((adx_vals[i-1] * (period - 1)) + dx[i]) / period
    return pd.Series(adx_vals, index=h.index, name="ADX")

def adx_hysteresis_state(adx: pd.Series,
                         entry_th: float = ADX_THRESHOLD,
                         low_th: float = ADX_HYST_LOW) -> tuple[pd.Series, pd.Series]:
    """
    Compute ADX-based hysteresis:
      - Enter range when ADX crosses from >= entry_th to < entry_th.
      - Once in range:
          * If ADX ever drops below low_th, then exit on cross from < low_th to >= low_th.
          * If it never drops below low_th, then exit on cross from < entry_th to >= entry_th.
    Returns:
      in_range: bool Series (True if in range at bar i)
      range_end: bool Series (True exactly on bars where range just ended)
    """
    values = adx.to_numpy(dtype=float)
    n = len(values)
    in_range = np.zeros(n, dtype=bool)
    range_end = np.zeros(n, dtype=bool)

    range_on = False
    saw_below_low = False
    prev = np.nan

    for i in range(n):
        v = values[i]
        if np.isnan(v):
            in_range[i] = range_on
            prev = v
            continue

        if not range_on:
            # Enter range on downward cross of entry_th
            if not np.isnan(prev) and prev >= entry_th and v < entry_th:
                range_on = True
                saw_below_low = (v < low_th)
        else:
            # Already in range
            if v < low_th:
                saw_below_low = True

            if saw_below_low:
                # Scenario 1: exit when crossing back above low_th
                if not np.isnan(prev) and prev < low_th and v >= low_th:
                    range_on = False
                    saw_below_low = False
                    range_end[i] = True
            else:
                # Scenario 2: never went below low_th → exit when crossing back above entry_th
                if not np.isnan(prev) and prev < entry_th and v >= entry_th:
                    range_on = False
                    saw_below_low = False
                    range_end[i] = True

        in_range[i] = range_on
        prev = v

    return (
        pd.Series(in_range, index=adx.index, name="in_range"),
        pd.Series(range_end, index=adx.index, name="range_end"),
    )

def rsi_wilder(close: pd.Series, period: int = 14) -> pd.Series:
    c = pd.Series(close, dtype=float)
    chg = c.diff().to_numpy()
    gains = np.where(chg > 0, chg, 0.0)
    losses = np.where(chg < 0, -chg, 0.0)
    n = len(c)
    avg_gain = np.full(n, np.nan, dtype=float)
    avg_loss = np.full(n, np.nan, dtype=float)
    if n <= period:
        return pd.Series(np.full(n, np.nan), index=c.index, name="RSI")
    avg_gain[period] = np.nanmean(gains[1:period+1])
    avg_loss[period] = np.nanmean(losses[1:period+1])
    for i in range(period + 1, n):
        avg_gain[i] = (avg_gain[i-1] * (period - 1) + gains[i]) / period
        avg_loss[i] = (avg_loss[i-1] * (period - 1) + losses[i]) / period
    rs = avg_gain / avg_loss
    rsi = 100.0 - (100.0 / (1.0 + rs))
    rsi[(avg_loss == 0) & (avg_gain > 0)] = 100.0
    rsi[(avg_loss == 0) & (avg_gain == 0)] = 50.0
    return pd.Series(rsi, index=c.index, name="RSI")

def stochastic_oscillator(high, low, close, k_period=14, d_period=3, smooth_k=1) -> pd.DataFrame:
    hh = high.rolling(k_period, min_periods=k_period).max()
    ll = low.rolling(k_period, min_periods=k_period).min()
    denom = (hh - ll)
    raw_k = 100.0 * (close - ll) / denom
    raw_k = raw_k.where(denom != 0)
    k = raw_k.rolling(smooth_k, min_periods=smooth_k).mean() if smooth_k > 1 else raw_k
    d = k.rolling(d_period, min_periods=d_period).mean()
    return pd.DataFrame({"%K": k, "%D": d}, index=close.index)

def macd_histogram(close: pd.Series,
                   fast: int = MACD_FAST,
                   slow: int = MACD_SLOW,
                   signal: int = MACD_SIGNAL) -> pd.DataFrame:
    """
    TradingView-style MACD:
      MACD line   = EMA(fast) - EMA(slow)
      Signal line = EMA(MACD, signal)
      Histogram   = MACD - Signal
    """
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    hist = macd_line - signal_line
    return pd.DataFrame(
        {"macd": macd_line, "signal": signal_line, "hist": hist},
        index=close.index,
    )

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

def crossed_up(a: pd.Series, b: pd.Series) -> bool:
    if len(a) < 2 or len(b) < 2:
        return False
    return bool((a.iloc[-2] <= b.iloc[-2]) and (a.iloc[-1] > b.iloc[-1]))

def crossed_down(a: pd.Series, b: pd.Series) -> bool:
    if len(a) < 2 or len(b) < 2:
        return False
    return bool((a.iloc[-2] >= b.iloc[-2]) and (a.iloc[-1] < b.iloc[-1]))

# =================
# Charts
# =================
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
    ax.plot(ef.index,  ef,           linewidth=LINEWIDTH_PRC, label=f"EMA{L1_EMA_FAST}")
    ax.plot(es.index,  es,           linewidth=LINEWIDTH_PRC, label=f"EMA{L1_EMA_SLOW}")
    ax.legend(loc="upper left", fontsize=9)
    ax.set_ylabel("Price")
    _format_time_axis(ax, f"{symbol} — Close + EMA({L1_EMA_FAST}/{L1_EMA_SLOW}) [{tf}]")
    plt.tight_layout()
    plt.savefig(out_path, bbox_inches="tight")
    plt.close(fig)

# =================
# Core runner
# =================
def run_for_symbol(symbol: str):
    warnings.filterwarnings("ignore")

    out_signal_json = os.path.join(BASE_DIR, f"{symbol}_signal.json")
    out_ha_png      = os.path.join(BASE_DIR, f"{symbol}_heiken.png")
    out_ema_png     = os.path.join(BASE_DIR, f"{symbol}_emas.png")

    if not mt5.initialize():
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart({symbol}): MT5 initialize() failed: {mt5.last_error()}")
        sys.exit(1)

    # Resolve symbol (handle broker suffix)
    sym_info = mt5.symbol_info(symbol)
    if sym_info is None:
        all_symbols = mt5.symbols_get()
        broker_symbol = next((s.name for s in (all_symbols or []) if s.name.upper().startswith(symbol.upper())), None)
        if not broker_symbol:
            print(f"[{datetime.now(timezone.utc).isoformat()}] justchart({symbol}): Cannot find symbol {symbol}")
            mt5.shutdown()
            sys.exit(1)
        trade_symbol = broker_symbol
    else:
        trade_symbol = symbol

    if not mt5.symbol_select(trade_symbol, True):
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart({symbol}): symbol_select failed for {trade_symbol}")
        mt5.shutdown()
        sys.exit(1)

    # Fetch data (separate TFs per logic)
    try:
        df_l2 = fetch_mt5_data(trade_symbol, TF_LOGIC_2, bars_needed=max(CHART_BARS+10, 300))
        df_l1 = fetch_mt5_data(trade_symbol, TF_LOGIC_1, bars_needed=max(CHART_BARS+10, 300))
        df_l3 = fetch_mt5_data(trade_symbol, TF_LOGIC_3, bars_needed=max(300, 2*ADX_PERIOD+10))
    except Exception as e:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart({symbol}): Failed to fetch data. {e}")
        mt5.shutdown()
        sys.exit(1)

    if df_l1.empty or df_l2.empty or df_l3.empty or len(df_l1) < ATR_PERIOD:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart({symbol}): DataFrames empty or too short.")
        mt5.shutdown()
        sys.exit(1)

    # -------- Logic 2: Trend --------
    trend_side = "neutral"
    trend_reason = ""
    # l2_ha is always defined for charts
    if TREND_METHOD.upper() == "HEIKEN":
        l2_ha = calculate_smoothed_ha(df_l2, len1=L2_HA_LEN1, len2=L2_HA_LEN2)
        last_color = l2_ha.iloc[-1]["color"]
        trend_side = "long" if last_color == "lime" else "short"
        trend_reason = f"Heiken({TF_LOGIC_2})={trend_side}"
    elif TREND_METHOD.upper() == "PSAR_TREND":
        l2_psar = psar_only(df_l2, PSAR_START, PSAR_INCREMENT, PSAR_MAX)
        last_close = df_l2["close"].iloc[-1]
        last_psar  = l2_psar.iloc[-1]
        trend_side = "long" if (last_psar < last_close) else "short"
        trend_reason = f"PSAR({TF_LOGIC_2})={'below' if last_psar < last_close else 'above'}-price→{trend_side}"
        # create a dummy l2_ha for chart if PSAR trend chosen
        l2_ha = calculate_smoothed_ha(df_l2, len1=L2_HA_LEN1, len2=L2_HA_LEN2)
    else:
        l2_ha = calculate_smoothed_ha(df_l2, len1=L2_HA_LEN1, len2=L2_HA_LEN2)
        trend_reason = "Invalid TREND_METHOD; defaulting charts only"

    # -------- Logic 3: Range (with optional ADX hysteresis) --------
    is_range_zone = False
    range_reason  = ""
    range_just_ended = False  # True only on bar where ADX range is detected as ended

    if RANGE_METHOD.upper() == "HA_BODY":
        l3_ha = calculate_smoothed_ha(df_l3, len1=L2_HA_LEN1, len2=L2_HA_LEN2)  # reuse HA config
        last_body = float(l3_ha["ha_body_size"].iloc[-1])
        is_range_zone = bool(last_body < HA_BODY_THRESHOLD)
        range_reason  = f"HA_BODY({TF_LOGIC_3})={last_body:.3f} < {HA_BODY_THRESHOLD}"
    elif RANGE_METHOD.upper() == "EMA_CHANNEL":
        ema_h = df_l3["high"].ewm(span=L3_EMA_HIGH_PERIOD, adjust=False).mean()
        ema_l = df_l3["low"].ewm(span=L3_EMA_LOW_PERIOD,  adjust=False).mean()
        ema_c = df_l3["close"].ewm(span=L3_EMA_CLOSE_PERIOD, adjust=False).mean()
        lh, ll, lc = float(ema_h.iloc[-1]), float(ema_l.iloc[-1]), float(ema_c.iloc[-1])
        is_range_zone = bool(ll < lc < lh)
        range_reason  = f"EMA_CHANNEL({TF_LOGIC_3}): {ll:.2f} < {lc:.2f} < {lh:.2f}"
    elif RANGE_METHOD.upper() == "ADX":
        adx_vals = adx_series(df_l3["high"], df_l3["low"], df_l3["close"], ADX_PERIOD)
        in_range, range_end = adx_hysteresis_state(adx_vals, entry_th=ADX_THRESHOLD, low_th=ADX_HYST_LOW)
        last_adx = float(adx_vals.iloc[-1])
        is_range_zone = bool(in_range.iloc[-1])
        range_just_ended = bool(range_end.iloc[-1])
        range_reason = (
            f"ADX({TF_LOGIC_3})={last_adx:.2f}, "
            f"in_range={is_range_zone}, "
            f"range_just_ended={range_just_ended}, "
            f"entry<{ADX_THRESHOLD}, low<{ADX_HYST_LOW}"
        )
    else:
        range_reason = f"Invalid RANGE_METHOD={RANGE_METHOD}"

    # -------- Logic 1: Trigger (event on last closed bar) --------
    trigger_side = "neutral"
    trigger_reason = ""

    if TRIGGER_METHOD.upper() == "EMA_CROSS":
        df_l1["ema_fast"] = df_l1["close"].ewm(span=L1_EMA_FAST, adjust=False).mean()
        df_l1["ema_slow"] = df_l1["close"].ewm(span=L1_EMA_SLOW, adjust=False).mean()
        ef, es = df_l1["ema_fast"], df_l1["ema_slow"]
        if crossed_up(ef, es):
            trigger_side, trigger_reason = "long",  f"EMA_CROSS up {L1_EMA_FAST}/{L1_EMA_SLOW}"
        elif crossed_down(ef, es):
            trigger_side, trigger_reason = "short", f"EMA_CROSS down {L1_EMA_FAST}/{L1_EMA_SLOW}"
        else:
            trigger_reason = "EMA_CROSS: no cross"

    elif TRIGGER_METHOD.upper() == "PSAR_CROSS":
        ps = psar_only(df_l1, PSAR_START, PSAR_INCREMENT, PSAR_MAX)
        close = df_l1["close"]
        # Cross from above→below (bullish), from below→above (bearish)
        if crossed_down(ps, close):
            trigger_side, trigger_reason = "long",  "PSAR_CROSS above→below (bullish)"
        elif crossed_up(ps, close):
            trigger_side, trigger_reason = "short", "PSAR_CROSS below→above (bearish)"
        else:
            trigger_reason = "PSAR_CROSS: no cross"
        # Keep EMAs for chart if available
        df_l1["ema_fast"] = df_l1["close"].ewm(span=L1_EMA_FAST, adjust=False).mean()
        df_l1["ema_slow"] = df_l1["close"].ewm(span=L1_EMA_SLOW, adjust=False).mean()

    elif TRIGGER_METHOD.upper() == "STOCH_MID_CROSS":
        st = stochastic_oscillator(df_l1["high"], df_l1["low"], df_l1["close"],
                                   k_period=STOCH_K_PERIOD,
                                   d_period=STOCH_D_PERIOD,
                                   smooth_k=STOCH_SMOOTH_K)
        k = st["%K"]
        mid = pd.Series(np.full(len(k), STOCH_MIDLINE), index=k.index)
        if crossed_up(k, mid):
            trigger_side, trigger_reason = "long",  f"STOCH %K cross ↑ {STOCH_MIDLINE}"
        elif crossed_down(k, mid):
            trigger_side, trigger_reason = "short", f"STOCH %K cross ↓ {STOCH_MIDLINE}"
        else:
            trigger_reason = "STOCH_MID_CROSS: no cross"
        # EMAs for chart
        df_l1["ema_fast"] = df_l1["close"].ewm(span=L1_EMA_FAST, adjust=False).mean()
        df_l1["ema_slow"] = df_l1["close"].ewm(span=L1_EMA_SLOW, adjust=False).mean()

    elif TRIGGER_METHOD.upper() == "MACD_HIST":
        macd_df = macd_histogram(df_l1["close"], MACD_FAST, MACD_SLOW, MACD_SIGNAL)
        hist = macd_df["hist"]
        zero = pd.Series(np.zeros(len(hist)), index=hist.index)
        if crossed_up(hist, zero):
            trigger_side, trigger_reason = "long", "MACD_HIST: histogram red→green (cross ↑ 0)"
        elif crossed_down(hist, zero):
            trigger_side, trigger_reason = "short", "MACD_HIST: histogram green→red (cross ↓ 0)"
        else:
            trigger_reason = "MACD_HIST: no zero-cross"
        # EMAs for chart (still handy for context)
        df_l1["ema_fast"] = df_l1["close"].ewm(span=L1_EMA_FAST, adjust=False).mean()
        df_l1["ema_slow"] = df_l1["close"].ewm(span=L1_EMA_SLOW, adjust=False).mean()

    else:
        trigger_reason = f"Invalid TRIGGER_METHOD={TRIGGER_METHOD}"
        df_l1["ema_fast"] = df_l1["close"].ewm(span=L1_EMA_FAST, adjust=False).mean()
        df_l1["ema_slow"] = df_l1["close"].ewm(span=L1_EMA_SLOW, adjust=False).mean()

    # -------- Range-end breakout (after hysteresis, "5th candle before") --------
    range_breakout_side = "neutral"
    range_breakout_reason = ""
    if (
        ENTRY_ON_RANGE_BREAKOUT
        and RANGE_METHOD.upper() == "ADX"
        and range_just_ended
    ):
        # Need at least N+1 closed candles to look N bars back
        if len(df_l1) > RANGE_BREAKOUT_LOOKBACK:
            last_close = float(df_l1["close"].iloc[-1])

            # "Fifth candle before" → index -(RANGE_BREAKOUT_LOOKBACK + 1)
            idx_back = -(RANGE_BREAKOUT_LOOKBACK + 1)
            ref_close = float(df_l1["close"].iloc[idx_back])

            if last_close > ref_close:
                range_breakout_side = "long"
                range_breakout_reason = (
                    f"RangeExit breakout LONG: close={last_close:.2f} > "
                    f"close[{RANGE_BREAKOUT_LOOKBACK} bars ago]={ref_close:.2f}"
                )
            elif last_close < ref_close:
                range_breakout_side = "short"
                range_breakout_reason = (
                    f"RangeExit breakout SHORT: close={last_close:.2f} < "
                    f"close[{RANGE_BREAKOUT_LOOKBACK} bars ago]={ref_close:.2f}"
                )
            else:
                range_breakout_reason = (
                    f"RangeExit: close={last_close:.2f} == "
                    f"close[{RANGE_BREAKOUT_LOOKBACK} bars ago]={ref_close:.2f}"
                )
        else:
            range_breakout_reason = (
                f"RangeExit: not enough bars ({len(df_l1)}) for "
                f"{RANGE_BREAKOUT_LOOKBACK}-bar lookback reference"
            )

    # -------- Final side decision (trend-aligned only; range gate is enforced by orchestrator) --------
    signal_side = "neutral"
    signal_origin = "none"

    # 1) Primary trigger
    if trigger_side == trend_side and trigger_side in {"long", "short"}:
        signal_side = trigger_side
        signal_origin = "trigger"

    # 2) If no primary trigger this bar, but we just exited a range and have a breakout aligned with trend
    elif (
        range_breakout_side in {"long", "short"}
        and range_breakout_side == trend_side
    ):
        signal_side = range_breakout_side
        signal_origin = "range_breakout"

    # -------- Initial SL from ATR on TF_LOGIC_1 --------
    l1_atr = calculate_atr(df_l1, period=ATR_PERIOD)
    l1_last_close = float(df_l1["close"].iloc[-1])
    atr_offset = l1_atr * ATR_MULTIPLIER
    signal_sl = 0.0
    if signal_side == "long":
        signal_sl = l1_last_close - atr_offset
    elif signal_side == "short":
        signal_sl = l1_last_close + atr_offset

    # -------- Manual RR TP for ATR_STATIC --------
    signal_tp = 0.0
    tp_reason = "none"
    if signal_side in {"long", "short"} and SL_METHOD.upper() == "ATR_STATIC" and MANUAL_RR:
        entry = l1_last_close
        if signal_side == "long":
            dist = entry - signal_sl  # positive
            if dist > 0:
                signal_tp = entry + RR * dist
                tp_reason = f"manual_RR long: TP = entry + RR*(entry-SL), RR={RR}"
        else:  # short
            dist = signal_sl - entry  # positive
            if dist > 0:
                signal_tp = entry - RR * dist
                tp_reason = f"manual_RR short: TP = entry - RR*(SL-entry), RR={RR}"

    # -------- Save charts --------
    if SAVE_CHARTS:
        try:
            save_heiken_line_chart(trade_symbol, TF_LOGIC_2, df_l2, l2_ha, out_ha_png)
        except Exception as e:
            print(f"[{datetime.now(timezone.utc).isoformat()}] WARN({symbol}): Failed to save HA chart: {e}")
        try:
            save_ema_chart(trade_symbol, TF_LOGIC_1, df_l1, df_l1["ema_fast"], df_l1["ema_slow"], out_ema_png)
        except Exception as e:
            print(f"[{datetime.now(timezone.utc).isoformat()}] WARN({symbol}): Failed to save EMA chart: {e}")

    # -------- Payload --------
    payload = {
        "symbol": symbol,
        "interval": TF_LOGIC_1,  # orchestrator waits on this TF
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "side": signal_side,  # neutral/long/short (trend-aligned only)

        # SL/TP
        "sl": round(signal_sl, 3),
        "sl_initial": round(signal_sl, 3),
        "tp": round(signal_tp, 3) if signal_tp else 0.0,
        "tp_method": ("manual_rr" if (SL_METHOD.upper() == "ATR_STATIC" and MANUAL_RR and signal_tp) else "none"),

        "sl_method": SL_METHOD.lower(),  # "atr_static" | "atr_trailing" | "rsi_exit" | "hybrid_atr_rsi"
        "atr_period": ATR_PERIOD,
        "atr_multiplier": ATR_MULTIPLIER,

        # expose manual RR settings for the orchestrator (informational)
        "manual_rr": bool(MANUAL_RR),
        "rr_value": float(RR),

        "config": {
            "trigger": {
                "method": TRIGGER_METHOD,
                "tf": TF_LOGIC_1,
                "ema_fast": L1_EMA_FAST,
                "ema_slow": L1_EMA_SLOW,
                "psar": {"start": PSAR_START, "increment": PSAR_INCREMENT, "max": PSAR_MAX},
                "stoch": {
                    "k_period": STOCH_K_PERIOD,
                    "d_period": STOCH_D_PERIOD,
                    "smooth_k": STOCH_SMOOTH_K,
                    "mid": STOCH_MIDLINE,
                },
                "macd": {
                    "fast": MACD_FAST,
                    "slow": MACD_SLOW,
                    "signal": MACD_SIGNAL,
                },
            },
            "trend": {
                "method": TREND_METHOD,
                "tf": TF_LOGIC_2,
                "ha": {"len1": L2_HA_LEN1, "len2": L2_HA_LEN2},
                "psar": {"start": PSAR_START, "increment": PSAR_INCREMENT, "max": PSAR_MAX},
            },
            "range": {
                "method": RANGE_METHOD,
                "tf": TF_LOGIC_3,
                "ha_body_threshold": HA_BODY_THRESHOLD,
                "ema_channel": {
                    "high_period": L3_EMA_HIGH_PERIOD,
                    "low_period": L3_EMA_LOW_PERIOD,
                    "close_period": L3_EMA_CLOSE_PERIOD,
                },
                "adx": {
                    "period": ADX_PERIOD,
                    "threshold": ADX_THRESHOLD,
                    "hyst_low": ADX_HYST_LOW,
                },
            },
        },

        "trail": {
            "enabled": (SL_METHOD.upper() in {"ATR_TRAILING", "HYBRID_ATR_RSI"}),
            "tf": TRAIL_TF,
            "atr_period": TRAIL_ATR_PERIOD,
            "atr_multiplier": TRAIL_ATR_MULTIPLIER,
            "only_tighten": TRAIL_ONLY_TIGHTEN,
        },

        "exit": {
            "rsi": {
                "enabled": (SL_METHOD.upper() in {"RSI_EXIT", "HYBRID_ATR_RSI"}),
                "tf": RSI_EXIT_TF,
                "period": RSI_PERIOD,
                "overbought": RSI_OVERBOUGHT,
                "oversold": RSI_OVERSOLD,
            }
        },

        "reason": (
            f"Trend={trend_reason}; Range={range_reason}; "
            f"Trigger={trigger_reason}; RangeBreak={range_breakout_reason}; "
            f"Origin={signal_origin}; TP={tp_reason}"
        ),
        "is_range_zone": bool(is_range_zone),  # orchestrator will block entries on true
        "range_just_ended": bool(range_just_ended),
        "debug": f"ATR_offset({TF_LOGIC_1})={atr_offset:.2f}",
        "artifacts": {"heiken_png": out_ha_png, "ema_png": out_ema_png},
    }

    try:
        with open(out_signal_json, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart({symbol}): Signal + charts generated.")
        print(json.dumps(payload, indent=2))
    except Exception as e:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart({symbol}): Failed to write JSON. {e}")
        mt5.shutdown()
        sys.exit(1)

    mt5.shutdown()
    sys.exit(0)

# =================
# Entry
# =================
def main():
    # symbol from CLI or default
    if len(sys.argv) >= 2 and sys.argv[1].strip():
        symbol = sys.argv[1].strip().upper()
    else:
        symbol = DEFAULT_SYMBOL
    run_for_symbol(symbol)


if __name__ == "__main__":
    main()
