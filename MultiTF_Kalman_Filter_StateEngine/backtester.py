#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import pandas as pd
import numpy as np
from datetime import datetime

# ==========================================
# 1. CONFIGURATION & FILE PATHS
# ==========================================

FILE_PATHS = {
    "1d": r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\1d\XAUUSD_1d.xlsx",
    "4h": r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\4h\XAUUSD_4h.xlsx",
    "1h": r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\1h\XAUUSD_1h.xlsx",
    "15m": r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\15min\XAUUSD_15min.xlsx",
    "5m": r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\5min\XAUUSD_5min.xlsx",
    "1m": r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\1min\XAUUSD_1min.xlsx"
}

# Account & Strategy Params
INITIAL_BALANCE = 10000.0
RISK_PERCENT = 0.5  # 0.5% per position
SL_ATR_MULT = 1.4
TP_ATR_MULT = 1.8
TRAIL_ATR_MULT = 1.4

# Main Trend Kalman Params (Trigger)
AKF_ADAPT_LEN = 20
AKF_K_R = 1.0
AKF_K_Q = 0.1
SMA_PERIOD = 15

# --- NEW: Range Detection Kalman Params ---
RANGE_AKF_K_R = 1.0          # Smoothing for range detection
RANGE_AKF_K_Q = 0.1          # Adaptation speed for range detection
RANGE_SLOPE_THRESHOLD = 0.5  # Minimum points the Kalman must move per candle to be "trending"

# ==========================================
# 2. DATA LOADING & INDICATORS
# ==========================================

def load_data(filepath: str) -> pd.DataFrame:
    df = pd.read_excel(filepath)
    column_map = {
        'Time': 'time', 'time': 'time', '<TIME>': 'time', 'Date': 'time', '<DATE>': 'time',
        'Open': 'open', 'open': 'open', '<OPEN>': 'open',
        'High': 'high', 'high': 'high', '<HIGH>': 'high',
        'Low': 'low',   'low': 'low',   '<LOW>': 'low',
        'Close': 'close', 'close': 'close', '<CLOSE>': 'close'
    }
    df.rename(columns=lambda x: column_map.get(x, x), inplace=True)
    if 'time' in df.columns:
        df['time'] = pd.to_datetime(df['time'])
        df.sort_values('time', inplace=True)
        df.reset_index(drop=True, inplace=True)
    return df

def calculate_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    
    # ATR & SMA
    df['prev_close'] = df['close'].shift(1)
    df['tr'] = np.maximum(
        df['high'] - df['low'],
        np.maximum(abs(df['high'] - df['prev_close']), abs(df['low'] - df['prev_close']))
    )
    df['atr'] = df['tr'].rolling(window=AKF_ADAPT_LEN).mean()
    df['volatility'] = df['atr']
    df['sma'] = df['close'].rolling(window=SMA_PERIOD).mean()

    # --- Setup for Dual Kalman Filters ---
    kalman_trend = np.full(len(df), np.nan)
    kalman_range = np.full(len(df), np.nan)
    
    P_trend = 1.0
    P_range = 1.0
    k_trend_est = None
    k_range_est = None

    close_arr = df['close'].values
    vol_arr = df['volatility'].values
    epsilon = 0.0001

    for i in range(len(df)):
        if np.isnan(vol_arr[i]):
            continue
            
        vol = max(vol_arr[i], epsilon)

        # 1. Main Trend Kalman Calculation
        R_trend = (AKF_K_R * vol)**2
        Q_trend = (AKF_K_Q * vol)**2
        if k_trend_est is None: k_trend_est = close_arr[i]
        
        pred_trend = k_trend_est
        P_pred_trend = P_trend + Q_trend
        K_trend = P_pred_trend / (P_pred_trend + R_trend)
        k_trend_est = pred_trend + K_trend * (close_arr[i] - pred_trend)
        P_trend = (1 - K_trend) * P_pred_trend
        kalman_trend[i] = k_trend_est

        # 2. Range Detection Kalman Calculation
        R_range = (RANGE_AKF_K_R * vol)**2
        Q_range = (RANGE_AKF_K_Q * vol)**2
        if k_range_est is None: k_range_est = close_arr[i]
        
        pred_range = k_range_est
        P_pred_range = P_range + Q_range
        K_range = P_pred_range / (P_pred_range + R_range)
        k_range_est = pred_range + K_range * (close_arr[i] - pred_range)
        P_range = (1 - K_range) * P_pred_range
        kalman_range[i] = k_range_est

    df['kalman'] = kalman_trend
    df['kalman_range'] = kalman_range
    
    # --- Range Math ---
    # Slope is the absolute difference between this candle's range Kalman and the last candle's
    df['kalman_slope'] = df['kalman_range'].diff().abs()
    
    # Flag True if slope is less than the threshold (meaning it is flat/ranging)
    df['is_ranging'] = df['kalman_slope'] < RANGE_SLOPE_THRESHOLD

    return df

# ==========================================
# 3. BACKTEST ENGINE
# ==========================================

