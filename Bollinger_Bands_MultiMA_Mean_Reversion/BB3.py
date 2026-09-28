#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import time
import subprocess
import platform
import numpy as np
import pandas as pd
import MetaTrader5 as mt5
from datetime import datetime

# --- MT5 HARDCODED CREDENTIALS ---
MT5_PATH = r"C:\MetaTrader 5_G\terminal64.exe"
MT5_LOGIN = int(os.getenv("MT5_LOGIN", "0"))          # Replace with your account login
MT5_PASSWORD = os.getenv("MT5_PASSWORD", "")      # Replace with your account password
MT5_SERVER = "MetaQuotes-Demo" # Replace with your broker's server name

# --- STRATEGY PARAMETERS ---
SYMBOL = "XAUUSD"
TIMEFRAME = mt5.TIMEFRAME_M1
MAGIC_CONSTANT = 1001
MAGIC_TRAIL = 1002
JOURNAL_FILE = "trading_journal.csv"

def connect_mt5(symbol: str, attempts: int = 4, wait_sec: float = 2.5) -> bool:
    os.environ["MT5_PATH"] = MT5_PATH

    if not os.path.exists(MT5_PATH):
        print(f"[ERROR] MT5 path does not exist: {MT5_PATH}")
        return False

    try:
        subprocess.Popen([MT5_PATH, "/portable"], close_fds=(platform.system() != "Windows"))
        time.sleep(2.0)
    except Exception as e:
        print(f"[WARN] Could not auto-start MT5 process: {e}")

    last_err = None

    for i in range(1, attempts + 1):
        print(f"[INFO] Connecting to MT5... Attempt {i}/{attempts}")
        
        ok = mt5.initialize(path=MT5_PATH, login=MT5_LOGIN, password=MT5_PASSWORD, server=MT5_SERVER)
        
        if ok:
            acc = mt5.account_info()
            if acc:
                print(f"[SUCCESS] Connected! Login={acc.login}, Server={acc.server}, Balance={acc.balance}")
            
            sym = mt5.symbol_info(symbol)
            if sym is None or not sym.visible:
                if not mt5.symbol_select(symbol, True):
                    print(f"[ERROR] Failed to select symbol {symbol}.")
                    return False
            return True
            
        last_err = mt5.last_error()
        print(f"[WARN] Initialization failed: {last_err}")
        mt5.shutdown()
        time.sleep(wait_sec)

    print(f"[FATAL] Could not connect. Last error: {last_err}")
    return False

def get_data(symbol, n_candles=100):
    """Fetches candle data and calculates indicators."""
    rates = mt5.copy_rates_from_pos(symbol, TIMEFRAME, 0, n_candles)
    if rates is None:
        return None
    
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    
    # Calculate MA1: Smoothed MA 13 (SMMA 13 = EMA with alpha 1/13)
    df['ma1'] = df['close'].ewm(alpha=1/13, adjust=False).mean()
    
    # Calculate MA2: EMA 18
    df['ma2'] = df['close'].ewm(span=18, adjust=False).mean()
    
    # Calculate MA3: EMA 50
    df['ma3'] = df['close'].ewm(span=50, adjust=False).mean()
    
    # Calculate Bollinger Band 20 (Middle line = SMA 20)
    df['bb_mid'] = df['close'].rolling(window=20).mean()
    
    # Calculate ATR 14
    df['prev_close'] = df['close'].shift(1)
    df['tr'] = np.maximum(df['high'] - df['low'], 
               np.maximum(abs(df['high'] - df['prev_close']), abs(df['low'] - df['prev_close'])))
    df['atr'] = df['tr'].rolling(window=14).mean()
    
    return df

