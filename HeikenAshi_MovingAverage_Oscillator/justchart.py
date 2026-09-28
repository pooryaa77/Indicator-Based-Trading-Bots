#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
justchart.py — MQL5 Strategy Signal Generator (Direction Only)

Generates a signal JSON based on the MQL5 strategy logic:
- Signal: Standard Heiken Ashi direction (Close vs Open) on TF_TRADE.
- Filter: MA Oscillator (SMA(Fast) - SMA(Slow) on Weighted Price) rising on TF_TRADE.
- SL/TP: No longer calculated here. Handled by autotrade.py.
"""

import os, json, warnings, numpy as np, pandas as pd
from datetime import datetime, timezone
import MetaTrader5 as mt5
import sys

# =========
# Config (MQL5 Strategy Based)
# =========
SYMBOL = "XAUUSD"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_SIGNAL_JSON = os.path.join(BASE_DIR, f"{SYMBOL}_signal.json")

# --- Timeframe Config ---
TF_TRADE = "1m" # Timeframe for ALL indicator calculations

# --- MA Oscillator Params (on TF_TRADE) ---
MA_OSC_FAST_PERIOD = 150
MA_OSC_SLOW_PERIOD = 62
# Base Price: Weighted, Smoothing: Simple (SMA)

# =========
# Standard Heiken Ashi Indicator
# =========
def calculate_standard_ha(df):
    """
    Calculates Standard Heiken Ashi candles.
    Returns a DataFrame with HA OHLC values.
    """
    data = df.copy()
    ha_close = (data['open'] + data['high'] + data['low'] + data['close']) / 4.0
    ha_open = pd.Series(index=data.index, dtype='float64')
    # Initial HA Open: Average of the first bar's open and close
    if not data.empty:
        ha_open.iloc[0] = (data['open'].iloc[0] + data['close'].iloc[0]) / 2.0
    # Subsequent HA Open calculations
    for i in range(1, len(data)):
        ha_open.iloc[i] = (ha_open.iloc[i - 1] + ha_close.iloc[i - 1]) / 2.0

    ha_high = pd.concat([data['high'], ha_open, ha_close], axis=1).max(axis=1)
    ha_low = pd.concat([data['low'], ha_open, ha_close], axis=1).min(axis=1)

    return pd.DataFrame({
        'ha_open': ha_open,
        'ha_high': ha_high,
        'ha_low': ha_low,
        'ha_close': ha_close
    })

# =========
# MT5 Data Fetching
# =========
def fetch_mt5_data(symbol: str, interval: str, bars_needed: int) -> pd.DataFrame:
    """
    Fetches OHLC data from MT5 and returns a DataFrame.
    Requests enough bars for the longest MA period.
    """
    tf_map = {
        "1m": mt5.TIMEFRAME_M1, "M1": mt5.TIMEFRAME_M1, "5m": mt5.TIMEFRAME_M5, "M5": mt5.TIMEFRAME_M5,
        "15m": mt5.TIMEFRAME_M15, "M15": mt5.TIMEFRAME_M15, "1h": mt5.TIMEFRAME_H1, "H1": mt5.TIMEFRAME_H1,
        "2h": mt5.TIMEFRAME_H2, "H2": mt5.TIMEFRAME_H2, "4h": mt5.TIMEFRAME_H4, "H4": mt5.TIMEFRAME_H4,
        "1d": mt5.TIMEFRAME_D1, "D1": mt5.TIMEFRAME_D1,
    }
    tf_const = tf_map.get(interval)
    if not tf_const:
        raise ValueError(f"Invalid interval: {interval}")

    # Request enough for the longest MA (150), plus 2 for comparison, plus ~5 buffer
    bars_to_request = MA_OSC_FAST_PERIOD + 2 + 5 # = 157
    rates = mt5.copy_rates_from_pos(symbol, tf_const, 0, bars_to_request)

    if rates is None or len(rates) == 0:
        raise RuntimeError(f"No data retrieved from MT5 for {symbol} {interval}.")

    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.set_index("time").sort_index()

    # Drop forming bar ONLY if we have more than one bar
    if len(df) > 1:
         df = df.iloc[:-1]

    df = df.rename(columns=str.lower)
    df = df[['open', 'high', 'low', 'close']]
    return df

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
            mt5.shutdown(); sys.exit(1)
        TRADE_SYMBOL = broker_symbol
    else:
        TRADE_SYMBOL = SYMBOL

    if not mt5.symbol_select(TRADE_SYMBOL, True):
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: mt5.symbol_select failed for {TRADE_SYMBOL}")
        mt5.shutdown(); sys.exit(1)

    # 2. Fetch Data
    try:
        # Pass a minimal 'bars_needed', the function calculates the actual required amount internally
        df_trade = fetch_mt5_data(TRADE_SYMBOL, TF_TRADE, bars_needed=2)
    except Exception as e:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Failed to fetch data. {e}")
        mt5.shutdown(); sys.exit(1)

    # Check if enough bars were actually retrieved for the longest MA
    if df_trade.empty or len(df_trade) < MA_OSC_FAST_PERIOD + 2:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Trade DataFrame empty or too short ({len(df_trade)} bars) for {MA_OSC_FAST_PERIOD} SMA.")
        mt5.shutdown(); sys.exit(1)

    # 3. Calculate Indicators
    df_trade['weighted_price'] = (df_trade['high'] + df_trade['low'] + 2 * df_trade['close']) / 4.0
    df_trade['ma_fast'] = df_trade['weighted_price'].rolling(window=MA_OSC_FAST_PERIOD).mean()
    df_trade['ma_slow'] = df_trade['weighted_price'].rolling(window=MA_OSC_SLOW_PERIOD).mean()
    df_trade['ma_osc'] = df_trade['ma_fast'] - df_trade['ma_slow']
    ha_df = calculate_standard_ha(df_trade)
    df_trade = pd.concat([df_trade, ha_df], axis=1)

    # Check for NaN values specifically in the required last two rows
    if df_trade['ma_osc'].iloc[-2:].isna().any() or \
       df_trade['ha_open'].iloc[-1:].isna().any() or \
       df_trade['ha_close'].iloc[-1:].isna().any():
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: NaN found in required indicator values on last bars.")
        mt5.shutdown(); sys.exit(1)


    # 4. Determine Signal (PREVIOUS CLOSED BAR [-1])
    ma_osc_prev = df_trade.iloc[-1]['ma_osc']
    ma_osc_prev_prev = df_trade.iloc[-2]['ma_osc'] # Bar before the previous one
    ha_open_prev = df_trade.iloc[-1]['ha_open']
    ha_close_prev = df_trade.iloc[-1]['ha_close']

    is_osc_rising = ma_osc_prev > ma_osc_prev_prev
    ha_direction = "long" if ha_close_prev > ha_open_prev else "short" if ha_close_prev < ha_open_prev else "neutral"

    # 5. Combine Logic
    signal_side = "neutral"
    reason = f"{TF_TRADE}_HA={ha_direction}, {TF_TRADE}_MAOscRising={is_osc_rising}"
    if is_osc_rising:
        if ha_direction == "long": signal_side = "long"
        elif ha_direction == "short": signal_side = "short"

    # 6. Save JSON (Signal Only)
    payload = {
        "symbol": SYMBOL,
        "interval": TF_TRADE,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "side": signal_side,
        "sl": 0.0, # SL price/distance not determined here
        "tp": 0.0, # TP price not determined here
        "reason": reason,
        "is_range_zone": False,
        "debug": f"{TF_TRADE}_MAOsc[-1]={ma_osc_prev:.5f}, MAOsc[-2]={ma_osc_prev_prev:.5f}"
    }

    # 7. Write JSON Output
    try:
        with open(OUT_SIGNAL_JSON, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Signal generated.")
        print(json.dumps(payload, indent=2))
    except Exception as e:
        print(f"[{datetime.now(timezone.utc).isoformat()}] justchart: Failed to write JSON. {e}")
        mt5.shutdown(); sys.exit(1)

    mt5.shutdown()
    sys.exit(0)

if __name__ == "__main__":
    main()