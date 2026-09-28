import time
import os
import csv
from datetime import datetime, timezone
import MetaTrader5 as mt5
import config
import mt5_connector
import indicators

# --- State Management ---
last_processed_candle = {tf: None for tf in config.TIMEFRAMES}
open_trailing_tickets = {} 
error_logged = {tf: False for tf in config.TIMEFRAMES} # Prevents spamming data errors

CSV_FILE = "trading_journal.csv"

def init_csv():
    if not os.path.exists(CSV_FILE):
        with open(CSV_FILE, mode='w', newline='') as file:
            writer = csv.writer(file)
            writer.writerow(["ticket", "entry_time", "exit_time", "side", "timeframe", "sl", "tp", "profit"])

def log_trade(ticket, entry_time, exit_time, side, timeframe, sl, tp, profit):
    with open(CSV_FILE, mode='a', newline='') as file:
        writer = csv.writer(file)
        writer.writerow([ticket, entry_time, exit_time, side, timeframe, sl, tp, profit])

def log(msg):
    print(f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] {msg}")

def execute_signal(symbol, side, timeframe, current_price, current_atr, tick_size):
    sl_dist = current_atr * config.SL_ATR_MULT
    tp_dist = current_atr * config.TP_ATR_MULT
    
    sl_points = sl_dist / tick_size
    volume = mt5_connector.calculate_risk_volume(symbol, sl_points, config.RISK_PERCENT_PER_TICKET)

    if side == "BUY":
        order_type = mt5.ORDER_TYPE_BUY
        sl = current_price - sl_dist
        tp_hard = current_price + tp_dist
    else: 
        order_type = mt5.ORDER_TYPE_SELL
        sl = current_price + sl_dist
        tp_hard = current_price - tp_dist

    digits = mt5.symbol_info(symbol).digits
    sl = round(sl, digits)
    tp_hard = round(tp_hard, digits)

    log(f"🚀 EXECUTING {side} on {timeframe}! Risking {config.RISK_PERCENT_PER_TICKET}%. Vol: {volume}. SL: {sl}")

    t1 = mt5_connector.place_trade(symbol, order_type, volume, current_price, sl, tp_hard, f"{timeframe}:T1")
    t2 = mt5_connector.place_trade(symbol, order_type, volume, current_price, sl, 0.0, f"{timeframe}:T2")

    entry_time = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')

    if t2:
        open_trailing_tickets[t2] = {"side": side, "entry_time": entry_time, "tf": timeframe, "sl": sl, "tp_initial": "Runner"}
    if t1:
        open_trailing_tickets[t1] = {"side": side, "entry_time": entry_time, "tf": timeframe, "sl": sl, "tp_initial": tp_hard, "is_t1": True}

def manage_trailing_stops_and_journal(symbol, current_atr):
    positions = mt5.positions_get(symbol=symbol)
    open_tickets_mt5 = [p.ticket for p in positions] if positions else []
    
    digits = mt5.symbol_info(symbol).digits
    tick = mt5.symbol_info_tick(symbol)
    if not tick: return
    
    tickets_to_remove = []

    for ticket, data in open_trailing_tickets.items():
        if ticket not in open_tickets_mt5:
            profit = mt5_connector.get_closed_trade_profit(ticket)
            exit_time = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
            log(f"💰 TRADE CLOSED | Ticket: {ticket} | Profit: ${profit:.2f}")
            log_trade(ticket, data["entry_time"], exit_time, data["side"], data["tf"], data["sl"], data["tp_initial"], profit)
            tickets_to_remove.append(ticket)
            continue
        
        if data.get("is_t1"): continue 
        
        pos = next(p for p in positions if p.ticket == ticket)
        trail_dist = current_atr * config.TRAIL_ATR_MULT
        
        if data["side"] == "BUY":
            new_sl = tick.bid - trail_dist
            if new_sl > pos.sl + (10 * mt5.symbol_info(symbol).point): 
                new_sl = round(new_sl, digits)
                if mt5_connector.modify_sl(symbol, ticket, new_sl):
                    log(f"🛡️ Trailed SL (BUY) ticket {ticket} to {new_sl}")
                    open_trailing_tickets[ticket]["sl"] = new_sl
                    
        elif data["side"] == "SELL":
            new_sl = tick.ask + trail_dist
            if pos.sl == 0.0 or new_sl < pos.sl - (10 * mt5.symbol_info(symbol).point):
                new_sl = round(new_sl, digits)
                if mt5_connector.modify_sl(symbol, ticket, new_sl):
                    log(f"🛡️ Trailed SL (SELL) ticket {ticket} to {new_sl}")
                    open_trailing_tickets[ticket]["sl"] = new_sl

    for tk in tickets_to_remove:
        del open_trailing_tickets[tk]

