#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
justchart.py — Strategy Signal Generator

Generates a signal JSON based on a multi-logic strategy.

- Logic 1 (Trade): EMA(9) vs EMA(18) on TF_LOGIC_1
- Logic 2 (Filter): Smoothed Heiken Ashi (10, 10) on TF_LOGIC_2
- Logic 3 (Range): A choice of two methods on TF_LOGIC_2:
    - "HA_BODY": Heiken Ashi body size is below a threshold.
    - "EMA_CHANNEL": EMA(50, close) is inside the channel of EMA(34, high) and EMA(34, low).

SL:
- Volatility-based: SL = Last_Close(TF1) +/- (ATR(14, TF1) * ATR_MULTIPLIER)
"""

import os, json, warnings, numpy as np, pandas as pd
from datetime import datetime, timezone
import MetaTrader5 as mt5
import sys 

# =========
# Config
# =========
SYMBOL = "XAUUSD"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_SIGNAL_JSON = os.path.join(BASE_DIR, "XAUUSD_signal.json")

# --- Timeframe Config ---
TF_LOGIC_1 = "15m"  # Trading Timeframe
TF_LOGIC_2 = "1h"  # Filter Timeframe
# Supported: "1m", "5m", "15m", "1h", "2h", "4h", "1d"

# --- Logic 1 (Trade TF) Params ---
L1_EMA_FAST = 9
L1_EMA_SLOW = 18

# --- Logic 2 (Filter TF) Params ---
L2_HA_LEN1 = 10
L2_HA_LEN2 = 10

# --- Logic 3 (Range Filter) Params ---

# --- CHOOSE YOUR RANGE METHOD ---
# Options: "HA_BODY" or "EMA_CHANNEL"
RANGE_FILTER_METHOD = "HA_BODY" # <--- YOUR SWITCH

# Params for "HA_BODY" method
HA_BODY_THRESHOLD = 0.5  # <--- SET TO 0.5 AS REQUESTED

# Params for "EMA_CHANNEL" method
L2_EMA_HIGH_PERIOD = 34
L2_EMA_LOW_PERIOD = 34
L2_EMA_CLOSE_PERIOD = 50

# --- SL Params (on Logic 1 TF) ---
ATR_PERIOD = 14
ATR_MULTIPLIER = 1.5

# =========
# Heiken Ashi Indicator
# =========
def calculate_smoothed_ha(df, len1=10, len2=10):
    """
    Calculates Smoothed Heiken Ashi candles.
    Returns a DataFrame with HA values and body size.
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
            haopen.iloc[i] = (haopen.iloc[i - 1] + haclose.iloc[i - 1]) / 2

    hahigh = pd.concat([h, haopen, haclose], axis=1).max(axis=1)
    halow = pd.concat([l, haopen, haclose], axis=1).min(axis=1)

    o2 = haopen.ewm(span=len2, adjust=False).mean()
    c2 = haclose.ewm(span=len2, adjust=False).mean()
    h2 = hahigh.ewm(span=len2, adjust=False).mean()
    l2 = halow.ewm(span=len2, adjust=False).mean()

    color = np.where(o2 > c2, 'red', 'lime')
    body_size = (o2 - c2).abs()

    return pd.DataFrame({
        'ha_open': o2,
        'ha_high': h2,
        'ha_low': l2,
        'ha_close': c2,
        'color': color,
        'ha_body_size': body_size
    })