def calculate_lot_size(symbol, stop_loss_dist_points, balance, risk_percent=0.005):
    """Calculates lot size using the broker's native profit calculator for 100% accuracy."""
    sym_info = mt5.symbol_info(symbol)
    risk_amount = balance * risk_percent
    
    tick = mt5.symbol_info_tick(symbol)
    if tick is None or sym_info is None:
        return 0.01 
        
    test_lot = 1.0
    price_open = tick.ask
    price_close = price_open - stop_loss_dist_points
    
    loss_for_one_lot = mt5.order_calc_profit(mt5.ORDER_TYPE_BUY, symbol, test_lot, price_open, price_close)
    
    if loss_for_one_lot is None or loss_for_one_lot == 0:
        print("[WARN] order_calc_profit failed. Falling back to minimum lot.")
        return sym_info.volume_min
        
    loss_for_one_lot = abs(loss_for_one_lot)
    
    raw_lot = (risk_amount / loss_for_one_lot) * test_lot
    lot = round(raw_lot / sym_info.volume_step) * sym_info.volume_step
    lot = max(sym_info.volume_min, min(lot, sym_info.volume_max))
    
    margin_required = mt5.order_calc_margin(mt5.ORDER_TYPE_BUY, symbol, lot, tick.ask)
    acc = mt5.account_info()
    
    if margin_required and acc and margin_required > (acc.margin_free * 0.8):
        safe_volume = (acc.margin_free * 0.8) / (margin_required / lot)
        lot = round(safe_volume / sym_info.volume_step) * sym_info.volume_step
        lot = max(sym_info.volume_min, lot)

    return lot

def open_position(symbol, order_type, lot, price, sl, tp, magic):
    """Executes a trade order."""
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": lot,
        "type": order_type,
        "price": price,
        "sl": sl,
        "tp": tp,
        "deviation": 20,
        "magic": magic,
        "comment": "Constant Setup" if magic == MAGIC_CONSTANT else "Trailing Setup",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    return mt5.order_send(request)

def update_journal(active_tickets):
    """Checks for closed trades and updates the CSV journal safely."""
    if not os.path.exists(JOURNAL_FILE):
        df_journal = pd.DataFrame(columns=[
            "Ticket", "OpenTime", "Type", "Lot", "Magic", "OpenPrice", 
            "SL", "TP", "CloseTime", "ClosePrice", "Profit", "Status"
        ])
        df_journal.to_csv(JOURNAL_FILE, index=False)
    else:
        df_journal = pd.read_csv(JOURNAL_FILE)
        
        for col in ['CloseTime', 'Status', 'ClosePrice', 'Profit']:
            if col in df_journal.columns:
                df_journal[col] = df_journal[col].astype(object)

    open_positions = mt5.positions_get(symbol=SYMBOL)
    open_tickets = [p.ticket for p in open_positions] if open_positions else []

    updated = False
    for ticket in list(active_tickets):
        if ticket not in open_tickets:
            deals = mt5.history_deals_get(position=ticket)
            if deals:
                close_deal = deals[-1]
                idx = df_journal.index[df_journal['Ticket'] == ticket].tolist()
                if idx:
                    df_journal.at[idx[0], 'CloseTime'] = datetime.fromtimestamp(close_deal.time).strftime('%Y-%m-%d %H:%M:%S')
                    df_journal.at[idx[0], 'ClosePrice'] = close_deal.price
                    df_journal.at[idx[0], 'Profit'] = close_deal.profit
                    df_journal.at[idx[0], 'Status'] = "CLOSED"
                    updated = True
                    print(f"[JOURNAL] Trade {ticket} closed. Profit: {close_deal.profit}")
            active_tickets.remove(ticket)

    if updated:
        df_journal.to_csv(JOURNAL_FILE, index=False)

def log_new_trade(ticket, magic, order_type, lot, price, sl, tp):
    """Appends a newly opened trade to the CSV journal."""
    new_data = {
        "Ticket": ticket,
        "OpenTime": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        "Type": "BUY" if order_type == mt5.ORDER_TYPE_BUY else "SELL",
        "Lot": lot,
        "Magic": magic,
        "OpenPrice": price,
        "SL": sl,
        "TP": tp,
        "CloseTime": "",
        "ClosePrice": "",
        "Profit": "",
        "Status": "OPEN"
    }
    df = pd.DataFrame([new_data])
    df.to_csv(JOURNAL_FILE, mode='a', header=not os.path.exists(JOURNAL_FILE), index=False)

