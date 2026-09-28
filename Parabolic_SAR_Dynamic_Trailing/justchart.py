#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
justchart.py — Strategy Signal Generator + Chart Snapshots (PSAR stop-and-reverse)

Outputs (in BASE_DIR):
  - {SYMBOL}_signal.json
  - {SYMBOL}_psar.png      (Close + PSAR dots on TF_LOGIC_1)
  - (optional) {SYMBOL}_heiken.png / {SYMBOL}_emas.png if you re-enable those toggles

Strategy:
- Primary signal: Parabolic SAR on TF_LOGIC_1 (stop-and-reverse).
  * If the last CLOSED bar's close crossed ABOVE its PSAR -> side = long
  * If it crossed BELOW -> side = short
  * Else side = neutral (no change)

Stop-Loss:
- Default: "PSAR" => SL = previous bar's PSAR (for the new direction)
- Optional: ATR-based ("ATR_STATIC" or "ATR_TRAILING") if you prefer

Notes:
- Uses forming-bar guard (works only with closed bars)
- Headless plotting enabled (matplotlib Agg)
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

# ---- indicators
import pandas_ta as ta

# =================
# Config
# =================
SYMBOL = "XAUUSD"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_SIGNAL_JSON = os.path.join(BASE_DIR, f"{SYMBOL}_signal.json")

# Charts
OUT_PSAR_PNG = os.path.join(BASE_DIR, f"{SYMBOL}_psar.png")
SAVE_PSAR_CHART = True
IMAGE_DPI = 170

# --- Timeframe Config ---
TF_LOGIC_1 = "1m"    # Trading TF for PSAR (you can set "1m", "5m", "15m", etc.)
# Supported: "1m","5m","15m","1h","2h","4h","1d"

# --- PSAR Params ---
PSAR_AF_START = 0.02
PSAR_AF_INC   = 0.02
PSAR_AF_MAX   = 0.20

# --- SL Method ---
# "PSAR"          -> SL = previous bar's PSAR (directional)
# "ATR_STATIC"    -> SL = last_close ± ATR*MULT at entry (fixed)
# "ATR_TRAILING"  -> initial as above; orchestrator may trail using 'trail' block
SL_METHOD = "ATR_TRAILING"

# ATR config (used only if SL_METHOD starts with "ATR")
ATR_PERIOD      = 14
ATR_MULTIPLIER  = 1

# Trailing config hint for orchestrator
TRAIL_TF              = TF_LOGIC_1
TRAIL_ATR_PERIOD      = ATR_PERIOD
TRAIL_ATR_MULTIPLIER  = ATR_MULTIPLIER
TRAIL_ONLY_TIGHTEN    = True

# --- Bars to fetch/plot ---
BARS_N = 600           # fetched bars (trade TF)
CHART_BARS = 300       # plotted bars

# =================
# Utilities
# =================
def tf_to_mt5(interval: str):
    s = (interval or "").strip().lower()
    return {
        "1m": mt5.TIMEFRAME_M1, "m1": mt5.TIMEFRAME_M1,
        "5m": mt5.TIMEFRAME_M5, "m5": mt5.TIMEFRAME_M5,
        "15m": mt5.TIMEFRAME_M15, "m15": mt5.TIMEFRAME_M15,
        "1h": mt5.TIMEFRAME_H1, "h1": mt5.TIMEFRAME_H1,
        "2h": mt5.TIMEFRAME_H2, "h2": mt5.TIMEFRAME_H2,
        "4h": mt5.TIMEFRAME_H4, "h4": mt5.TIMEFRAME_H4,
        "1d": mt5.TIMEFRAME_D1, "d1": mt5.TIMEFRAME_D1,
    }.get(s, None)

def now_utc():
    return datetime.now(timezone.utc).isoformat()

