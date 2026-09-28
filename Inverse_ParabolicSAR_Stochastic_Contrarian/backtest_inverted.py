#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
backtest_inverted.py — MT5-powered historical backtest for the current strategy

What it reproduces (parity with your live stack):
  - justchart logic (Trigger/Trend/Range) on independent TFs
  - SL/TP computation (ATR_STATIC with optional manual RR TP)
  - Orchestrator rules:
      * NO exit on neutral
      * Reverse on opposite (unless range)
      * Hold during range (but trail/RSI exits are allowed)
      * RSI exit and/or ATR trailing on their own TFs
  - INVERSION LAYER (flip side; swap SL<->TP if TP>0)

Notes:
  - Intrabar SL/TP: checked with bar high/low. If both hit same bar, SL has priority by default.
  - RSI exit: applied at the close of the RSI TF bar that triggers it.
  - Trailing: updated on close of TRAIL_TF bars; never loosens.
  - Uses MT5 to fetch data. Run MT5 before this or provide MT5_PATH / credentials.

Outputs:
  - Prints summary & per-trade table
  - Writes trades CSV to ./backtest_trades_<SYMBOL>_<TF_LOGIC_1>.csv
  - Writes equity curve CSV to ./equity_<SYMBOL>_<TF_LOGIC_1>.csv