def trail_stop_loss(symbol, current_atr):
    """Updates the stop loss for active trailing positions."""
    positions = mt5.positions_get(symbol=symbol)
    if not positions:
        return

    sym_info = mt5.symbol_info(symbol)
    trail_dist = 1.2 * current_atr

    for pos in positions:
        if pos.magic == MAGIC_TRAIL:
            tick = mt5.symbol_info_tick(symbol)
            new_sl = 0.0
            
            if pos.type == mt5.ORDER_TYPE_BUY:
                new_sl = round(tick.bid - trail_dist, sym_info.digits)
                if new_sl > pos.sl and new_sl < tick.bid:
                    request = {
                        "action": mt5.TRADE_ACTION_SLTP,
                        "position": pos.ticket,
                        "symbol": symbol,
                        "sl": new_sl,
                        "tp": pos.tp
                    }
                    mt5.order_send(request)
                    print(f"[TRAILING] Updated BUY {pos.ticket} SL to {new_sl}")

            elif pos.type == mt5.ORDER_TYPE_SELL:
                new_sl = round(tick.ask + trail_dist, sym_info.digits)
                if (new_sl < pos.sl or pos.sl == 0.0) and new_sl > tick.ask:
                    request = {
                        "action": mt5.TRADE_ACTION_SLTP,
                        "position": pos.ticket,
                        "symbol": symbol,
                        "sl": new_sl,
                        "tp": pos.tp
                    }
                    mt5.order_send(request)
                    print(f"[TRAILING] Updated SELL {pos.ticket} SL to {new_sl}")