# =================
# MT5 Data
# =================
def fetch_mt5_data(symbol: str, interval: str, bars_needed: int) -> pd.DataFrame:
    tf_const = tf_to_mt5(interval)
    if not tf_const:
        raise ValueError(f"Invalid interval: {interval}")

    rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, bars_needed)
    if rates is None or len(rates) == 0:
        raise RuntimeError(f"No data retrieved from MT5 for {symbol} {interval}.")

    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.set_index("time").sort_index()

    # drop forming bar
    if len(df) > 0:
        df = df.iloc[:-1]

    df = df.rename(columns=str.lower)
    return df[['open','high','low','close']]

# =================
# Indicators
# =================
def calculate_psar(df: pd.DataFrame,
                   af_start=0.02, af_inc=0.02, af_max=0.2) -> pd.Series:
    """
    Returns a Series 'psar' aligned with df.index using pandas_ta.
    pandas_ta expects columns: high, low, close
    """
    psar_df = ta.psar(high=df['high'], low=df['low'], close=df['close'],
                      af=af_start, af_max=af_max, offset=0, append=False,
                      acceleration=af_start, maximum=af_max, increment=af_inc)
    # pandas_ta.psar returns DataFrame with columns like PSARl_0.02_0.2, PSARs_0.02_0.2, PSARaf_..., PSARr_...
    # Combine long/short into one PSAR line (the active one is non-NaN)
    if isinstance(psar_df, pd.DataFrame):
        # try to auto-detect columns
        cols = list(psar_df.columns)
        psarl = next((c for c in cols if c.lower().startswith('psarl')), None)
        psars = next((c for c in cols if c.lower().startswith('psars')), None)
        if psarl and psars:
            return psar_df[psarl].fillna(psar_df[psars]).rename("psar")
        # fallback: single column?
        one = next((c for c in cols if c.lower().startswith('psar')), None)
        if one:
            return psar_df[one].rename("psar")
        raise ValueError(f"Unexpected PSAR columns from pandas_ta: {cols}")
    else:
        # Sometimes pandas_ta returns a Series
        return psar_df.rename("psar")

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

def save_psar_chart(symbol: str, tf: str, df: pd.DataFrame, psar: pd.Series, out_path: str):
    if df.empty or psar.empty:
        return
    dfx  = df.tail(CHART_BARS).copy()
    psar = psar.reindex(dfx.index)

    fig, ax = plt.subplots(figsize=(12, 6), dpi=IMAGE_DPI)
    ax.plot(dfx.index, dfx['close'], linewidth=1.2, label="Close", zorder=1)

    # PSAR dots
    ax.scatter(dfx.index, psar, s=8, marker='o', alpha=0.9, label="PSAR", zorder=2)

    ax.legend(loc="upper left", fontsize=9)
    ax.set_ylabel("Price")
    _format_time_axis(ax, f"{symbol} — Close + PSAR [{tf}]")
    plt.tight_layout()
    plt.savefig(out_path, bbox_inches="tight")
    plt.close(fig)

