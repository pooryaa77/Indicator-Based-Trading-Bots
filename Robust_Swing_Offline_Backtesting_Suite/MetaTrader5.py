#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# FAKE MetaTrader5.py (Shadow Module for Backtesting)

import pandas as pd
import time
from datetime import datetime, timezone

# --- VIRTUAL BROKER STATE ---
_df = None
_current_step = 0
_virtual_positions = {}
_ticket_counter = 100000
_balance = 10000.0

# MT5 Constants used in your scripts
TIMEFRAME_M1 = 1
TIMEFRAME_M5 = 5
TIMEFRAME_M15 = 15
TIMEFRAME_H1 = 16385
TIMEFRAME_H2 = 16386
TIMEFRAME_H4 = 16388
TIMEFRAME_D1 = 16408

POSITION_TYPE_BUY = 0
POSITION_TYPE_SELL = 1
ORDER_TYPE_BUY = 0
ORDER_TYPE_SELL = 1
TRADE_ACTION_DEAL = 1
TRADE_ACTION_SLTP = 6
TRADE_RETCODE_DONE = 10009
ORDER_FILLING_IOC = 1

# --- CORE FUNCTIONS ---

def initialize(*args, **kwargs):
    global _df
    print("[MOCK MT5] Initializing Offline Backtester...")
    try:
        # Load your exact Excel file
        file_path = r"C:\Users\poori\OneDrive\Desktop\data\MT5\MT5_Data\1min\XAUUSD_1min.xlsx"
        _df = pd.read_excel(file_path)
        
        # Ensure standard column naming based on typical MT5 exports
        _df.columns = [c.lower() for c in _df.columns]
        if 'time' in _df.columns:
            _df['time'] = pd.to_datetime(_df['time']).astype('int64') // 10**9
            
        print(f"[MOCK MT5] Loaded {len(_df)} rows from Excel.")
        return True
    except Exception as e:
        print(f"[MOCK MT5] Failed to load Excel: {e}")
        return False

def shutdown():
    print(f"[MOCK MT5] Shutdown. Final Virtual Balance: {_balance:.2f}")
    return True

def last_error():
    return (1, "Mock Error")

# --- ACCOUNT & SYMBOL INFO ---

class _MockAccount:
    def __init__(self):
        self.login = 999999
        self.server = "Mock-Server"
        self.balance = _balance
        self.leverage = 100
        self.currency = "USD"

def account_info():
    return _MockAccount()

class _MockSymbol:
    def __init__(self, name):
        self.name = name
        self.visible = True
        self.digits = 3
        self.point = 0.001
        self.volume_min = 0.01
        self.volume_max = 100.0
        self.volume_step = 0.01
        self.trade_contract_size = 100
        self.trade_tick_value = 1.0
        self.trade_tick_size = 0.001

def symbol_info(symbol):
    return _MockSymbol(symbol)

def symbols_get():
    return [_MockSymbol("XAUUSD")]

def symbol_select(symbol, select):
    return True

class _MockTick:
    def __init__(self, bid, ask):
        self.bid = bid
        self.ask = ask

def symbol_info_tick(symbol):
    # Advance virtual time slightly when tick is requested to simulate market movement
    global _current_step
    if _df is None or _current_step >= len(_df):
        return _MockTick(0, 0)
    
    row = _df.iloc[_current_step]
    # Simulate a small spread
    bid = row['close']
    ask = row['close'] + 0.050 
    return _MockTick(bid, ask)

# --- DATA RETRIEVAL ---

def copy_rates_from_pos(symbol, timeframe, start_pos, count):
    global _current_step
    if _df is None or _current_step >= len(_df):
        return []
    
    # Slice the dataframe up to the current virtual time step
    start_idx = max(0, _current_step - count - start_pos)
    end_idx = _current_step - start_pos
    
    if start_idx >= end_idx:
        return []
        
    subset = _df.iloc[start_idx:end_idx].copy()
    
    # Advance the virtual time clock every time your scripts pull data
    # (Since autotrade.py loops infinitely, this moves the backtest forward)
    _current_step += 1 
    
    # Format to match MT5 numpy array structure
    records = subset.to_dict('records')
    return records

# --- TRADING EXECUTION ---

class _MockPosition:
    def __init__(self, ticket, p_type, price, vol, sl, tp, comment):
        self.ticket = ticket
        self.type = p_type
        self.price_open = price
        self.volume = vol
        self.sl = sl
        self.tp = tp
        self.comment = comment
        self.time = int(datetime.now(timezone.utc).timestamp())

def positions_get(symbol=None):
    return list(_virtual_positions.values())

class _MockOrderResult:
    def __init__(self, order_id, comment):
        self.retcode = TRADE_RETCODE_DONE
        self.order = order_id
        self.comment = comment

def order_send(req):
    global _ticket_counter, _balance
    action = req.get("action")
    symbol = req.get("symbol")
    
    # Place new order
    if action == TRADE_ACTION_DEAL:
        if req.get("position"):
            # CLOSING AN EXISTING POSITION
            ticket = req.get("position")
            if ticket in _virtual_positions:
                pos = _virtual_positions.pop(ticket)
                # Calculate rough virtual profit
                diff = req["price"] - pos.price_open if pos.type == POSITION_TYPE_BUY else pos.price_open - req["price"]
                profit = (diff / 0.001) * pos.volume * 1.0 # simplistic mock calc
                _balance += profit
                print(f"[MOCK MT5] Closed Ticket {ticket}. Profit: {profit:.2f}. New Balance: {_balance:.2f}")
            return _MockOrderResult(ticket, "mock_close")
        else:
            # OPENING A NEW POSITION
            _ticket_counter += 1
            pos = _MockPosition(
                ticket=_ticket_counter,
                p_type=req.get("type"),
                price=req.get("price"),
                vol=req.get("volume"),
                sl=req.get("sl", 0.0),
                tp=req.get("tp", 0.0),
                comment=req.get("comment", "")
            )
            _virtual_positions[_ticket_counter] = pos
            return _MockOrderResult(_ticket_counter, "mock_open")
            
    # Modify SL/TP
    elif action == TRADE_ACTION_SLTP:
        ticket = req.get("position")
        if ticket in _virtual_positions:
            _virtual_positions[ticket].sl = req.get("sl", 0.0)
            _virtual_positions[ticket].tp = req.get("tp", 0.0)
        return _MockOrderResult(ticket, "mock_modify")

    return None

def history_deals_get(*args, **kwargs):
    # Your script checks history to calculate closed PnL for the CSV journal.
    # A full mock requires storing closed trades in a virtual history array.
    # For now, we return an empty list to keep the engine running smoothly.
    return []

def order_calc_profit(action, symbol, volume, price_open, price_close):
    # Simplistic mock profit calculator
    diff = price_close - price_open if action == ORDER_TYPE_BUY else price_open - price_close
    return (diff / 0.001) * volume * 1.0