"""

import os, sys, math, json, time, platform
from dataclasses import dataclass
from typing import Optional, List, Dict, Tuple
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import MetaTrader5 as mt5

# =============== CONFIG (match your justchart/orchestrator) ===============
SYMBOL           = "XAUUSD"

# Time windows
HISTORY_START    = "2025-10-01 00:00:00Z"   # <-- change for your run
HISTORY_END      = "2025-11-01 23:59:59Z"   # <-- change for your run

# Logic TFs (must match justchart)
TF_LOGIC_1 = "1m"    # trigger/execution
TF_LOGIC_2 = "15m"   # trend
TF_LOGIC_3 = "15m"   # range

# Methods (must match justchart)
TRIGGER_METHOD = "STOCH_MID_CROSS"  # "EMA_CROSS" | "PSAR_CROSS" | "STOCH_MID_CROSS"
TREND_METHOD   = "PSAR_TREND"       # "HEIKEN"     | "PSAR_TREND"
RANGE_METHOD   = "ADX"              # "HA_BODY"    | "EMA_CHANNEL" | "ADX"

# Trigger params
L1_EMA_FAST = 12
L1_EMA_SLOW = 24
PSAR_START, PSAR_INCREMENT, PSAR_MAX = 0.02, 0.02, 0.2
STOCH_K_PERIOD, STOCH_D_PERIOD, STOCH_SMOOTH_K, STOCH_MIDLINE = 14, 3, 1, 50.0

# Trend params
L2_HA_LEN1, L2_HA_LEN2 = 10, 10   # used if HEIKEN; for PSAR_TREND only for chart-parity logic

# Range params
HA_BODY_THRESHOLD = 0.5
L3_EMA_HIGH_PERIOD, L3_EMA_LOW_PERIOD, L3_EMA_CLOSE_PERIOD = 34, 34, 200
ADX_PERIOD, ADX_THRESHOLD = 14, 25.0

# SL/Exit method from justchart payload
SL_METHOD = "ATR_STATIC"           # "ATR_STATIC" | "ATR_TRAILING" | "RSI_EXIT" | "HYBRID_ATR_RSI"
ATR_PERIOD, ATR_MULTIPLIER = 14, 1.5

# Manual RR for ATR_STATIC
MANUAL_RR = True
RR        = 1

# RSI exit config
RSI_EXIT_TF = "1m"
RSI_PERIOD = 14
RSI_OVERBOUGHT = 75.0
RSI_OVERSOLD   = 25.0

# Trailing config (used if ATR_TRAILING or HYBRID_ATR_RSI)
TRAIL_TF = TF_LOGIC_1
TRAIL_ATR_PERIOD = ATR_PERIOD
TRAIL_ATR_MULTIPLIER = ATR_MULTIPLIER
TRAIL_ONLY_TIGHTEN = True

# Execution-like controls for backtest engine
EXIT_PRIORITY_SL_FIRST = True   # If both SL and TP touched in the same bar, prefer SL
SPREAD_POINTS_SIM = 0           # Optional: spread in points for fill simulation; 0 keeps it simple

# INVERSION LAYER: same as live orchestrator
INVERT = True

# MT5 connection
MT5_PATH = os.getenv("MT5_PATH", r"C:\MT5_G\terminal64.exe")  # adjust if needed

# ========================================================================

# ---- TF helpers
MT5_TF_MAP = {
    "1m": mt5.TIMEFRAME_M1, "m1": mt5.TIMEFRAME_M1,
    "5m": mt5.TIMEFRAME_M5, "m5": mt5.TIMEFRAME_M5,
    "15m": mt5.TIMEFRAME_M15, "m15": mt5.TIMEFRAME_M15,
    "30m": mt5.TIMEFRAME_M30, "m30": mt5.TIMEFRAME_M30,
    "1h": mt5.TIMEFRAME_H1, "h1": mt5.TIMEFRAME_H1,
    "2h": mt5.TIMEFRAME_H2, "h2": mt5.TIMEFRAME_H2,
    "4h": mt5.TIMEFRAME_H4, "h4": mt5.TIMEFRAME_H4,
    "1d": mt5.TIMEFRAME_D1, "d1": mt5.TIMEFRAME_D1,
}

# --- proper datetime helper for MT5 range fetch
def to_utc_dt(ts: str) -> datetime:
    """
    Return a timezone-aware UTC datetime (what MT5 expects).
    Accepts 'YYYY-MM-DD HH:MM:SSZ' or without Z (assumed UTC).
    """
    t = pd.Timestamp(ts)
    if t.tzinfo is None:
        t = t.tz_localize("UTC")
    else:
        t = t.tz_convert("UTC")
    return datetime.fromtimestamp(t.timestamp(), tz=timezone.utc)

# ---- Indicators (same math as your live code)
def calculate_smoothed_ha(df: pd.DataFrame, len1=10, len2=10) -> pd.DataFrame:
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
    color = np.where(o2 > c2, 'red', 'lime')
    body_size = (o2 - c2).abs()
    return pd.DataFrame({'ha_open': o2, 'ha_high': h2, 'ha_low': l2, 'ha_close': c2,
                         'color': color, 'ha_body_size': body_size}, index=data.index)

def psar_only(df: pd.DataFrame, start=0.02, increment=0.02, maximum=0.2) -> pd.Series:
    h = df["high"].to_numpy(dtype=float)
    l = df["low"].to_numpy(dtype=float)
    c = df["close"].to_numpy(dtype=float)
    n = len(df)
    if n == 0: return pd.Series(dtype=float, name="psar")
    if n == 1: return pd.Series([np.nan], index=df.index, name="psar")
    psar = np.full(n, np.nan, dtype=float)
    if c[1] > c[0]:
        uptrend = True;  ep = h[1]; sar = l[0]
    else:
        uptrend = False; ep = l[1]; sar = h[0]
    af = start
    def clamp_up(i, v):   return min(v, l[i-1], l[i-2]) if i >= 2 else min(v, l[i-1])
    def clamp_down(i, v): return max(v, h[i-1], h[i-2]) if i >= 2 else max(v, h[i-1])
    for i in range(1, n):
        sar_next = sar + af * (ep - sar)
        if uptrend:
            sar_next = clamp_up(i, sar_next)
            if l[i] > sar_next:
                if h[i] > ep: ep = h[i]; af = min(af + increment, maximum)
            else:
                uptrend = False; sar_next = ep; ep = l[i]; af = start
        else:
            sar_next = clamp_down(i, sar_next)
            if h[i] < sar_next:
                if l[i] < ep: ep = l[i]; af = min(af + increment, maximum)
            else:
                uptrend = True; sar_next = ep; ep = h[i]; af = start
        sar = sar_next; psar[i] = sar
    return pd.Series(psar, index=df.index, name="psar")

def adx_series(high, low, close, period: int = 14) -> pd.Series:
    h = pd.Series(high, dtype=float); l = pd.Series(low, dtype=float); c = pd.Series(close, dtype=float)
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
        if len(x) <= length: return out
        seed = np.nansum(x[1:length+1]); out[length] = seed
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
        seed = np.nanmean(dx[period+1:2*period+1]); adx_vals[2*period] = seed
        for i in range(2*period + 1, len(dx)):
            adx_vals[i] = ((adx_vals[i-1] * (period - 1)) + dx[i]) / period
    return pd.Series(adx_vals, index=h.index, name="ADX")

def rsi_wilder(close: pd.Series, period: int = 14) -> pd.Series:
    c = pd.Series(close, dtype=float); chg = c.diff().to_numpy()
    gains = np.where(chg > 0, chg, 0.0); losses = np.where(chg < 0, -chg, 0.0)
    n = len(c); avg_gain = np.full(n, np.nan, dtype=float); avg_loss = np.full(n, np.nan, dtype=float)
    if n <= period: return pd.Series(np.full(n, np.nan), index=c.index, name="RSI")
    avg_gain[period] = np.nanmean(gains[1:period+1]); avg_loss[period] = np.nanmean(losses[1:period+1])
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
    raw_k = 100 * (close - ll) / denom
    raw_k = raw_k.where(denom != 0)
    k = raw_k.rolling(smooth_k, min_periods=smooth_k).mean() if smooth_k > 1 else raw_k
    d = k.rolling(d_period, min_periods=d_period).mean()
    return pd.DataFrame({"%K": k, "%D": d}, index=close.index)

def crossed_up(a: pd.Series, b: pd.Series) -> bool:
    if len(a) < 2 or len(b) < 2: return False
    return bool((a.iloc[-2] <= b.iloc[-2]) and (a.iloc[-1] > b.iloc[-1]))

def crossed_down(a: pd.Series, b: pd.Series) -> bool:
    if len(a) < 2 or len(b) < 2: return False
    return bool((a.iloc[-2] >= b.iloc[-2]) and (a.iloc[-1] < b.iloc[-1]))

# ---- robust MT5 data fetch (datetime + fallback + window filter)
def fetch_mt5_ohlc(symbol: str, tf_str: str, start_dt: datetime, end_dt: datetime) -> pd.DataFrame:
    """
    Try copy_rates_range first (datetime bounds). If empty, fall back to copy_rates_from_pos
    with an estimated bar count based on timeframe and window size.
    """
    tf = MT5_TF_MAP[tf_str.lower()]

    # 1) Primary: copy_rates_range with datetime
    rates = mt5.copy_rates_range(symbol, tf, start_dt, end_dt)

    # 2) Fallback: use copy_rates_from_pos if empty
    if rates is None or len(rates) == 0:
        seconds = int((end_dt - start_dt).total_seconds())
        if tf == mt5.TIMEFRAME_M1:
            bars_est = max(300, int(seconds / 60) + 50)
        elif tf == mt5.TIMEFRAME_M5:
            bars_est = max(300, int(seconds / 300) + 50)
        elif tf == mt5.TIMEFRAME_M15:
            bars_est = max(300, int(seconds / 900) + 50)
        elif tf == mt5.TIMEFRAME_H1:
            bars_est = max(300, int(seconds / 3600) + 20)
        else:
            bars_est = 1000  # generic fallback

        rates = mt5.copy_rates_from_pos(symbol, tf, 0, bars_est)

        if rates is None or len(rates) == 0:
            raise RuntimeError(
                f"No rates for {symbol} {tf_str} in range "
                f"({start_dt.isoformat()} → {end_dt.isoformat()}). "
                f"Possible causes: broker has limited history for this TF, or wrong symbol."
            )

        df_tmp = pd.DataFrame(rates)
        df_tmp["time"] = pd.to_datetime(df_tmp["time"], unit="s", utc=True)
        df_tmp = df_tmp.set_index("time").sort_index()
        df_tmp = df_tmp.rename(columns=str.lower)[['open','high','low','close']]
        df_tmp = df_tmp.loc[(df_tmp.index >= pd.Timestamp(start_dt)) & (df_tmp.index <= pd.Timestamp(end_dt))]
        if df_tmp.empty:
            raise RuntimeError(
                f"Fetched {len(rates)} bars but none fall within "
                f"{start_dt.isoformat()} → {end_dt.isoformat()} for {symbol} {tf_str}."
            )
        return df_tmp

    # Normal path
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.set_index("time").sort_index()
    df = df.rename(columns=str.lower)[['open','high','low','close']]
    return df

# ---- Backtest engine
@dataclass
class Position:
    side: str            # "long" | "short"
    entry_time: pd.Timestamp
    entry_price: float
    sl: float
    tp: float
    ticket: int          # synthetic id for tracking

@dataclass
class Trade:
    side: str
    entry_time: pd.Timestamp
    entry_price: float
    sl_init: float
    tp_init: float
    exit_time: pd.Timestamp
    exit_price: float
    exit_reason: str     # "SL" | "TP" | "RSI" | "Reverse"
    rr_at_entry: float

def invert_signal(side: str, sl: float, tp: float) -> Tuple[str, float, float]:
    side = (side or "neutral").strip().lower()
    if side == "long": new_side = "short"
    elif side == "short": new_side = "long"
    else: new_side = "neutral"
    sl = float(sl or 0.0); tp = float(tp or 0.0)
    if tp > 0.0:
        return new_side, tp, sl
    return new_side, sl, 0.0

def _atr_last(df: pd.DataFrame, period: int) -> float:
    high_low   = df['high'] - df['low']
    high_close = (df['high'] - df['close'].shift(1)).abs()
    low_close  = (df['low']  - df['close'].shift(1)).abs()
    tr  = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = tr.ewm(span=period, adjust=False).mean()
    return float(atr.iloc[-1])

def compute_signal_on_bar(ts: pd.Timestamp,
                          l1: pd.DataFrame, l2: pd.DataFrame, l3: pd.DataFrame) -> Tuple[str,str,bool,float,float,str]:
    """
    Returns: (signal_side, reason, is_range, sl_price, tp_price, tp_reason)
    Everything computed using data up to and including 'ts' (CLOSED bars).
    """
    l1c = l1.loc[:ts]
    l2c = l2.loc[:ts]
    l3c = l3.loc[:ts]

    # --- Trend
    trend_side = "neutral"; trend_reason = ""
    if TREND_METHOD.upper() == "HEIKEN":
        l2_ha = calculate_smoothed_ha(l2c, len1=L2_HA_LEN1, len2=L2_HA_LEN2)
        last_color = l2_ha.iloc[-1]['color']
        trend_side = "long" if last_color == 'lime' else "short"
        trend_reason = f"Heiken({TF_LOGIC_2})={trend_side}"
    else:  # PSAR_TREND
        ps = psar_only(l2c, PSAR_START, PSAR_INCREMENT, PSAR_MAX)
        last_psar = ps.iloc[-1]; last_close = l2c['close'].iloc[-1]
        trend_side = "long" if last_psar < last_close else "short"
        trend_reason = f"PSAR({TF_LOGIC_2})={'below' if last_psar < last_close else 'above'}→{trend_side}"

    # --- Range
    is_range = False; range_reason = ""
    if RANGE_METHOD.upper() == "HA_BODY":
        l3_ha = calculate_smoothed_ha(l3c, len1=L2_HA_LEN1, len2=L2_HA_LEN2)
        sz = float(l3_ha['ha_body_size'].iloc[-1])
        is_range = bool(sz < HA_BODY_THRESHOLD)
        range_reason = f"HA_BODY({TF_LOGIC_3}) {sz:.3f}<{HA_BODY_THRESHOLD}"
    elif RANGE_METHOD.upper() == "EMA_CHANNEL":
        ema_h = l3c['high'].ewm(span=L3_EMA_HIGH_PERIOD, adjust=False).mean()
        ema_l = l3c['low'].ewm(span=L3_EMA_LOW_PERIOD,  adjust=False).mean()
        ema_c = l3c['close'].ewm(span=L3_EMA_CLOSE_PERIOD, adjust=False).mean()
        ll, lc, lh = float(ema_l.iloc[-1]), float(ema_c.iloc[-1]), float(ema_h.iloc[-1])
        is_range = bool(ll < lc < lh); range_reason = f"EMA_CHANNEL {ll:.2f}< {lc:.2f}< {lh:.2f}"
    else:  # ADX
        adx = adx_series(l3c['high'], l3c['low'], l3c['close'], ADX_PERIOD).iloc[-1]
        is_range = bool(float(adx) < ADX_THRESHOLD)
        range_reason = f"ADX={float(adx):.2f}<{ADX_THRESHOLD}"

    # --- Trigger
    trigger_side = "neutral"; trigger_reason = ""
    if TRIGGER_METHOD.upper() == "EMA_CROSS":
        ef = l1c['close'].ewm(span=L1_EMA_FAST, adjust=False).mean()
        es = l1c['close'].ewm(span=L1_EMA_SLOW, adjust=False).mean()
        if crossed_up(ef, es): trigger_side, trigger_reason = "long",  "EMA up"
        elif crossed_down(ef, es): trigger_side, trigger_reason = "short", "EMA down"
        else: trigger_reason = "EMA: no cross"
    elif TRIGGER_METHOD.upper() == "PSAR_CROSS":
        ps = psar_only(l1c, PSAR_START, PSAR_INCREMENT, PSAR_MAX)
        close = l1c['close']
        if crossed_down(ps, close): trigger_side, trigger_reason = "long",  "PSAR above→below"
        elif crossed_up(ps, close): trigger_side, trigger_reason = "short", "PSAR below→above"
        else: trigger_reason = "PSAR: no cross"
    else:  # STOCH_MID_CROSS
        st = stochastic_oscillator(l1c['high'], l1c['low'], l1c['close'],
                                   k_period=STOCH_K_PERIOD, d_period=STOCH_D_PERIOD, smooth_k=STOCH_SMOOTH_K)
        k = st['%K']
        mid = pd.Series(np.full(len(k), STOCH_MIDLINE), index=k.index)
        if crossed_up(k, mid): trigger_side, trigger_reason = "long",  f"%K cross ↑{STOCH_MIDLINE}"
        elif crossed_down(k, mid): trigger_side, trigger_reason = "short", f"%K cross ↓{STOCH_MIDLINE}"
        else: trigger_reason = "STOCH: no cross"

    # Final side (trend-aligned only)
    signal_side = "neutral"
    if trigger_side == trend_side and trigger_side in {"long","short"}:
        signal_side = trigger_side

    # SL from ATR on L1
    l1_atr = _atr_last(l1c, ATR_PERIOD)
    last_close = float(l1c['close'].iloc[-1])
    atr_offset = l1_atr * ATR_MULTIPLIER
    sl = 0.0
    if signal_side == "long":  sl = last_close - atr_offset
    elif signal_side == "short": sl = last_close + atr_offset

    # Optional TP via manual RR (ATR_STATIC only)
    tp = 0.0; tp_reason = "none"
    if signal_side in {"long","short"} and SL_METHOD.upper() == "ATR_STATIC" and MANUAL_RR:
        entry = last_close
        if signal_side == "long":
            dist = entry - sl
            if dist > 0: tp = entry + RR * dist; tp_reason = f"TP=entry+RR*SLdist (RR={RR})"
        else:
            dist = sl - entry
            if dist > 0: tp = entry - RR * dist; tp_reason = f"TP=entry-RR*SLdist (RR={RR})"

    reason = f"Trend={trend_reason}; Range={range_reason}; Trigger={trigger_reason}; TP={tp_reason}"
    return signal_side, reason, is_range, sl, tp, tp_reason

def last_bar_before_or_equal(df: pd.DataFrame, ts: pd.Timestamp) -> Optional[pd.Timestamp]:
    idx = df.index
    if ts < idx[0]: return None
    pos = idx.searchsorted(ts, side='right') - 1
    if pos < 0: return None
    return idx[pos]

def run_backtest():
    # ---- MT5 init (autostart if path exists) ----
    if MT5_PATH and os.path.exists(MT5_PATH):
        try:
            import subprocess
            subprocess.Popen([MT5_PATH, "/portable"], close_fds=(platform.system() != "Windows"))
            time.sleep(1.0)
        except Exception:
            pass
    if not mt5.initialize(path=MT5_PATH if MT5_PATH and os.path.exists(MT5_PATH) else None):
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")

    # ---- Resolve symbol with broker suffix (robust) ----
    base_symbol = SYMBOL
    info = mt5.symbol_info(base_symbol)
    if info is None or (not info.visible and not mt5.symbol_select(base_symbol, True)):
        all_syms = mt5.symbols_get()
        candidates = [s.name for s in all_syms if s.name.upper().startswith(base_symbol.upper())]
        if not candidates:
            raise RuntimeError(f"Cannot find any symbol starting with '{base_symbol}'. Add it to Market Watch.")
        symbol = None
        for name in candidates:
            if mt5.symbol_select(name, True):
                symbol = name; break
        if symbol is None:
            raise RuntimeError(f"Found candidates {candidates} but failed to select any.")
    else:
        symbol = base_symbol
        mt5.symbol_select(symbol, True)

    sym = mt5.symbol_info(symbol)
    point, digits = sym.point, sym.digits
    print(f"[info] Using symbol: {symbol} (digits={digits}, point={point})")

    # ---- Convert history strings to timezone-aware datetimes ----
    start_dt = to_utc_dt(HISTORY_START)
    end_dt   = to_utc_dt(HISTORY_END)

    # ---- Fetch data (now using datetime + fallback) ----
    l1 = fetch_mt5_ohlc(symbol, TF_LOGIC_1, start_dt, end_dt)
    l2 = fetch_mt5_ohlc(symbol, TF_LOGIC_2, start_dt, end_dt)
    l3 = fetch_mt5_ohlc(symbol, TF_LOGIC_3, start_dt, end_dt)

    # RSI / Trailing TF
    rsi_df   = fetch_mt5_ohlc(symbol, RSI_EXIT_TF, start_dt, end_dt)
    rsi_vals = rsi_wilder(rsi_df['close'], period=RSI_PERIOD)
    trail_df = fetch_mt5_ohlc(symbol, TRAIL_TF, start_dt, end_dt)

    print(f"[info] Loaded bars: L1={len(l1)} L2={len(l2)} L3={len(l3)} RSI({RSI_EXIT_TF})={len(rsi_df)} TRAIL({TRAIL_TF})={len(trail_df)}")

    # ---- Iterate over L1 bars (skip warmup)
    trades: List[Trade] = []
    pos: Optional[Position] = None
    ticket_seq = 1
    equity = 0.0
    curve = []

    warmup = max(ATR_PERIOD * 3, 2*ADX_PERIOD + 5, L1_EMA_SLOW + 5, STOCH_K_PERIOD + STOCH_D_PERIOD + 5)
    l1_index = l1.index[max(1, warmup):]

    def bar_hit_exit(side: str, bar: pd.Series, sl: float, tp: float) -> Optional[str]:
        """Return 'SL' or 'TP' if touched in this bar; uses priority setting when both."""
        lo, hi = float(bar['low']), float(bar['high'])
        if side == "long":
            sl_hit = lo <= sl if sl > 0 else False
            tp_hit = hi >= tp if tp > 0 else False
        else:
            sl_hit = hi >= sl if sl > 0 else False
            tp_hit = lo <= tp if tp > 0 else False
        if sl_hit and tp_hit:
            return "SL" if EXIT_PRIORITY_SL_FIRST else "TP"
        if sl_hit: return "SL"
        if tp_hit: return "TP"
        return None

    for ts in l1_index:
        # build signal on this closed L1 bar
        sig_side, _, is_range, sl_raw, tp_raw, _ = compute_signal_on_bar(ts, l1, l2, l3)

        # Inversion layer (same as live)
        if INVERT:
            sig_side, sl_raw, tp_raw = invert_signal(sig_side, sl_raw, tp_raw)

        # ----- manage current position exits BEFORE any reverse/open, using the RSI/trailing bars <= ts
        if pos is not None:
            # RSI exit check at the latest RSI bar <= ts
            if SL_METHOD.upper() in {"RSI_EXIT", "HYBRID_ATR_RSI"}:
                rsi_series = rsi_vals
                rsi_bar_time = last_bar_before_or_equal(rsi_series.to_frame(), ts)
                if rsi_bar_time is not None:
                    r = float(rsi_series.loc[rsi_bar_time])
                    if (pos.side == "long" and r > RSI_OVERBOUGHT) or (pos.side == "short" and r < RSI_OVERSOLD):
                        px = float(rsi_df.loc[rsi_bar_time, 'close'])
                        trades.append(Trade(pos.side, pos.entry_time, pos.entry_price, pos.sl, pos.tp,
                                            rsi_bar_time, px, "RSI", rr_at_entry=_rr_at_entry(pos)))
                        equity += (px - pos.entry_price) if pos.side == "long" else (pos.entry_price - px)
                        pos = None

            # ATR trailing update at latest TRAIL_TF bar <= ts
            if pos is not None and SL_METHOD.upper() in {"ATR_TRAILING", "HYBRID_ATR_RSI"}:
                trail_time = last_bar_before_or_equal(trail_df, ts)
                if trail_time is not None:
                    close_px = float(trail_df.loc[trail_time, 'close'])
                    atr_val  = _atr_last(trail_df.loc[:trail_time], TRAIL_ATR_PERIOD)
                    dist     = atr_val * TRAIL_ATR_MULTIPLIER
                    target_sl = (close_px - dist) if pos.side == "long" else (close_px + dist)
                    # never loosen
                    if TRAIL_ONLY_TIGHTEN:
                        if pos.side == "long" and target_sl > pos.sl and target_sl < close_px:
                            pos.sl = target_sl
                        if pos.side == "short" and target_sl < pos.sl and target_sl > close_px:
                            pos.sl = target_sl

        # ----- reconcile open/close based on signal (no neutral exit, block in range)
        current_side = pos.side if pos else "none"
        opposite = (current_side in {"long","short"} and sig_side in {"long","short"} and sig_side != current_side)

        if opposite and pos is not None and (not is_range):
            # Close at this bar's close (ts)
            exit_px = float(l1.loc[ts, 'close'])
            trades.append(Trade(pos.side, pos.entry_time, pos.entry_price, pos.sl, pos.tp,
                                ts, exit_px, "Reverse", rr_at_entry=_rr_at_entry(pos)))
            equity += (exit_px - pos.entry_price) if pos.side == "long" else (pos.entry_price - exit_px)
            pos = None
            # Open new if valid SL
            if sig_side in {"long","short"} and sl_raw != 0.0:
                entry_px = float(l1.loc[ts, 'close'])
                pos = Position(sig_side, ts, entry_px, sl_raw, (tp_raw or 0.0), ticket_seq); ticket_seq += 1

        elif sig_side in {"long","short"} and current_side == "none" and (not is_range) and sl_raw != 0.0:
            entry_px = float(l1.loc[ts, 'close'])
            pos = Position(sig_side, ts, entry_px, sl_raw, (tp_raw or 0.0), ticket_seq); ticket_seq += 1

        # ----- SL/TP evaluation on previous bar for the position that existed during that bar
        if 'prev_ts' not in locals(): prev_ts = None
        if 'pos_prev_for_bar' not in locals(): pos_prev_for_bar = None

        if prev_ts is not None and pos_prev_for_bar is not None:
            bar = l1.loc[prev_ts]
            hit = bar_hit_exit(pos_prev_for_bar.side, bar, pos_prev_for_bar.sl, pos_prev_for_bar.tp)
            if hit is not None:
                exit_px = pos_prev_for_bar.sl if hit == "SL" else pos_prev_for_bar.tp
                trades.append(Trade(pos_prev_for_bar.side, pos_prev_for_bar.entry_time, pos_prev_for_bar.entry_price,
                                    pos_prev_for_bar.sl, pos_prev_for_bar.tp, prev_ts, exit_px, hit,
                                    rr_at_entry=_rr_at_entry(pos_prev_for_bar)))
                equity += (exit_px - pos_prev_for_bar.entry_price) if pos_prev_for_bar.side == "long" \
                          else (pos_prev_for_bar.entry_price - exit_px)
                if pos is not None and pos.entry_time == pos_prev_for_bar.entry_time and pos.side == pos_prev_for_bar.side:
                    pos = None

        prev_ts = ts
        pos_prev_for_bar = None if pos is None else Position(pos.side, pos.entry_time, pos.entry_price, pos.sl, pos.tp, pos.ticket)

        # Track equity (mark-to-close)
        curve.append((ts, equity + (float(l1.loc[ts, 'close']) - pos.entry_price if (pos and pos.side=="long") else
                                    (pos.entry_price - float(l1.loc[ts, 'close']) if pos and pos.side=="short" else 0.0))))

    # finalize last buffered bar
    if 'prev_ts' in locals() and 'pos_prev_for_bar' in locals() and pos_prev_for_bar is not None:
        bar = l1.loc[prev_ts]
        def bar_hit_exit_final(side: str, bar: pd.Series, sl: float, tp: float) -> Optional[str]:
            lo, hi = float(bar['low']), float(bar['high'])
            if side == "long":
                sl_hit = lo <= sl if sl > 0 else False
                tp_hit = hi >= tp if tp > 0 else False
            else:
                sl_hit = hi >= sl if sl > 0 else False
                tp_hit = lo <= tp if tp > 0 else False
            if sl_hit and tp_hit:
                return "SL" if EXIT_PRIORITY_SL_FIRST else "TP"
            if sl_hit: return "SL"
            if tp_hit: return "TP"
            return None

        hit = bar_hit_exit_final(pos_prev_for_bar.side, bar, pos_prev_for_bar.sl, pos_prev_for_bar.tp)
        if hit is not None:
            exit_px = pos_prev_for_bar.sl if hit == "SL" else pos_prev_for_bar.tp
            trades.append(Trade(pos_prev_for_bar.side, pos_prev_for_bar.entry_time, pos_prev_for_bar.entry_price,
                                pos_prev_for_bar.sl, pos_prev_for_bar.tp, prev_ts, exit_px, hit,
                                rr_at_entry=_rr_at_entry(pos_prev_for_bar)))
            equity += (exit_px - pos_prev_for_bar.entry_price) if pos_prev_for_bar.side == "long" \
                      else (pos_prev_for_bar.entry_price - exit_px)
            if pos is not None and pos.entry_time == pos_prev_for_bar.entry_time and pos.side == pos_prev_for_bar.side:
                pos = None

    mt5.shutdown()

    # ---- Summaries
    trades_df = pd.DataFrame([{
        "side": t.side,
        "entry_time": t.entry_time,
        "entry_price": round(t.entry_price, digits),
        "sl_init": round(t.sl_init, digits),
        "tp_init": round(t.tp_init, digits),
        "exit_time": t.exit_time,
        "exit_price": round(t.exit_price, digits),
        "exit_reason": t.exit_reason,
        "pnl_points": (t.exit_price - t.entry_price) if t.side=="long" else (t.entry_price - t.exit_price),
        "rr_at_entry_points": t.rr_at_entry
    } for t in trades])

    if not trades_df.empty:
        trades_df["win"] = trades_df["pnl_points"] > 0
        total_trades = len(trades_df)
        win_rate = trades_df["win"].mean() * 100.0
        avg_pnl = trades_df["pnl_points"].mean()
        total_pnl = trades_df["pnl_points"].sum()
        avg_rr = (trades_df["pnl_points"] / trades_df["rr_at_entry_points"]).replace([np.inf,-np.inf], np.nan).dropna().mean()

        curve_df = pd.DataFrame(curve, columns=["time","equity"]).set_index("time")
        dd = _max_drawdown(curve_df["equity"])
        sharpe = _sharpe(curve_df["equity"].diff().fillna(0))

        print("\n=== Backtest Summary ===")
        print(f"Symbol: {symbol} | Trigger TF: {TF_LOGIC_1} | Period: {HISTORY_START} → {HISTORY_END}")
        print(f"Trades: {total_trades} | Win rate: {win_rate:.1f}%")
        print(f"Total PnL (points): {total_pnl:.1f} | Avg PnL/trade: {avg_pnl:.3f}")
        print(f"Avg realized RR (approx): {avg_rr:.3f}")
        print(f"Max Drawdown (points): {dd:.1f} | Sharpe (bar-scale): {sharpe:.2f}")

        out_trades = f"backtest_trades_{symbol}_{TF_LOGIC_1}.csv"
        out_equity = f"equity_{symbol}_{TF_LOGIC_1}.csv"
        trades_df.to_csv(out_trades, index=False)
        curve_df.to_csv(out_equity)
        print(f"\nSaved: {out_trades}\nSaved: {out_equity}")

        print("\nLast 10 trades:")
        print(trades_df.tail(10).to_string(index=False))
    else:
        print("No trades generated in the selected window/parameters.")

def _rr_at_entry(p: Position) -> float:
    if p.side == "long":
        return abs(p.entry_price - p.sl)
    return abs(p.sl - p.entry_price)

def _max_drawdown(series: pd.Series) -> float:
    if series.empty: return 0.0
    cummax = series.cummax()
    dd = (series - cummax)
    return float(dd.min())

def _sharpe(returns: pd.Series) -> float:
    if returns.std(ddof=0) == 0 or returns.empty: return 0.0
    return float((returns.mean() / returns.std(ddof=0)) * math.sqrt(252))

if __name__ == "__main__":
    run_backtest()