# --- MAIN LOOP ---
def run_bot():
    if not connect_mt5(SYMBOL):
        return

    print("==================================================")
    print(f"Starting Strategy on {SYMBOL} ({TIMEFRAME} Timeframe)")
    print("==================================================")

    last_bar_time = 0
    last_trade_time = 0  # NEW: Tracks the exact minute a trade was last opened
    active_tickets = set()

    open_pos = mt5.positions_get(symbol=SYMBOL)
    if open_pos:
        for p in open_pos:
            if p.magic in [MAGIC_CONSTANT, MAGIC_TRAIL]:
                active_tickets.add(p.ticket)

    while True:
        rates = mt5.copy_rates_from_pos(SYMBOL, TIMEFRAME, 0, 1)
        if rates is None:
            time.sleep(1)
            continue
            
        current_bar_time = rates[0]['time']

        if current_bar_time > last_bar_time:
            last_bar_time = current_bar_time
            dt_str = datetime.fromtimestamp(current_bar_time).strftime('%Y-%m-%d %H:%M')
            
            update_journal(active_tickets)
            
            df = get_data(SYMBOL, n_candles=100)
            if df is None or df.empty or pd.isna(df['atr'].iloc[-1]):
                continue
                
            curr = df.iloc[-2] 
            prev = df.iloc[-3]
            
            trail_stop_loss(SYMBOL, curr['atr'])
            
            trend_bearish = (curr['ma1'] < curr['ma3']) and (curr['ma2'] < curr['ma3'])
            trend_bullish = (curr['ma1'] > curr['ma3']) and (curr['ma2'] > curr['ma3'])
            
            ma_high = max(curr['ma1'], curr['ma2'])
            ma_low = min(curr['ma1'], curr['ma2'])
            bb_is_between = (ma_low <= curr['bb_mid'] <= ma_high)
            
            cross_down = (prev['close'] < prev['ma2']) and (curr['high'] >= curr['ma2']) and (curr['close'] < curr['ma2'])
            cross_up = (prev['close'] > prev['ma2']) and (curr['low'] <= curr['ma2']) and (curr['close'] > curr['ma2'])
            
            print(f"\n[{dt_str}] Close: {curr['close']:.2f} | MA1: {curr['ma1']:.2f} | MA2: {curr['ma2']:.2f} | MA3: {curr['ma3']:.2f}")
            print(f"  -> Trend Bearish: {trend_bearish} | Trend Bullish: {trend_bullish}")
            print(f"  -> BB Mid ({curr['bb_mid']:.2f}) Between MA1/MA2: {bb_is_between}")
            
            signal = None
            if trend_bearish and bb_is_between and cross_down:
                signal = "SELL"
            elif trend_bullish and bb_is_between and cross_up:
                signal = "BUY"
            
            if signal:
                # --- NEW COOLDOWN LOGIC ---
                candles_passed = (current_bar_time - last_trade_time) / 60
                
                if last_trade_time > 0 and candles_passed < 5:
                    print(f">>> SIGNAL IGNORED ({signal}): Cooldown active. Only {int(candles_passed)} candles since last trade.")
                else:
                    print(f">>> TRIGGER FOUND: {signal}! Executing trades...")
                    
                    acc = mt5.account_info()
                    sym_info = mt5.symbol_info(SYMBOL)
                    
                    sl_dist_points = 1.2 * curr['atr']
                    tp_dist_points = 1.8 * curr['atr']
                    
                    lot = calculate_lot_size(SYMBOL, sl_dist_points, acc.balance, risk_percent=0.005)
                    
                    tick = mt5.symbol_info_tick(SYMBOL)
                    
                    if signal == "BUY":
                        price = tick.ask
                        sl_const = round(price - sl_dist_points, sym_info.digits)
                        tp_const = round(price + tp_dist_points, sym_info.digits)
                        sl_trail = round(price - sl_dist_points, sym_info.digits)
                        
                        res_const = open_position(SYMBOL, mt5.ORDER_TYPE_BUY, lot, price, sl_const, tp_const, MAGIC_CONSTANT)
                        res_trail = open_position(SYMBOL, mt5.ORDER_TYPE_BUY, lot, price, sl_trail, 0.0, MAGIC_TRAIL)
                        
                    elif signal == "SELL":
                        price = tick.bid
                        sl_const = round(price + sl_dist_points, sym_info.digits)
                        tp_const = round(price - tp_dist_points, sym_info.digits)
                        sl_trail = round(price + sl_dist_points, sym_info.digits)
                        
                        res_const = open_position(SYMBOL, mt5.ORDER_TYPE_SELL, lot, price, sl_const, tp_const, MAGIC_CONSTANT)
                        res_trail = open_position(SYMBOL, mt5.ORDER_TYPE_SELL, lot, price, sl_trail, 0.0, MAGIC_TRAIL)

                    trade_opened = False

                    if res_const and res_const.retcode == mt5.TRADE_RETCODE_DONE:
                        print(f"[SUCCESS] Constant Position Opened! Ticket: {res_const.order}")
                        active_tickets.add(res_const.order)
                        log_new_trade(res_const.order, MAGIC_CONSTANT, res_const.request.type, lot, price, sl_const, tp_const)
                        trade_opened = True
                    else:
                        err = res_const.retcode if res_const else "Unknown"
                        print(f"[ERROR] Constant trade failed. Code: {err}")

                    if res_trail and res_trail.retcode == mt5.TRADE_RETCODE_DONE:
                        print(f"[SUCCESS] Trailing Position Opened! Ticket: {res_trail.order}")
                        active_tickets.add(res_trail.order)
                        log_new_trade(res_trail.order, MAGIC_TRAIL, res_trail.request.type, lot, price, sl_trail, 0.0)
                        trade_opened = True
                    else:
                        err = res_trail.retcode if res_trail else "Unknown"
                        print(f"[ERROR] Trailing trade failed. Code: {err}")
                        
                    # Reset the cooldown timer if at least one trade successfully fired
                    if trade_opened:
                        last_trade_time = current_bar_time
        
        time.sleep(1)

if __name__ == "__main__":
    try:
        run_bot()
    except KeyboardInterrupt:
        print("\nStopping strategy bot...")
        mt5.shutdown()