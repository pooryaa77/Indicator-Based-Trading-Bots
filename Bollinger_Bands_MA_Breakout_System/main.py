import time
import math
import pandas as pd
import pandas_ta as ta
import MetaTrader5 as mt5
from datetime import datetime
from mt5_setup import connect_mt5
import journal_manager

SYMBOL = "XAUUSD"
TIMEFRAME = mt5.TIMEFRAME_M1
RISK_PERCENT = 0.005  # 0.5% per position

def calculate_smma(series, length):
    return series.ewm(alpha=1.0/length, adjust=False).mean()

def get_data(symbol, n_candles=100):
    rates = mt5.copy_rates_from_pos(symbol, TIMEFRAME, 0, n_candles)
    if rates is None or len(rates) == 0:
        return None
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    
    # Calculate Indicators
    df['ma1'] = calculate_smma(df['close'], 13) # SMMA 13
    df['ma2'] = df['close'].ewm(span=18, adjust=False).mean() # EMA 18
    df['ma3'] = df['close'].ewm(span=50, adjust=False).mean() # EMA 50
    
    # Bollinger Bands
    bbands = ta.bbands(df['close'], length=20, std=2)
    if bbands is not None:
        df['bb_mid'] = bbands['BBM_20_2.0_2.0']
    else:
        df['bb_mid'] = pd.Series([None] * len(df))
        
    df['atr'] = ta.atr(df['high'], df['low'], df['close'], length=14)
    
    return df

def calculate_volume(sl_distance_price):
    account_info = mt5.account_info()
    if account_info is None:
        return 0.01
    balance = account_info.balance
    risk_amount = balance * RISK_PERCENT
    
    symbol_info = mt5.symbol_info(SYMBOL)
    contract_size = symbol_info.trade_contract_size
    volume_step = symbol_info.volume_step
    volume_min = symbol_info.volume_min
    volume_max = symbol_info.volume_max
    
    if contract_size == 0 or sl_distance_price <= 0:
        return volume_min

    # Calculate volume based on risk (Price difference * Contract Size)
    # Assumes account currency is USD and pair quote is USD (e.g. XAUUSD)
    monetary_risk_per_lot = sl_distance_price * contract_size
    
    if monetary_risk_per_lot == 0:
        return volume_min
        
    raw_volume = risk_amount / monetary_risk_per_lot
    
    # Round to volume step
    steps = int(raw_volume / volume_step)
    final_volume = steps * volume_step
    
    if final_volume < volume_min:
        final_volume = volume_min
    elif final_volume > volume_max:
        final_volume = volume_max
        
    return round(final_volume, 2)

def send_order(order_type, volume, price, sl, tp, comment):
    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": SYMBOL,
        "volume": volume,
        "type": order_type,
        "price": price,
        "sl": sl,
        "tp": tp,
        "deviation": 20,
        "magic": 123456,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    
    result = mt5.order_send(request)
    if result.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"[ERROR] Order send failed, retcode={result.retcode}")
        return None
    return result

def update_trailing_stops(current_price):
    positions = mt5.positions_get(symbol=SYMBOL)
    if not positions:
        return
        
    df = get_data(SYMBOL, 50)
    if df is None or df.empty:
        return
    
    current_atr = df['atr'].iloc[-1]
    if pd.isna(current_atr):
        return
        
    sl_distance = 1.2 * current_atr
    symbol_info = mt5.symbol_info(SYMBOL)
    point = symbol_info.point
    
    for pos in positions:
        # Check if it's our trailing position
        if pos.magic == 123456 and "Trail" in pos.comment:
            new_sl = pos.sl
            if pos.type == mt5.ORDER_TYPE_BUY:
                candidate_sl = current_price - sl_distance
                # Only move SL up
                if candidate_sl > pos.sl or pos.sl == 0:
                    new_sl = candidate_sl
            elif pos.type == mt5.ORDER_TYPE_SELL:
                candidate_sl = current_price + sl_distance
                # Only move SL down
                if candidate_sl < pos.sl or pos.sl == 0:
                    new_sl = candidate_sl
            
            # Normalize to avoid invalid prices
            new_sl = round(new_sl, symbol_info.digits)
            
            # Update SL if changed by at least 1 point
            if abs(new_sl - pos.sl) > point:
                request = {
                    "action": mt5.TRADE_ACTION_SLTP,
                    "position": pos.ticket,
                    "symbol": SYMBOL,
                    "sl": new_sl,
                    "tp": pos.tp
                }
                result = mt5.order_send(request)
                if result.retcode != mt5.TRADE_RETCODE_DONE:
                    print(f"[WARN] Failed to update trailing SL for ticket {pos.ticket}, retcode={result.retcode}")
                else:
                    print(f"[INFO] Trailing SL updated for ticket {pos.ticket} to {new_sl}")

def check_closed_positions():
    open_tickets = journal_manager.get_open_tickets()
    if not open_tickets:
        return
        
    # Get history for the last 7 days
    from_date = datetime.now() - pd.Timedelta(days=7)
    to_date = datetime.now() + pd.Timedelta(days=1)
    
    history_deals = mt5.history_deals_get(from_date, to_date)
    if history_deals is None:
        return
        
    # Group history deals by position ID
    closed_positions = {}
    for deal in history_deals:
        if deal.entry == mt5.DEAL_ENTRY_OUT:
            pos_id = deal.position_id
            if pos_id in open_tickets:
                if pos_id not in closed_positions:
                    closed_positions[pos_id] = 0.0
                closed_positions[pos_id] += deal.profit
                
    for pos_id, profit in closed_positions.items():
        journal_manager.log_close_position(pos_id, profit, "Closed")
        print(f"[INFO] Logged closed position {pos_id} with profit {profit}")