# =========
# MT5 Data Fetching
# =========
def fetch_mt5_data(symbol: str, interval: str, bars_needed: int) -> pd.DataFrame:
    """
    Fetches OHLC data from MT5 and returns a DataFrame.
    """
    tf_map = {
        "1m": mt5.TIMEFRAME_M1, "M1": mt5.TIMEFRAME_M1,
        "5m": mt5.TIMEFRAME_M5, "M5": mt5.TIMEFRAME_M5,
        "15m": mt5.TIMEFRAME_M15, "M15": mt5.TIMEFRAME_M15,
        "1h":  mt5.TIMEFRAME_H1, "H1": mt5.TIMEFRAME_H1,
        "2h":  mt5.TIMEFRAME_H2, "H2": mt5.TIMEFRAME_H2,
        "4h":  mt5.TIMEFRAME_H4, "H4": mt5.TIMEFRAME_H4,
        "1d":  mt5.TIMEFRAME_D1, "D1": mt5.TIMEFRAME_D1,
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
    df = df.iloc[:-1]  # Drop forming bar
    df = df.rename(columns=str.lower)
    df = df[['open', 'high', 'low', 'close']]
    return df


# =========
# ATR Calculation
# =========
def calculate_atr(df: pd.DataFrame, period: int = 14) -> float:
    """
    Calculates the Average True Range (ATR).
    """
    if df.empty:
        return 0.0

    high_low = df['high'] - df['low']
    high_close = (df['high'] - df['close'].shift(1)).abs()
    low_close = (df['low'] - df['close'].shift(1)).abs()

    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = tr.ewm(span=period, adjust=False).mean()
    return float(atr.iloc[-1])


# =========
# Main Logic
# =========
def main():
    warnings.filterwarnings("ignore")

    if not mt5.initialize():
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: MT5 initialize() failed: {mt5.last_error()}")
        sys.exit(1)

    # 1. Resolve Symbol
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
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: mt5.symbol_select failed for {TRADE_SYMBOL}")
        mt5.shutdown()
        sys.exit(1)

    # 2. Fetch Data
    try:
        df_logic_2 = fetch_mt5_data(TRADE_SYMBOL, TF_LOGIC_2, bars_needed=200) # Filter TF
        df_logic_1 = fetch_mt5_data(TRADE_SYMBOL, TF_LOGIC_1, bars_needed=200) # Trade TF
    except Exception as e:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Failed to fetch data. {e}")
        mt5.shutdown()
        sys.exit(1)

    if df_logic_2.empty or df_logic_1.empty or len(df_logic_1) < ATR_PERIOD:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: DataFrames empty or too short.")
        mt5.shutdown()
        sys.exit(1)

    # 3. Logic 2 (Direction Filter) & Logic 3 (Range Filter)
    
    # --- Logic 2: HA Direction (Always needed) ---
    l2_ha = calculate_smoothed_ha(df_logic_2, len1=L2_HA_LEN1, len2=L2_HA_LEN2)
    l2_last_bar = l2_ha.iloc[-1]
    l2_filter_side = "long" if l2_last_bar['color'] == 'lime' else "short"

    # --- Logic 3: Range Filter (Based on choice) ---
    is_range_zone = False
    debug_range_reason = ""

    if RANGE_FILTER_METHOD == "HA_BODY":
        l2_last_body_size = l2_last_bar['ha_body_size']
        is_range_zone = bool(l2_last_body_size < HA_BODY_THRESHOLD)
        debug_range_reason = f"{TF_LOGIC_2}_HA_Body={l2_last_body_size:.2f} (Threshold={HA_BODY_THRESHOLD})"
    
    elif RANGE_FILTER_METHOD == "EMA_CHANNEL":
        # Calculate the 3 EMAs on Logic 2 Timeframe
        ema1_high = df_logic_2['high'].ewm(span=L2_EMA_HIGH_PERIOD, adjust=False).mean()
        ema2_low = df_logic_2['low'].ewm(span=L2_EMA_LOW_PERIOD, adjust=False).mean()
        ema3_close = df_logic_2['close'].ewm(span=L2_EMA_CLOSE_PERIOD, adjust=False).mean()
        
        # Get the most recent (last closed) value
        last_ema1 = ema1_high.iloc[-1]
        last_ema2 = ema2_low.iloc[-1]
        last_ema3 = ema3_close.iloc[-1]
        
        # Check if ema3 is inside the channel (ema1 > ema3 > ema2)
        is_range_zone = bool(last_ema3 < last_ema1 and last_ema3 > last_ema2)
        debug_range_reason = f"{TF_LOGIC_2}_EMA_Channel(H:{last_ema1:.2f} > C:{last_ema3:.2f} > L:{last_ema2:.2f})"
        
    else:
        is_range_zone = False # Fail-safe
        debug_range_reason = f"Invalid Range Method: {RANGE_FILTER_METHOD}"


    # 4. Logic 1: Trade TF (EMA)
    df_logic_1['ema_fast'] = df_logic_1['close'].ewm(span=L1_EMA_FAST, adjust=False).mean()
    df_logic_1['ema_slow'] = df_logic_1['close'].ewm(span=L1_EMA_SLOW, adjust=False).mean()

    l1_last_ema_fast = df_logic_1.iloc[-1]['ema_fast']
    l1_last_ema_slow = df_logic_1.iloc[-1]['ema_slow']
    l1_state = "long" if l1_last_ema_fast > l1_last_ema_slow else "short"

    # 5. Combine Logic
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

    # 6. Save JSON
    payload = {
        "symbol": SYMBOL,
        "interval": TF_LOGIC_1, # Pass the trade timeframe to autotrade.py
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "side": signal_side,
        "sl": round(signal_sl, 3), # <--- ROUNDED SL AS REQUESTED
        "tp": 0.0,
        "reason": f"{TF_LOGIC_2}_Filter={l2_filter_side}, {TF_LOGIC_1}_State={l1_state}",
        "is_range_zone": is_range_zone,
        "debug": f"RangeCheck: {debug_range_reason}, {TF_LOGIC_1}_SL_Offset={atr_offset:.2f}"
    }

    try:
        with open(OUT_SIGNAL_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Signal generated.")
        print(json.dumps(payload, indent=2))
    except Exception as e:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Failed to write JSON. {e}")
        mt5.shutdown()
        sys.exit(1)

    mt5.shutdown()
    sys.exit(0)


if __name__ == "__main__":
    main()