def run_backtest(df: pd.DataFrame):
    balance = INITIAL_BALANCE
    open_trades = []
    closed_trades = []
    
    for i in range(2, len(df)):
        curr = df.iloc[i]
        prev = df.iloc[i-1]
        prev2 = df.iloc[i-2]
        
        if pd.isna(prev['kalman']) or pd.isna(prev['sma']) or pd.isna(curr['open']):
            continue

        # -----------------------------------
        # A. MANAGE OPEN TRADES (EXITS)
        # -----------------------------------
        trades_to_remove = []
        for trade in open_trades:
            exit_price = None
            reason = ""
            
            if trade['side'] == 'buy':
                if curr['low'] <= trade['sl']:
                    exit_price = trade['sl']
                    reason = "SL"
                elif trade['tp'] and curr['high'] >= trade['tp']:
                    exit_price = trade['tp']
                    reason = "TP"
                else:
                    if trade['pos_type'] == 'trail':
                        new_sl = curr['close'] - (prev['atr'] * TRAIL_ATR_MULT)
                        if new_sl > trade['sl']:
                            trade['sl'] = new_sl

            elif trade['side'] == 'sell':
                if curr['high'] >= trade['sl']:
                    exit_price = trade['sl']
                    reason = "SL"
                elif trade['tp'] and curr['low'] <= trade['tp']:
                    exit_price = trade['tp']
                    reason = "TP"
                else:
                    if trade['pos_type'] == 'trail':
                        new_sl = curr['close'] + (prev['atr'] * TRAIL_ATR_MULT)
                        if new_sl < trade['sl']:
                            trade['sl'] = new_sl

            if exit_price is not None:
                profit_per_unit = (exit_price - trade['entry_price']) if trade['side'] == 'buy' else (trade['entry_price'] - exit_price)
                pnl = trade['volume'] * profit_per_unit
                balance += pnl
                
                closed_trades.append({
                    'side': trade['side'],
                    'pos_type': trade['pos_type'],
                    'pnl': pnl,
                    'reason': reason
                })
                trades_to_remove.append(trade)
                
        for t in trades_to_remove:
            open_trades.remove(t)

        # -----------------------------------
        # B. SIGNAL EVALUATION (ENTRIES)
        # -----------------------------------
        
        # Check if the previous closed candle flagged a range zone
        in_range_zone = prev['is_ranging']

        kalman_green = (prev['kalman'] > prev2['kalman'])
        kalman_red   = (prev['kalman'] < prev2['kalman'])
        
        sma_crossed_below = (prev2['sma'] > prev2['kalman']) and (prev['sma'] < prev['kalman'])
        sma_crossed_above = (prev2['sma'] < prev2['kalman']) and (prev['sma'] > prev['kalman'])

        signal = "none"
        
        # ONLY process signals if we are NOT in a range zone
        if not in_range_zone:
            if kalman_red and sma_crossed_below:
                signal = "sell"
            elif kalman_green and sma_crossed_above:
                signal = "buy"

        # Execute Entries
        if signal != "none" and len(open_trades) == 0:
            entry_price = curr['open']
            atr_val = prev['atr']
            
            risk_money = balance * (RISK_PERCENT / 100.0)
            sl_distance = atr_val * SL_ATR_MULT
            volume = risk_money / sl_distance if sl_distance > 0 else 0
            
            if signal == "buy":
                sl_price = entry_price - sl_distance
                tp_price = entry_price + (atr_val * TP_ATR_MULT)
                open_trades.append({'side': 'buy', 'entry_price': entry_price, 'sl': sl_price, 'tp': tp_price, 'pos_type': 'fixed', 'volume': volume})
                open_trades.append({'side': 'buy', 'entry_price': entry_price, 'sl': sl_price, 'tp': None, 'pos_type': 'trail', 'volume': volume})
                
            elif signal == "sell":
                sl_price = entry_price + sl_distance
                tp_price = entry_price - (atr_val * TP_ATR_MULT)
                open_trades.append({'side': 'sell', 'entry_price': entry_price, 'sl': sl_price, 'tp': tp_price, 'pos_type': 'fixed', 'volume': volume})
                open_trades.append({'side': 'sell', 'entry_price': entry_price, 'sl': sl_price, 'tp': None, 'pos_type': 'trail', 'volume': volume})

    return closed_trades, balance

# ==========================================
# 4. METRICS & EXECUTION
# ==========================================

def calculate_metrics(closed_trades, final_balance, start_time, end_time):
    total_profit = final_balance - INITIAL_BALANCE
    total_profit_pct = (total_profit / INITIAL_BALANCE) * 100
    
    days_tested = (end_time - start_time).days
    if days_tested == 0: days_tested = 1 
    
    wins = [t['pnl'] for t in closed_trades if t['pnl'] > 0]
    losses = [abs(t['pnl']) for t in closed_trades if t['pnl'] <= 0]
    
    win_rate = (len(wins) / len(closed_trades)) * 100 if closed_trades else 0.0
    
    avg_win = np.mean(wins) if wins else 0.0
    avg_loss = np.mean(losses) if losses else 0.0
    
    reward_risk = (avg_win / avg_loss) if avg_loss > 0 else 0.0
    
    return {
        "Total Profit ($)": f"${total_profit:.2f}",
        "Total Profit (%)": f"{total_profit_pct:.2f}%",
        "Win Rate (%)": f"{win_rate:.2f}%",
        "Days Tested": days_tested,
        "Total Trades": len(closed_trades),
        "Avg Reward/Risk": f"{reward_risk:.2f}"
    }

def main():
    print("Starting Multi-Timeframe Backtest Engine (v3.0 - Range Filtering)...")
    print("-" * 50)
    
    for tf, path in FILE_PATHS.items():
        if not os.path.exists(path):
            print(f"[SKIP] {tf} - File not found at: {path}")
            continue
            
        print(f"Processing Timeframe: {tf}...")
        try:
            df = load_data(path)
            df = calculate_indicators(df)
            
            start_time = df['time'].iloc[0]
            end_time = df['time'].iloc[-1]
            closed_trades, final_balance = run_backtest(df)
            
            metrics = calculate_metrics(closed_trades, final_balance, start_time, end_time)
            
            print(f"\n--- Results for {tf.upper()} ---")
            for k, v in metrics.items():
                print(f"  {k}: {v}")
            print("-" * 50)
            
        except Exception as e:
            print(f"[ERROR] Failed processing {tf}: {e}")

if __name__ == "__main__":
    main()