#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
autotrade_backtest.py — Fast Offline Event-Driven Backtester
"""

import os, json
import pandas as pd
from datetime import datetime
from justchart import prepare_data, evaluate_signal

# ========= Config =========
SYMBOL              = "XAUUSD"
EXCEL_PATH          = r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\1min\XAUUSD_1min.xlsx"
POINT               = 0.001

# ---- Lot sizing / Account ----
INITIAL_BALANCE     = 10000.0
RISK_PERCENT        = 0.5       
FALLBACK_VOLUME_LOTS = 0.1      

# ---- Trailing Config ----
USE_TRAILING_INSTEAD_OF_TP = True
TRAIL_ATR_MULTIPLIER       = 1.2   
MIN_SL_BUMP_POINTS         = 10   

FREERISK_ENABLED           = False
FREERISK_PARTIAL_CLOSE_LOT = 0.05
FREERISK_TRAIL_ATR_MULT    = 1.0

# ========= Internal State =========
open_positions = {}
trade_journal = []
ticket_counter = 100000
current_balance = INITIAL_BALANCE

def _normalize_volume(vol: float) -> float:
    return max(0.01, round(vol, 2))

def calc_risk_volume(entry_price: float, sl_price: float) -> float:
    risk_money = current_balance * (RISK_PERCENT / 100.0)
    loss_1lot = abs(entry_price - sl_price) / POINT * 1.0  # Approx tick value
    if loss_1lot <= 0:
        return FALLBACK_VOLUME_LOTS
    return _normalize_volume(risk_money / loss_1lot)

def close_virtual_position(ticket: int, close_price: float, close_time, reason: str):
    global current_balance
    pos = open_positions.pop(ticket)
    
    # Calculate Profit
    if pos["side"] == "long":
        diff_points = (close_price - pos["price_open"]) / POINT
    else:
        diff_points = (pos["price_open"] - close_price) / POINT
        
    net_profit = diff_points * pos["volume"] * 1.0 # 1.0 tick value approximation
    current_balance += net_profit
    
    trade_journal.append({
        "open_time": pos["open_time"],
        "close_time": close_time,
        "ticket": ticket,
        "side": pos["side"],
        "trigger": pos["entry_trigger"],
        "volume": pos["volume"],
        "open_price": pos["price_open"],
        "close_price": close_price,
        "profit": round(net_profit, 2),
        "balance_after": round(current_balance, 2),
        "reason": reason
    })

def place_virtual_order(side: str, sl: float, tp: float, entry_trigger: str, price: float, time_str: str):
    global ticket_counter
    ticket_counter += 1
    
    volume = calc_risk_volume(price, sl) if sl > 0 else FALLBACK_VOLUME_LOTS
    
    open_positions[ticket_counter] = {
        "ticket": ticket_counter,
        "side": side,
        "price_open": price,
        "volume": volume,
        "sl": sl,
        "tp": 0.0 if USE_TRAILING_INSTEAD_OF_TP else tp,
        "entry_trigger": entry_trigger,
        "open_time": time_str,
        "freerisk_active": False
    }

# ========= Main Loop =========

def main():
    global current_balance
    print(f"Loading data from {EXCEL_PATH}...")
    try:
        raw_df = pd.read_excel(EXCEL_PATH)
    except Exception as e:
        print(f"Failed to load Excel: {e}")
        return

    # Vectorized indicator setup
    df = prepare_data(raw_df)
    df = df.dropna()
    print(f"Data prepared. {len(df)} rows ready for backtesting.")

    for index, row in df.iterrows():
        current_time = str(row.get('time', index))
        tick_bid = row['close'] # Approximation for backtesting
        tick_ask = row['close'] + (0.050) # Approx 50 points spread
        
        # 1. Internal Broker Check: SL & TP Exits
        for ticket in list(open_positions.keys()):
            pos = open_positions[ticket]
            
            if pos["side"] == "long":
                if row['low'] <= pos["sl"]:
                    close_virtual_position(ticket, pos["sl"], current_time, "SL Hit")
                elif pos["tp"] > 0 and row['high'] >= pos["tp"]:
                    close_virtual_position(ticket, pos["tp"], current_time, "TP Hit")
                    
            elif pos["side"] == "short":
                if row['high'] >= pos["sl"]:
                    close_virtual_position(ticket, pos["sl"], current_time, "SL Hit")
                elif pos["tp"] > 0 and row['low'] <= pos["tp"]:
                    close_virtual_position(ticket, pos["tp"], current_time, "TP Hit")

        # 2. Get new signal
        sig = evaluate_signal(row, POINT)
        desired_side = sig["side"]
        desired_sl = sig["sl_initial"]
        
        has_long = any(p["side"] == "long" for p in open_positions.values())
        has_short = any(p["side"] == "short" for p in open_positions.values())

        # 3. Entry Logic (Hedging)
        if desired_side == "long":
            if not has_long and not sig["is_range_zone"] and desired_sl != 0.0:
                place_virtual_order("long", desired_sl, sig["tp"], sig["entry_trigger"], tick_ask, current_time)
            elif has_long and FREERISK_ENABLED and not sig["is_range_zone"]:
                any_active = any(p["freerisk_active"] for p in open_positions.values() if p["side"] == "long")
                if any_active and desired_sl != 0.0:
                    place_virtual_order("long", desired_sl, sig["tp"], sig["entry_trigger"], tick_ask, current_time)
                    
        elif desired_side == "short":
            if not has_short and not sig["is_range_zone"] and desired_sl != 0.0:
                place_virtual_order("short", desired_sl, sig["tp"], sig["entry_trigger"], tick_bid, current_time)
            elif has_short and FREERISK_ENABLED and not sig["is_range_zone"]:
                any_active = any(p["freerisk_active"] for p in open_positions.values() if p["side"] == "short")
                if any_active and desired_sl != 0.0:
                    place_virtual_order("short", desired_sl, sig["tp"], sig["entry_trigger"], tick_bid, current_time)

        # 4. Trailing SL Logic
        for ticket, pos in open_positions.items():
            side = pos["side"]
            atr_val = sig["atr"]
            if atr_val <= 0: continue
            
            price_now = tick_bid if side == "long" else tick_ask
            
            # Freerisk Virtual Trailing
            if FREERISK_ENABLED:
                active = pos["freerisk_active"]
                if not active:
                    # Check Virtual TP for partial close simulation
                    vtp = sig["bollinger_upper"] if side == "long" else sig["bollinger_lower"]
                    tp_hit = (price_now >= vtp) if side == "long" else (price_now <= vtp)
                    
                    if tp_hit:
                        # Simulate partial close
                        pos["volume"] = max(0.01, pos["volume"] - FREERISK_PARTIAL_CLOSE_LOT)
                        pos["freerisk_active"] = True
                        
                        new_sl = (price_now - FREERISK_TRAIL_ATR_MULT * atr_val) if side == "long" else (price_now + FREERISK_TRAIL_ATR_MULT * atr_val)
                        if side == "long" and new_sl >= price_now: new_sl = price_now - atr_val
                        if side == "short" and new_sl <= price_now: new_sl = price_now + atr_val
                        pos["sl"] = new_sl
                        continue
                else:
                    target_sl = (price_now - FREERISK_TRAIL_ATR_MULT * atr_val) if side == "long" else (price_now + FREERISK_TRAIL_ATR_MULT * atr_val)
                    tighten = (target_sl > pos["sl"] + MIN_SL_BUMP_POINTS*POINT) if side == "long" else (target_sl < pos["sl"] - MIN_SL_BUMP_POINTS*POINT)
                    if tighten:
                        if side == "long" and target_sl < price_now: pos["sl"] = target_sl
                        if side == "short" and target_sl > price_now: pos["sl"] = target_sl
                    continue

            # Standard ATR Virtual Trailing
            if USE_TRAILING_INSTEAD_OF_TP and not pos["freerisk_active"]:
                target_sl = (price_now - TRAIL_ATR_MULTIPLIER * atr_val) if side == "long" else (price_now + TRAIL_ATR_MULTIPLIER * atr_val)
                tighten = (target_sl > pos["sl"] + MIN_SL_BUMP_POINTS*POINT) if side == "long" else (target_sl < pos["sl"] - MIN_SL_BUMP_POINTS*POINT)
                
                if tighten:
                    if side == "long" and target_sl < price_now: pos["sl"] = target_sl
                    if side == "short" and target_sl > price_now: pos["sl"] = target_sl

    # End of backtest reporting
    print("Backtest Complete!")
    print(f"Final Balance: ${current_balance:.2f}")
    
    if trade_journal:
        report_df = pd.DataFrame(trade_journal)
        report_path = os.path.join(os.path.dirname(__file__), f"{SYMBOL}_backtest_report.csv")
        report_df.to_csv(report_path, index=False)
        print(f"Detailed trade journal saved to: {report_path}")

if __name__ == "__main__":
    main()