# =================
# Main
# =================
def main():
    warnings.filterwarnings("ignore")

    if not mt5.initialize():
        print(f"[{now_utc()}] justchart: MT5 initialize() failed: {mt5.last_error()}")
        sys.exit(1)

    # Resolve broker symbol name (suffixes)
    sym_info = mt5.symbol_info(SYMBOL)
    if sym_info is None:
        all_symbols = mt5.symbols_get()
        broker_symbol = next((s.name for s in (all_symbols or []) if s.name.upper().startswith(SYMBOL.upper())), None)
        if not broker_symbol:
            print(f"[{now_utc()}] justchart: Cannot find symbol {SYMBOL}")
            mt5.shutdown(); sys.exit(1)
        TRADE_SYMBOL = broker_symbol
    else:
        TRADE_SYMBOL = SYMBOL

    if not mt5.symbol_select(TRADE_SYMBOL, True):
        print(f"[{now_utc()}] justchart: mt5.symbol_select failed for {TRADE_SYMBOL}")
        mt5.shutdown(); sys.exit(1)

    # Fetch trade TF data
    try:
        df = fetch_mt5_data(TRADE_SYMBOL, TF_LOGIC_1, bars_needed=BARS_N)
    except Exception as e:
        print(f"[{now_utc()}] justchart: Failed to fetch data. {e}")
        mt5.shutdown(); sys.exit(1)

    if df.empty or len(df) < max(ATR_PERIOD + 3, 10):
        print(f"[{now_utc()}] justchart: DataFrame empty or too short.")
        mt5.shutdown(); sys.exit(1)

    # PSAR
    psar = calculate_psar(df, PSAR_AF_START, PSAR_AF_INC, PSAR_AF_MAX)

    # Determine signal using last TWO closed bars
    # Compare close vs PSAR on previous bar to detect cross
    close_prev2 = df['close'].iloc[-2]    # bar -2 close
    close_prev1 = df['close'].iloc[-1]    # bar -1 close
    psar_prev2  = psar.iloc[-2]
    psar_prev1  = psar.iloc[-1]

    # Cross detection (from bar-2 to bar-1)
    crossed_up   = (close_prev2 <= psar_prev2) and (close_prev1 > psar_prev1)
    crossed_down = (close_prev2 >= psar_prev2) and (close_prev1 < psar_prev1)

    if crossed_up:
        side = "long"
    elif crossed_down:
        side = "short"
    else:
        side = "neutral"

    # SL selection
    sl_method = (SL_METHOD or "PSAR").upper()
    last_close = close_prev1

    if sl_method == "PSAR":
        # Use the previous bar's PSAR as stop
        # For long, PSAR should be below price; for short, above price
        sl = float(psar_prev1) if side in ("long", "short") else 0.0
    else:
        # ATR-based fallback
        atr = calculate_atr(df, period=ATR_PERIOD)
        offset = atr * ATR_MULTIPLIER
        if side == "long":
            sl = last_close - offset
        elif side == "short":
            sl = last_close + offset
        else:
            sl = 0.0

    # Charts
    if SAVE_PSAR_CHART:
        try:
            save_psar_chart(TRADE_SYMBOL, TF_LOGIC_1, df, psar, OUT_PSAR_PNG)
        except Exception as e:
            print(f"[{now_utc()}] WARN: Failed to save PSAR chart: {e}")

    # Payload
    payload = {
        "symbol": SYMBOL,
        "interval": TF_LOGIC_1,
        "generated_at": now_utc(),
        "side": side,
        "sl": round(float(sl or 0.0), 3),
        "sl_initial": round(float(sl or 0.0), 3),
        "sl_method": ("psar" if sl_method == "PSAR" else sl_method.lower()),
        "trail": {
            "enabled": (sl_method == "ATR_TRAILING"),
            "tf": TRAIL_TF,
            "atr_period": TRAIL_ATR_PERIOD,
            "atr_multiplier": TRAIL_ATR_MULTIPLIER,
            "only_tighten": TRAIL_ONLY_TIGHTEN
        },
        "tp": 0.0,  # you can add TP logic if you want RR gating in the orchestrator
        "reason": f"PSAR({PSAR_AF_START},{PSAR_AF_INC},{PSAR_AF_MAX}) cross on {TF_LOGIC_1}",
        "is_range_zone": False,  # SAR is stop-and-reverse; we disable range gating by default
        "debug": f"prev_close2={close_prev2:.3f}, prev_psar2={psar_prev2:.3f}, prev_close1={close_prev1:.3f}, prev_psar1={psar_prev1:.3f}, crossed_up={crossed_up}, crossed_down={crossed_down}, sl_method={sl_method}",
        "artifacts": {
            "psar_png": OUT_PSAR_PNG
        }
    }

    try:
        with open(OUT_SIGNAL_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"[{now_utc()}] justchart: PSAR signal generated.")
        print(json.dumps(payload, indent=2))
    except Exception as e:
        print(f"[{now_utc()}] justchart: Failed to write JSON. {e}")
        mt5.shutdown(); sys.exit(1)

    mt5.shutdown(); sys.exit(0)

if __name__ == "__main__":
    main()