def check_triggers(df):
    if len(df) < 3:
        return False, None
        
    prev = df.iloc[-2]
    prev2 = df.iloc[-3]
    
    # Trend rules
    bullish = prev['ma1'] > prev['ma3'] and prev['ma2'] > prev['ma3']
    bearish = prev['ma1'] < prev['ma3'] and prev['ma2'] < prev['ma3']
    
    # BB mid between ma1 and ma2
    bb_between = (min(prev['ma1'], prev['ma2']) <= prev['bb_mid'] <= max(prev['ma1'], prev['ma2']))
    
    if not bb_between:
        return False, None
        
    # Trigger rules
    # 1. Bearish trend + BB mid between ma1/ma2 + price crossed ma1 (downwards) -> Sell
    if bearish and prev['close'] < prev['ma1'] and prev2['close'] >= prev2['ma1']:
        return True, 'sell'
        
    # 2. Bullish trend + BB mid between ma1/ma2 + price crossed ma1 (upwards) -> Buy
    if bullish and prev['close'] > prev['ma1'] and prev2['close'] <= prev2['ma1']:
        return True, 'buy'
        
    return False, None

def print_situation(df):
    prev = df.iloc[-2]
    print("\n--- Candle Closed ---")
    print(f"Time: {prev['time']}")
    print(f"Close: {prev['close']}")
    print(f"MA1 (SMMA13): {prev['ma1']:.2f}")
    print(f"MA2 (EMA18): {prev['ma2']:.2f}")
    print(f"MA3 (EMA50): {prev['ma3']:.2f}")
    print(f"BB Mid: {prev['bb_mid']:.2f}")
    print(f"ATR(14): {prev['atr']:.2f}")
    
    trend = "None"
    if prev['ma1'] > prev['ma3'] and prev['ma2'] > prev['ma3']:
        trend = "Bullish"
    elif prev['ma1'] < prev['ma3'] and prev['ma2'] < prev['ma3']:
        trend = "Bearish"
    print(f"Trend: {trend}")
    
    bb_between = (min(prev['ma1'], prev['ma2']) <= prev['bb_mid'] <= max(prev['ma1'], prev['ma2']))
    print(f"BB Mid between MA1 and MA2: {bb_between}")
    print("---------------------\n")

def main():
    if not connect_mt5(SYMBOL):
        return
        
    print("[INFO] Bot started. Waiting for 1-minute candle closes...")
    
    last_candle_time = None
    
    while True:
        df = get_data(SYMBOL, 100)
        if df is None or df.empty:
            time.sleep(1)
            continue
            
        current_candle_time = df['time'].iloc[-1]
        
        # When a new candle starts (meaning the previous one just closed)
        if last_candle_time is None:
            last_candle_time = current_candle_time
        elif current_candle_time > last_candle_time:
            last_candle_time = current_candle_time
            
            # Print situation
            print_situation(df)
            
            # Check closed positions and log them
            check_closed_positions()
            
            # Check and update trailing stops for active positions
            current_price = df['close'].iloc[-1]
            update_trailing_stops(current_price)
            
            # Check for triggers based on closed candle
            triggered, direction = check_triggers(df)
            if triggered:
                print(f"[TRIGGER] Trigger detected: {direction.upper()}")
                
                prev = df.iloc[-2]
                atr = prev['atr']
                sl_distance = 1.2 * atr
                tp_distance = 1.8 * atr
                
                volume = calculate_volume(sl_distance)
                print(f"[INFO] Calculated volume per position: {volume}")
                
                symbol_info = mt5.symbol_info(SYMBOL)
                if direction == 'buy':
                    price = symbol_info.ask
                    sl = price - sl_distance
                    tp = price + tp_distance
                    
                    # Position 1: Fixed
                    res1 = send_order(mt5.ORDER_TYPE_BUY, volume, price, sl, tp, "BBMA_Fixed")
                    if res1:
                        journal_manager.log_open_position(res1.order, 0, "Fixed", volume, res1.price, sl, tp)
                        print(f"[SUCCESS] Opened Fixed BUY. Ticket={res1.order}")
                        
                    # Position 2: Trailing
                    res2 = send_order(mt5.ORDER_TYPE_BUY, volume, price, sl, 0.0, "BBMA_Trail")
                    if res2:
                        journal_manager.log_open_position(res2.order, 0, "Trailing", volume, res2.price, sl, 0.0)
                        print(f"[SUCCESS] Opened Trailing BUY. Ticket={res2.order}")
                        
                elif direction == 'sell':
                    price = symbol_info.bid
                    sl = price + sl_distance
                    tp = price - tp_distance
                    
                    # Position 1: Fixed
                    res1 = send_order(mt5.ORDER_TYPE_SELL, volume, price, sl, tp, "BBMA_Fixed")
                    if res1:
                        journal_manager.log_open_position(res1.order, 1, "Fixed", volume, res1.price, sl, tp)
                        print(f"[SUCCESS] Opened Fixed SELL. Ticket={res1.order}")
                        
                    # Position 2: Trailing
                    res2 = send_order(mt5.ORDER_TYPE_SELL, volume, price, sl, 0.0, "BBMA_Trail")
                    if res2:
                        journal_manager.log_open_position(res2.order, 1, "Trailing", volume, res2.price, sl, 0.0)
                        print(f"[SUCCESS] Opened Trailing SELL. Ticket={res2.order}")
                        
        time.sleep(1)

if __name__ == "__main__":
    main()
