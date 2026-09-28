#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import time
import json
from datetime import datetime, timezone
import pandas as pd
import numpy as np
import MetaTrader5 as mt5

from mt5_setup import connect_mt5

# ==========================================
# 1. CONFIGURATION
# ==========================================

SYMBOL = "XAUUSD"
MAGIC_NUMBER = 1002

# Multi-Timeframe Control (Toggle True/False to enable/disable)
TIMEFRAMES = {
    "1d":  {"mt5_tf": mt5.TIMEFRAME_D1,  "enabled": True,  "seconds": 86400},
    "4h":  {"mt5_tf": mt5.TIMEFRAME_H4,  "enabled": True,  "seconds": 14400},
    "1h":  {"mt5_tf": mt5.TIMEFRAME_H1,  "enabled": True,  "seconds": 3600},
    "15m": {"mt5_tf": mt5.TIMEFRAME_M15, "enabled": True,  "seconds": 900},
    "5m":  {"mt5_tf": mt5.TIMEFRAME_M5,  "enabled": True,  "seconds": 300},
    "1m":  {"mt5_tf": mt5.TIMEFRAME_M1,  "enabled": False, "seconds": 60},
}

# Indicator Parameters (Main Trend Trigger)
AKF_ADAPT_LEN = 20
AKF_VOL_TYPE = 'ATR'
AKF_K_R = 1.0
AKF_K_Q = 0.1
SMA_PERIOD = 15

# --- Range Detection Kalman Params ---
RANGE_AKF_K_R = 1.0          
RANGE_AKF_K_Q = 0.1          
RANGE_SLOPE_THRESHOLD = 0.8  # <--- Change this based on your terminal slope prints!

# Risk & Order Management
RISK_PERCENT_PER_POS = 0.5   
SL_ATR_MULTIPLIER = 1.4      
TP_ATR_MULTIPLIER = 1.8      
TWIN_POSITIONS_ENABLED = True 

# Trailing Stop Management
TRAIL_SL_DISTANCE_ATR = 1.4
MIN_TRAIL_BUMP_POINTS = 10   

# File Paths
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE_DIR, f"{SYMBOL}_active_trades.json")
REPORT_FILE = os.path.join(BASE_DIR, f"{SYMBOL}_trade_journal.csv")

# ==========================================
# 2. UTILITY & REPORTING FUNCTIONS
# ==========================================

def now_utc():
    return datetime.now(timezone.utc).isoformat()

def load_state() -> dict:
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, 'r') as f:
                return json.load(f)
        except:
            pass
    return {"open_trades": {}}

def save_state(state: dict):
    with open(STATE_FILE, 'w') as f:
        json.dump(state, f, indent=4)

def record_open_trade(ticket, side, tf_label, sl, tp):
    state = load_state()
    state["open_trades"][str(ticket)] = {
        "ticket": ticket,
        "entry_time": now_utc(),
        "side": side,
        "timeframe": tf_label,
        "sl": sl,
        "tp": tp
    }
    save_state(state)

def reconcile_trades():
    state = load_state()
    open_tickets_memory = list(state.get("open_trades", {}).keys())
    
    if not open_tickets_memory:
        return

    active_positions = mt5.positions_get(symbol=SYMBOL)
    active_tickets = [str(p.ticket) for p in active_positions] if active_positions else []
    closed_tickets = [tk for tk in open_tickets_memory if tk not in active_tickets]
    
    if closed_tickets:
        if not os.path.exists(REPORT_FILE):
            with open(REPORT_FILE, 'w') as f:
                f.write("ticket,entry_time,exit_time,side,timeframe,sl,tp,pnl\n")

        for tk in closed_tickets:
            trade_data = state["open_trades"][tk]
            ticket_int = int(tk)
            
            # FIXED: Search MT5 database using position=ticket_int, NOT ticket=ticket_int
            history = mt5.history_deals_get(position=ticket_int)
            net_pnl = 0.0
            if history:
                for deal in history:
                    net_pnl += (deal.profit + deal.swap + deal.commission)
            else:
                print(f"[WARN] No history deals found for position {ticket_int}")
            
            # Format ticket_int as string to stop Excel scientific notation issues
            row = (f"'{ticket_int},{trade_data['entry_time']},{now_utc()},"
                   f"{trade_data['side']},{trade_data['timeframe']},"
                   f"{trade_data['sl']},{trade_data['tp']},{net_pnl:.2f}\n")
            
            with open(REPORT_FILE, 'a') as f:
                f.write(row)
                
            print(f"[{now_utc()}] [REPORT] Trade {tk} closed. PnL: {net_pnl:.2f}. Recorded to CSV.")
            del state["open_trades"][tk]
            
        save_state(state)

# ==========================================
# 3. INDICATOR MATH
# ==========================================