def main():
    mt5_connector.connect()
    init_csv()
    symbol = config.SYMBOL
    
    # Check if symbol is actually visible
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        log(f"❌ CRITICAL ERROR: MT5 cannot find symbol '{symbol}'. Check your config.py!")
        mt5.shutdown()
        return

    tick_size = symbol_info.point
    log(f"Orchestrator started. Monitoring {symbol} on enabled timeframes...")

    while True:
        try:
            for tf, enabled in config.TIMEFRAMES.items():
                if not enabled: continue
                
                df = mt5_connector.get_historical_data(symbol, tf, 3000)
                if df is None or len(df) < 50:
                    if not error_logged[tf]:
                        log(f"⚠️ Warning: Could not fetch enough data for {tf}. Waiting...")
                        error_logged[tf] = True
                    continue
                else:
                    error_logged[tf] = False # Reset error flag if data comes back

                last_completed_time = df.iloc[-2]['time']
                if last_processed_candle[tf] == last_completed_time:
                    continue # Waiting for next candle

                # NEW CANDLE HAS CLOSED! Calculate indicators.
                df = indicators.apply_indicators(df, config.KALMAN_ADAPT_LEN, config.KALMAN_K_R, config.KALMAN_K_Q, config.MA_LENGTH, config.MA_TYPE, tick_size)
                
                ma_prev = df.iloc[-3]['MA']
                kalman_prev = df.iloc[-3]['Kalman']
                
                ma_curr = df.iloc[-2]['MA']
                kalman_curr = df.iloc[-2]['Kalman']
                
                kalman_is_green = df.iloc[-2]['Kalman_Green']
                kalman_is_red = df.iloc[-2]['Kalman_Red']
                current_atr = df.iloc[-2]['ATR']
                
                # --- HEARTBEAT LOG ---
                trend_color = "🟢 GREEN" if kalman_is_green else ("🔴 RED" if kalman_is_red else "⚪ FLAT")
                log(f"[{tf}] Candle Closed. MA: {ma_curr:.2f} | Kalman: {kalman_curr:.2f} | Trend: {trend_color}")
                # ---------------------

                buy_signal = (ma_prev <= kalman_prev) and (ma_curr > kalman_curr) and kalman_is_green
                sell_signal = (ma_prev >= kalman_prev) and (ma_curr < kalman_curr) and kalman_is_red

                if buy_signal:
                    tick = mt5.symbol_info_tick(symbol)
                    execute_signal(symbol, "BUY", tf, tick.ask, current_atr, tick_size)
                    
                elif sell_signal:
                    tick = mt5.symbol_info_tick(symbol)
                    execute_signal(symbol, "SELL", tf, tick.bid, current_atr, tick_size)
                
                # Update processed time whether we traded or not
                last_processed_candle[tf] = last_completed_time

            # Retrieve ATR from 1m for trailing stops
            df_trail = mt5_connector.get_historical_data(symbol, "1m", 2000)
            if df_trail is not None:
                df_trail['ATR'] = indicators.calc_atr(df_trail, config.KALMAN_ADAPT_LEN)
                current_atr_1m = df_trail.iloc[-1]['ATR']
                manage_trailing_stops_and_journal(symbol, current_atr_1m)

            time.sleep(1) 

        except KeyboardInterrupt:
            log("Bot stopped by user.")
            break
        except Exception as e:
            log(f"❌ Error in main loop: {e}")
            time.sleep(5)

    mt5.shutdown()

if __name__ == "__main__":
    main()