def calculate_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    
    # 1. True Range & ATR
    df['prev_close'] = df['close'].shift(1)
    df['tr'] = np.maximum(
        df['high'] - df['low'],
        np.maximum(abs(df['high'] - df['prev_close']), abs(df['low'] - df['prev_close']))
    )
    df['atr'] = df['tr'].rolling(window=AKF_ADAPT_LEN).mean()

    # Volatility Select
    if AKF_VOL_TYPE == 'ATR':
        df['volatility'] = df['atr']
    else:
        df['volatility'] = df['close'].rolling(window=AKF_ADAPT_LEN).std()

    # 2. Simple Moving Average
    df['sma'] = df['close'].rolling(window=SMA_PERIOD).mean()

    # 3. Dual Adaptive Kalman Filters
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

        # Main Trend Filter
        R_trend = (AKF_K_R * vol)**2
        Q_trend = (AKF_K_Q * vol)**2
        if k_trend_est is None: k_trend_est = close_arr[i]
        
        pred_trend = k_trend_est
        P_pred_trend = P_trend + Q_trend
        K_trend = P_pred_trend / (P_pred_trend + R_trend)
        k_trend_est = pred_trend + K_trend * (close_arr[i] - pred_trend)
        P_trend = (1 - K_trend) * P_pred_trend
        kalman_trend[i] = k_trend_est

        # Range Detection Filter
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
    
    # Calculate Slope and Range Zone Boolean
    df['kalman_slope'] = df['kalman_range'].diff().abs()
    df['is_ranging'] = df['kalman_slope'] < RANGE_SLOPE_THRESHOLD

    return df

# ==========================================
# 4. EXECUTION & LOGIC
# ==========================================

def calc_risk_volume(symbol, side, entry_price, sl_price):
    acc = mt5.account_info()
    info = mt5.symbol_info(symbol)
    if acc is None or info is None:
        return info.volume_min if info else 0.01

    balance = acc.balance
    risk_money = balance * (RISK_PERCENT_PER_POS / 100.0)

    order_type = mt5.ORDER_TYPE_BUY if side == "buy" else mt5.ORDER_TYPE_SELL
    profit_1lot = mt5.order_calc_profit(order_type, symbol, 1.0, entry_price, sl_price)
    
    if profit_1lot is None or profit_1lot == 0:
        return info.volume_min

    loss_1lot = abs(profit_1lot)
    raw_vol = risk_money / loss_1lot
    
    step = info.volume_step
    vol = round(raw_vol / step) * step
    vol = max(info.volume_min, min(vol, info.volume_max))
    
    return float(vol)

def place_order(symbol, side, sl, tp, comment):
    info = mt5.symbol_info(symbol)
    tick = mt5.symbol_info_tick(symbol)
    
    price = tick.ask if side == "buy" else tick.bid
    volume = calc_risk_volume(symbol, side, price, sl)
    
    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": volume,
        "type": mt5.ORDER_TYPE_BUY if side == "buy" else mt5.ORDER_TYPE_SELL,
        "price": price,
        "sl": round(sl, info.digits),
        "tp": round(tp, info.digits),
        "deviation": 20,
        "magic": MAGIC_NUMBER,
        "comment": comment,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    
    res = mt5.order_send(req)
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"[{now_utc()}] [ERROR] Order failed: {res.comment}")
        return None
        
    print(f"[{now_utc()}] [EXEC] Opened {side} ticket={res.order} vol={volume} SL={sl} TP={tp} ({comment})")
    return res.order

def handle_trailing_stops():
    positions = mt5.positions_get(symbol=SYMBOL)
    if not positions:
        return

    tick = mt5.symbol_info_tick(SYMBOL)
    info = mt5.symbol_info(SYMBOL)
    point = info.point

    for pos in positions:
        if pos.magic != MAGIC_NUMBER:
            continue
            
        if "pos2" not in (pos.comment or ""):
            continue

        rates = mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_M15, 0, AKF_ADAPT_LEN + 1)
        if rates is None:
            continue
            
        df = pd.DataFrame(rates)
        df = calculate_indicators(df)
        current_atr = df['atr'].iloc[-1]
        
        sl_dist = current_atr * TRAIL_SL_DISTANCE_ATR
        
        if pos.type == mt5.POSITION_TYPE_BUY:
            target_sl = tick.bid - sl_dist
            if target_sl > (pos.sl + MIN_TRAIL_BUMP_POINTS * point):
                _modify_sl(pos.ticket, target_sl, pos.tp, info.digits)
                
        elif pos.type == mt5.POSITION_TYPE_SELL:
            target_sl = tick.ask + sl_dist
            if pos.sl == 0.0 or target_sl < (pos.sl - MIN_TRAIL_BUMP_POINTS * point):
                _modify_sl(pos.ticket, target_sl, pos.tp, info.digits)

def _modify_sl(ticket, new_sl, current_tp, digits):
    req = {
        "action": mt5.TRADE_ACTION_SLTP,
        "symbol": SYMBOL,
        "position": ticket,
        "sl": round(new_sl, digits),
        "tp": current_tp,
        "magic": MAGIC_NUMBER
    }
    res = mt5.order_send(req)
    if res and res.retcode == mt5.TRADE_RETCODE_DONE:
        print(f"[{now_utc()}] [TRAIL] Adjusted SL for ticket {ticket} to {new_sl:.4f}")

# ==========================================
# 5. MAIN ORCHESTRATOR LOOP
# ==========================================

def main():
    if not connect_mt5(SYMBOL):
        return

    print(f"\n[INFO] Bot Started on {SYMBOL} (v3.1 Bug Fixes Active).")
    print("-" * 50)

    last_candle_times = {tf: 0 for tf in TIMEFRAMES}

    try:
        while True:
            reconcile_trades()
            handle_trailing_stops()
            
            for tf_label, cfg in TIMEFRAMES.items():
                if not cfg['enabled']:
                    continue
                    
                mt_tf = cfg['mt5_tf']
                rates = mt5.copy_rates_from_pos(SYMBOL, mt_tf, 0, 50)
                if rates is None or len(rates) < 2:
                    continue
                    
                closed_time = int(rates[-2]['time'])
                
                if closed_time > last_candle_times[tf_label]:
                    last_candle_times[tf_label] = closed_time
                    
                    df = pd.DataFrame(rates)
                    df = calculate_indicators(df)
                    
                    last = df.iloc[-2]  
                    prev = df.iloc[-3]  
                    
                    if np.isnan(last['kalman']) or np.isnan(last['sma']):
                        continue

                    range_status = "YES" if last['is_ranging'] else "NO"
                    print(f"[{now_utc()}] [CANDLE CLOSE - {tf_label}] Price: {last['close']:.2f} | "
                          f"Kalman: {last['kalman']:.2f} | Slope: {last['kalman_slope']:.4f} | Ranging: {range_status}")

                    tick = mt5.symbol_info_tick(SYMBOL)
                    atr_val = last['atr']
                    
                    # --- SIGNAL EVALUATION ---
                    kalman_green = (last['kalman'] > prev['kalman'])
                    kalman_red   = (last['kalman'] < prev['kalman'])
                    
                    sma_crossed_below = (prev['sma'] > prev['kalman']) and (last['sma'] < last['kalman'])
                    sma_crossed_above = (prev['sma'] < prev['kalman']) and (last['sma'] > last['kalman'])

                    signal = "none"
                    if kalman_red and sma_crossed_below:
                        signal = "sell"
                    elif kalman_green and sma_crossed_above:
                        signal = "buy"

                    # --- RANGE FILTER BLOCKER ---
                    if signal != "none" and last['is_ranging']:
                        print(f"[{now_utc()}] [BLOCKED] {signal.upper()} signal on {tf_label} blocked. Slope {last['kalman_slope']:.4f} < {RANGE_SLOPE_THRESHOLD}.")
                        signal = "none"

                    # --- EXECUTION ---
                    if signal == "buy":
                        print(f"[{now_utc()}] [SIGNAL] Valid BUY on {tf_label}. Kalman: Green. SMA crossed above.")
                        sl_price = tick.ask - (atr_val * SL_ATR_MULTIPLIER)
                        tp_price = tick.ask + (atr_val * TP_ATR_MULTIPLIER)
                        
                        t1 = place_order(SYMBOL, "buy", sl_price, tp_price, f"auto:pos1:{tf_label}")
                        if t1: record_open_trade(t1, "buy", tf_label, sl_price, tp_price)
                        
                        if TWIN_POSITIONS_ENABLED:
                            t2 = place_order(SYMBOL, "buy", sl_price, 0.0, f"auto:pos2:{tf_label}")
                            if t2: record_open_trade(t2, "buy", tf_label, sl_price, 0.0)

                    elif signal == "sell":
                        print(f"[{now_utc()}] [SIGNAL] Valid SELL on {tf_label}. Kalman: Red. SMA crossed below.")
                        sl_price = tick.bid + (atr_val * SL_ATR_MULTIPLIER)
                        tp_price = tick.bid - (atr_val * TP_ATR_MULTIPLIER)
                        
                        t1 = place_order(SYMBOL, "sell", sl_price, tp_price, f"auto:pos1:{tf_label}")
                        if t1: record_open_trade(t1, "sell", tf_label, sl_price, tp_price)
                        
                        if TWIN_POSITIONS_ENABLED:
                            t2 = place_order(SYMBOL, "sell", sl_price, 0.0, f"auto:pos2:{tf_label}")
                            if t2: record_open_trade(t2, "sell", tf_label, sl_price, 0.0)

            time.sleep(1)

    except KeyboardInterrupt:
        print("\n[INFO] User interrupted process. Shutting down MT5 connection...")
    except Exception as e:
        print(f"\n[FATAL] Unexpected Error: {e}")
    finally:
        mt5.shutdown()

if __name__ == "__main__":
    main()